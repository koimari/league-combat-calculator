//! Complete League of Legends StartingDefenses resolver in Rust.
//!
//! Single canonical home for all 4 innate champion opening defenses (Anivia, Galio, Zac, Zilean)
//! and all 24 defensive item opening contracts + Spirit Visage Boundless Vitality scaling.

#[repr(C)]
#[derive(Debug, Clone, Copy, Default)]
pub struct DefenseItemFlagSpec {
    pub kind: u32, // enum DefenseItemKind
    pub p1: f64,
    pub p2: f64,
    pub p3: f64,
    pub p4: f64,
    pub p5: f64,
    pub p6: f64,
    pub p7: f64,
}

#[repr(u32)]
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum DefenseItemKind {
    None = 0,
    KaenicRookern = 1,       // p1=max_hp_ratio
    Bloodthirster = 2,       // p1=min, p2=max, p3=start_lvl, p4=end_lvl, p5=starting_shield_opt
    SpellShield = 3,         // Banshee's / Edge of Night / Verdant Barrier
    PlatedSteelcaps = 4,     // p1=basic_mult (0.90)
    ArmoredAdvance = 5,      // p1=basic_mult (0.90), p2=base_shield, p3=max_hp_ratio, p4=dur, p5=cd
    ChainlacedCrushers = 6,  // p1=base_shield, p2=max_hp_ratio, p3=dur, p4=cd
    CelestialOpposition = 7, // p1=mult (0.65 melee / 0.75 ranged), p2=linger (2.0), p3=cd (20.0)
    GuardiansHorn = 8,       // p1=flat_red (15.0), p2=dot_flat_red (3.75)
    RockSolid = 9,           // p1=flat_red (15.0), p2=cap_ratio (0.20) (Warden's Mail / Frozen Heart / Randuin's)
    RanduinsResilience = 10, // p1=crit_mult (0.70)
    SpiritVisage = 11,       // p1=heal_shield_mult (1.25)
    LifelineShield = 12,     // p1=shield_amt, p2=hp_ratio (0.3), p3=dur, p4=dmg_type(0=all,1=magic), p5=maw_omnivamp
    LifelineProtoplasm = 13, // p1=temp_hp_bonus, p2=heal_amt, p3=hp_ratio (0.3), p4=dur (5.0)
    GuardianAngel = 14,      // p1=base_hp_ratio (0.5), p2=delay (4.0), p3=cd (300.0)
    DeathsDance = 15,        // p1=defer_frac, p2=defer_dur, p3=defer_ticks, p4=defy_win, p5=defy_bad_ratio, p6=defy_dur, p7=defy_ticks
    ForceOfNature = 16,      // p1=dur, p2=max_stacks, p3=interval, p4=immob_stacks, p5=bonus_mr, p6=bonus_ms_pct
    JakSho = 17,             // p1=interval, p2=max_stacks, p3=bonus_res_mult
    StartingStasis = 18,     // p1=duration (Zhonya's / Seeker's opt)
}

#[repr(C)]
#[derive(Debug, Clone, Copy, Default)]
pub struct DefenseSubjectInput {
    pub level: u32,
    pub is_melee: i32,
    pub health: f64,
    pub base_health: f64,
    pub bonus_health: f64,
    pub max_mana: f64,
    pub bonus_ad: f64,
    pub ap: f64,
    /// Innate champion opening defense: 0=none, 1=Galio, 2=Anivia, 3=Zac, 4=Zilean
    pub champ_innate_kind: u32,
    pub champ_p1: f64,
    pub champ_p2: f64,
    pub champ_p3: f64,
    pub champ_p4: f64,
}

