//! Complete 5v5 discrete-event survival walk engine in Rust.
//!
//! Executes a sorted sequence of `SurvivalActionC` records over `N` actors using the
//! canonical FSMs (`LifeFSM`, `ShieldPools`, `CelestialOppositionFSM`, `BonePlatingFSM`,
//! `VenomWindowFSM`, `ControlTimeline`, `ModifierSet`) and canonical Wiki resistance math.

use crate::fsm::{
    BonePlatingFSM, CelestialOppositionFSM, ControlKind, ControlTimeline, LifeFSM, LifePhase, ShieldPoolKind,
    ShieldPools, ThresholdHealth, ThresholdShield, VenomWindowFSM,
};
use crate::math::{effective_resistance, resist_multiplier, DamageClass, ResistanceInput, EPS};
use crate::modifiers::{ActiveGrievous, ModifierSet};
use std::collections::{HashMap, HashSet};

#[repr(u32)]
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum ActionKindC {
    PlainDamage = 0,
    Damage = 1,
    Execute = 2,
    Defer = 3,
    Redirect = 4,
    Heal = 5,
    OverhealShield = 6,
    IchorConvert = 7,
    Shield = 8,
    TempHealth = 9,
    Revive = 10,
    Stasis = 11,
    Invulnerable = 12,
    Untargetable = 13,
    SpellShield = 14,
    CrowdControl = 15,
    CrowdControlResist = 16,
    StatBuff = 17,
    DamageModifier = 18,
    OnHitMagic = 19,
    Utility = 20,
}

#[repr(C)]
#[derive(Debug, Clone, Copy, Default)]
pub struct SurvivalActorInit {
    pub max_health: f64,
    pub starting_health: f64,
    pub magic_shield: f64,
    pub physical_shield: f64,
    pub general_shield: f64,
    pub threshold_shield_amount: f64,
    pub threshold_shield_health_ratio: f64,
    pub threshold_shield_duration: f64,
    pub threshold_shield_damage_type: u32, // 0=all, 1=magic
    pub threshold_health_bonus: f64,
    pub threshold_health_heal: f64,
    pub threshold_health_ratio: f64,
    pub threshold_health_duration: f64,
    pub armor: f64,
    pub bonus_armor: f64,
    pub mr: f64,
    pub bonus_mr: f64,
    pub lethality: f64,
    pub armor_pen_pct: f64,
    pub armor_pen_bonus_pct: f64,
    pub flat_mpen: f64,
    pub mpen_pct: f64,
    pub hsp_percent: f64,
    pub healing_received_multiplier: f64,
    pub below_half_healing_bonus: f64,
    pub tenacity_percent: f64,
    pub revive_health_amount: f64,
    pub revive_delay: f64,
    pub starting_stasis_duration: f64,
    pub spell_shield_ready: i32,
    pub celestial_multiplier: f64,
    pub celestial_linger: f64,
    pub celestial_cooldown: f64,
    pub bone_plating_reduction: f64,
    pub bone_plating_hits: i32,
    pub bone_plating_window: f64,
    pub bone_plating_cooldown: f64,
    pub reactive_shield_amount: f64,
    pub reactive_shield_damage_type: u32, // 0=none, 1=phys, 2=magic
    pub reactive_shield_duration: f64,
    pub reactive_shield_cooldown: f64,
    pub ichorshield_cap: f64,
    pub ichorshield_current: f64,
    pub force_max_stacks: i32,
    pub force_stack_duration: f64,
    pub force_stack_interval: f64,
    pub force_immobilize_stacks: i32,
    pub force_bonus_mr: f64,
    pub jaksho_max_stacks: i32,
    pub jaksho_stack_interval: f64,
    pub jaksho_bonus_res_mult: f64,
    pub maw_lifeline_omnivamp_pct: f64,
}

#[repr(C)]
#[derive(Debug, Clone, Copy, Default)]
pub struct SurvivalActionC {
    pub time: f64,
    pub phase: i32,
    pub kind: u32,
    pub subject: i32,
    pub attacker: i32,
    pub holder: i32,
    pub aidx: i32,
    pub trigger: i32,
    pub event_slot: i32,
    pub trigger_slot: i32,
    pub rebinds_on_ability_hit: i32,
    pub cast_blocked_by_attacker_control: i32,
    pub amount: f64,
    pub raw_damage: f64,
    pub damage_type: u32, // 0=physical, 1=magic, 2=true
    pub baseline_effective_armor: f64,
    pub has_baseline_armor: i32,
    pub baseline_effective_mr: f64,
    pub has_baseline_mr: i32,
    pub basic_attack: i32,
    pub is_ability: i32,
    pub damage_over_time: i32,
    pub reactive: i32,
    pub deferred: i32,
    pub deferred_batch_slot: i32,
    pub redirected: i32,
    pub redirect_holder_health_ratio: f64,
    pub duration: f64,
    pub delay: f64,
    pub health_ratio: f64,
    pub shield_pool: u32, // 0=general, 1=physical, 2=magic
    pub amplified_recovery: i32,
    pub overheal_to_shield: i32,
    pub overheal_shield_cap: f64,
    pub overheal_shield_duration: f64,
    pub overheal_to_temp_hp: i32,
    pub temp_hp_duration: f64,
    pub execute_threshold_ratio: f64,
    pub live_amp_threshold: f64,
    pub live_amp_fraction: f64,
    pub multiplier: f64,
    pub next_event_only: i32,
    pub all_sources: i32,
    pub damage_reduction: i32,
    pub armor_reduction_flat: f64,
    pub armor_reduction_percent: f64,
    pub mr_reduction_flat: f64,
    pub mr_reduction_percent: f64,
    pub grievous_factor: f64,
    pub grievous_duration: f64,
    pub venom_factor: f64,
    pub venom_duration: f64,
    pub on_hit_magic_damage: f64,
    pub bonus_armor: f64,
    pub bonus_mr: f64,
    pub cc_kind: u32, // 0=none,1=stun,2=root,3=silence,4=airborne,5=suppression,6=slow,7=charm,8=fear,9=taunt,10=polymorph
    pub cc_duration: f64,
    pub cleanse: i32,
    pub cleanse_removes_suppression: i32,
    pub cast_while_disabled: i32,
    pub cast_time: f64,
    pub has_cast_time: i32,
    pub is_ongoing_dot: i32,
    pub damage_classes_mask: u32, // bit0=phys, bit1=magic, bit2=true (0=all)
    pub mod_source_id: u32,       // unique source hash for deduplicating Black Cleaver / Bloodletter / etc.
    // Linear missing-HP formulas (e.g. Darius Q heal: base + slope * missing_hp; Seraphine Q dmg: (base + slope * missing_ratio) * resist_mult)
    pub has_amt_formula: i32,
    pub amt_formula_base: f64,
    pub amt_formula_missing_hp_slope: f64,
    pub has_raw_formula: i32,
    pub raw_formula_base: f64,
    pub raw_formula_missing_ratio_slope: f64,
}

