//! Single canonical discrete-event combat kernel.
//!
//! A 1v1 pair fight is simply a 2-actor WorldState; a 5v5 teamfight is a 10-actor WorldState.
//! Resistance is computed ONCE at impact time from live stats & active shreds — never retroactively rescaled.
//! Every step emits a typed TraceEntry so total_damage == sum(trace.mitigated) holds by construction.

use crate::fsm::{
    AbsorbOutcome, BlockResult, BonePlatingFSM, CelestialOppositionFSM, ControlKind, ControlTimeline, DefenseBlockFSM,
    LifeFSM, ManaflowFSM, RegenWindowFSM, ShieldPoolKind, ShieldPools, VenomWindowFSM,
};
use crate::math::{
    combine_multiplicative, effective_resistance, mitigate_damage, resolve_recovery, vamp_heal_from_damage,
    DamageClass, RecoveryKind, ResistanceInput, EPS,
};
use crate::modifiers::{ActiveGrievous, ActiveShred, ActiveStatBuff, ModifierSet, ResistTarget};
use std::collections::HashSet;

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Team {
    Ally = 0,
    Enemy = 1,
}

#[derive(Debug, Clone, Default)]
pub struct BaseStats {
    pub ad: f64,
    pub ap: f64,
    pub max_hp: f64,
    pub armor: f64,
    pub bonus_armor: f64,
    pub mr: f64,
    pub bonus_mr: f64,
    pub ah: f64,
    pub as_pct: f64,
    pub lethality: f64,
    pub armor_pen_pct: f64,       // fraction 0..=1
    pub armor_pen_bonus_pct: f64, // fraction 0..=1
    pub flat_mpen: f64,
    pub mpen_pct: f64,            // fraction 0..=1
    pub magic_amp: f64,           // multiplier >= 1.0 (e.g. 1.12 Abyssal)
    pub lifesteal: f64,           // fraction 0..=1
    pub omnivamp: f64,            // fraction 0..=1
    pub hsp: f64,                 // heal & shield power fraction
    pub tenacity: f64,            // fraction 0..=1 (multiplicative Group A)
    pub phys_flat_red: f64,
    pub phys_flat_cap_ratio: f64,
    pub deaths_dance_ratio: f64,  // e.g. 0.30 melee, 0.10 ranged
    pub collector_threshold: f64, // e.g. 0.05 if holding The Collector
    pub revive_stasis_duration: f64,
    pub revive_hp_ratio: f64,
}

#[derive(Debug, Clone)]
pub struct ActorState {
    pub id: usize,
    pub team: Team,
    pub base: BaseStats,
    pub life: LifeFSM,
    pub pools: ShieldPools,
    pub cc: ControlTimeline,
    pub blocks: DefenseBlockFSM,
    pub celestial: Option<CelestialOppositionFSM>,
    pub bone_plating: Option<BonePlatingFSM>,
    pub regen: RegenWindowFSM,
    pub venom: VenomWindowFSM,
    pub manaflow: Option<ManaflowFSM>,
    pub modifiers: ModifierSet,
    pub damage_dealt: f64,
    pub damage_dealt_by_class: [f64; 3],
}

impl ActorState {
    pub fn new(id: usize, team: Team, base: BaseStats, revive_available: bool) -> Self {
        let max_hp = base.max_hp;
        Self {
            id,
            team,
            base,
            life: LifeFSM::new(revive_available),
            pools: ShieldPools::new(max_hp, max_hp),
            cc: ControlTimeline::default(),
            blocks: DefenseBlockFSM::default(),
            celestial: None,
            bone_plating: None,
            regen: RegenWindowFSM::default(),
            venom: VenomWindowFSM::default(),
            manaflow: None,
            modifiers: ModifierSet::default(),
            damage_dealt: 0.0,
            damage_dealt_by_class: [0.0; 3],
        }
    }

    pub fn live_armor(&self, t: f64) -> (f64, f64) {
        let delta = self.modifiers.stats_at(t);
        (self.base.armor + delta.armor, self.base.bonus_armor + delta.armor)
    }

    pub fn live_mr(&self, t: f64) -> f64 {
        self.base.mr + self.modifiers.stats_at(t).mr
    }
}