#[repr(C)]
#[derive(Debug, Clone, Copy)]
pub struct ResolvedDefenses {
    pub magic_shield: f64,
    pub physical_shield: f64,
    pub general_shield: f64,
    pub reactive_shield_amount: f64,
    pub reactive_shield_damage_type: u32, // 0=none, 1=physical, 2=magic
    pub reactive_shield_duration: f64,
    pub reactive_shield_cooldown: f64,
    pub bloodthirster_shield_cap: f64,
    pub bloodthirster_starting_shield: f64,
    pub spell_shield_ready: i32,
    pub basic_damage_multiplier: f64,
    pub incoming_damage_multiplier: f64,
    pub incoming_damage_linger: f64,
    pub incoming_damage_cooldown: f64,
    pub champion_damage_flat_reduction: f64,
    pub champion_dot_damage_flat_reduction: f64,
    pub basic_damage_flat_reduction: f64,
    pub basic_damage_flat_reduction_cap: f64,
    pub critical_strike_damage_multiplier: f64,
    pub healing_received_multiplier: f64,
    pub maw_lifeline_omnivamp_percent: f64,
    pub threshold_shield_amount: f64,
    pub threshold_shield_health_ratio: f64,
    pub threshold_shield_duration: f64,
    pub threshold_shield_damage_type: u32, // 0=all, 1=magic
    pub threshold_health_bonus: f64,
    pub threshold_health_heal: f64,
    pub threshold_health_ratio: f64,
    pub threshold_health_duration: f64,
    pub revive_health_amount: f64,
    pub revive_delay: f64,
    pub revive_cooldown: f64,
    pub damage_deferral_fraction: f64,
    pub damage_deferral_duration: f64,
    pub damage_deferral_ticks: i32,
    pub defy_window: f64,
    pub defy_heal_bonus_ad_ratio: f64,
    pub defy_heal_duration: f64,
    pub defy_heal_ticks: i32,
    pub force_stack_duration: f64,
    pub force_max_stacks: i32,
    pub force_stack_interval: f64,
    pub force_immobilize_stacks: i32,
    pub force_bonus_magic_resistance: f64,
    pub force_bonus_move_speed_percent: f64,
    pub jaksho_stack_interval: f64,
    pub jaksho_max_stacks: i32,
    pub jaksho_bonus_resistance_multiplier: f64,
    pub starting_stasis_duration: f64,
}

impl Default for ResolvedDefenses {
    fn default() -> Self {
        Self {
            magic_shield: 0.0,
            physical_shield: 0.0,
            general_shield: 0.0,
            reactive_shield_amount: 0.0,
            reactive_shield_damage_type: 0,
            reactive_shield_duration: 0.0,
            reactive_shield_cooldown: 0.0,
            bloodthirster_shield_cap: 0.0,
            bloodthirster_starting_shield: 0.0,
            spell_shield_ready: 0,
            basic_damage_multiplier: 1.0,
            incoming_damage_multiplier: 1.0,
            incoming_damage_linger: 0.0,
            incoming_damage_cooldown: 0.0,
            champion_damage_flat_reduction: 0.0,
            champion_dot_damage_flat_reduction: 0.0,
            basic_damage_flat_reduction: 0.0,
            basic_damage_flat_reduction_cap: 0.0,
            critical_strike_damage_multiplier: 1.0,
            healing_received_multiplier: 1.0,
            maw_lifeline_omnivamp_percent: 0.0,
            threshold_shield_amount: 0.0,
            threshold_shield_health_ratio: 0.0,
            threshold_shield_duration: 0.0,
            threshold_shield_damage_type: 0,
            threshold_health_bonus: 0.0,
            threshold_health_heal: 0.0,
            threshold_health_ratio: 0.0,
            threshold_health_duration: 0.0,
            revive_health_amount: 0.0,
            revive_delay: 0.0,
            revive_cooldown: 0.0,
            damage_deferral_fraction: 0.0,
            damage_deferral_duration: 0.0,
            damage_deferral_ticks: 0,
            defy_window: 0.0,
            defy_heal_bonus_ad_ratio: 0.0,
            defy_heal_duration: 0.0,
            defy_heal_ticks: 0,
            force_stack_duration: 0.0,
            force_max_stacks: 0,
            force_stack_interval: 0.0,
            force_immobilize_stacks: 0,
            force_bonus_magic_resistance: 0.0,
            force_bonus_move_speed_percent: 0.0,
            jaksho_stack_interval: 0.0,
            jaksho_max_stacks: 0,
            jaksho_bonus_resistance_multiplier: 0.0,
            starting_stasis_duration: 0.0,
        }
    }
}