#[repr(C)]
#[derive(Debug, Clone, Copy, Default)]
pub struct SurvivalActorOut {
    pub ending_health: f64,
    pub max_health: f64,
    pub remaining_shield: f64,
    pub damage_taken: f64,
    pub health_damage: f64,
    pub shield_absorbed: f64,
    pub shield_expired: f64,
    pub overkill: f64,
    pub healing_received: f64,
    pub overhealing: f64,
    pub healing_reduced: f64,
    pub support_shield_received: f64,
    pub effective_health: f64,
    pub damage_dealt: f64,
    pub death_time: f64,       // -1.0 if alive at end
    pub first_death_time: f64, // -1.0 if never died
    pub revive_time: f64,      // -1.0 if never revived
    pub survived_window: i32,
    pub action_downtime: f64,
    pub crowd_control_downtime: f64,
}

#[derive(Debug, Clone)]
struct ActiveDmgMod {
    source_id: u32,
    until: f64,
    multiplier: f64,
    flat_reduction: f64,
    next_event_only: bool,
    used: bool,
    all_sources: bool,
    attacker: i32,
    holder: i32,
    damage_classes_mask: u32,
    armor_red_flat: f64,
    armor_red_pct: f64,
    mr_red_flat: f64,
    mr_red_pct: f64,
}

#[derive(Debug, Clone)]
struct ActiveOnHit {
    until: f64,
    amount: f64,
    next_event_only: bool,
    used: bool,
}

#[derive(Debug, Clone)]
struct TempHpWindow {
    amount: f64,
    until: f64,
    expired: bool,
}

struct ActorState {
    init: SurvivalActorInit,
    pools: ShieldPools,
    starting_shield: f64,
    life: LifeFSM,
    celestial: Option<CelestialOppositionFSM>,
    bone_plating: Option<BonePlatingFSM>,
    venom: VenomWindowFSM,
    cc: ControlTimeline,
    modifiers: ModifierSet,
    dmg_mods: Vec<ActiveDmgMod>,
    on_hit_magic: Vec<ActiveOnHit>,
    temp_hp_windows: Vec<TempHpWindow>,
    healing_received: f64,
    overhealing: f64,
    healing_reduced: f64,
    support_shield_received: f64,
    damage_dealt: f64,
    stasis_until: f64,
    revive_stasis_until: f64,
    invulnerable_until: f64,
    untargetable_until: f64,
    spell_shield_ready: bool,
    reactive_shield_cd_until: f64,
    aftershock_armor: f64,
    aftershock_mr: f64,
    aftershock_until: f64,
    jaksho_stacks: i32,
    jaksho_next_at: f64,
    force_stacks: i32,
    force_until: f64,
    force_last_at: f64,
    dynamic_bonus_armor: f64,
    dynamic_bonus_mr: f64,
    downtime: Vec<(f64, f64)>,
    cleared_batches: HashSet<i32>,
    ichorshield_current: f64,
    revive_used: bool,
    revive_time: Option<f64>,
    death_time: Option<f64>,
    first_death_time: Option<f64>,
}

fn cc_kind_from_u32(v: u32) -> Option<ControlKind> {
    match v {
        1 => Some(ControlKind::Stun),
        2 => Some(ControlKind::Root),
        3 => Some(ControlKind::Silence),
        4 => Some(ControlKind::Airborne),
        5 => Some(ControlKind::Suppression),
        6 => Some(ControlKind::Slow),
        7 => Some(ControlKind::Charm),
        8 => Some(ControlKind::Fear),
        9 => Some(ControlKind::Taunt),
        10 => Some(ControlKind::Polymorph),
        _ => None,
    }
}

fn merged_duration(intervals: &[(f64, f64)]) -> f64 {
    if intervals.is_empty() {
        return 0.0;
    }
    let mut v: Vec<(f64, f64)> = intervals.iter().copied().filter(|(s, e)| e > s).collect();
    if v.is_empty() {
        return 0.0;
    }
    v.sort_by(|a, b| a.0.total_cmp(&b.0).then_with(|| a.1.total_cmp(&b.1)));
    let mut total = 0.0;
    let (mut cs, mut ce) = v[0];
    for (s, e) in v.into_iter().skip(1) {
        if s <= ce + EPS {
            ce = ce.max(e);
        } else {
            total += (ce - cs.max(0.0)).max(0.0);
            cs = s;
            ce = e;
        }
    }
    total += (ce - cs.max(0.0)).max(0.0);
    total
}