#[derive(Debug, Clone)]
pub enum EventKind {
    Damage {
        attacker: usize,
        target: usize,
        raw: f64,
        class: DamageClass,
        is_basic_or_on_hit: bool,
        is_projectile: bool,
        is_spell: bool,
        /// Burns/DoTs applied earlier keep ticking even if the caster is currently CC'd or dead!
        is_dot_tick: bool,
        /// Death's Dance deferred bleed carries its parent event_id; skipped if parent was blocked/skipped!
        deferred_from_parent: Option<u64>,
    },
    Heal {
        caster: usize,
        target: usize,
        base_amount: f64,
        kind: RecoveryKind,
    },
    Shield {
        caster: usize,
        target: usize,
        base_amount: f64,
        pool: ShieldPoolKind,
        duration: f64,
        grants_cc_immunity: bool,
    },
    ApplyShred {
        target: usize,
        shred: ActiveShred,
    },
    ApplyStatBuff {
        target: usize,
        buff: ActiveStatBuff,
    },
    ApplyGrievous {
        target: usize,
        grievous: ActiveGrievous,
    },
    ApplyCC {
        attacker: usize,
        target: usize,
        kind: ControlKind,
        duration: f64,
    },
    Cleanse {
        target: usize,
        removes_suppression: bool,
    },
    CompleteRevive {
        target: usize,
    },
}

#[derive(Debug, Clone)]
pub struct CombatEvent {
    pub id: u64,
    pub time: f64,
    pub order: u32,
    pub kind: EventKind,
}

#[derive(Debug, Clone)]
pub struct TraceEntry {
    pub event_id: u64,
    pub time: f64,
    pub applied: bool,
    pub skip_reason: Option<&'static str>,
    pub raw: f64,
    pub resistance_met: Option<f64>,
    pub mitigated: f64,
    pub absorb: AbsorbOutcome,
}

#[derive(Debug, Clone)]
pub struct WorldState {
    pub duration: f64,
    pub actors: Vec<ActorState>,
    pub applied_events: HashSet<u64>,
    pub blocked_events: HashSet<u64>,
    pub trace: Vec<TraceEntry>,
}

impl WorldState {
    pub fn new(duration: f64, actors: Vec<ActorState>) -> Self {
        Self {
            duration,
            actors,
            applied_events: HashSet::new(),
            blocked_events: HashSet::new(),
            trace: Vec::new(),
        }
    }