pub fn resolve_defenses(subj: &DefenseSubjectInput, items: &[DefenseItemFlagSpec]) -> ResolvedDefenses {
    let mut out = ResolvedDefenses::default();

    // Champion innate opening defenses
    match subj.champ_innate_kind {
        1 => {
            // Galio W magic shield (p1 = max_hp_ratio at current W rank)
            out.magic_shield += subj.health * subj.champ_p1;
        }
        2 | 3 | 4 => {
            // Anivia / Zac / Zilean revive: p1=health_amount, p2=delay, p3=cooldown
            out.revive_health_amount = subj.champ_p1;
            out.revive_delay = subj.champ_p2;
            out.revive_cooldown = subj.champ_p3;
        }
        _ => {}
    }

    let mut spirit_visage_mult: f64 = 1.0;

    for it in items {
        match it.kind {
            1 => {
                // Kaenic Rookern: magic shield = p1 * max_hp
                out.magic_shield += subj.health * it.p1;
            }
            2 => {
                // Bloodthirster Ichorshield cap scales over (start_lvl-1)..=end_lvl (Wiki late-level formula)
                let base_lvl = it.p3 - 1.0;
                let t = if it.p4 > base_lvl && (subj.level as f64) >= it.p3 {
                    ((subj.level as f64 - base_lvl) / (it.p4 - base_lvl)).clamp(0.0, 1.0)
                } else {
                    0.0
                };
                let cap = it.p1 + (it.p2 - it.p1) * t;
                out.bloodthirster_shield_cap = out.bloodthirster_shield_cap.max(cap);
                let start = it.p5.clamp(0.0, cap);
                out.bloodthirster_starting_shield = out.bloodthirster_starting_shield.max(start);
                out.general_shield += start;
            }
            3 => {
                out.spell_shield_ready = 1;
            }
            4 => {
                out.basic_damage_multiplier *= it.p1;
            }
            5 => {
                // Armored Advance: basic_mult + physical reactive shield (base + ratio * bonus_health)
                out.basic_damage_multiplier *= it.p1;
                out.reactive_shield_amount = it.p2 + subj.bonus_health * it.p3;
                out.reactive_shield_damage_type = 1;
                out.reactive_shield_duration = it.p4;
                out.reactive_shield_cooldown = it.p5;
            }
            6 => {
                // Chainlaced Crushers: magic reactive shield (base + ratio * bonus_health)
                out.reactive_shield_amount = it.p1 + subj.bonus_health * it.p2;
                out.reactive_shield_damage_type = 2;
                out.reactive_shield_duration = it.p3;
                out.reactive_shield_cooldown = it.p4;
            }
            7 => {
                out.incoming_damage_multiplier = out.incoming_damage_multiplier.min(it.p1);
                out.incoming_damage_linger = it.p2;
                out.incoming_damage_cooldown = it.p3;
            }
            8 => {
                out.champion_damage_flat_reduction = out.champion_damage_flat_reduction.max(it.p1);
                out.champion_dot_damage_flat_reduction = out.champion_dot_damage_flat_reduction.max(it.p2);
            }
            9 => {
                out.basic_damage_flat_reduction = out.basic_damage_flat_reduction.max(it.p1);
                out.basic_damage_flat_reduction_cap = out.basic_damage_flat_reduction_cap.max(it.p2);
            }
            10 => {
                out.critical_strike_damage_multiplier *= it.p1;
            }
            11 => {
                spirit_visage_mult = spirit_visage_mult.max(it.p1);
            }
            12 => {
                if it.p1 >= out.threshold_shield_amount && out.threshold_shield_health_ratio == 0.0 {
                    out.threshold_shield_amount = it.p1;
                    out.threshold_shield_health_ratio = it.p2;
                    out.threshold_shield_duration = it.p3;
                    out.threshold_shield_damage_type = it.p4 as u32;
                }
                if it.p5 > 0.0 {
                    out.maw_lifeline_omnivamp_percent = out.maw_lifeline_omnivamp_percent.max(it.p5);
                }
            }
            13 => {
                out.threshold_health_bonus = it.p1;
                out.threshold_health_heal = it.p2;
                out.threshold_health_ratio = it.p3;
                out.threshold_health_duration = it.p4;
            }
            14 => {
                out.revive_health_amount = subj.base_health * it.p1;
                out.revive_delay = it.p2;
                out.revive_cooldown = it.p3;
            }
            15 => {
                out.damage_deferral_fraction = it.p1;
                out.damage_deferral_duration = it.p2;
                out.damage_deferral_ticks = it.p3 as i32;
                out.defy_window = it.p4;
                out.defy_heal_bonus_ad_ratio = it.p5;
                out.defy_heal_duration = it.p6;
                out.defy_heal_ticks = it.p7 as i32;
            }
            16 => {
                out.force_stack_duration = it.p1;
                out.force_max_stacks = it.p2 as i32;
                out.force_stack_interval = it.p3;
                out.force_immobilize_stacks = it.p4 as i32;
                out.force_bonus_magic_resistance = it.p5;
                out.force_bonus_move_speed_percent = it.p6;
            }
            17 => {
                out.jaksho_stack_interval = it.p1;
                out.jaksho_max_stacks = it.p2 as i32;
                out.jaksho_bonus_resistance_multiplier = it.p3;
            }
            18 => {
                out.starting_stasis_duration = out.starting_stasis_duration.max(it.p1);
            }
            _ => {}
        }
    }

    // Spirit Visage Boundless Vitality scales all shields and Protoplasm Harness healing
    if spirit_visage_mult > 1.0 {
        out.healing_received_multiplier = spirit_visage_mult;
        out.magic_shield *= spirit_visage_mult;
        out.physical_shield *= spirit_visage_mult;
        out.general_shield *= spirit_visage_mult;
        out.reactive_shield_amount *= spirit_visage_mult;
        out.threshold_shield_amount *= spirit_visage_mult;
        out.threshold_health_heal *= spirit_visage_mult;
    }

    out
}