impl ActorState {
    fn from_init(init: SurvivalActorInit) -> Self {
        let start_hp = if init.starting_health > 0.0 {
            init.starting_health.min(init.max_health)
        } else {
            init.max_health
        };
        let mut pools = ShieldPools::new(start_hp, init.max_health);
        pools.magic_shield = init.magic_shield.max(0.0);
        pools.physical_shield = init.physical_shield.max(0.0);
        pools.general_shield = init.general_shield.max(0.0);
        if init.threshold_shield_amount > 0.0 {
            pools.threshold_shield = Some(ThresholdShield {
                amount: init.threshold_shield_amount,
                health_threshold: init.max_health * init.threshold_shield_health_ratio.max(0.0),
                duration: init.threshold_shield_duration.max(0.0),
                kind: if init.threshold_shield_damage_type == 1 {
                    ShieldPoolKind::Magic
                } else {
                    ShieldPoolKind::General
                },
                triggered: false,
            });
        }
        if init.threshold_health_bonus > 0.0 {
            pools.threshold_health = Some(ThresholdHealth {
                bonus: init.threshold_health_bonus,
                heal: init.threshold_health_heal.max(0.0),
                health_ratio: init.threshold_health_ratio.max(0.0),
                duration: init.threshold_health_duration.max(0.0),
                triggered: false,
                expires_at: None,
                expired: false,
            });
        }
        let starting_shield = pools.magic_shield + pools.physical_shield + pools.general_shield;
        let revive_avail = init.revive_health_amount > 0.0 && init.revive_delay > 0.0;
        let celestial = if init.celestial_multiplier > 0.0 && init.celestial_multiplier < 1.0 {
            Some(CelestialOppositionFSM::new(
                init.celestial_multiplier,
                init.celestial_linger,
                init.celestial_cooldown,
            ))
        } else {
            None
        };
        let bone_plating = if init.bone_plating_reduction > 0.0 && init.bone_plating_hits > 0 {
            Some(BonePlatingFSM::new(
                init.bone_plating_reduction,
                init.bone_plating_hits as u32,
                init.bone_plating_window,
                init.bone_plating_cooldown,
            ))
        } else {
            None
        };
        let mut downtime = Vec::new();
        if init.starting_stasis_duration > 0.0 {
            downtime.push((0.0, init.starting_stasis_duration));
        }
        Self {
            init,
            pools,
            starting_shield,
            life: LifeFSM::new(revive_avail),
            celestial,
            bone_plating,
            venom: VenomWindowFSM::default(),
            cc: ControlTimeline::default(),
            modifiers: ModifierSet::default(),
            dmg_mods: Vec::new(),
            on_hit_magic: Vec::new(),
            temp_hp_windows: Vec::new(),
            healing_received: 0.0,
            overhealing: 0.0,
            healing_reduced: 0.0,
            support_shield_received: 0.0,
            damage_dealt: 0.0,
            stasis_until: init.starting_stasis_duration.max(0.0),
            revive_stasis_until: 0.0,
            invulnerable_until: 0.0,
            untargetable_until: 0.0,
            spell_shield_ready: init.spell_shield_ready != 0,
            reactive_shield_cd_until: 0.0,
            aftershock_armor: 0.0,
            aftershock_mr: 0.0,
            aftershock_until: 0.0,
            jaksho_stacks: 0,
            jaksho_next_at: -1.0,
            force_stacks: 0,
            force_until: 0.0,
            force_last_at: f64::NEG_INFINITY,
            dynamic_bonus_armor: 0.0,
            dynamic_bonus_mr: 0.0,
            downtime,
            cleared_batches: HashSet::new(),
            ichorshield_current: init.ichorshield_current,
            revive_used: false,
            revive_time: None,
            death_time: None,
            first_death_time: None,
        }
    }

    fn expire_at(&mut self, t: f64) {
        self.pools.expire_timed(t);
        for w in &mut self.temp_hp_windows {
            if !w.expired && w.until <= t + EPS {
                w.expired = true;
                let removed = w.amount.min(self.pools.max_health).max(0.0);
                self.pools.max_health -= removed;
                self.pools.health = self.pools.health.min(self.pools.max_health);
            }
        }
        if self.force_stacks > 0 && t >= self.force_until - EPS {
            self.force_stacks = 0;
        }
        self.recompute_dynamic_resists(t);
    }

    fn recompute_dynamic_resists(&mut self, t: f64) {
        let mut da = 0.0;
        let mut dm = 0.0;
        if self.init.jaksho_max_stacks > 0 && self.jaksho_stacks >= self.init.jaksho_max_stacks {
            da += self.init.bonus_armor * self.init.jaksho_bonus_res_mult;
            dm += self.init.bonus_mr * self.init.jaksho_bonus_res_mult;
        }
        if self.aftershock_until > t + EPS {
            da += self.aftershock_armor;
            dm += self.aftershock_mr;
        }
        if self.init.force_max_stacks > 0 && self.force_stacks >= self.init.force_max_stacks && t < self.force_until - EPS {
            dm += self.init.force_bonus_mr;
        }
        self.dynamic_bonus_armor = da;
        self.dynamic_bonus_mr = dm;
    }

    #[inline]
    fn in_stasis(&self, t: f64) -> bool {
        self.stasis_until > t + EPS || self.revive_stasis_until > t + EPS
    }

    fn record_death(&mut self, t: f64, duration: f64) {
        self.life.take_lethal(t, duration, self.init.revive_delay);
        if self.first_death_time.is_none() {
            self.first_death_time = Some(t);
        }
        self.death_time = Some(t.min(duration));
        if self.life.phase == LifePhase::ReviveStasis {
            let until = (t + self.init.revive_delay).min(duration);
            self.revive_stasis_until = self.revive_stasis_until.max(until);
            self.downtime.push((t, until));
        } else {
            self.downtime.push((t, duration));
        }
    }
}

pub fn run_survival_walk_rust(
    duration: f64,
    inits: &[SurvivalActorInit],
    actions_in: &[SurvivalActionC],
) -> Vec<SurvivalActorOut> {
    run_survival_walk_rust_ex(duration, inits, actions_in, None)
}