    pub fn step(&mut self, ev: CombatEvent) -> TraceEntry {
        let t = ev.time;
        let id = ev.id;
        match ev.kind {
            EventKind::Damage {
                attacker,
                target,
                raw,
                class,
                is_basic_or_on_hit,
                is_projectile,
                is_spell,
                is_dot_tick,
                deferred_from_parent,
            } => {
                // 1. Death's Dance trigger linkage: if parent hit was blocked/skipped, cancel deferred bleed!
                if let Some(parent_id) = deferred_from_parent {
                    if self.blocked_events.contains(&parent_id) || !self.applied_events.contains(&parent_id) {
                        let tr = TraceEntry {
                            event_id: id,
                            time: t,
                            applied: false,
                            skip_reason: Some("parent_blocked_or_skipped"),
                            raw,
                            resistance_met: None,
                            mitigated: 0.0,
                            absorb: AbsorbOutcome::default(),
                        };
                        self.trace.push(tr.clone());
                        return tr;
                    }
                }

                // 2. Attacker-alive and CC-hold gates MUST run BEFORE Braum E / Spell Shield consumption!
                if deferred_from_parent.is_none() && !is_dot_tick {
                    let att = &self.actors[attacker];
                    if !att.life.is_alive() {
                        let tr = TraceEntry {
                            event_id: id,
                            time: t,
                            applied: false,
                            skip_reason: Some("attacker_dead"),
                            raw,
                            resistance_met: None,
                            mitigated: 0.0,
                            absorb: AbsorbOutcome::default(),
                        };
                        self.blocked_events.insert(id);
                        self.trace.push(tr.clone());
                        return tr;
                    }
                    if att.cc.is_action_blocked_at(t) {
                        let tr = TraceEntry {
                            event_id: id,
                            time: t,
                            applied: false,
                            skip_reason: Some("attacker_cc_blocked"),
                            raw,
                            resistance_met: None,
                            mitigated: 0.0,
                            absorb: AbsorbOutcome::default(),
                        };
                        self.blocked_events.insert(id);
                        self.trace.push(tr.clone());
                        return tr;
                    }
                }

                // 3. Target-alive & revive stasis gate
                if !self.actors[target].life.is_alive() || self.actors[target].life.in_stasis(t) {
                    let tr = TraceEntry {
                        event_id: id,
                        time: t,
                        applied: false,
                        skip_reason: Some("target_dead_or_stasis"),
                        raw,
                        resistance_met: None,
                        mitigated: 0.0,
                        absorb: AbsorbOutcome::default(),
                    };
                    self.blocked_events.insert(id);
                    self.trace.push(tr.clone());
                    return tr;
                }

                // 4. Braum E full-block (precedes Banshee's Veil!) and Spell Shield
                let (block_res, wall_factor) = if deferred_from_parent.is_none() {
                    self.actors[target].blocks.intercept(t, is_projectile, is_spell)
                } else {
                    (BlockResult::NotBlocked, 1.0)
                };
                if matches!(block_res, BlockResult::BlockedByBraumFullBlock | BlockResult::BlockedBySpellShield) {
                    self.blocked_events.insert(id);
                    let tr = TraceEntry {
                        event_id: id,
                        time: t,
                        applied: false,
                        skip_reason: Some(match block_res {
                            BlockResult::BlockedByBraumFullBlock => "blocked_by_braum_e",
                            _ => "blocked_by_spell_shield",
                        }),
                        raw,
                        resistance_met: None,
                        mitigated: 0.0,
                        absorb: AbsorbOutcome::default(),
                    };
                    self.trace.push(tr.clone());
                    return tr;
                }

                // 5. Impact-time resistance evaluation (EXACT 4-step Wiki order; zero retroactive rescaling!)
                let att_base = self.actors[attacker].base.clone();
                let (res_met, mut mitigated) = match class {
                    DamageClass::True => (None, raw.max(0.0)),
                    DamageClass::Physical => {
                        let (opening_ar, bonus_ar) = self.actors[target].live_armor(t);
                        let (flat_red, pct_red) = self.actors[target].modifiers.shred_at(ResistTarget::Armor, t);
                        let eff = effective_resistance(ResistanceInput {
                            opening_res: opening_ar,
                            bonus_res: Some(bonus_ar),
                            flat_reduction: flat_red,
                            pct_reduction: pct_red,
                            pct_pen: att_base.armor_pen_pct,
                            pct_bonus_pen: att_base.armor_pen_bonus_pct,
                            flat_pen: att_base.lethality,
                        });
                        let m = mitigate_damage(
                            raw,
                            DamageClass::Physical,
                            eff,
                            1.0,
                            self.actors[target].base.phys_flat_red,
                            self.actors[target].base.phys_flat_cap_ratio,
                        );
                        (Some(eff), m)
                    }
                    DamageClass::Magic => {
                        let opening_mr = self.actors[target].live_mr(t);
                        let (flat_red, pct_red) = self.actors[target].modifiers.shred_at(ResistTarget::MagicResist, t);
                        let eff = effective_resistance(ResistanceInput {
                            opening_res: opening_mr,
                            bonus_res: None,
                            flat_reduction: flat_red,
                            pct_reduction: pct_red,
                            pct_pen: att_base.mpen_pct,
                            pct_bonus_pen: 0.0,
                            flat_pen: att_base.flat_mpen,
                        });
                        let m = mitigate_damage(raw, DamageClass::Magic, eff, att_base.magic_amp, 0.0, 0.0);
                        (Some(eff), m)
                    }
                };

                // 6. Post-mitigation target defenses: Braum wall reduction, Celestial Opposition, Bone Plating.
                // Wiki: True damage is strictly exempt from all damage reductions (still absorbed by General shields).
                if deferred_from_parent.is_none() && class != DamageClass::True {
                    mitigated *= wall_factor;
                    if let Some(cel) = self.actors[target].celestial.as_mut() {
                        mitigated *= cel.on_damage_received(t);
                    }
                    if let Some(bp) = self.actors[target].bone_plating.as_mut() {
                        let (reduced, flat) = bp.on_hit(t);
                        if reduced {
                            mitigated = (mitigated - flat).max(0.0);
                        }
                    }
                }

                // 7. Absorb through ShieldPools (Typed -> General -> Lifeline -> HP -> Overkill)
                let absorb = self.actors[target].pools.absorb(mitigated, class, t);

                // 8. Collector execute threshold check (books exact health_damage & damage_taken)
                let exec_dmg = if att_base.collector_threshold > 0.0 && deferred_from_parent.is_none() {
                    self.actors[target].pools.execute_if_below(att_base.collector_threshold)
                } else {
                    0.0
                };
                let total_mitigated = mitigated + exec_dmg;

                // 9. Lethal check -> LifeFSM (Alive -> ReviveStasis or Dead)
                if self.actors[target].pools.health <= EPS {
                    let stasis_dur = self.actors[target].base.revive_stasis_duration;
                    self.actors[target].life.take_lethal(t, self.duration, stasis_dur);
                }

                // 10. Attacker vamp healing (lifesteal on physical basic/on-hit, omnivamp on ALL incl. True!)
                if attacker != target && deferred_from_parent.is_none() {
                    let att_gw = self.actors[attacker].modifiers.grievous_at(t);
                    let vamp = vamp_heal_from_damage(
                        mitigated,
                        class,
                        is_basic_or_on_hit,
                        att_base.lifesteal,
                        att_base.omnivamp,
                        att_gw,
                    );
                    if vamp > 0.0 && self.actors[attacker].life.is_alive() {
                        self.actors[attacker].pools.heal(vamp);
                    }
                }

                // 11. Book attacker damage & record applied event
                self.actors[attacker].damage_dealt += total_mitigated;
                self.actors[attacker].damage_dealt_by_class[class as usize] += total_mitigated;
                self.applied_events.insert(id);

                let tr = TraceEntry {
                    event_id: id,
                    time: t,
                    applied: true,
                    skip_reason: None,
                    raw,
                    resistance_met: res_met,
                    mitigated: total_mitigated,
                    absorb,
                };
                self.trace.push(tr.clone());
                tr
            }

            EventKind::Heal {
                caster,
                target,
                base_amount,
                kind,
            } => {
                if !self.actors[target].life.is_alive() {
                    let tr = TraceEntry {
                        event_id: id,
                        time: t,
                        applied: false,
                        skip_reason: Some("target_dead"),
                        raw: base_amount,
                        resistance_met: None,
                        mitigated: 0.0,
                        absorb: AbsorbOutcome::default(),
                    };
                    self.trace.push(tr.clone());
                    return tr;
                }
                let hsp = self.actors[caster].base.hsp;
                let gw = self.actors[target].modifiers.grievous_at(t);
                let amt = resolve_recovery(base_amount, kind, hsp, gw);
                self.actors[target].pools.heal(amt);
                self.applied_events.insert(id);
                let tr = TraceEntry {
                    event_id: id,
                    time: t,
                    applied: true,
                    skip_reason: None,
                    raw: base_amount,
                    resistance_met: None,
                    mitigated: 0.0,
                    absorb: AbsorbOutcome::default(),
                };
                self.trace.push(tr.clone());
                tr
            }

            EventKind::Shield {
                caster,
                target,
                base_amount,
                pool,
                duration,
                grants_cc_immunity,
            } => {
                if !self.actors[target].life.is_alive() {
                    let tr = TraceEntry {
                        event_id: id,
                        time: t,
                        applied: false,
                        skip_reason: Some("target_dead"),
                        raw: base_amount,
                        resistance_met: None,
                        mitigated: 0.0,
                        absorb: AbsorbOutcome::default(),
                    };
                    self.trace.push(tr.clone());
                    return tr;
                }
                let hsp = self.actors[caster].base.hsp;
                let venom_factor = self.actors[target].venom.factor_at(t);
                let amt = resolve_recovery(base_amount, RecoveryKind::Shield, hsp, 0.0) * venom_factor;
                let exp = if duration > 0.0 { Some(t + duration) } else { None };
                self.actors[target].pools.grant(amt, pool, exp, grants_cc_immunity);
                self.applied_events.insert(id);
                let tr = TraceEntry {
                    event_id: id,
                    time: t,
                    applied: true,
                    skip_reason: None,
                    raw: base_amount,
                    resistance_met: None,
                    mitigated: 0.0,
                    absorb: AbsorbOutcome::default(),
                };
                self.trace.push(tr.clone());
                tr
            }

            EventKind::ApplyShred { target, shred } => {
                self.actors[target].modifiers.shreds.push(shred);
                self.applied_events.insert(id);
                let tr = TraceEntry {
                    event_id: id,
                    time: t,
                    applied: true,
                    skip_reason: None,
                    raw: 0.0,
                    resistance_met: None,
                    mitigated: 0.0,
                    absorb: AbsorbOutcome::default(),
                };
                self.trace.push(tr.clone());
                tr
            }

            EventKind::ApplyStatBuff { target, buff } => {
                self.actors[target].modifiers.stat_buffs.push(buff);
                self.applied_events.insert(id);
                let tr = TraceEntry {
                    event_id: id,
                    time: t,
                    applied: true,
                    skip_reason: None,
                    raw: 0.0,
                    resistance_met: None,
                    mitigated: 0.0,
                    absorb: AbsorbOutcome::default(),
                };
                self.trace.push(tr.clone());
                tr
            }

            EventKind::ApplyGrievous { target, grievous } => {
                self.actors[target].modifiers.grievous.push(grievous);
                self.applied_events.insert(id);
                let tr = TraceEntry {
                    event_id: id,
                    time: t,
                    applied: true,
                    skip_reason: None,
                    raw: 0.0,
                    resistance_met: None,
                    mitigated: 0.0,
                    absorb: AbsorbOutcome::default(),
                };
                self.trace.push(tr.clone());
                tr
            }

            EventKind::ApplyCC {
                attacker,
                target,
                kind,
                duration,
            } => {
                if !self.actors[attacker].life.is_alive() || !self.actors[target].life.is_alive() {
                    let tr = TraceEntry {
                        event_id: id,
                        time: t,
                        applied: false,
                        skip_reason: Some("actor_dead"),
                        raw: 0.0,
                        resistance_met: None,
                        mitigated: 0.0,
                        absorb: AbsorbOutcome::default(),
                    };
                    self.trace.push(tr.clone());
                    return tr;
                }
                let immune = self.actors[target].pools.has_active_cc_immunity_shield(t);
                let tenacity = self.actors[target].base.tenacity;
                let applied = self.actors[target].cc.apply(kind, t, duration, tenacity, immune);
                if applied {
                    self.applied_events.insert(id);
                }
                let tr = TraceEntry {
                    event_id: id,
                    time: t,
                    applied,
                    skip_reason: if applied { None } else { Some("cc_immune") },
                    raw: 0.0,
                    resistance_met: None,
                    mitigated: 0.0,
                    absorb: AbsorbOutcome::default(),
                };
                self.trace.push(tr.clone());
                tr
            }

            EventKind::Cleanse {
                target,
                removes_suppression,
            } => {
                self.actors[target].cc.cleanse_at(t, removes_suppression);
                self.applied_events.insert(id);
                let tr = TraceEntry {
                    event_id: id,
                    time: t,
                    applied: true,
                    skip_reason: None,
                    raw: 0.0,
                    resistance_met: None,
                    mitigated: 0.0,
                    absorb: AbsorbOutcome::default(),
                };
                self.trace.push(tr.clone());
                tr
            }

            EventKind::CompleteRevive { target } => {
                let ok = self.actors[target].life.complete_revive(t);
                if ok {
                    let hp = (self.actors[target].pools.max_health * self.actors[target].base.revive_hp_ratio.clamp(0.0, 1.0))
                        .max(1.0);
                    self.actors[target].pools.health = hp;
                    self.applied_events.insert(id);
                }
                let tr = TraceEntry {
                    event_id: id,
                    time: t,
                    applied: ok,
                    skip_reason: if ok { None } else { Some("not_in_revive_stasis") },
                    raw: 0.0,
                    resistance_met: None,
                    mitigated: 0.0,
                    absorb: AbsorbOutcome::default(),
                };
                self.trace.push(tr.clone());
                tr
            }
        }
    }

    pub fn simulate(&mut self, mut events: Vec<CombatEvent>) {
        events.sort_by(|a, b| {
            a.time
                .partial_cmp(&b.time)
                .unwrap_or(std::cmp::Ordering::Equal)
                .then_with(|| a.order.cmp(&b.order))
                .then_with(|| a.id.cmp(&b.id))
        });
        for ev in events {
            self.step(ev);
        }
        let end = self.duration;
        for actor in &mut self.actors {
            actor.pools.expire_timed(end);
        }
    }

    pub fn team_damage(&self, team: Team) -> f64 {
        self.actors.iter().filter(|a| a.team == team).map(|a| a.damage_dealt).sum()
    }
}

/// Helper for combining multiple Group A tenacity sources cleanly.
#[inline]
pub fn combine_tenacity(sources: &[f64]) -> f64 {
    sources.iter().copied().fold(0.0, combine_multiplicative)
}