pub fn run_survival_walk_rust_ex(
    duration: f64,
    inits: &[SurvivalActorInit],
    actions_in: &[SurvivalActionC],
    mut out_applied: Option<&mut [f64]>,
) -> Vec<SurvivalActorOut> {
    let mut write_applied = |slot: i32, val: f64| {
        if slot >= 0 {
            if let Some(buf) = out_applied.as_deref_mut() {
                if (slot as usize) < buf.len() {
                    buf[slot as usize] += val;
                }
            }
        }
    };
    let mut actors: Vec<ActorState> = inits.iter().copied().map(ActorState::from_init).collect();
    let mut slot_applied: HashSet<i32> = HashSet::new();
    let mut aidx_applied: HashSet<i32> = HashSet::new();
    let mut pending_self_shields: HashMap<i32, Vec<SurvivalActionC>> = HashMap::new();
    let mut queue: Vec<SurvivalActionC> = actions_in.to_vec();
    let mut planned_casts: HashMap<i32, Vec<f64>> = HashMap::new();
    for a in &queue {
        if a.has_cast_time != 0 {
            planned_casts.entry(a.attacker).or_default().push(a.cast_time);
        }
    }
    for v in planned_casts.values_mut() {
        v.sort_by(|a, b| a.total_cmp(b));
        v.dedup_by(|a, b| (*a - *b).abs() <= EPS);
    }

    let mark_applied = |act: &SurvivalActionC, slots: &mut HashSet<i32>, aidxs: &mut HashSet<i32>| {
        if act.event_slot >= 0 {
            slots.insert(act.event_slot);
        }
        if act.aidx >= 0 {
            aidxs.insert(act.aidx);
        }
    };
    let is_trigger_applied = |act: &SurvivalActionC, slots: &HashSet<i32>, aidxs: &HashSet<i32>| -> bool {
        if act.trigger_slot >= 0 {
            slots.contains(&act.trigger_slot)
        } else if act.trigger >= 0 {
            aidxs.contains(&act.trigger)
        } else {
            true
        }
    };

    let hold_span = |cc: &ControlTimeline, at: f64, began_before: bool| -> Option<(f64, f64)> {
        let mut spans: Vec<(f64, f64)> = cc
            .intervals
            .iter()
            .filter(|iv| iv.kind.blocks_actions() && iv.end > iv.start)
            .map(|iv| (iv.start, iv.end))
            .collect();
        if spans.is_empty() {
            return None;
        }
        spans.sort_by(|a, b| a.0.total_cmp(&b.0).then_with(|| a.1.total_cmp(&b.1)));
        let mut merged: Vec<(f64, f64)> = Vec::with_capacity(spans.len());
        for (s, e) in spans {
            if let Some(last) = merged.last_mut() {
                if s <= last.1 {
                    last.1 = last.1.max(e);
                    continue;
                }
            }
            merged.push((s, e));
        }
        for (s, e) in merged {
            let opened = if began_before { s < at - EPS } else { s <= at + EPS };
            if opened && e > at + EPS {
                return Some((s, e));
            }
        }
        None
    };

    let mut action_idx = 0usize;
    while action_idx < queue.len() {
        let act = queue[action_idx];
        action_idx += 1;
        let t = act.time;
        if t > duration + EPS {
            continue;
        }
        let subj_idx = act.subject as usize;
        if act.subject < 0 || subj_idx >= actors.len() {
            continue;
        }
        // Check trigger linkage
        if (act.trigger_slot >= 0 || act.trigger >= 0) && !is_trigger_applied(&act, &slot_applied, &aidx_applied) {
            if act.rebinds_on_ability_hit != 0 {
                pending_self_shields.entry(act.attacker).or_default().push(act);
            }
            continue;
        }

        actors[subj_idx].expire_at(t);
        if act.attacker >= 0 && (act.attacker as usize) < actors.len() && act.attacker != act.subject {
            actors[act.attacker as usize].expire_at(t);
        }

        let kind = act.kind;

        // Revive completes before death checks
        if kind == ActionKindC::Revive as u32 {
            let s = &mut actors[subj_idx];
            if s.death_time.is_some() && !s.revive_used {
                let restore = if act.amount > 0.0 {
                    act.amount
                } else if act.health_ratio > 0.0 {
                    s.pools.max_health * act.health_ratio
                } else {
                    s.init.revive_health_amount
                };
                s.pools.health = restore.min(s.pools.max_health);
                s.life.complete_revive(t);
                s.death_time = None;
                s.revive_time = Some(t);
                s.revive_used = true;
                mark_applied(&act, &mut slot_applied, &mut aidx_applied);
            }
            continue;
        }

        // Subject dead check
        if actors[subj_idx].death_time.is_some() {
            continue;
        }

        // Delayed cast rescheduling when cast_time falls inside an active CC span that began before cast_time
        let mut made_while_free = false;
        if act.has_cast_time != 0
            && act.attacker >= 0
            && (act.attacker as usize) < actors.len()
            && act.reactive == 0
            && act.cast_while_disabled == 0
        {
            if let Some((span_s, span_e)) = hold_span(&actors[act.attacker as usize].cc, act.cast_time, true) {
                let first_blocked = planned_casts
                    .get(&act.attacker)
                    .and_then(|v| v.iter().copied().find(|&ct| span_s < ct && ct < span_e))
                    .unwrap_or(act.cast_time);
                let shift = (span_e - first_blocked).max(0.0);
                if shift > EPS {
                    let mut moved = act;
                    moved.time += shift;
                    moved.cast_time += shift;
                    let mut ins = action_idx;
                    while ins < queue.len() && (queue[ins].time < moved.time || ((queue[ins].time - moved.time).abs() <= EPS && queue[ins].phase <= moved.phase)) {
                        ins += 1;
                    }
                    queue.insert(ins, moved);
                    continue;
                }
            } else {
                made_while_free = true;
            }
        }

        // Handle non-damage action kinds that run BEFORE the general phase>=3 attacker-CC gate (matching transitions.py:2480-2515)
        if kind == ActionKindC::Stasis as u32 {
            let until = (t + act.duration.max(0.0)).min(duration);
            let s = &mut actors[subj_idx];
            s.stasis_until = s.stasis_until.max(until);
            s.downtime.push((t, until));
            mark_applied(&act, &mut slot_applied, &mut aidx_applied);
            continue;
        }
        if kind == ActionKindC::Invulnerable as u32 {
            actors[subj_idx].invulnerable_until = actors[subj_idx].invulnerable_until.max(t + act.duration.max(0.0));
            mark_applied(&act, &mut slot_applied, &mut aidx_applied);
            continue;
        }
        if kind == ActionKindC::Untargetable as u32 {
            actors[subj_idx].untargetable_until = actors[subj_idx].untargetable_until.max(t + act.duration.max(0.0));
            mark_applied(&act, &mut slot_applied, &mut aidx_applied);
            continue;
        }
        if kind == ActionKindC::SpellShield as u32 {
            actors[subj_idx].spell_shield_ready = true;
            mark_applied(&act, &mut slot_applied, &mut aidx_applied);
            continue;
        }
        if act.cast_blocked_by_attacker_control != 0
            && (kind == ActionKindC::Shield as u32 || kind == ActionKindC::StatBuff as u32 || kind == ActionKindC::TempHealth as u32)
            && act.attacker >= 0
            && (act.attacker as usize) < actors.len()
        {
            let att = &actors[act.attacker as usize];
            if att.death_time.is_some()
                || att.in_stasis(t)
                || (hold_span(&att.cc, t, false).is_some() && act.cast_while_disabled == 0)
            {
                continue;
            }
        }
        if kind == ActionKindC::StatBuff as u32 {
            let s = &mut actors[subj_idx];
            if act.bonus_armor > 0.0 || act.bonus_mr > 0.0 {
                s.aftershock_armor = s.aftershock_armor.max(act.bonus_armor);
                s.aftershock_mr = s.aftershock_mr.max(act.bonus_mr);
                s.aftershock_until = s.aftershock_until.max(t + act.duration.max(0.0));
                s.recompute_dynamic_resists(t);
            }
            if act.on_hit_magic_damage > 0.0 {
                s.on_hit_magic.push(ActiveOnHit {
                    until: t + act.duration.max(0.0),
                    amount: act.on_hit_magic_damage,
                    next_event_only: act.next_event_only != 0,
                    used: false,
                });
            }
            mark_applied(&act, &mut slot_applied, &mut aidx_applied);
            continue;
        }
        if kind == ActionKindC::OnHitMagic as u32 {
            actors[subj_idx].on_hit_magic.push(ActiveOnHit {
                until: t + act.duration.max(0.0),
                amount: act.on_hit_magic_damage.max(act.amount),
                next_event_only: act.next_event_only != 0,
                used: false,
            });
            mark_applied(&act, &mut slot_applied, &mut aidx_applied);
            continue;
        }
        if kind == ActionKindC::DamageModifier as u32 {
            let until = if act.duration > 0.0 { t + act.duration } else { f64::INFINITY };
            let new_mod = ActiveDmgMod {
                source_id: act.mod_source_id,
                until,
                multiplier: if act.multiplier > 0.0 { act.multiplier } else { 1.0 },
                flat_reduction: if act.damage_reduction != 0 { act.amount.max(0.0) } else { 0.0 },
                next_event_only: act.next_event_only != 0,
                used: false,
                all_sources: act.all_sources != 0,
                attacker: act.attacker,
                holder: act.holder,
                damage_classes_mask: act.damage_classes_mask,
                armor_red_flat: act.armor_reduction_flat,
                armor_red_pct: act.armor_reduction_percent,
                mr_red_flat: act.mr_reduction_flat,
                mr_red_pct: act.mr_reduction_percent,
            };
            // Keep strongest active stack per source_id (matching unique shred dedup)
            let mods = &mut actors[subj_idx].dmg_mods;
            if new_mod.source_id != 0 {
                if let Some(existing) = mods.iter_mut().find(|m| m.source_id == new_mod.source_id && !m.used && m.until > t + EPS) {
                    existing.until = existing.until.max(new_mod.until);
                    existing.multiplier = existing.multiplier.max(new_mod.multiplier);
                    existing.flat_reduction = existing.flat_reduction.max(new_mod.flat_reduction);
                    existing.armor_red_flat = existing.armor_red_flat.max(new_mod.armor_red_flat);
                    existing.armor_red_pct = existing.armor_red_pct.max(new_mod.armor_red_pct);
                    existing.mr_red_flat = existing.mr_red_flat.max(new_mod.mr_red_flat);
                    existing.mr_red_pct = existing.mr_red_pct.max(new_mod.mr_red_pct);
                } else {
                    mods.push(new_mod);
                }
            } else {
                mods.push(new_mod);
            }
            mark_applied(&act, &mut slot_applied, &mut aidx_applied);
            continue;
        }
        if kind == ActionKindC::Shield as u32 {
            let s = &mut actors[subj_idx];
            if s.in_stasis(t) {
                continue;
            }
            let hsp = if act.amplified_recovery != 0 && act.attacker >= 0 && (act.attacker as usize) < actors.len() {
                1.0 + actors[act.attacker as usize].init.hsp_percent / 100.0
            } else {
                1.0
            };
            let s = &mut actors[subj_idx];
            let venom_f = s.venom.factor_at(t);
            let recv_mult = s.init.healing_received_multiplier.max(1.0);
            let amt = act.amount.max(0.0) * hsp * recv_mult * venom_f;
            if amt > 0.0 {
                let pool = match act.shield_pool {
                    1 => ShieldPoolKind::Physical,
                    2 => ShieldPoolKind::Magic,
                    _ => ShieldPoolKind::General,
                };
                let exp = if act.duration > 0.0 { Some(t + act.duration) } else { None };
                s.pools.grant(amt, pool, exp, false);
                s.support_shield_received += amt;
                write_applied(act.event_slot, amt);
            }
            mark_applied(&act, &mut slot_applied, &mut aidx_applied);
            continue;
        }

        // Attacker state/death checks apply to DAMAGE-phase and later actions (matching transitions.py:2625)
        if act.phase >= 3 && act.attacker >= 0 && (act.attacker as usize) < actors.len() && act.reactive == 0 && act.deferred == 0 {
            let att = &actors[act.attacker as usize];
            if att.death_time.is_some() {
                continue;
            }
            let is_heal_kind = kind == ActionKindC::Heal as u32
                || kind == ActionKindC::OverhealShield as u32
                || kind == ActionKindC::IchorConvert as u32;
            let heal_carry_exempt = is_heal_kind
                && (((act.trigger_slot >= 0 || act.trigger >= 0) && is_trigger_applied(&act, &slot_applied, &aidx_applied))
                    || act.cast_while_disabled != 0);
            let control_exempt = heal_carry_exempt || act.cast_while_disabled != 0 || made_while_free || act.is_ongoing_dot != 0;
            if att.in_stasis(t)
                || att.invulnerable_until > t + EPS
                || att.untargetable_until > t + EPS
                || (hold_span(&att.cc, t, false).is_some() && !control_exempt)
            {
                continue;
            }
        }

        if kind == ActionKindC::TempHealth as u32 {
            let amt = act.amount.max(0.0);
            if amt > 0.0 {
                let s = &mut actors[subj_idx];
                s.pools.max_health += amt;
                s.pools.health += amt;
                if act.duration > 0.0 {
                    s.temp_hp_windows.push(TempHpWindow {
                        amount: amt,
                        until: t + act.duration,
                        expired: false,
                    });
                }
            }
            mark_applied(&act, &mut slot_applied, &mut aidx_applied);
            continue;
        }
        if kind == ActionKindC::Heal as u32 || kind == ActionKindC::OverhealShield as u32 || kind == ActionKindC::IchorConvert as u32 {
            let caster_hsp = if act.amplified_recovery != 0 && act.attacker >= 0 && (act.attacker as usize) < actors.len() {
                1.0 + actors[act.attacker as usize].init.hsp_percent / 100.0
            } else {
                1.0
            };
            let s = &mut actors[subj_idx];
            if s.in_stasis(t) {
                continue;
            }
            let raw = if act.has_amt_formula != 0 {
                let missing_hp = (s.pools.max_health - s.pools.health).max(0.0);
                (act.amt_formula_base + act.amt_formula_missing_hp_slope * missing_hp).max(0.0)
            } else {
                act.amount.max(0.0)
            };
            let gw = 1.0 - s.modifiers.grievous_at(t);
            let below_half = if s.pools.max_health > 0.0 && s.pools.health < 0.5 * s.pools.max_health {
                1.0 + s.init.below_half_healing_bonus
            } else {
                1.0
            };
            let recv_mult = s.init.healing_received_multiplier.max(1.0);
            let pre_gw = raw * caster_hsp * recv_mult * below_half;
            let eff = pre_gw * gw;
            let reduced = (pre_gw - eff).max(0.0);
            let missing = (s.pools.max_health - s.pools.health).max(0.0);
            let applied = eff.min(missing);
            let over = (eff - applied).max(0.0);
            s.pools.health += applied;
            s.healing_received += applied;
            s.overhealing += over;
            s.healing_reduced += reduced;
            write_applied(act.event_slot, applied);
            if over > 0.0 && act.overheal_to_shield != 0 {
                let cap = if act.overheal_shield_cap > 0.0 {
                    act.overheal_shield_cap
                } else {
                    s.init.ichorshield_cap
                };
                let room = (cap - s.ichorshield_current).max(0.0);
                let grant_amt = over.min(room) * s.venom.factor_at(t);
                if grant_amt > 0.0 {
                    s.ichorshield_current += grant_amt;
                    let exp = if act.overheal_shield_duration > 0.0 {
                        Some(t + act.overheal_shield_duration)
                    } else {
                        None
                    };
                    s.pools.grant(grant_amt, ShieldPoolKind::General, exp, false);
                    s.support_shield_received += grant_amt;
                }
            }
            if act.cleanse != 0 {
                s.cc.cleanse_at(t, act.cleanse_removes_suppression != 0);
            }
            mark_applied(&act, &mut slot_applied, &mut aidx_applied);
            continue;
        }
        if kind == ActionKindC::CrowdControl as u32 {
            if let Some(ck) = cc_kind_from_u32(act.cc_kind) {
                let s = &mut actors[subj_idx];
                if !s.in_stasis(t) {
                    let applied = s.cc.apply(ck, t, act.cc_duration, s.init.tenacity_percent / 100.0, false);
                    if applied && ck.blocks_actions() {
                        if let Some(iv) = s.cc.intervals.last() {
                            s.downtime.push((iv.start, iv.end.min(duration)));
                        }
                    }
                }
            }
            mark_applied(&act, &mut slot_applied, &mut aidx_applied);
            continue;
        }
        if kind == ActionKindC::Utility as u32 || kind == ActionKindC::CrowdControlResist as u32 {
            if act.cleanse != 0 {
                actors[subj_idx].cc.cleanse_at(t, act.cleanse_removes_suppression != 0);
            }
            mark_applied(&act, &mut slot_applied, &mut aidx_applied);
            continue;
        }

        // Damage phase: PLAIN_DAMAGE, DAMAGE, EXECUTE, DEFER, REDIRECT
        if act.deferred != 0 && act.deferred_batch_slot >= 0 && actors[subj_idx].cleared_batches.contains(&act.deferred_batch_slot) {
            continue;
        }
        if actors[subj_idx].in_stasis(t) || actors[subj_idx].invulnerable_until > t + EPS || actors[subj_idx].untargetable_until > t + EPS {
            continue;
        }

        // Spell shield consumption on hostile ability
        if actors[subj_idx].spell_shield_ready && act.is_ability != 0 && act.damage_over_time == 0 && act.deferred == 0 {
            actors[subj_idx].spell_shield_ready = false;
            continue;
        }

        let dmg_class = DamageClass::from_u8(act.damage_type as u8).unwrap_or(DamageClass::Physical);
        let mut amount = if act.has_raw_formula != 0 {
            let s = &actors[subj_idx];
            let missing_ratio = if s.pools.max_health > 0.0 {
                ((s.pools.max_health - s.pools.health) / s.pools.max_health).clamp(0.0, 1.0)
            } else {
                0.0
            };
            let live_raw = (act.raw_formula_base + act.raw_formula_missing_ratio_slope * missing_ratio).max(0.0);
            let base_eff = if dmg_class == DamageClass::Physical && act.has_baseline_armor != 0 {
                act.baseline_effective_armor
            } else if dmg_class == DamageClass::Magic && act.has_baseline_mr != 0 {
                act.baseline_effective_mr
            } else {
                0.0
            };
            if dmg_class == DamageClass::True {
                live_raw
            } else {
                live_raw * resist_multiplier(base_eff)
            }
        } else {
            act.amount.max(0.0)
        };

        // Apply active cross-participant modifiers (shreds, amps, flat damage reductions like Dream Maker)
        let mut flat_red = 0.0;
        let mut pct_red = 0.0;
        let mut mult_prod = 1.0;
        let mut flat_dmg_red = 0.0;
        let class_bit: u32 = match dmg_class {
            DamageClass::Physical => 1,
            DamageClass::Magic => 2,
            DamageClass::True => 4,
        };
        for m in &mut actors[subj_idx].dmg_mods {
            if m.until <= t + EPS || m.used {
                continue;
            }
            if m.damage_classes_mask != 0 && (m.damage_classes_mask & class_bit) == 0 {
                continue;
            }
            // Holder's own pair fight already priced their own debuffs/shreds
            if m.holder >= 0 && m.holder == act.attacker {
                continue;
            }
            if !m.all_sources && m.holder < 0 && m.attacker >= 0 && m.attacker == act.attacker {
                continue;
            }
            if dmg_class == DamageClass::Physical {
                flat_red += m.armor_red_flat;
                pct_red = 1.0 - (1.0 - pct_red) * (1.0 - m.armor_red_pct);
            } else if dmg_class == DamageClass::Magic {
                flat_red += m.mr_red_flat;
                pct_red = 1.0 - (1.0 - pct_red) * (1.0 - m.mr_red_pct);
            }
            if m.multiplier != 1.0 && (dmg_class != DamageClass::True || (m.damage_classes_mask & 4) != 0) {
                mult_prod *= m.multiplier;
            }
            if m.flat_reduction > 0.0 && dmg_class != DamageClass::True {
                flat_dmg_red += m.flat_reduction;
            }
            if m.next_event_only {
                m.used = true;
            }
        }

        // Dynamic resistance delta (Jak'Sho, Aftershock, Force of Nature) + cross-ally shreds
        let dyn_delta = match dmg_class {
            DamageClass::Physical => actors[subj_idx].dynamic_bonus_armor,
            DamageClass::Magic => actors[subj_idx].dynamic_bonus_mr,
            DamageClass::True => 0.0,
        };
        if dmg_class != DamageClass::True && (flat_red > 0.0 || pct_red > 0.0 || dyn_delta > 0.0) {
            let (base_eff, has_base) = if dmg_class == DamageClass::Physical {
                (act.baseline_effective_armor, act.has_baseline_armor != 0)
            } else {
                (act.baseline_effective_mr, act.has_baseline_mr != 0)
            };
            if has_base {
                let (att_flat_pen, att_pct_pen, att_bpen) = if act.attacker >= 0 && (act.attacker as usize) < actors.len() {
                    let ai = &actors[act.attacker as usize].init;
                    if dmg_class == DamageClass::Physical {
                        (ai.lethality, ai.armor_pen_pct / 100.0, ai.armor_pen_bonus_pct / 100.0)
                    } else {
                        (ai.flat_mpen, ai.mpen_pct / 100.0, 0.0)
                    }
                } else {
                    (0.0, 0.0, 0.0)
                };
                if flat_red > 0.0 || pct_red > 0.0 {
                    let si = &actors[subj_idx].init;
                    let (open_res, bonus_res) = if dmg_class == DamageClass::Physical {
                        (si.armor + dyn_delta, Some(si.bonus_armor + dyn_delta))
                    } else {
                        (si.mr + dyn_delta, None)
                    };
                    let eff_before_no_shred = effective_resistance(ResistanceInput {
                        opening_res: open_res,
                        bonus_res,
                        flat_reduction: 0.0,
                        pct_reduction: 0.0,
                        pct_pen: att_pct_pen,
                        pct_bonus_pen: att_bpen,
                        flat_pen: att_flat_pen,
                    });
                    // Account for any in-fight passive pen already baked into base_eff (e.g. Pantheon R 30% armor pen)
                    let eff_pct_pen = if eff_before_no_shred > base_eff + 1e-4 && open_res > 0.0 {
                        let extra = 1.0 - (base_eff / eff_before_no_shred).clamp(0.0, 1.0);
                        1.0 - (1.0 - att_pct_pen) * (1.0 - extra)
                    } else {
                        att_pct_pen
                    };
                    let eff_after = effective_resistance(ResistanceInput {
                        opening_res: open_res,
                        bonus_res,
                        flat_reduction: flat_red,
                        pct_reduction: pct_red,
                        pct_pen: eff_pct_pen,
                        pct_bonus_pen: att_bpen,
                        flat_pen: att_flat_pen,
                    });
                    let base_m = resist_multiplier(base_eff);
                    if base_m > 0.0 {
                        amount *= resist_multiplier(eff_after) / base_m;
                    }
                } else if dyn_delta > 0.0 {
                    let base_m = resist_multiplier(base_eff);
                    if base_m > 0.0 {
                        amount *= resist_multiplier(base_eff + dyn_delta) / base_m;
                    }
                }
            }
        }
        amount = (amount * mult_prod - flat_dmg_red).max(0.0);

        // Live HP-threshold amp (e.g. Shadowflame)
        if act.live_amp_fraction > 0.0 && act.live_amp_threshold > 0.0 {
            let s = &actors[subj_idx];
            if s.pools.max_health > 0.0 && s.pools.health < s.pools.max_health * act.live_amp_threshold {
                amount *= 1.0 + act.live_amp_fraction;
            }
        }

        // Celestial Opposition & Bone Plating (never reduce True damage!)
        if dmg_class != DamageClass::True && act.deferred == 0 {
            if let Some(ref mut cel) = actors[subj_idx].celestial {
                amount *= cel.on_damage_received(t);
            }
            if let Some(ref mut bp) = actors[subj_idx].bone_plating {
                let (reduced, flat) = bp.on_hit(t);
                if reduced {
                    amount = (amount - flat).max(0.0);
                }
            }
        }

        // Apply Grievous Wounds, Venom, and Crowd Control carried on this damage packet
        if act.cc_kind > 0 && act.cc_duration > 0.0 {
            if let Some(ck) = cc_kind_from_u32(act.cc_kind) {
                let s = &mut actors[subj_idx];
                let applied = s.cc.apply(ck, t, act.cc_duration, s.init.tenacity_percent / 100.0, false);
                if applied && ck.blocks_actions() {
                    if let Some(iv) = s.cc.intervals.last() {
                        s.downtime.push((iv.start, iv.end.min(duration)));
                    }
                }
            }
        }
        if act.grievous_factor > 0.0 && act.grievous_factor < 1.0 && act.grievous_duration > 0.0 {
            actors[subj_idx].modifiers.grievous.push(ActiveGrievous {
                start: t,
                end: t + act.grievous_duration,
                reduction: 1.0 - act.grievous_factor,
            });
        }
        if act.venom_factor > 0.0 && act.venom_factor < 1.0 && act.venom_duration > 0.0 {
            let _ = actors[subj_idx].venom.on_hit(t, act.venom_factor, act.venom_duration);
        }

        // Absorb into ShieldPools + Health (passing live healing factor for Protoplasm Harness threshold heal)
        let th_healing_factor = (1.0 - actors[subj_idx].modifiers.grievous_at(t)).max(0.0);
        let outcome = actors[subj_idx]
            .pools
            .absorb_with_healing_factor(amount, dmg_class, t, th_healing_factor);
        if outcome.threshold_health_healed > 0.0 {
            actors[subj_idx].healing_received += outcome.threshold_health_healed;
        }

        // Active Ardent Censer / Dream Maker Purple Bubble on-hit magic rider
        let mut rider_dealt = 0.0;
        if act.attacker >= 0 && (act.attacker as usize) < actors.len() && act.deferred == 0 {
            let att_idx = act.attacker as usize;
            let mut rider_raw = 0.0;
            for oh in &mut actors[att_idx].on_hit_magic {
                if oh.used || oh.until <= t + EPS {
                    continue;
                }
                if oh.next_event_only || act.basic_attack != 0 {
                    rider_raw += oh.amount;
                    if oh.next_event_only {
                        oh.used = true;
                    }
                }
            }
            if rider_raw > 0.0 {
                let ai = &actors[att_idx].init;
                let si = &actors[subj_idx].init;
                let eff_mr = effective_resistance(ResistanceInput {
                    opening_res: si.mr + actors[subj_idx].dynamic_bonus_mr,
                    bonus_res: None,
                    flat_reduction: 0.0,
                    pct_reduction: 0.0,
                    pct_pen: ai.mpen_pct / 100.0,
                    pct_bonus_pen: 0.0,
                    flat_pen: ai.flat_mpen,
                });
                let rider_mit = rider_raw * resist_multiplier(eff_mr);
                let r_out = actors[subj_idx].pools.absorb(rider_mit, DamageClass::Magic, t);
                rider_dealt = r_out.absorbed + r_out.applied_to_health;
            }
        }

        // Collector execute check
        if act.execute_threshold_ratio > 0.0 && actors[subj_idx].pools.health > 0.0 {
            let thresh = actors[subj_idx].pools.max_health * act.execute_threshold_ratio;
            if actors[subj_idx].pools.health < thresh {
                let exec_dmg = actors[subj_idx].pools.health;
                actors[subj_idx].pools.health = 0.0;
                actors[subj_idx].pools.health_damage += exec_dmg;
                actors[subj_idx].pools.damage_taken += exec_dmg;
            }
        }

        // Credit attacker damage_dealt
        let total_dealt = outcome.absorbed + outcome.applied_to_health + rider_dealt;
        write_applied(act.event_slot, total_dealt);
        if act.attacker >= 0 && (act.attacker as usize) < actors.len() {
            actors[act.attacker as usize].damage_dealt += total_dealt;
        }

        // Reactive shield (Armored Advance / Chainlaced Crushers)
        {
            let s = &mut actors[subj_idx];
            if s.init.reactive_shield_amount > 0.0 && t >= s.reactive_shield_cd_until - EPS {
                let matches = (s.init.reactive_shield_damage_type == 1 && dmg_class == DamageClass::Physical)
                    || (s.init.reactive_shield_damage_type == 2 && dmg_class == DamageClass::Magic);
                if matches {
                    let pool = if s.init.reactive_shield_damage_type == 1 {
                        ShieldPoolKind::Physical
                    } else {
                        ShieldPoolKind::Magic
                    };
                    let amt = s.init.reactive_shield_amount * s.venom.factor_at(t);
                    s.pools.grant(amt, pool, Some(t + s.init.reactive_shield_duration), false);
                    s.support_shield_received += amt;
                    s.reactive_shield_cd_until = t + s.init.reactive_shield_cooldown;
                }
            }
            // Jak'Sho combat stack accrual
            if s.init.jaksho_max_stacks > 0 && s.jaksho_stacks < s.init.jaksho_max_stacks {
                if s.jaksho_next_at < 0.0 {
                    s.jaksho_next_at = t + s.init.jaksho_stack_interval;
                }
                while s.jaksho_stacks < s.init.jaksho_max_stacks && t >= s.jaksho_next_at - EPS {
                    s.jaksho_stacks += 1;
                    s.jaksho_next_at += s.init.jaksho_stack_interval;
                }
                s.recompute_dynamic_resists(t);
            }
            // Force of Nature stack accrual on magic damage
            if s.init.force_max_stacks > 0 && dmg_class == DamageClass::Magic {
                if t >= s.force_last_at + s.init.force_stack_interval - EPS {
                    s.force_stacks = (s.force_stacks + 1).min(s.init.force_max_stacks);
                    s.force_last_at = t;
                    s.force_until = t + s.init.force_stack_duration;
                    s.recompute_dynamic_resists(t);
                }
            }
            if s.pools.health <= EPS {
                s.record_death(t, duration);
            }
        }

        mark_applied(&act, &mut slot_applied, &mut aidx_applied);

        // Rebind any pending self-shield riders onto this attacker's ability hit
        if act.is_ability != 0 && act.event_slot >= 0 {
            if let Some(riders) = pending_self_shields.remove(&act.attacker) {
                for mut r in riders {
                    r.time = act.time;
                    r.trigger_slot = act.event_slot;
                    r.trigger = -1;
                    let mut ins = action_idx;
                    while ins < queue.len()
                        && (queue[ins].time < r.time
                            || ((queue[ins].time - r.time).abs() <= EPS && queue[ins].phase <= r.phase))
                    {
                        ins += 1;
                    }
                    queue.insert(ins, r);
                }
            }
        }
    }

    // Finalize states at `duration` (matching `finalize_states` + `survival_folds`)
    actors
        .into_iter()
        .map(|mut s| {
            s.expire_at(duration);
            let rem_shield = s.pools.total_remaining_shields();
            let eff_hp = s.pools.max_health
                + s.starting_shield
                + s.support_shield_received
                - s.pools.shield_expired
                + s.healing_received;
            let cc_spans: Vec<(f64, f64)> = s.cc.intervals.iter().map(|iv| (iv.start, iv.end.min(duration))).collect();
            SurvivalActorOut {
                ending_health: s.pools.health,
                max_health: s.pools.max_health,
                remaining_shield: rem_shield,
                damage_taken: s.pools.damage_taken,
                health_damage: s.pools.health_damage,
                shield_absorbed: s.pools.shield_absorbed,
                shield_expired: s.pools.shield_expired,
                overkill: s.pools.overkill,
                healing_received: s.healing_received,
                overhealing: s.overhealing,
                healing_reduced: s.healing_reduced,
                support_shield_received: s.support_shield_received,
                effective_health: eff_hp,
                damage_dealt: s.damage_dealt,
                death_time: s.death_time.unwrap_or(-1.0),
                first_death_time: s.first_death_time.unwrap_or(-1.0),
                revive_time: s.revive_time.unwrap_or(-1.0),
                survived_window: if s.death_time.is_none() { 1 } else { 0 },
                action_downtime: merged_duration(&s.downtime),
                crowd_control_downtime: merged_duration(&cc_spans),
            }
        })
        .collect()
}
