//! Universal discrete-event League of Legends pair fight engine (`lcc_run_fight`).
//!
//! Single canonical Rust implementation covering all 173 champions, all offensive items,
//! keystones & minor runes, timed & one-rotation casts, auto-attacks & on-hit streams,
//! burns, procs, actives, live resistance shreds, damage amplifiers, stored damage,
//! Collector executes, and ShieldPools walks.

use crate::autos::{
    schedule_swings, simulate_autos_and_on_hits, AsWindowSpec, AutoCombatSpec, DecayingRampSpec,
    RearmedWindowSpec, SwingScheduleCfg, WindupSpec,
};
use crate::defenses::ResolvedDefenses;
use crate::fsm::{ShieldPoolKind, ShieldPools, ThresholdHealth, ThresholdShield};
use crate::math::{
    apply_resistance, effective_cooldown, effective_resistance, resist_multiplier, DamageClass, ResistanceInput, EPS,
};
use crate::stats::ComputedStats;

// ── C ABI Input/Output Structs ───────────────────────────────────────────────

#[repr(C)]
#[derive(Debug, Clone, Copy, Default)]
pub struct DamagePartC {
    pub damage_type: u32,       // 0=physical, 1=magic, 2=true
    pub amount: f64,            // pre-mitigation base/scaled damage per hit
    pub count: i32,             // hit count per cast
    pub time_offset: f64,       // delay after cast start
    pub hit_interval: f64,      // spacing between repeated hits
    pub hp_scaled_kind: u32,    // 0=none, 1=linear_capped(base+ratio*min(r,cap)), 2=linear_floored(max(cap, base+ratio*r)), 3=step_capped(if r>=cap {step_val} else {base+ratio*r})
    pub hp_scaled_ratio: f64,
    pub hp_scaled_base: f64,
    pub hp_scaled_cap: f64,     // kind=1: cap ratio; kind=2: floor value; kind=3: step threshold
    pub hp_scaled_step_val: f64,// kind=3: value at/above threshold
    pub crit_effectiveness: f64,
    pub basic_damage: i32,
    pub cc_kind: u32,
    pub cc_duration: f64,
    pub bonus_ad_ratio: f64,    // for stack_triggered_buff (Darius Noxian Might)
    pub dot_stack_scaled: i32,  // hits = live stacking_dot stacks (Darius R)
    pub stack_scaled_kind: i32, // 1 = base + per_stack * stack_level (Mel R, Tristana E, Varus Blight)
    pub stack_scaled_base: f64,
    pub stack_scaled_per: f64,
}

#[repr(C)]
#[derive(Debug, Clone, Copy, Default)]
pub struct AbilitySlotC {
    pub slot_id: u32, // 0=Q, 1=W, 2=E, 3=R, 4=P, 5+=recasts/extras
    pub is_ultimate: i32,
    pub is_passive: i32,
    pub is_recast: i32,
    pub parent_slot_id: i32,
    pub cooldown: f64,
    pub cast_time: f64,
    pub resource_cost: f64,
    pub resource_kind: u32, // 0=none, 1=mana, 2=energy
    pub max_charges: i32,
    pub charge_recharge: f64,
    pub charge_gap: f64,
    pub parts_offset: u32,
    pub parts_len: u32,
    pub dot_duration: f64,
    pub dot_tick_interval: f64,
    pub empowers_next_auto: i32,
    pub empowers_auto_count: i32,
    pub empowers_auto_delay: f64,
    pub applies_item_on_hits: i32,
    pub on_hit_effectiveness: f64,
    pub is_on_hit_passive: i32,
    pub on_hit_raw: f64,
    pub on_hit_dmg_type: u32,
    pub on_hit_every_n: i32,
    pub on_hit_max_procs: i32,
    pub on_hit_crit_eff: f64,
    pub on_hit_proc_cd: f64,
    pub on_hit_min_dmg: f64,
    pub on_hit_max_hp_ratio: f64,
    pub on_hit_cur_hp_ratio: f64,
    pub on_hit_missing_hp_ratio: f64,
    pub on_hit_active_duration: f64,
    pub area_damage: i32,
    pub skillshot: i32,
    pub proc_count: i32,
    pub requires_swings: i32,
    pub total_ticks: i32,
    pub stat_buff_as_pct: f64,
    pub stat_buff_ad: f64,
    pub stat_buff_ap: f64,
    pub stat_buff_crit_pct: f64,
    pub stat_buff_armor_pen_pct: f64,
    pub stat_buff_mpen_pct: f64,
    pub stat_buff_duration: f64,
    pub stat_buff_start_offset: f64,
    pub crit_chance_mult: f64,
    pub crit_dmg_factor: f64,
    pub excess_crit_ad_per_pct: f64,
    pub debuff_armor_flat: f64,
    pub debuff_armor_pct: f64,
    pub debuff_mr_flat: f64,
    pub debuff_mr_pct: f64,
    pub debuff_amp_pct: f64,
    pub debuff_duration: f64,
    pub debuff_max_stacks: i32,
    pub debuff_threshold_hits: i32,
    pub stored_damage_ratio: f64,
    pub stored_damage_delay: f64,
    pub stored_damage_type: u32,
    pub execute_threshold_ratio: f64,
    pub swing_ramp: DecayingRampSpec,
    pub stacking_dot_per_stack: f64,
    pub stacking_dot_max_stacks: i32,
    pub stacking_dot_duration: f64,
    pub stacking_dot_interval: f64,
    pub stacking_dot_dmg_type: u32,
    pub stacking_dot_extra_eff: f64,
    pub stacking_dot_bonus_ad_ratio: f64,
    pub stacking_dot_applied_by_autos: i32,
    pub stacking_dot_starting_stacks: i32,
    pub applies_dot_stack: i32,
    pub stack_buff_trigger_stacks: i32,
    pub stack_buff_duration: f64,
    pub stack_buff_bonus_ad: f64,
    pub swing_cd_refund_flat: f64,
    pub swing_cd_refund_pct: f64,
    pub cast_instances: i32,
    pub on_hit_counts_ability_hits: i32,
    pub on_hit_ramping: i32,
    pub on_hit_applies_on_ability_on_hits: i32,
    pub on_hit_stack_ramp_per: f64,
    pub on_hit_stack_ramp_max: i32,
    pub on_hit_slot_stack_slot_id: i32, // -1 if none, else slot_id (e.g. Xin Zhao W=1)
    pub on_hit_slot_stack_mult: i32,    // e.g. Xin Zhao W: 2 stacks per W cast
    pub armed_active: i32,
    pub armed_requested: i32,
    pub armed_at_start: i32,
    pub armed_max_stacks: i32,
    pub armed_hits_required: i32,
    pub armed_per_cast: i32,
    pub armed_cd: f64,
    pub armed_cd_refund_per_cast: f64,
    pub armed_stack_seconds: f64,
    pub armed_flags: u32,
    pub armed_slot_mask: u32,
    pub auto_stack_every: i32,
    pub requires_auto_coupling: i32,
    pub ability_on_hit_hits: i32, // applies_item_on_hits.hits
    pub echo_delay: f64,          // > 0 if this cast echoes (e.g. Seraphine E 0.033s)
    pub is_untimed_slot: i32,     // 1 if slot has no authored timing & not single_hit & not dynamic -> lands at -inf for _landed_by
    pub auto_conv_active: i32,    // 1 if auto_attack_conversion (Galio, Sylas)
    pub auto_conv_bonus_raw: f64,
    pub auto_conv_dmg_type: u32,
    pub auto_conv_count: i32,
    pub cast_requires_stacks: i32, // > 0 (Ashe Q = 4): requires N swings before stat_buff/override activates
    pub on_hit_missing_hp_amp: f64, // Samira passive on-hit: scales by (1 + amp * missing_hp_ratio)
    pub stack_cd_table: [f64; 4],  // stack_scaled_cooldown.by_stacks (Hecarim Q: [4.0, 3.25, 2.5, 1.75])
    pub has_spellblade_true: i32,  // 1 on slot declaring spellblade_true_ratio (Camille Q2)
    pub empowers_burst_as: f64,    // Jayce W Hyper Charge: attack_speed (3.003) for `empowers_auto_count` hits
    pub empowers_rides_auto: i32,  // 1 if empowers_next_auto.rides_scheduled_auto (Jayce R)
}

#[repr(C)]
#[derive(Debug, Clone, Copy, Default)]
pub struct BurnSpecC {
    pub kind: u32, // 0=none, 1=liandry_max_hp, 2=flat_ap_burn(blackfire/fated), 3=immolate_dps, 4=periodic_aoe(unending), 5=ult_zone(malignance/zeke)
    pub base: f64,
    pub max_hp_ratio: f64,
    pub ap_ratio: f64,
    pub bonus_hp_ratio: f64,
    pub duration: f64,
    pub tick_interval: f64,
    pub cooldown: f64,
    pub damage_type: u32,
    pub mr_shred_flat: f64,
}

#[repr(C)]
#[derive(Debug, Clone, Copy, Default)]
pub struct CastProcSpecC {
    pub kind: u32, // 0=none, 1=cooldown_hit(luden/alternator/zazzak/slingshot), 2=eclipse(2-stack), 3=stormsurge(25%hp), 4=bastionbreaker
    pub raw_damage: f64,
    pub max_hp_ratio: f64,
    pub damage_type: u32,
    pub cooldown: f64,
    pub stack_required: i32,
    pub stack_window: f64,
    pub ability_only: i32,
    pub damage_threshold_ratio: f64,
    pub on_attack_cd_refund: f64,
    pub ap_ratio: f64,
}

#[repr(C)]
#[derive(Debug, Clone, Copy, Default)]
pub struct FirstAutoSpecC {
    pub active: i32,
    pub raw_damage: f64,
    pub cur_hp_ratio: f64,
    pub cap: f64,
    pub damage_type: u32,
    pub energized_ability_trigger: i32,
    pub temp_lethality: f64,
    pub temp_lethality_duration: f64,
    pub energized_max_stacks: i32,
    pub energized_attack_stacks: i32,
}

#[repr(C)]
#[derive(Debug, Clone, Copy, Default)]
pub struct ActiveItemSpecC {
    pub active: i32,
    pub raw_damage: f64,
    pub low_hp_mult: f64,
    pub low_hp_threshold: f64,
    pub damage_type: u32,
    pub cooldown: f64,
    pub is_auto_reset: i32,
    pub total_ad_ratio: f64,
}

#[repr(C)]
#[derive(Debug, Clone, Copy, Default)]
pub struct ItemFightSpecC {
    // Crit & auto modifiers
    pub crit_damage_bonus: f64,
    pub navori_refund_pct: f64,
    pub sundered_sky_cd: f64,
    pub sundered_sky_crit_ratio: f64,
    pub fiendhunter_count: i32,
    pub fiendhunter_as_pct: f64,
    pub fiendhunter_dur: f64,
    pub fiendhunter_true_ratio: f64,
    pub fiendhunter_crit_ratio: f64,
    // On-hit & swing ramps
    pub flat_phys_on_hit: f64,
    pub flat_magic_on_hit: f64,
    pub flat_true_on_hit: f64,
    pub magic_on_hit_bonus_ad_ratio: f64,
    pub magic_on_hit_ap_ratio: f64,
    pub botrk_current_hp_ratio: f64,
    pub botrk_min_damage: f64,
    pub kraken_base_damage: f64,
    pub kraken_missing_hp_amp_max: f64,
    pub guinsoo_phantom_enabled: i32,
    pub guinsoo_stacks_required: i32,
    pub guinsoo_phantom_every: i32,
    pub hullbreaker_every: i32,
    pub hullbreaker_damage: f64,
    pub item_ramp: DecayingRampSpec,
    pub rearmed_window: RearmedWindowSpec,
    // Spellblade
    pub spellblade_raw: f64,
    pub spellblade_dmg_type: u32,
    pub spellblade_cd: f64,
    pub spellblade_weave_delay: f64,
    pub spellblade_double_on_hit: i32,
    pub spellblade_mana_restore: f64,
    pub expose_weakness_amp: f64,
    // Muramana Shock
    pub muramana_ability_raw: f64,
    // Burns / periodic (up to 6)
    pub burns: [BurnSpecC; 6],
    pub num_burns: u32,
    // Cast / hit procs (up to 6)
    pub procs: [CastProcSpecC; 6],
    pub num_procs: u32,
    // First-auto / charged strikes (up to 4)
    pub first_autos: [FirstAutoSpecC; 4],
    pub num_first_autos: u32,
    // Active items (up to 3)
    pub actives: [ActiveItemSpecC; 3],
    pub num_actives: u32,
    // Resistance shreds
    pub black_cleaver_pct_per_stack: f64,
    pub black_cleaver_max_stacks: i32,
    pub bloodletter_pct_per_stack: f64,
    pub bloodletter_max_stacks: i32,
    pub terminus_dark_pen_per_stack: f64,
    pub terminus_dark_max_stacks: i32,
    // Damage amplifiers
    pub shadowflame_amp: f64,
    pub shadowflame_threshold: f64,
    pub horizon_amp: f64,
    pub riftmaker_amp_per_sec: f64,
    pub riftmaker_amp_max: f64,
    pub haunting_guise_amp_per_sec: f64,
    pub haunting_guise_amp_max: f64,
    pub shojin_amp_per_stack: f64,
    pub shojin_max_stacks: i32,
    pub abyssal_magic_amp: f64,
    pub actualizer_ability_amp: f64,
    pub actualizer_dur: f64,
    pub actualizer_cd_speed: f64,
    pub actualizer_mana_mult: f64,
    pub hexoptics_amp: f64,
    pub immortal_path_amp: f64,
    pub imperial_mandate_amp: f64,
    pub imperial_mandate_dur: f64,
    pub immobilize_haste: f64,
    pub ldr_max_amp: f64,
    pub ldr_bonus_hp_cap: f64,
    // Execute & Shield bypass
    pub collector_threshold: f64,
    pub shield_reaver_mult: f64,
}

#[repr(C)]
#[derive(Debug, Clone, Copy, Default)]
pub struct RuneFightSpecC {
    pub keystone_kind: u32, // 0=None,1=Electrocute,2=DarkHarvest,3=Comet,4=Aery,5=Conqueror,6=PTA,7=FirstStrike,8=Grasp,9=Aftershock,10=HoB,11=LT,12=Fleet,13=Deathfire
    pub ks_raw: f64,
    pub ks_dmg_type: u32,
    pub ks_cooldown: f64,
    pub ks_bonus_as_pct: f64,
    pub ks_initial_stacks: i32,
    pub ks_max_stacks: i32,
    pub ks_stack_duration: f64,
    pub ks_expiry_step: f64,
    pub ks_amp_pct: f64,
    pub ks_adaptive_per_stack: f64,
    pub ks_bolt_raw: f64,
    pub ks_bolt_as_scale: f64,
    pub ks_threshold_ratio: f64,
    pub ks_bonus_ad_ratio: f64,
    pub ks_ap_ratio: f64,
    // Minor runes
    pub coup_amp: f64,
    pub coup_threshold: f64,
    pub cut_down_amp: f64,
    pub cut_down_threshold: f64,
    pub last_stand_amp: f64,
    pub sudden_impact_raw: f64,
    pub sudden_impact_cd: f64,
    pub cheap_shot_raw: f64,
    pub cheap_shot_cd: f64,
    pub scorch_raw: f64,
    pub scorch_cd: f64,
    pub axiom_ult_amp: f64,
}

#[repr(C)]
#[derive(Debug, Clone, Copy, Default)]
pub struct FightConfigC {
    pub level: u32,
    pub duration: f64,
    pub one_rotation: i32,
    pub auto_attacks_only: i32,
    pub auto_attack_uptime: f64,
    pub deterministic: i32,
    pub clip_to_window: i32,
    pub include_actives: i32,
    pub enforce_resource_limits: i32,
    pub target_health: f64,
    pub target_max_health: f64,
    pub target_missing_health: f64,
    pub target_bonus_health: f64,
    pub target_armor: f64,
    pub target_bonus_armor: f64,
    pub target_mr: f64,
    pub target_bonus_mr: f64,
    pub target_defenses: ResolvedDefenses,
    pub windup: WindupSpec,
    pub base_attack_speed: f64,
    pub champ_crit_dmg_mult: f64, // 0 => standard 1.75 + crit_damage_bonus
    pub champ_basic_true_ratio: f64,
    pub champ_spellblade_true_ratio: f64,
    pub champ_double_shot_chance: f64,
    pub champ_double_shot_ratio: f64,
    pub champ_auto_override_ratio: f64,
    pub champ_auto_override_dmg_type: u32,
    pub champ_auto_override_ad_ratio: f64,
    pub champ_auto_override_replace_raw: f64, // > 0 replaces auto swing raw (Azir W)
    pub champ_auto_override_crit_as_bonus: i32,
    pub champ_auto_override_win_start: f64,
    pub champ_auto_override_win_end: f64,
    pub num_extra_as_windows: u32,
    pub extra_as_windows: [AsWindowSpec; 4],
    pub lethal_bolt_unmitigated: i32,
    pub champ_double_shot_per_cast: i32, // 1 for Lucian Lightslinger (fires once per cast, capped by swings)
    pub champ_auto_on_hit_eff: f64,      // 0 => 1.0; Azir W = 0.5
    pub stat_ramp_per_stack_ad: f64,     // Zaahen Determination: bonus_ad per stack
    pub stat_ramp_max_stacks: i32,
    pub stat_ramp_duration: f64,
    pub stat_ramp_flags: u32,            // bit 1=swings, bit 2=casts
    pub stat_ramp_filled_mult: f64,
    pub champ_spellblade_bonus_true_ratio: f64, // Corki Hextech Munitions (+20% bonus true damage on Spellblade)
    pub champ_crit_magic_ratio: f64,            // Yunara passive (+10% crit damage as bonus magic)
    pub use_authored_casts: i32,
    pub num_authored_casts: u32,
    pub authored_slot_ord: [u32; 32],
    pub authored_time: [f64; 32],
}

#[repr(C)]
#[derive(Debug, Clone, Copy, Default)]
pub struct FightEventOut {
    pub time: f64,
    pub raw_damage: f64,
    pub mitigated_damage: f64,
    pub damage_type: u32,
    pub source_kind: u32, // 0=ability,1=auto,2=on_hit,3=spellblade,4=burn,5=proc,6=active,7=rune,8=amp_delta,9=stored,10=execute
    pub source_id: u32,
    pub is_ability: i32,
    pub is_basic: i32,
    pub is_dot: i32,
    pub baseline_eff_armor: f64,
    pub baseline_eff_mr: f64,
    pub cc_kind: u32,
    pub cc_duration: f64,
}

#[repr(C)]
#[derive(Debug, Clone, Copy, Default)]
pub struct FightResultC {
    pub total_damage: f64,
    pub ability_damage: f64,
    pub auto_attack_damage: f64,
    pub effective_armor: f64,
    pub effective_mr: f64,
    pub num_auto_attacks: i32,
    pub resource_spent: f64,
    pub resource_remaining: f64,
    pub ending_health: f64,
    pub shield_absorbed: f64,
    pub health_damage: f64,
    pub overkill: f64,
    pub event_count: u32,
    pub phantom_hit_count: i32,
    pub shadowflame_bonus: f64,
}

// ── Internal Event Representation ────────────────────────────────────────────

#[derive(Debug, Clone, Copy)]
struct InternalEvent {
    time: f64,
    raw: f64,
    mitigated: f64,
    dmg_type: DamageClass,
    source_kind: u32,
    source_id: u32,
    is_ability: bool,
    is_basic: bool,
    is_dot: bool,
    is_ult: bool,
    base_eff_armor: f64,
    base_eff_mr: f64,
    cc_kind: u32,
    cc_duration: f64,
    amp_exempt: bool,
    // Deferred chronological HP-scaled evaluation (Akali R, Veigar R, Jhin R, Jinx R, Akshan R, etc.)
    hp_scaled_kind: u32,
    hp_scaled_base: f64,
    hp_scaled_ratio: f64,
    hp_scaled_cap: f64,
    hp_scaled_step_val: f64,
    hp_part_hits: i32,
    hp_eval_time: f64,
    hp_part_id: u32,
    crit_mult_factor: f64,
    cast_seq: u32,
    is_untimed: bool,
    same_cast_prior_mit: f64,
}

impl Default for InternalEvent {
    fn default() -> Self {
        Self {
            time: 0.0,
            raw: 0.0,
            mitigated: 0.0,
            dmg_type: DamageClass::Physical,
            source_kind: 0,
            source_id: 0,
            is_ability: false,
            is_basic: false,
            is_dot: false,
            is_ult: false,
            base_eff_armor: 0.0,
            base_eff_mr: 0.0,
            cc_kind: 0,
            cc_duration: 0.0,
            amp_exempt: false,
            hp_scaled_kind: 0,
            hp_scaled_base: 0.0,
            hp_scaled_ratio: 0.0,
            hp_scaled_cap: 1.0,
            hp_scaled_step_val: 0.0,
            hp_part_hits: 1,
            hp_eval_time: 0.0,
            hp_part_id: 0,
            crit_mult_factor: 1.0,
            cast_seq: 0,
            is_untimed: false,
            same_cast_prior_mit: 0.0,
        }
    }
}

#[inline]
fn dmg_class(code: u32) -> DamageClass {
    match code {
        1 => DamageClass::Magic,
        2 => DamageClass::True,
        _ => DamageClass::Physical,
    }
}

#[inline]
fn dmg_code(c: DamageClass) -> u32 {
    match c {
        DamageClass::Physical => 0,
        DamageClass::Magic => 1,
        DamageClass::True => 2,
    }
}

#[derive(Debug, Clone, Copy)]
struct ShredWindow {
    start: f64,
    end: f64,
    source_ord: u32,
    exclude_self: bool,
    is_ramp: bool,
    armor_flat: f64,
    armor_pct: f64,
    mr_flat: f64,
    mr_pct: f64,
}

#[derive(Debug, Clone, Copy)]
struct TempLethalityWindow {
    start: f64,
    end: f64,
    amount: f64,
}

fn armed_proc_times(
    sl: &AbilitySlotC,
    cast_times: &[(u32, f64)], // (slot_id, time)
    swing_times: &[f64],
    ability_hit_times: &[f64],
) -> Vec<f64> {
    let stacks_from_swings = (sl.armed_flags & 1) != 0;
    let stacks_from_ability_hits = (sl.armed_flags & 2) != 0;
    let consumed_by_swing = (sl.armed_flags & 4) != 0;
    let spent_by_ability_hits = (sl.armed_flags & 8) != 0;
    let retained_at_threshold = (sl.armed_flags & 16) != 0;
    let max_stacks = sl.armed_max_stacks.max(1) as usize;
    let hits_req = sl.armed_hits_required.max(0) as usize;

    let slot_matches = |sid: u32| -> bool { sid < 32 && ((sl.armed_slot_mask >> sid) & 1) != 0 };

    if retained_at_threshold && hits_req > 0 {
        let mut evs: Vec<f64> = Vec::new();
        if stacks_from_swings {
            evs.extend_from_slice(swing_times);
        }
        if stacks_from_ability_hits {
            evs.extend_from_slice(ability_hit_times);
        }
        evs.sort_by(|a, b| a.total_cmp(b));
        let mut stacks: std::collections::VecDeque<f64> = std::collections::VecDeque::new();
        let mut spans: Vec<(f64, f64)> = Vec::new();
        let mut reached: Option<f64> = None;
        for t in evs {
            while let Some(&exp) = stacks.front() {
                if exp <= t {
                    stacks.pop_front();
                    if let Some(r) = reached {
                        if stacks.len() < hits_req {
                            spans.push((r, t));
                            reached = None;
                        }
                    }
                } else {
                    break;
                }
            }
            if stacks.len() >= max_stacks {
                stacks.pop_front();
            }
            stacks.push_back(if sl.armed_stack_seconds > 0.0 { t + sl.armed_stack_seconds } else { f64::INFINITY });
            if reached.is_none() && stacks.len() >= hits_req {
                reached = Some(t);
            }
        }
        if let Some(r) = reached {
            let end = stacks.front().copied().unwrap_or(f64::INFINITY);
            spans.push((r, end));
        }
        let mut sorted_sw = swing_times.to_vec();
        sorted_sw.sort_by(|a, b| a.total_cmp(b));
        return sorted_sw
            .into_iter()
            .filter(|&s| spans.iter().any(|&(st, en)| st < s && s < en))
            .collect();
    }

    if hits_req > 0 {
        if sl.armed_slot_mask != 0 {
            let mut marks: Vec<f64> = cast_times.iter().filter(|&&(sid, _)| slot_matches(sid)).map(|&(_, t)| t).collect();
            marks.sort_by(|a, b| a.total_cmp(b));
            let mut hits: Vec<f64> = Vec::new();
            if stacks_from_swings {
                hits.extend_from_slice(swing_times);
            }
            if stacks_from_ability_hits {
                hits.extend_from_slice(ability_hit_times);
            }
            hits.sort_by(|a, b| a.total_cmp(b));
            let mut procs = Vec::new();
            let mut stacks = 0usize;
            let mut marked_until = -1.0;
            let mut mi = 0usize;
            for h in hits {
                while mi < marks.len() && marks[mi] <= h {
                    marked_until = marks[mi] + sl.armed_stack_seconds;
                    stacks = 0;
                    mi += 1;
                }
                if h > marked_until {
                    stacks = 0;
                    continue;
                }
                stacks = (stacks + 1).min(max_stacks);
                marked_until = h + sl.armed_stack_seconds;
                if stacks >= hits_req {
                    procs.push(h);
                    stacks = 0;
                    marked_until = -1.0;
                }
            }
            return procs;
        }
        let mut evs: Vec<(f64, bool)> = Vec::new();
        if stacks_from_swings {
            evs.extend(swing_times.iter().map(|&t| (t, true)));
        } else if consumed_by_swing {
            evs.extend(swing_times.iter().map(|&t| (t, false)));
        }
        if stacks_from_ability_hits {
            evs.extend(ability_hit_times.iter().map(|&t| (t, true)));
        }
        evs.sort_by(|a, b| a.0.total_cmp(&b.0));
        let mut stacks: std::collections::VecDeque<f64> = std::collections::VecDeque::new();
        let mut procs = Vec::new();
        for (t, applies) in evs {
            while let Some(&exp) = stacks.front() {
                if exp < t {
                    stacks.pop_front();
                } else {
                    break;
                }
            }
            if applies {
                if stacks.len() >= max_stacks {
                    stacks.pop_front();
                }
                stacks.push_back(if sl.armed_stack_seconds > 0.0 { t + sl.armed_stack_seconds } else { f64::INFINITY });
            } else if !stacks.is_empty() && sl.armed_stack_seconds > 0.0 {
                let n = stacks.len();
                stacks.clear();
                for _ in 0..n {
                    stacks.push_back(t + sl.armed_stack_seconds);
                }
            }
            let spends = (!consumed_by_swing) || (!applies);
            if spends && stacks.len() >= hits_req {
                procs.push(t);
                stacks.clear();
            }
        }
        return procs;
    }

    // armed_swing_times (cooldown / per_cast arming, e.g. Ziggs Short Fuse, Galio, Lux, Lucian, etc.)
    let mut casts: Vec<(f64, u32)> = cast_times.iter().map(|&(sid, t)| (t, sid)).collect();
    casts.sort_by(|a, b| a.0.total_cmp(&b.0));
    let mut stacks: std::collections::VecDeque<f64> = std::collections::VecDeque::new();
    let mut ready_at = if sl.armed_at_start != 0 { 0.0 } else { sl.armed_cd };
    let mut ci = 0usize;
    let mut empowered = Vec::new();
    let mut spends = swing_times.to_vec();
    if spent_by_ability_hits {
        spends.extend_from_slice(ability_hit_times);
    }
    spends.sort_by(|a, b| a.total_cmp(b));
    for s in spends {
        while ci < casts.len() && casts[ci].0 <= s {
            let (ct, sid) = casts[ci];
            ci += 1;
            if !slot_matches(sid) {
                continue;
            }
            if sl.armed_cd_refund_per_cast > 0.0 {
                ready_at = ct.max(ready_at - sl.armed_cd_refund_per_cast);
            }
            if sl.armed_per_cast > 0 {
                for _ in 0..sl.armed_per_cast {
                    if stacks.len() >= max_stacks {
                        stacks.pop_front();
                    }
                    stacks.push_back(if sl.armed_stack_seconds > 0.0 { ct + sl.armed_stack_seconds } else { f64::INFINITY });
                }
            }
        }
        while let Some(&exp) = stacks.front() {
            if exp < s {
                stacks.pop_front();
            } else {
                break;
            }
        }
        if sl.armed_cd > 0.0 && s >= ready_at {
            empowered.push(s);
            ready_at = s + sl.armed_cd;
            continue;
        }
        if !stacks.is_empty() {
            stacks.pop_front();
            empowered.push(s);
        }
    }
    empowered
}

// ── Main Pair Fight Engine ───────────────────────────────────────────────────

pub fn run_fight_rust(
    stats: &ComputedStats,
    slots: &[AbilitySlotC],
    parts: &[DamagePartC],
    items: &ItemFightSpecC,
    runes: &RuneFightSpecC,
    cfg: &FightConfigC,
    events_out: Option<&mut [FightEventOut]>,
) -> FightResultC {
    let duration = cfg.duration.max(0.0);
    let one_rot = cfg.one_rotation != 0;
    let clip_end = cfg.clip_to_window != 0 && !one_rot;
    let target_max_hp = if cfg.target_max_health > 0.0 {
        cfg.target_max_health
    } else {
        cfg.target_health.max(1.0)
    };
    let mut target_cur_hp = cfg.target_health.max(0.0);

    // 1. Apply champion stat buffs & kit swing ramps (matching stat_buff_ultimates.py)
    let mut live_ad = stats.attack_damage;
    let mut live_bonus_ad = stats.bonus_attack_damage;
    let mut live_ap = stats.ability_power;
    let mut live_bonus_as = stats.bonus_attack_speed;
    let mut live_crit_pct = stats.critical_strike_chance;
    let mut live_armor_pen_pct = stats.armor_penetration_percent;
    let mut live_mpen_pct = stats.magic_penetration_percent;
    let mut as_win_start = 0.0;
    let mut as_win_end = 0.0;
    let mut as_win_bonus_pct = 0.0;
    let mut kit_ramp = DecayingRampSpec::default();
    let mut crit_chance_mult = 1.0;
    let mut crit_dmg_factor = 1.0;
    let mut excess_crit_ad_per_pct = 0.0;

    if cfg.auto_attacks_only == 0 {
        for sl in slots {
            if sl.stat_buff_ad != 0.0 {
                live_bonus_ad += sl.stat_buff_ad;
                live_ad = stats.base_attack_damage + live_bonus_ad;
            }
            live_ap += sl.stat_buff_ap;
            live_crit_pct += sl.stat_buff_crit_pct;
            live_armor_pen_pct += sl.stat_buff_armor_pen_pct;
            live_mpen_pct += sl.stat_buff_mpen_pct;
            if sl.stat_buff_as_pct > 0.0 {
                if sl.cast_requires_stacks > 0 {
                    // Deferred until cast_requires_stacks swings have landed (Ashe Q = 4 Focus stacks)
                } else if sl.stat_buff_duration > 0.0 {
                    as_win_bonus_pct = sl.stat_buff_as_pct;
                    as_win_start = sl.stat_buff_start_offset.max(0.0);
                    as_win_end = as_win_start + sl.stat_buff_duration;
                } else {
                    live_bonus_as += sl.stat_buff_as_pct;
                }
            }
            if sl.swing_ramp.active != 0 && kit_ramp.active == 0 {
                kit_ramp = sl.swing_ramp;
            }
            if sl.crit_chance_mult > 0.0 && crit_chance_mult == 1.0 {
                crit_chance_mult = sl.crit_chance_mult;
                crit_dmg_factor = if sl.crit_dmg_factor > 0.0 { sl.crit_dmg_factor } else { 1.0 };
                excess_crit_ad_per_pct = sl.excess_crit_ad_per_pct;
            }
        }
    }
    if crit_chance_mult > 1.0 && excess_crit_ad_per_pct > 0.0 {
        let excess = (live_crit_pct * crit_chance_mult - 100.0).max(0.0);
        if excess > 0.0 {
            live_bonus_ad += excess * excess_crit_ad_per_pct;
            live_ad = stats.base_attack_damage + live_bonus_ad;
        }
    }
    let crit_chance = ((live_crit_pct / 100.0) * crit_chance_mult).clamp(0.0, 1.0);
    let eff_crit_mult = if cfg.champ_crit_dmg_mult > 0.0 {
        cfg.champ_crit_dmg_mult
    } else {
        (2.0 + items.crit_damage_bonus) * crit_dmg_factor
    };

    let mut eff_armor_pen_pct = live_armor_pen_pct / 100.0;
    let mut eff_mpen_pct = live_mpen_pct / 100.0;
    let eff_armor_pen_bonus_pct = stats.armor_penetration_bonus_percent / 100.0;
    // Terminus: stats.py pre-loads max_pen (30%) into armor/magic_pen_percent; strip it so we fold terminus_avg_pen cleanly
    if items.terminus_dark_max_stacks > 0 && items.terminus_dark_pen_per_stack > 0.0 {
        let term_max = (items.terminus_dark_max_stacks as f64) * items.terminus_dark_pen_per_stack;
        if term_max < 1.0 - EPS {
            eff_armor_pen_pct = (1.0 - (1.0 - eff_armor_pen_pct) / (1.0 - term_max)).max(0.0);
            eff_mpen_pct = (1.0 - (1.0 - eff_mpen_pct) / (1.0 - term_max)).max(0.0);
        }
    }
    // Yun Tal Wildarrows: stats.py pre-loads Flurry (+30% AS) into bonus_attack_speed; strip it before swing scheduling (combat_state.py:161)
    if items.rearmed_window.active != 0 && items.rearmed_window.bonus_percent > 0.0 {
        live_bonus_as = (live_bonus_as - items.rearmed_window.bonus_percent).max(0.0);
    }

    // 2. Schedule auto-attack swings (reusing `autos.rs`)
    let mut swing_times: Vec<f64> = Vec::new();
    let mut hail_active_indices: Vec<usize> = Vec::new();
    let mut lethal_bolt_indices: Vec<usize> = Vec::new();
    let mut fiendhunter_empowered_autos: usize = 0;
    let allow_autos = cfg.auto_attack_uptime > 0.0 && duration > 0.0;
    if allow_autos {
        let base_as = if cfg.base_attack_speed > 0.0 {
            cfg.base_attack_speed
        } else if stats.attack_speed > 0.0 {
            stats.attack_speed / (1.0 + stats.bonus_attack_speed / 100.0)
        } else {
            0.625
        };
        // Fixed attack speed (Jhin Whisper): stats.attack_speed == base_as despite bonus_attack_speed > 0
        if stats.attack_speed > 0.0 && (stats.attack_speed - base_as).abs() <= 1e-6 && stats.bonus_attack_speed > 0.0 {
            live_bonus_as = 0.0;
        }
        let as_ratio = if stats.attack_speed_ratio > 0.0 {
            stats.attack_speed_ratio
        } else {
            base_as
        };
        let has_ult_slot = slots.iter().any(|sl| sl.is_ultimate != 0 && sl.is_passive == 0);
        if items.fiendhunter_count > 0 && has_ult_slot {
            // Exact match for combat_state.py:167-182 (Fiendhunter Bolts opener_spans)
            let base_rate = crate::math::attack_speed(base_as, as_ratio, live_bonus_as, crate::autos::ATTACK_SPEED_CAP);
            let buffed_rate = (base_rate + as_ratio * (items.fiendhunter_as_pct / 100.0)).min(crate::autos::ATTACK_SPEED_CAP);
            let phase = cfg.windup.phase(buffed_rate);
            let buff_dur = items.fiendhunter_dur.min(duration);
            let eff_buff_rate = buffed_rate * cfg.auto_attack_uptime;
            let eff_base_rate = base_rate * cfg.auto_attack_uptime;
            let max_in_buff = if eff_buff_rate > 0.0 && buff_dur > 0.0 {
                let raw = buff_dur * eff_buff_rate - phase;
                if raw >= -1e-9 { (raw + 1e-9).floor() as usize + 1 } else { 0 }
            } else {
                0
            };
            fiendhunter_empowered_autos = (items.fiendhunter_count as usize).min(max_in_buff);
            // Opener span: empowered_autos swings at eff_buff_rate, then remainder at eff_base_rate
            let mut cursor = 0.0;
            let mut prog = 0.0;
            if fiendhunter_empowered_autos > 0 && eff_buff_rate > 0.0 {
                let span_end = ((fiendhunter_empowered_autos as f64) / eff_buff_rate).min(duration);
                for k in 0..fiendhunter_empowered_autos {
                    let target = phase + (k as f64);
                    let t = (target - prog) / eff_buff_rate;
                    if t <= duration + 1e-9 {
                        swing_times.push(t);
                    }
                }
                prog = span_end * eff_buff_rate;
                cursor = span_end;
            }
            if eff_base_rate > 0.0 && cursor < duration - 1e-9 {
                let mut k = swing_times.len();
                loop {
                    let target = phase + (k as f64);
                    let dt = (target - prog) / eff_base_rate;
                    let t = cursor + dt;
                    if t > duration + 1e-9 {
                        break;
                    }
                    swing_times.push(t);
                    k += 1;
                }
            }
        } else {
            let ks_cadence = match runes.keystone_kind {
                10 => 1, // HailOfBlades
                11 => 2, // LethalTempo
                _ => 0,
            };
            let item_ramp_eff = if one_rot { DecayingRampSpec::default() } else { items.item_ramp };
            let scfg = SwingScheduleCfg {
                base_attack_speed: base_as,
                attack_speed_ratio: as_ratio,
                duration,
                uptime: cfg.auto_attack_uptime,
                crit_chance,
                windup: cfg.windup,
                as_win_start,
                as_win_end,
                as_win_bonus_pct,
                item_ramp: item_ramp_eff,
                kit_ramp,
                rearmed_window: items.rearmed_window,
                keystone_kind: ks_cadence,
                keystone_bonus_as_pct: runes.ks_bonus_as_pct,
                keystone_initial_stacks: runes.ks_initial_stacks,
                keystone_max_stacks: runes.ks_max_stacks,
                keystone_stack_duration: runes.ks_stack_duration,
                keystone_expiry_step: runes.ks_expiry_step,
                keystone_cooldown: runes.ks_cooldown,
                spellblade_as_pct: 0.0,
            };
            let n_extra = (cfg.num_extra_as_windows as usize).min(cfg.extra_as_windows.len());
            let mut all_windows: Vec<AsWindowSpec> = Vec::with_capacity(n_extra + 1);
            if live_bonus_as > 0.0 {
                all_windows.push(AsWindowSpec {
                    start: 0.0,
                    end: duration + 1.0,
                    bonus_percent: live_bonus_as,
                    stack_group_id: 9998,
                });
            }
            all_windows.extend_from_slice(&cfg.extra_as_windows[..n_extra]);
            let sched = schedule_swings(&scfg, &all_windows, &[], &[]);
            swing_times = sched.times;
            hail_active_indices = sched.hail_active_indices;
            lethal_bolt_indices = sched.lethal_bolt_indices;
        }
    }

    // Baseline Black Cleaver (Cesaro average with leading_stacks=4) & Terminus average_pen
    let bc_base_red = if items.black_cleaver_max_stacks > 0 && items.black_cleaver_pct_per_stack > 0.0 {
        let cap = items.black_cleaver_max_stacks as f64;
        let hits = (swing_times.len() as f64) + 4.0;
        let avg_stacks = if hits >= cap { cap * 0.8 } else { hits / 2.0 };
        items.black_cleaver_pct_per_stack * avg_stacks
    } else {
        0.0
    };
    let terminus_avg_pen = if items.terminus_dark_max_stacks > 0 && items.terminus_dark_pen_per_stack > 0.0 && !swing_times.is_empty() {
        let mut total_pen = 0.0;
        let mut dark = 0i32;
        for auto_num in 1..=swing_times.len() {
            if auto_num % 2 == 0 {
                dark = (dark + 1).min(items.terminus_dark_max_stacks);
            }
            total_pen += (dark as f64) * items.terminus_dark_pen_per_stack;
        }
        total_pen / (swing_times.len() as f64)
    } else {
        0.0
    };
    let eff_armor_pen_with_term = 1.0 - (1.0 - eff_armor_pen_pct) * (1.0 - terminus_avg_pen);
    let eff_mpen_with_term = 1.0 - (1.0 - eff_mpen_pct) * (1.0 - terminus_avg_pen);

    let base_eff_armor = effective_resistance(ResistanceInput {
        opening_res: cfg.target_armor,
        bonus_res: Some(cfg.target_bonus_armor),
        flat_reduction: 0.0,
        pct_reduction: bc_base_red,
        pct_pen: eff_armor_pen_with_term,
        pct_bonus_pen: eff_armor_pen_bonus_pct,
        flat_pen: stats.flat_armor_penetration,
    });
    let base_eff_mr = effective_resistance(ResistanceInput {
        opening_res: cfg.target_mr,
        bonus_res: None,
        flat_reduction: 0.0,
        pct_reduction: 0.0,
        pct_pen: eff_mpen_with_term,
        pct_bonus_pen: 0.0,
        flat_pen: stats.magic_penetration_flat,
    });

    let mitigate_base = |raw: f64, cls: DamageClass| -> f64 {
        match cls {
            DamageClass::Physical => apply_resistance(raw, base_eff_armor),
            DamageClass::Magic => apply_resistance(raw, base_eff_mr),
            DamageClass::True => raw.max(0.0),
        }
    };

    // 3. Schedule ability casts (exact match for `_schedule_shared_casts`) & walk resources
    let mut events: Vec<InternalEvent> = Vec::with_capacity(128);
    let mut cast_times: Vec<(usize, f64)> = Vec::new(); // (slot_index, cast_time)
    let mut shred_windows: Vec<ShredWindow> = Vec::new();
    let mut resource_spent = 0.0;
    let mut cur_mana = stats.max_mana.max(0.0);
    let mana_regen = stats.resource_regen_per_second.max(0.0);
    let mut last_mana_t = 0.0;
    let basic_ah = stats.ability_haste + stats.basic_ability_haste;
    let ult_ah = stats.ability_haste + stats.ultimate_haste;

    let mut forced_basic_attacks = 0usize;
    let mut forced_swing_casts = 0usize;
    let replaced_basic_swings = 0usize;
    let mut stack_buff_windows_all: Vec<(f64, f64, f64)> = Vec::new(); // (start, end, bonus_ad)
    if cfg.auto_attacks_only == 0 {
        let mut scheduled: Vec<(f64, usize, usize)> = Vec::new(); // (time, order_idx, slot_idx)
        let autos_per_sec = if duration > 0.0 && !swing_times.is_empty() {
            swing_times.len() as f64 / duration
        } else {
            0.0
        };
        let mut eff_cds: Vec<f64> = vec![0.0; slots.len()];
        for (i, sl) in slots.iter().enumerate() {
            if sl.is_passive != 0 {
                continue;
            }
            let mut ah = if sl.is_ultimate != 0 { ult_ah } else { basic_ah };
            if sl.is_ultimate == 0 && items.immobilize_haste > 0.0 {
                let ps = sl.parts_offset as usize;
                let pe = (ps + sl.parts_len as usize).min(parts.len());
                if parts[ps..pe].iter().any(|p| p.cc_kind != 0) {
                    ah += items.immobilize_haste;
                }
            }
            let mut cd = if sl.cooldown > 0.0 { effective_cooldown(sl.cooldown, ah) } else { 0.0 };
            if sl.is_ultimate == 0 && cd > 0.0 && autos_per_sec > 0.0 {
                let flat_ref = sl.swing_cd_refund_flat;
                let pct_ref = (items.navori_refund_pct + sl.swing_cd_refund_pct).clamp(0.0, 0.9);
                if flat_ref > 0.0 || pct_ref > 0.0 {
                    // Exact match for cast_schedule.py:_attack_paid_cooldown
                    let retain = 1.0 - pct_ref;
                    let auto_interval = 1.0 / autos_per_sec;
                    let mut remaining = cd;
                    let mut elapsed = 0.0;
                    let mut guard = 0;
                    while remaining > EPS && guard < 1000 {
                        guard += 1;
                        if auto_interval > remaining {
                            elapsed += remaining;
                            break;
                        }
                        elapsed += auto_interval;
                        remaining -= auto_interval;
                        if pct_ref > 0.0 {
                            remaining *= retain;
                        }
                        if flat_ref > 0.0 {
                            remaining -= flat_ref;
                        }
                    }
                    cd = elapsed.max(0.0);
                }
            }
            eff_cds[i] = cd;
        }

        if cfg.use_authored_casts != 0 {
            let n_auth = (cfg.num_authored_casts as usize).min(cfg.authored_slot_ord.len());
            for k in 0..n_auth {
                let s_idx = cfg.authored_slot_ord[k] as usize;
                if s_idx < slots.len() {
                    scheduled.push((cfg.authored_time[k], s_idx, s_idx));
                }
            }
        } else if one_rot {
            for (i, sl) in slots.iter().enumerate() {
                if sl.is_passive != 0 {
                    continue;
                }
                scheduled.push((0.0, i, i));
            }
        } else {
            // Exact `_schedule_shared_casts` loop
            let active_indices: Vec<usize> = slots
                .iter()
                .enumerate()
                .filter(|(_, sl)| sl.is_passive == 0 && sl.is_recast == 0)
                .map(|(i, _)| i)
                .collect();
            let mut pending: Vec<bool> = vec![false; slots.len()];
            let mut next_ready: Vec<f64> = vec![0.0; slots.len()];
            let mut stock: Vec<f64> = slots.iter().map(|sl| sl.max_charges.max(1) as f64).collect();
            let mut stock_t: Vec<f64> = vec![0.0; slots.len()];
            let mut slot_casts: Vec<usize> = vec![0; slots.len()];
            let mut recast_ready: Vec<f64> = vec![0.0; slots.len()];
            for &i in &active_indices {
                pending[i] = true;
            }
            let mut now = 0.0;
            let mut guard = 0usize;
            while now <= duration + EPS && guard < 2000 {
                guard += 1;
                let ready = active_indices.iter().copied().find(|&i| pending[i] && next_ready[i] <= now + EPS);
                let idx = match ready {
                    Some(i) => i,
                    None => {
                        let min_next = active_indices
                            .iter()
                            .copied()
                            .filter(|&i| pending[i])
                            .map(|i| next_ready[i])
                            .fold(f64::INFINITY, f64::min);
                        if !min_next.is_finite() || min_next > duration + EPS {
                            break;
                        }
                        now = min_next;
                        continue;
                    }
                };
                let sl = &slots[idx];
                scheduled.push((now, idx, idx));
                slot_casts[idx] += 1;
                // Also fire any recast slot riding this parent (respecting charge_between_casts e.g. Syndra Q2 = 7.0s)
                for (ri, rsl) in slots.iter().enumerate() {
                    if rsl.is_recast != 0 && rsl.parent_slot_id == sl.slot_id as i32 {
                        if sl.max_charges <= 1 && sl.charge_gap > 0.0 {
                            if now + EPS >= recast_ready[ri] {
                                scheduled.push((now, ri, ri));
                                recast_ready[ri] = now + sl.charge_gap;
                            }
                        } else {
                            scheduled.push((now, ri, ri));
                        }
                    }
                }
                let cd = if sl.stack_cd_table[0] > 0.0 {
                    let base_cd_s = sl.stack_cd_table[slot_casts[idx].min(3)];
                    effective_cooldown(base_cd_s, if sl.is_ultimate != 0 { ult_ah } else { basic_ah })
                } else {
                    eff_cds[idx]
                };
                if cd <= EPS || sl.is_ultimate != 0 {
                    pending[idx] = false;
                } else {
                    let burst_delay = if sl.empowers_burst_as > 0.0 {
                        (sl.empowers_auto_count.max(1) as f64) / sl.empowers_burst_as
                    } else {
                        0.0
                    };
                    let cd_start = now + sl.cast_time.max(0.0) + sl.empowers_auto_delay.max(0.0) + burst_delay;
                    if sl.max_charges > 1 {
                        let pool = sl.max_charges as f64;
                        let recharge = cd;
                        let gap = sl.charge_gap.max(0.0);
                        let accrued = (stock[idx] + (cd_start - stock_t[idx]).max(0.0) / recharge).min(pool) - 1.0;
                        stock[idx] = accrued.max(0.0);
                        stock_t[idx] = cd_start;
                        next_ready[idx] = if stock[idx] >= 1.0 - EPS {
                            (now + gap).max(cd_start)
                        } else {
                            (cd_start + (1.0 - stock[idx]) * recharge).max(now + gap)
                        };
                    } else {
                        next_ready[idx] = cd_start + cd;
                    }
                }
                now += sl.cast_time.max(0.0);
            }
        }
        scheduled.sort_by(|a, b| a.0.total_cmp(&b.0).then_with(|| a.1.cmp(&b.1)));

        // If champion has a kit swing_ramp (Ezreal P, Irelia P, Volibear P) in timed mode,
        // re-schedule swings with the actual ability cast times!
        let mut as_win_shifted = false;
        if as_win_bonus_pct > 0.0 && as_win_end > as_win_start && !one_rot {
            if let Some(&(ct, _, _)) = scheduled.iter().find(|&&(_, _, si)| slots[si].stat_buff_duration > 0.0 && slots[si].stat_buff_as_pct > 0.0) {
                if ct > as_win_start + EPS {
                    let dur_w = as_win_end - as_win_start;
                    as_win_start = ct;
                    as_win_end = ct + dur_w;
                    as_win_shifted = true;
                }
            }
        }
        // Deferred stack-gated AS steroid (Ashe Q Ranger's Focus: activates after 4th swing!)
        if as_win_bonus_pct <= 0.0 && !one_rot && !swing_times.is_empty() {
            if let Some(qsl) = slots.iter().find(|sl| sl.cast_requires_stacks > 0 && sl.stat_buff_as_pct > 0.0 && sl.stat_buff_duration > 0.0) {
                let req_idx = (qsl.cast_requires_stacks as usize).saturating_sub(1);
                if let Some(&t_act) = swing_times.get(req_idx) {
                    as_win_bonus_pct = qsl.stat_buff_as_pct;
                    as_win_start = t_act;
                    as_win_end = t_act + qsl.stat_buff_duration;
                    as_win_shifted = true;
                }
            }
        }
        // Exact burst attack-speed empowered auto scheduling (burst_autos.py:9-74: Jayce W + R)
        let mut burst_impacts_by_slot: Vec<(usize, Vec<f64>)> = Vec::new();
        let mut burst_all_times: Vec<f64> = Vec::new();
        let mut ride_times_by_slot: Vec<(usize, Vec<f64>)> = Vec::new();
        if !one_rot && allow_autos && items.fiendhunter_count == 0 {
            let mut spans: Vec<(f64, f64)> = Vec::new();
            for (bsi, bsl) in slots.iter().enumerate() {
                if bsl.is_passive != 0 || bsl.empowers_burst_as <= 0.0 {
                    continue;
                }
                let burst_as = bsl.empowers_burst_as;
                let phase_b = cfg.windup.phase(burst_as);
                let hits = bsl.empowers_auto_count.max(1) as usize;
                let mut imps: Vec<f64> = Vec::new();
                for &(ct, _, si) in &scheduled {
                    if si != bsi {
                        continue;
                    }
                    let mut landed_n = 0usize;
                    for k in 0..hits {
                        let t_k = ct + (phase_b + (k as f64)) / burst_as;
                        if t_k < duration - EPS {
                            imps.push(t_k);
                            burst_all_times.push(t_k);
                            landed_n += 1;
                        }
                    }
                    if landed_n > 0 {
                        spans.push((ct, duration.min(ct + (landed_n as f64) / burst_as)));
                    }
                }
                if !imps.is_empty() {
                    burst_impacts_by_slot.push((bsi, imps));
                }
            }
            if !spans.is_empty() {
                spans.sort_by(|a, b| a.0.total_cmp(&b.0));
                let mut merged: Vec<(f64, f64)> = Vec::new();
                for (s, e) in spans {
                    if let Some(last) = merged.last_mut() {
                        if s <= last.1 + EPS {
                            last.1 = last.1.max(e);
                            continue;
                        }
                    }
                    merged.push((s, e));
                }
                let burst_sec: f64 = merged.iter().map(|&(s, e)| (e - s).max(0.0)).sum();
                let leftover = (duration - burst_sec).max(0.0);
                let base_as = if cfg.base_attack_speed > 0.0 { cfg.base_attack_speed } else { 0.625 };
                let as_ratio = if stats.attack_speed_ratio > 0.0 { stats.attack_speed_ratio } else { base_as };
                let normal_as = crate::math::attack_speed(base_as, as_ratio, live_bonus_as, crate::autos::ATTACK_SPEED_CAP);
                let phase_n = cfg.windup.phase(normal_as);
                let eff_rate = normal_as * cfg.auto_attack_uptime;
                let n_normal = if eff_rate > 0.0 && leftover > EPS {
                    let raw = leftover * eff_rate - phase_n;
                    if raw >= -EPS { (raw + EPS).floor() as usize + 1 } else { 0 }
                } else {
                    0
                };
                let mut new_swings: Vec<f64> = burst_all_times.clone();
                // Place normal swings outside merged burst spans (matching _auto_attack_timestamps)
                let mut cursor = 0.0;
                let mut span_idx = 0usize;
                for k in 0..n_normal {
                    let need = if k == 0 { phase_n / eff_rate } else { 1.0 / eff_rate };
                    let mut rem = need;
                    while rem > EPS {
                        while span_idx < merged.len() && merged[span_idx].1 <= cursor + EPS {
                            span_idx += 1;
                        }
                        if span_idx < merged.len() && merged[span_idx].0 <= cursor + EPS {
                            cursor = merged[span_idx].1;
                            continue;
                        }
                        let next_block = if span_idx < merged.len() { merged[span_idx].0 } else { duration + 10.0 };
                        let avail = next_block - cursor;
                        if rem <= avail + EPS {
                            cursor += rem;
                            rem = 0.0;
                        } else {
                            rem -= avail;
                            cursor = merged[span_idx].1;
                        }
                    }
                    if cursor < duration + EPS {
                        new_swings.push(cursor);
                    }
                }
                new_swings.sort_by(|a, b| a.total_cmp(b));
                swing_times = new_swings;
            }
        }
        if (kit_ramp.active != 0 || as_win_shifted) && burst_impacts_by_slot.is_empty() && allow_autos && !one_rot && items.fiendhunter_count == 0 {
            let mut ab_stack_times: Vec<f64> = Vec::new();
            if kit_ramp.active != 0 && (kit_ramp.stacks_from_swings & 2) != 0 {
                for &(ct, _, si) in &scheduled {
                    let sl = &slots[si];
                    let p_start = sl.parts_offset as usize;
                    let p_end = (p_start + sl.parts_len as usize).min(parts.len());
                    if parts[p_start..p_end].iter().any(|p| p.basic_damage != 2 && (p.amount > 0.0 || p.hp_scaled_kind != 0)) {
                        ab_stack_times.push(ct);
                    }
                }
            }
            if !ab_stack_times.is_empty() || as_win_shifted {
                let base_as = if cfg.base_attack_speed > 0.0 { cfg.base_attack_speed } else { 0.625 };
                let as_ratio = if stats.attack_speed_ratio > 0.0 { stats.attack_speed_ratio } else { base_as };
                let ks_cadence = match runes.keystone_kind { 10 => 1, 11 => 2, _ => 0 };
                let scfg = SwingScheduleCfg {
                    base_attack_speed: base_as,
                    attack_speed_ratio: as_ratio,
                    duration,
                    uptime: cfg.auto_attack_uptime,
                    crit_chance,
                    windup: cfg.windup,
                    as_win_start,
                    as_win_end,
                    as_win_bonus_pct,
                    item_ramp: items.item_ramp,
                    kit_ramp,
                    rearmed_window: items.rearmed_window,
                    keystone_kind: ks_cadence,
                    keystone_bonus_as_pct: runes.ks_bonus_as_pct,
                    keystone_initial_stacks: runes.ks_initial_stacks,
                    keystone_max_stacks: runes.ks_max_stacks,
                    keystone_stack_duration: runes.ks_stack_duration,
                    keystone_expiry_step: runes.ks_expiry_step,
                    keystone_cooldown: runes.ks_cooldown,
                    spellblade_as_pct: 0.0,
                };
                let n_extra = (cfg.num_extra_as_windows as usize).min(cfg.extra_as_windows.len());
                let mut all_windows: Vec<AsWindowSpec> = Vec::with_capacity(n_extra + 1);
                if live_bonus_as > 0.0 {
                    all_windows.push(AsWindowSpec { start: 0.0, end: duration + 1.0, bonus_percent: live_bonus_as, stack_group_id: 9998 });
                }
                all_windows.extend_from_slice(&cfg.extra_as_windows[..n_extra]);
                let sched = schedule_swings(&scfg, &all_windows, &ab_stack_times, &[]);
                swing_times = sched.times;
                hail_active_indices = sched.hail_active_indices;
                lethal_bolt_indices = sched.lethal_bolt_indices;
            }
        }

        // Resolve rides_scheduled_auto claims (burst_autos.py:48-74: Jayce R claims first non-burst swing >= cast_time)
        if !one_rot && !swing_times.is_empty() {
            let avail_swings: Vec<f64> = swing_times
                .iter()
                .copied()
                .filter(|t| !burst_all_times.iter().any(|bt| (bt - t).abs() <= 1e-6))
                .collect();
            let mut taken = 0usize;
            for (rsi, rsl) in slots.iter().enumerate() {
                if rsl.is_passive != 0 || rsl.empowers_rides_auto == 0 {
                    continue;
                }
                let hits = rsl.empowers_auto_count.max(1) as usize;
                let mut claimed: Vec<f64> = Vec::new();
                for &(ct, _, si) in &scheduled {
                    if si != rsi {
                        continue;
                    }
                    for _ in 0..hits {
                        while taken < avail_swings.len() && avail_swings[taken] < ct - EPS {
                            taken += 1;
                        }
                        if taken >= avail_swings.len() {
                            break;
                        }
                        claimed.push(avail_swings[taken]);
                        taken += 1;
                    }
                }
                if !claimed.is_empty() {
                    ride_times_by_slot.push((rsi, claimed));
                }
            }
        }

        // Cap empowered-auto slot casts by num_auto_attacks // empower_hits (cast_plan.py:40-41: Shen Q, Cho'Gath E, etc.)
        if !one_rot && !swing_times.is_empty() {
            let mut emp_cast_counts: Vec<usize> = vec![0; slots.len()];
            scheduled.retain(|&(_, _, si)| {
                let sl = &slots[si];
                if sl.empowers_next_auto != 0 {
                    let cap = swing_times.len() / (sl.empowers_auto_count.max(1) as usize);
                    if emp_cast_counts[si] >= cap {
                        return false;
                    }
                    emp_cast_counts[si] += 1;
                }
                true
            });
        }

        // Walk scheduled casts with mana admission (including Essence Reaver Spellblade mana restore)
        let mut admitted_casts: Vec<(f64, usize, usize)> = Vec::with_capacity(scheduled.len());
        let mut sb_mana_next_t = 0.0;
        let sb_mana_eff_cd = (items.spellblade_cd.max(1.5) + items.spellblade_weave_delay.max(0.0)).max(EPS);
        let mut sb_mana_procs = 0usize;
        for (t, ord_idx, s_idx) in scheduled {
            let sl = &slots[s_idx];
            if cfg.enforce_resource_limits != 0 && sl.resource_kind == 1 && sl.resource_cost > 0.0 && stats.max_mana > 0.0 {
                let dt = (t - last_mana_t).max(0.0);
                cur_mana = (cur_mana + dt * mana_regen).min(stats.max_mana);
                last_mana_t = t;
                let mult = if items.actualizer_mana_mult > 1.0 && t < items.actualizer_dur {
                    items.actualizer_mana_mult
                } else {
                    1.0
                };
                let cost = sl.resource_cost * mult;
                if cur_mana + EPS < cost {
                    continue;
                }
                cur_mana -= cost;
                resource_spent += cost;
                if items.spellblade_mana_restore > 0.0 && !swing_times.is_empty() && t + EPS >= sb_mana_next_t && sb_mana_procs < swing_times.len() {
                    cur_mana = (cur_mana + items.spellblade_mana_restore).min(stats.max_mana);
                    sb_mana_procs += 1;
                    sb_mana_next_t = t + sb_mana_eff_cd;
                }
            }
            admitted_casts.push((t, ord_idx, s_idx));
            cast_times.push((s_idx, t));
        }

        // Champion stat_ramp (e.g. Zaahen Determination: mean_stack_level over swings + casts)
        if cfg.stat_ramp_per_stack_ad > 0.0 && cfg.stat_ramp_max_stacks > 0 && cfg.stat_ramp_duration > 0.0 && !one_rot {
            let mut sr_evs: Vec<f64> = Vec::new();
            if (cfg.stat_ramp_flags & 1) != 0 {
                sr_evs.extend(swing_times.iter().copied().filter(|&t| t >= 0.0 && t < duration));
            }
            if (cfg.stat_ramp_flags & 2) != 0 {
                sr_evs.extend(admitted_casts.iter().map(|x| x.0).filter(|&t| t >= 0.0 && t < duration));
            }
            sr_evs.sort_by(|a, b| a.total_cmp(b));
            if !sr_evs.is_empty() {
                let max_s = cfg.stat_ramp_max_stacks as usize;
                let s_dur = cfg.stat_ramp_duration;
                let mut sum_held = 0usize;
                for idx in 0..sr_evs.len() {
                    let instant = sr_evs[idx];
                    let mut live: Vec<f64> = Vec::new();
                    for &t_ev in &sr_evs[..idx] {
                        if t_ev > instant {
                            break;
                        }
                        live.retain(|&exp| exp > t_ev);
                        if live.len() >= max_s {
                            live.remove(0);
                        }
                        live.push(t_ev + s_dur);
                    }
                    sum_held += live.iter().filter(|&&exp| exp > instant).count();
                }
                let mean_lvl = (sum_held as f64) / (sr_evs.len() as f64);
                let held = mean_lvl.clamp(0.0, max_s as f64);
                let mult = if held >= (max_s as f64) && cfg.stat_ramp_filled_mult > 0.0 {
                    cfg.stat_ramp_filled_mult
                } else {
                    1.0
                };
                let grant_ad = cfg.stat_ramp_per_stack_ad * held * mult;
                if grant_ad > 0.0 {
                    live_bonus_ad += grant_ad;
                    live_ad = stats.base_attack_damage + live_bonus_ad;
                }
            }
        }

        // Build stacking_dot & stack_triggered_buff timeline (exact match for stack_timeline.py & dot_ticks.py)
        let dot_slot = slots.iter().find(|sl| sl.stacking_dot_per_stack > 0.0 && sl.stacking_dot_duration > 0.0);
        let mut cast_dot_stacks: Vec<i32> = vec![0; admitted_casts.len()];
        let mut cast_buff_ad: Vec<f64> = vec![0.0; admitted_casts.len()];
        if let Some(dsl) = dot_slot {
            let dur = dsl.stacking_dot_duration;
            let max_st = dsl.stacking_dot_max_stacks.max(1);
            let trig_st = dsl.stack_buff_trigger_stacks;
            let buff_dur = dsl.stack_buff_duration;
            let buff_ad = dsl.stack_buff_bonus_ad;
            let start_st = dsl.stacking_dot_starting_stacks.clamp(0, max_st);
            let mut apps: Vec<(f64, Option<usize>)> = Vec::new();
            for (ci, &(ct, _, si)) in admitted_casts.iter().enumerate() {
                let sl = &slots[si];
                if sl.applies_dot_stack == 0 {
                    continue;
                }
                apps.push((ct, Some(ci)));
            }
            if dsl.stacking_dot_applied_by_autos != 0 && !swing_times.is_empty() {
                for &st in &swing_times {
                    apps.push((st, None));
                }
            }
            apps.sort_by(|a, b| a.0.total_cmp(&b.0));
            let mut stacks = start_st;
            let mut prev_t = 0.0;
            let mut buff_until = 0.0;
            let mut buff_windows: Vec<(f64, f64)> = Vec::new();
            if trig_st > 0 && start_st > 0 && start_st >= trig_st {
                buff_until = buff_dur;
                buff_windows.push((0.0, buff_until));
            }
            let mut app_records: Vec<(f64, i32)> = Vec::new();
            for (at, cast_i_opt) in apps {
                if stacks > 0 && at - prev_t >= dur {
                    stacks = 0;
                }
                let active_ad = if trig_st > 0 && at < buff_until { buff_ad } else { 0.0 };
                stacks = (stacks + 1).min(max_st);
                if let Some(ci) = cast_i_opt {
                    cast_dot_stacks[ci] = stacks;
                    cast_buff_ad[ci] = active_ad;
                }
                app_records.push((at, stacks));
                if trig_st > 0 && stacks >= trig_st {
                    buff_until = at + buff_dur;
                    if let Some(last) = buff_windows.last_mut() {
                        if at <= last.1 {
                            last.1 = buff_until;
                        } else {
                            buff_windows.push((at, buff_until));
                        }
                    } else {
                        buff_windows.push((at, buff_until));
                    }
                }
                prev_t = at;
            }
            // Export stack_triggered_buff windows for auto attacks (Darius Noxian Might +85 AD!)
            for &(ws, we) in &buff_windows {
                stack_buff_windows_all.push((ws, we, buff_ad));
            }
            // Integrate stacking_dot raw damage (dot_ticks.py:164-205)
            let single_dps = dsl.stacking_dot_per_stack / dur;
            let buffed_bonus_dps = dsl.stacking_dot_bonus_ad_ratio * buff_ad / dur;
            let extra_eff = dsl.stacking_dot_extra_eff;
            let integrate = |start: f64, end: f64, st_cnt: i32| -> f64 {
                if end <= start || st_cnt <= 0 {
                    return 0.0;
                }
                let mult = 1.0 + extra_eff * ((st_cnt - 1) as f64);
                let mut total_raw = 0.0;
                let mut cursor = start;
                for &(ws, we) in &buff_windows {
                    if we <= cursor {
                        continue;
                    }
                    if ws >= end {
                        break;
                    }
                    if ws > cursor {
                        total_raw += (ws - cursor) * single_dps * mult;
                        cursor = ws;
                    }
                    let hi = end.min(we);
                    if hi > cursor {
                        total_raw += (hi - cursor) * (single_dps + buffed_bonus_dps) * mult;
                        cursor = hi;
                    }
                }
                if cursor < end {
                    total_raw += (end - cursor) * single_dps * mult;
                }
                total_raw
            };
            let mut dot_raw_total = 0.0;
            let clip_limit = if clip_end { duration } else { f64::INFINITY };
            let mut dot_end_t = 0.0_f64;
            if app_records.is_empty() && start_st > 0 {
                dot_end_t = dur.min(clip_limit);
                dot_raw_total += integrate(0.0, dot_end_t, start_st);
            } else {
                if start_st > 0 && !app_records.is_empty() && app_records[0].0 > EPS {
                    let lead_end = app_records[0].0.min(dur).min(clip_limit);
                    dot_raw_total += integrate(0.0, lead_end, start_st);
                }
                for idx in 0..app_records.len() {
                    let (t0, st_cnt) = app_records[idx];
                    let next_t = if idx + 1 < app_records.len() { app_records[idx + 1].0 } else { t0 + dur };
                    let seg_end = next_t.min(t0 + dur).min(clip_limit);
                    dot_end_t = dot_end_t.max(seg_end);
                    dot_raw_total += integrate(t0, seg_end, st_cnt);
                }
            }
            if dot_raw_total > 0.0 {
                let cls = dmg_class(dsl.stacking_dot_dmg_type);
                let dot_t = if start_st > 0 { 0.0 } else { app_records.first().map(|x| x.0).unwrap_or(0.0) };
                let iv = dsl.stacking_dot_interval.max(0.25);
                let n_ticks = (((dot_end_t - dot_t).max(iv) / iv).round() as usize).max(1);
                let per_raw = dot_raw_total / (n_ticks as f64);
                let per_mit = mitigate_base(per_raw, cls);
                for ti in 0..n_ticks {
                    let tt = (dot_t + ((ti + 1) as f64) * iv).min(clip_limit);
                    events.push(InternalEvent {
                        time: tt,
                        raw: per_raw,
                        mitigated: per_mit,
                        dmg_type: cls,
                        source_kind: 0,
                        source_id: 1050 + dsl.slot_id,
                        is_ability: false,
                        is_basic: false,
                        is_dot: true,
                        is_ult: false,
                        base_eff_armor,
                        base_eff_mr,
                        ..Default::default()
                    });
                }
            }
        }

        // Emit damage parts for each admitted cast
        let mut ab_hit_times_all: Vec<f64> = Vec::new();
        for (cast_seq_i, &(t, ord_idx, s_idx)) in admitted_casts.iter().enumerate() {
            let sl = &slots[s_idx];
            let c_dot_stacks = cast_dot_stacks[cast_seq_i];
            let c_buff_ad = cast_buff_ad[cast_seq_i];

            // Compute stack_level for stack_scaled parts (Mel R, Tristana E, Varus Blight)
            let stack_level: i32 = if sl.armed_active != 0 {
                let stacks_from_sw = (sl.armed_flags & 1) != 0;
                let stacks_from_ab = (sl.armed_flags & 2) != 0;
                let collects_after = (sl.armed_flags & 32) != 0;
                let mut hits_ts: Vec<f64> = Vec::new();
                if stacks_from_sw {
                    hits_ts.extend_from_slice(&swing_times);
                }
                if stacks_from_ab && sl.armed_slot_mask != 0 {
                    for &(ct2, _, si2) in &admitted_casts {
                        let sl2_bit = if slots[si2].slot_id < 32 { 1u32 << slots[si2].slot_id } else { 0 };
                        if (sl.armed_slot_mask & sl2_bit) != 0 {
                            hits_ts.push(ct2);
                        }
                    }
                }
                let landed = if collects_after {
                    let end = if sl.armed_stack_seconds > 0.0 { t + sl.armed_stack_seconds } else { f64::INFINITY };
                    hits_ts.iter().filter(|&&h| h > t + EPS && h <= end + EPS).count()
                } else {
                    let start = if sl.armed_stack_seconds > 0.0 { t - sl.armed_stack_seconds } else { f64::NEG_INFINITY };
                    hits_ts.iter().filter(|&&h| h >= start - EPS && h < t - EPS).count()
                };
                (landed as i32).min(sl.armed_max_stacks.max(0))
            } else {
                0
            };

            let has_debuff = sl.debuff_duration > 0.0
                && (sl.debuff_armor_flat > 0.0
                    || sl.debuff_armor_pct > 0.0
                    || sl.debuff_mr_flat > 0.0
                    || sl.debuff_mr_pct > 0.0);
            let is_ramp_debuff = has_debuff && sl.debuff_max_stacks > 0;
            let is_thresh_debuff = has_debuff && sl.debuff_threshold_hits > 0;

            let mut slot_hit_counter = 0i32;
            let mut cast_running_mit = 0.0_f64;
            let echo_reps = if sl.echo_delay > 0.0 { 2 } else { 1 };
            let p_start = sl.parts_offset as usize;
            let p_end = (p_start + sl.parts_len as usize).min(parts.len());

            for echo_i in 0..echo_reps {
                let echo_off = if echo_i == 1 { sl.echo_delay } else { 0.0 };
                for (p_idx, p) in parts[p_start..p_end].iter().enumerate() {
                    // basic_damage == 2 marks swing_parts (Camille Q/Q2): only replaces forced swing when 0 autos exist!
                    if p.basic_damage == 2 && !swing_times.is_empty() {
                        continue;
                    }
                    let count = if p.dot_stack_scaled != 0 {
                        c_dot_stacks.max(0)
                    } else {
                        p.count.max(1)
                    };
                    if count <= 0 {
                        continue;
                    }
                    let cls = dmg_class(p.damage_type);
                    let crit_factor = if p.crit_effectiveness > 0.0 && crit_chance > 0.0 {
                        1.0 + crit_chance * (eff_crit_mult - 1.0) * p.crit_effectiveness
                    } else {
                        1.0
                    };
                    let is_post_proc = p.basic_damage == 3;
                    let ev_source_id = if is_post_proc { 1000 + (ord_idx as u32) } else { ord_idx as u32 };
                    let ev_is_basic = p.basic_damage == 1 || p.basic_damage == 2;
                    let slot_untimed = sl.is_untimed_slot != 0 && !(sl.empowers_next_auto != 0 && sl.empowers_auto_count == 1 && !swing_times.is_empty());
                    if p.hp_scaled_kind != 0 {
                        let base_t = t + echo_off + p.time_offset;
                        let split_hits = count > 1 && p.hit_interval > 0.0;
                        let n_emit = if split_hits { count } else { 1 };
                        let per_hits = if split_hits { 1 } else { count };
                        let hp_pid = (((cast_seq_i as u32) + 1) << 12) | ((echo_i as u32) << 8) | ((p_idx as u32) & 0xFF);
                        for hi in 0..n_emit {
                            let hit_t = base_t + (hi as f64) * p.hit_interval;
                            if clip_end && hit_t > duration + EPS {
                                continue;
                            }
                            if split_hits {
                                ab_hit_times_all.push(hit_t);
                            } else {
                                for h2 in 0..count {
                                    ab_hit_times_all.push(base_t + (h2 as f64) * p.hit_interval);
                                }
                            }
                            let init_raw = (p.hp_scaled_base + p.bonus_ad_ratio * c_buff_ad) * crit_factor * (per_hits as f64);
                            events.push(InternalEvent {
                                time: hit_t,
                                raw: init_raw,
                                mitigated: mitigate_base(init_raw, cls),
                                dmg_type: cls,
                                source_kind: 0,
                                source_id: ev_source_id,
                                is_ability: !is_post_proc,
                                is_basic: ev_is_basic,
                                is_dot: sl.dot_duration > 0.0 && p.hit_interval > 0.0,
                                is_ult: sl.is_ultimate != 0 && !is_post_proc,
                                base_eff_armor,
                                base_eff_mr,
                                cc_kind: p.cc_kind,
                                cc_duration: p.cc_duration,
                                amp_exempt: false,
                                hp_scaled_kind: p.hp_scaled_kind,
                                hp_scaled_base: p.hp_scaled_base + p.bonus_ad_ratio * c_buff_ad,
                                hp_scaled_ratio: p.hp_scaled_ratio,
                                hp_scaled_cap: p.hp_scaled_cap,
                                hp_scaled_step_val: p.hp_scaled_step_val,
                                hp_part_hits: per_hits,
                                hp_eval_time: base_t,
                                hp_part_id: hp_pid,
                                crit_mult_factor: crit_factor,
                                cast_seq: (cast_seq_i as u32) + 1,
                                is_untimed: false,
                                same_cast_prior_mit: cast_running_mit,
                            });
                        }
                        continue;
                    }
                    let base_part_amt = if p.stack_scaled_kind != 0 {
                        p.stack_scaled_base + p.stack_scaled_per * (stack_level as f64)
                    } else {
                        p.amount
                    };
                    let raw = (base_part_amt + p.bonus_ad_ratio * c_buff_ad) * crit_factor;
                    if raw.abs() <= EPS {
                        continue;
                    }
                    let slot_burst_ts = if sl.empowers_burst_as > 0.0 {
                        burst_impacts_by_slot.iter().find(|&&(bsi, _)| bsi == s_idx).map(|x| x.1.as_slice())
                    } else {
                        None
                    };
                    let lump_untimed = slot_untimed && sl.cast_instances <= 1 && !is_ramp_debuff && !is_thresh_debuff && count > 1 && p.hit_interval <= 0.0 && slot_burst_ts.is_none();
                    let n_loop = if lump_untimed { 1 } else { count };
                    let hit_raw = if lump_untimed { raw * (count as f64) } else { raw };
                    for hit_i in 0..n_loop {
                        let hit_t = if let Some(bts) = slot_burst_ts {
                            bts.get(hit_i as usize).copied().unwrap_or(t + echo_off + p.time_offset)
                        } else {
                            t + echo_off + p.time_offset + (hit_i as f64) * p.hit_interval
                        };
                        if clip_end && hit_t > duration + EPS {
                            continue;
                        }
                        if p.basic_damage != 2 && !is_post_proc {
                            let push_n = if lump_untimed { count } else { 1 };
                            for _ in 0..push_n {
                                ab_hit_times_all.push(hit_t);
                            }
                        }
                        // Intra-slot ramp / threshold shred (Corki E stacks=4, Garen E threshold_hits=6)
                        let mut hit_flat_ar = 0.0;
                        let mut hit_flat_mr = 0.0;
                        let mut hit_pct_ar = bc_base_red;
                        let mut hit_pct_mr = 0.0;
                        if is_ramp_debuff {
                            let st_now = slot_hit_counter.min(sl.debuff_max_stacks);
                            let frac = (st_now as f64) / (sl.debuff_max_stacks as f64);
                            hit_flat_ar += sl.debuff_armor_flat * frac;
                            hit_flat_mr += sl.debuff_mr_flat * frac;
                        } else if is_thresh_debuff && slot_hit_counter >= sl.debuff_threshold_hits {
                            hit_pct_ar = 1.0 - (1.0 - hit_pct_ar) * (1.0 - sl.debuff_armor_pct);
                            hit_pct_mr = 1.0 - (1.0 - hit_pct_mr) * (1.0 - sl.debuff_mr_pct);
                        }
                        slot_hit_counter += if lump_untimed { count } else { 1 };
                        let mit = if hit_flat_ar > 0.0 || hit_flat_mr > 0.0 || hit_pct_ar > bc_base_red + EPS || hit_pct_mr > 0.0 {
                            let eff_r = match cls {
                                DamageClass::Physical => effective_resistance(ResistanceInput {
                                    opening_res: cfg.target_armor,
                                    bonus_res: Some(cfg.target_bonus_armor),
                                    flat_reduction: hit_flat_ar,
                                    pct_reduction: hit_pct_ar,
                                    pct_pen: eff_armor_pen_with_term,
                                    pct_bonus_pen: eff_armor_pen_bonus_pct,
                                    flat_pen: stats.flat_armor_penetration,
                                }),
                                DamageClass::Magic => effective_resistance(ResistanceInput {
                                    opening_res: cfg.target_mr,
                                    bonus_res: None,
                                    flat_reduction: hit_flat_mr,
                                    pct_reduction: hit_pct_mr,
                                    pct_pen: eff_mpen_with_term,
                                    pct_bonus_pen: 0.0,
                                    flat_pen: stats.magic_penetration_flat,
                                }),
                                DamageClass::True => 0.0,
                            };
                            if cls == DamageClass::True { hit_raw } else { hit_raw * resist_multiplier(eff_r) }
                        } else {
                            if cls == DamageClass::True {
                                hit_raw
                            } else if cls == DamageClass::Physical {
                                hit_raw * resist_multiplier(base_eff_armor)
                            } else {
                                hit_raw * resist_multiplier(base_eff_mr)
                            }
                        };
                        target_cur_hp = (target_cur_hp - mit).max(0.0);
                        cast_running_mit += mit;
                        // Also lump multiple untimed parts of the same cast/dmg_type (e.g. Darius R base + stack part)
                        let merged_untimed = if slot_untimed && sl.cast_instances <= 1 && !is_post_proc && !is_ramp_debuff && !is_thresh_debuff {
                            if let Some(last) = events.last_mut() {
                                if last.source_kind == 0
                                    && last.source_id == ev_source_id
                                    && last.cast_seq == (cast_seq_i as u32) + 1
                                    && last.dmg_type == cls
                                    && last.hp_scaled_kind == 0
                                    && (last.time - hit_t).abs() <= EPS
                                {
                                    last.raw += hit_raw;
                                    last.mitigated += mit;
                                    true
                                } else {
                                    false
                                }
                            } else {
                                false
                            }
                        } else {
                            false
                        };
                        if !merged_untimed {
                            events.push(InternalEvent {
                                time: hit_t,
                                raw: hit_raw,
                                mitigated: mit,
                                dmg_type: cls,
                                source_kind: 0,
                                source_id: ev_source_id,
                                is_ability: !is_post_proc,
                                is_basic: ev_is_basic,
                                is_dot: sl.dot_duration > 0.0 && p.hit_interval > 0.0,
                                is_ult: sl.is_ultimate != 0 && !is_post_proc,
                                base_eff_armor,
                                base_eff_mr,
                                cc_kind: p.cc_kind,
                                cc_duration: p.cc_duration,
                                amp_exempt: false,
                                cast_seq: (cast_seq_i as u32) + 1,
                                is_untimed: slot_untimed && !is_post_proc,
                                ..Default::default()
                            });
                        }
                    }
                }
            }

            // swing_parts are skipped when swing_times is non-empty, so ordinary swings stay intact (Camille Q/Q2)

            // Record champion target resistance debuff window AFTER this cast's parts
            if has_debuff && (!is_thresh_debuff || slot_hit_counter >= sl.debuff_threshold_hits) {
                let first_p = parts[p_start..p_end].first();
                if is_ramp_debuff {
                    // Ramped flat shred (Corki E: 4 equal steps at hit 0, 1, 2, 3!)
                    let n_st = sl.debuff_max_stacks.max(1);
                    let f_ar = sl.debuff_armor_flat / (n_st as f64);
                    let f_mr = sl.debuff_mr_flat / (n_st as f64);
                    let base_off = first_p.map(|fp| fp.time_offset).unwrap_or(0.0);
                    let step_iv = first_p.map(|fp| fp.hit_interval).unwrap_or(0.0);
                    for k in 0..n_st {
                        let st_t = t + base_off + (k as f64) * step_iv;
                        shred_windows.push(ShredWindow {
                            start: st_t,
                            end: st_t + sl.debuff_duration,
                            source_ord: ord_idx as u32,
                            exclude_self: false,
                            is_ramp: true,
                            armor_flat: f_ar,
                            armor_pct: 0.0,
                            mr_flat: f_mr,
                            mr_pct: 0.0,
                        });
                    }
                } else {
                    // Threshold shred (Garen E: in sustained mode starts at threshold hit timestamp; in 1rot applies to post-E slots!)
                    let thresh_start = if is_thresh_debuff && !one_rot {
                        let base_off = first_p.map(|fp| fp.time_offset).unwrap_or(0.0);
                        let step_iv = first_p.map(|fp| fp.hit_interval).unwrap_or(0.0);
                        t + base_off + ((sl.debuff_threshold_hits - 1).max(0) as f64) * step_iv
                    } else if sl.empowers_rides_auto != 0 && !one_rot {
                        if let Some(rt) = ride_times_by_slot.iter().find(|&&(rsi, _)| rsi == s_idx).and_then(|x| x.1.first().copied()) {
                            rt + 2.0 * EPS
                        } else {
                            t
                        }
                    } else if !one_rot {
                        let base_off = first_p.map(|fp| fp.time_offset).unwrap_or(0.0);
                        let charge_off = if sl.cast_time >= 1.0 { sl.cast_time } else { 0.0 };
                        t + base_off.max(charge_off)
                    } else {
                        t
                    };
                    shred_windows.push(ShredWindow {
                        start: thresh_start,
                        end: thresh_start + sl.debuff_duration,
                        source_ord: ord_idx as u32,
                        exclude_self: is_thresh_debuff,
                        is_ramp: false,
                        armor_flat: sl.debuff_armor_flat,
                        armor_pct: sl.debuff_armor_pct,
                        mr_flat: sl.debuff_mr_flat,
                        mr_pct: sl.debuff_mr_pct,
                    });
                }
            }

            // Forced basic attack when empowers_next_auto is set and num_auto_attacks == 0 (matches _forced_swing_parts)
            if sl.empowers_next_auto != 0 && swing_times.is_empty() {
                let hits = sl.empowers_auto_count.max(1) as usize;
                forced_basic_attacks += hits;
                forced_swing_casts += 1;
                if sl.empowers_next_auto == 1 {
                    let crit_bonus = eff_crit_mult - 1.0;
                    let raw = (live_ad + c_buff_ad) * (1.0 + crit_chance * crit_bonus) * (hits as f64);
                    let mit = mitigate_base(raw, DamageClass::Physical);
                    target_cur_hp = (target_cur_hp - mit).max(0.0);
                    events.push(InternalEvent {
                        time: t,
                        raw,
                        mitigated: mit,
                        dmg_type: DamageClass::Physical,
                        source_kind: 0,
                        source_id: (ord_idx as u32),
                        is_ability: true,
                        is_basic: true,
                        is_dot: false,
                        is_ult: sl.is_ultimate != 0,
                        base_eff_armor,
                        base_eff_mr,
                        cc_kind: 0,
                        cc_duration: 0.0,
                        amp_exempt: false,
                        cast_seq: (cast_seq_i as u32) + 1,
                        is_untimed: true,
                        ..Default::default()
                    });
                }
            }
        }

        // Emit passive/pet precomputed procs (with full armed_procs simulation!)
        let cast_slot_times: Vec<(u32, f64)> = cast_times.iter().map(|&(si, ct)| (slots[si].slot_id, ct)).collect();
        let ability_hit_times: Vec<f64> = if !ab_hit_times_all.is_empty() {
            ab_hit_times_all
        } else {
            events.iter().filter(|e| e.source_kind == 0 && e.source_id < 1000).map(|e| e.time).collect()
        };
        for sl in slots {
            if sl.is_passive == 0 || sl.is_on_hit_passive != 0 || sl.parts_len == 0 {
                continue;
            }
            if sl.requires_swings != 0 && swing_times.is_empty() {
                continue;
            }
            if sl.armed_active != 0 && sl.proc_count <= 0 && swing_times.is_empty() {
                continue;
            }
            let mut proc_times: Vec<f64> = Vec::new();
            let mut procs = sl.proc_count.max(0) as usize;
            if sl.armed_active != 0 && !swing_times.is_empty() {
                if one_rot {
                    let take_n = procs.min(swing_times.len());
                    proc_times = swing_times[..take_n].to_vec();
                    procs = proc_times.len();
                } else {
                    let times = armed_proc_times(sl, &cast_slot_times, &swing_times, &ability_hit_times);
                    if sl.armed_requested != 0 {
                        let take_n = procs.min(times.len());
                        proc_times = times[..take_n].to_vec();
                        procs = proc_times.len();
                    } else {
                        proc_times = times;
                        procs = proc_times.len();
                    }
                }
            } else if sl.requires_swings != 0 && !one_rot {
                procs = procs.min(swing_times.len());
            }
            if sl.auto_stack_every > 0 && !one_rot {
                let every = sl.auto_stack_every as usize;
                procs = procs.min(swing_times.len() / every);
                proc_times = (0..procs).map(|pi| swing_times[(pi + 1) * every - 1]).collect();
            }
            if sl.requires_auto_coupling != 0 {
                procs = procs.min(swing_times.len());
            }
            if procs == 0 {
                continue;
            }
            let p_start = sl.parts_offset as usize;
            let p_end = (p_start + sl.parts_len as usize).min(parts.len());
            for pi in 0..procs {
                let proc_t = if pi < proc_times.len() {
                    proc_times[pi]
                } else if pi < cast_times.len() {
                    cast_times[pi].1
                } else {
                    0.0
                };
                for p in &parts[p_start..p_end] {
                    let count = p.count.max(1);
                    let cls = dmg_class(p.damage_type);
                    let lump_armed_passive = sl.armed_active != 0 && !proc_times.is_empty() && count > 1 && p.hit_interval > 0.0;
                    let n_loop_p = if lump_armed_passive { 1 } else { count };
                    let per_amt_p = if lump_armed_passive { p.amount.max(0.0) * (count as f64) } else { p.amount.max(0.0) };
                    for hit_i in 0..n_loop_p {
                        let hit_t = proc_t + p.time_offset + (hit_i as f64) * p.hit_interval;
                        if clip_end && hit_t > duration + EPS {
                            continue;
                        }
                        let mut raw = per_amt_p;
                        if p.basic_damage != 0 && items.hexoptics_amp > 0.0 {
                            raw *= 1.0 + items.hexoptics_amp;
                        }
                        if raw <= 0.0 {
                            continue;
                        }
                        let mit = mitigate_base(raw, cls);
                        target_cur_hp = (target_cur_hp - mit).max(0.0);
                        events.push(InternalEvent {
                            time: hit_t,
                            raw,
                            mitigated: mit,
                            dmg_type: cls,
                            source_kind: 0,
                            source_id: 1000 + sl.slot_id,
                            is_ability: true,
                            is_basic: p.basic_damage != 0,
                            is_dot: sl.dot_duration > 0.0,
                            is_ult: false,
                            base_eff_armor,
                            base_eff_mr,
                            cc_kind: p.cc_kind,
                            cc_duration: p.cc_duration,
                            amp_exempt: false,
                            ..Default::default()
                        });
                    }
                }
            }
        }
    }

    // 4. Simulate auto-attacks & on-hit stream (reusing `autos.rs`)
    if !swing_times.is_empty() {
        let mut flat_phys = items.flat_phys_on_hit;
        let mut flat_magic = items.flat_magic_on_hit
            + items.magic_on_hit_bonus_ad_ratio * live_bonus_ad
            + items.magic_on_hit_ap_ratio * live_ap;
        let mut flat_true = items.flat_true_on_hit;
        let basic_amp = 1.0 + items.hexoptics_amp;
        let acfg = AutoCombatSpec {
            attack_damage: live_ad,
            base_ad: stats.base_attack_damage,
            bonus_ad: live_bonus_ad,
            ap: live_ap,
            max_mana: stats.max_mana,
            bonus_hp: stats.bonus_health,
            crit_chance,
            crit_multiplier: eff_crit_mult,
            basic_amp,
            magic_amp: 1.0,
            target_hp: target_max_hp,
            target_armor: cfg.target_armor,
            target_bonus_armor: cfg.target_bonus_armor,
            has_target_bonus_armor: if cfg.target_bonus_armor > 0.0 { 1 } else { 0 },
            target_mr: cfg.target_mr,
            lethality: stats.flat_armor_penetration,
            armor_pen_pct: eff_armor_pen_with_term,
            armor_pen_bonus_pct: eff_armor_pen_bonus_pct,
            flat_mpen: stats.magic_penetration_flat,
            mpen_pct: eff_mpen_with_term,
            target_basic_mult: cfg.target_defenses.basic_damage_multiplier,
            target_crit_mult: cfg.target_defenses.critical_strike_damage_multiplier,
            target_phys_flat_red: cfg.target_defenses.basic_damage_flat_reduction,
            target_phys_flat_cap: cfg.target_defenses.basic_damage_flat_reduction_cap,
            flat_phys_on_hit: flat_phys,
            flat_magic_on_hit: flat_magic,
            botrk_current_hp_ratio: 0.0,
            botrk_min_damage: 0.0,
            kraken_base_damage: 0.0,
            kraken_missing_hp_amp_max: 0.0,
            guinsoo_phantom_enabled: items.guinsoo_phantom_enabled,
            guinsoo_stacks_required: items.guinsoo_stacks_required,
            guinsoo_phantom_every: items.guinsoo_phantom_every,
            hullbreaker_every: items.hullbreaker_every,
            hullbreaker_damage: items.hullbreaker_damage,
        };
        let auto_out = simulate_autos_and_on_hits(&acfg, &swing_times);
        let n_swings = swing_times.len() as f64;
        // Re-mitigate basic auto with base_eff_armor (with optional champion auto_attack_override: Azir W, Ashe Q, Graves, Xayah W!)
        let dmg_ratio = if cfg.champ_auto_override_ratio > 0.0 { cfg.champ_auto_override_ratio } else { 1.0 };
        let eff_ad = live_ad * dmg_ratio;
        let normal_raw_swing = eff_ad * (1.0 + crit_chance * (eff_crit_mult - 1.0)) * basic_amp;
        let per_auto_raw_base = normal_raw_swing;
        let per_auto_mit_base = mitigate_base(per_auto_raw_base, DamageClass::Physical);
        let cast_slot_times_oh: Vec<(u32, f64)> = cast_times.iter().map(|&(si, ct)| (slots[si].slot_id, ct)).collect();
        let ab_hit_times_oh: Vec<f64> = events.iter().filter(|e| e.source_kind == 0 && e.source_id < 1000).map(|e| e.time).collect();
        let slot_oh_armed_cap: Vec<i32> = slots
            .iter()
            .map(|sl| {
                if sl.is_on_hit_passive != 0 && sl.armed_active != 0 && sl.armed_requested == 0 {
                    armed_proc_times(sl, &cast_slot_times_oh, &swing_times, &ab_hit_times_oh).len() as i32
                } else {
                    -1
                }
            })
            .collect();
        // Auto-attack conversion (Galio Colossal Smash, Sylas Petricite Burst): replaces N ordinary swings with magic autos
        let conv_spec: Option<(usize, f64, DamageClass)> = slots.iter().find_map(|sl| {
            if sl.auto_conv_active == 0 {
                return None;
            }
            let cnt = if sl.armed_active != 0 && sl.armed_requested == 0 {
                armed_proc_times(sl, &cast_slot_times_oh, &swing_times, &ab_hit_times_oh).len()
            } else {
                sl.auto_conv_count.max(0) as usize
            };
            if cnt > 0 {
                Some((cnt.min(swing_times.len()), sl.auto_conv_bonus_raw, dmg_class(sl.auto_conv_dmg_type)))
            } else {
                None
            }
        });
        let mut slot_oh_procs: Vec<i32> = vec![0; slots.len()];
        let mut slot_oh_ready: Vec<f64> = vec![0.0; slots.len()];
        let mut live_oh_hp = target_max_hp;
        let mut k_cnt = 0i32;
        if items.kraken_base_damage > 0.0 {
            let mut k_ab_dealt = 0.0;
            // Iterate in cast_order (matching rotation.ability_item_applications in stacking_strikes.py:33, 52-55)
            for (csi, csl) in slots.iter().enumerate() {
                if csl.is_passive != 0 || csl.applies_item_on_hits == 0 {
                    continue;
                }
                let n_h = csl.ability_on_hit_hits.max(1);
                let eff = if csl.on_hit_effectiveness > 0.0 { csl.on_hit_effectiveness } else { 1.0 };
                let p_start = csl.parts_offset as usize;
                let p_end = (p_start + csl.parts_len as usize).min(parts.len());
                let hit_iv = parts[p_start..p_end].first().map(|p| p.hit_interval).unwrap_or(0.0);
                for &(_, ct) in cast_times.iter().filter(|&&(si2, _)| si2 == csi) {
                    for hi in 0..n_h {
                        k_cnt += 1;
                        if k_cnt >= 3 {
                            k_cnt = 0;
                            let ht = ct + (hi as f64) * hit_iv;
                            let prior_dealt: f64 = events
                                .iter()
                                .filter(|e| e.source_kind == 0 && e.source_id <= (csi as u32))
                                .map(|e| e.mitigated)
                                .sum();
                            let hp_now = (target_max_hp - prior_dealt - k_ab_dealt).max(0.0);
                            let missing_frac = if target_max_hp > 0.0 {
                                ((target_max_hp - hp_now) / target_max_hp).clamp(0.0, 1.0)
                            } else {
                                0.0
                            };
                            let raw = items.kraken_base_damage * (1.0 + items.kraken_missing_hp_amp_max * missing_frac) * eff * (1.0 + items.hexoptics_amp);
                            let mit = mitigate_base(raw, DamageClass::Physical);
                            k_ab_dealt += mit;
                            events.push(InternalEvent {
                                time: ht,
                                raw,
                                mitigated: mit,
                                dmg_type: DamageClass::Physical,
                                source_kind: 2,
                                source_id: 104,
                                is_ability: false,
                                is_basic: true,
                                is_dot: false,
                                is_ult: false,
                                base_eff_armor,
                                base_eff_mr,
                                cast_seq: csi as u32,
                                crit_mult_factor: eff,
                                ..Default::default()
                            });
                        }
                    }
                }
            }
        }
        let ordinary_swings_to_skip = replaced_basic_swings.min(swing_times.len());
        let double_shot_cap = swing_times.len();
        let auto_oh_eff = if cfg.champ_auto_on_hit_eff > 0.0 { cfg.champ_auto_on_hit_eff } else { 1.0 };
        let req_stacks_for_ao = slots
            .iter()
            .filter(|sl| sl.cast_requires_stacks > 0)
            .map(|sl| sl.cast_requires_stacks)
            .max()
            .unwrap_or(0);
        for (i, &st) in swing_times.iter().enumerate() {
            let hp_before_swing = live_oh_hp;
            let is_phantom_swing = items.guinsoo_phantom_enabled != 0
                && items.guinsoo_phantom_every > 0
                && i >= (items.guinsoo_stacks_required.max(0) as usize)
                && (i - (items.guinsoo_stacks_required.max(0) as usize)) % (items.guinsoo_phantom_every as usize) == 0;
            let has_ds_here = cfg.champ_double_shot_ratio > 0.0 && i < double_shot_cap;
            let oh_mult: u32 = (if is_phantom_swing { 2 } else { 1 }) + (if has_ds_here { 1 } else { 0 });
            let is_replaced = i < ordinary_swings_to_skip;
            let swing_buff_ad: f64 = stack_buff_windows_all
                .iter()
                .filter(|&&(ws, we, _)| st >= ws - EPS && st < we - EPS)
                .map(|&(_, _, bad)| bad)
                .fold(0.0_f64, f64::max);
            let live_swing_ad = eff_ad + swing_buff_ad * dmg_ratio;
            let (swing_raw, swing_cls, fh_true_raw) = if is_replaced {
                (0.0, DamageClass::Physical, 0.0)
            } else if let Some((conv_lim, conv_bonus, conv_cls)) = conv_spec {
                if i < conv_lim {
                    let conv_ad = live_swing_ad * (1.0 + crit_chance * (eff_crit_mult - 1.0));
                    ((conv_bonus + conv_ad) * basic_amp, conv_cls, 0.0)
                } else if cfg.champ_auto_override_replace_raw > 0.0 {
                    (cfg.champ_auto_override_replace_raw, dmg_class(cfg.champ_auto_override_dmg_type), 0.0)
                } else {
                    (live_swing_ad * (1.0 + crit_chance * (eff_crit_mult - 1.0)) * basic_amp, DamageClass::Physical, 0.0)
                }
            } else if cfg.champ_auto_override_replace_raw > 0.0 {
                (cfg.champ_auto_override_replace_raw, dmg_class(cfg.champ_auto_override_dmg_type), 0.0)
            } else {
                let ao_cast_start = if req_stacks_for_ao > 0 {
                    // Ashe Q (cast_requires_stacks = 4): use the exact activation time as_win_start!
                    if as_win_bonus_pct > 0.0 && as_win_end > as_win_start {
                        as_win_start
                    } else {
                        let req_idx = (req_stacks_for_ao as usize).saturating_sub(1);
                        swing_times.get(req_idx).copied().unwrap_or(f64::INFINITY)
                    }
                } else if cfg.champ_auto_override_win_end > 0.0 && cfg.champ_auto_override_win_start <= EPS {
                    cast_times
                        .iter()
                        .find(|&&(csi, _)| slots[csi].stat_buff_duration > 0.0)
                        .map(|&(_, ct)| ct)
                        .unwrap_or(0.0)
                } else {
                    cfg.champ_auto_override_win_start
                };
                let ao_win_end = ao_cast_start + (cfg.champ_auto_override_win_end - cfg.champ_auto_override_win_start);
                let in_ao_win = if req_stacks_for_ao > 0 {
                    st >= ao_cast_start && st < ao_win_end
                } else {
                    st >= ao_cast_start - EPS && st < ao_win_end - EPS
                };
                let win_ad_ratio = if cfg.champ_auto_override_ad_ratio > 0.0
                    && (cfg.champ_auto_override_win_end <= 0.0 || in_ao_win)
                {
                    cfg.champ_auto_override_ad_ratio
                } else {
                    1.0
                };
                let swing_ad = live_swing_ad * win_ad_ratio;
                let mut sr = swing_ad * (1.0 + crit_chance * (eff_crit_mult - 1.0)) * basic_amp;
                let mut fht = 0.0;
                if fiendhunter_empowered_autos > 0 && i < fiendhunter_empowered_autos {
                    let raw_crit = swing_ad * eff_crit_mult;
                    let raw_no = swing_ad * eff_crit_mult * items.fiendhunter_crit_ratio;
                    sr = (crit_chance * raw_crit + (1.0 - crit_chance) * raw_no) * basic_amp;
                    fht = crit_chance * raw_crit * items.fiendhunter_true_ratio;
                } else if items.sundered_sky_crit_ratio > 0.0 && i == 0 {
                    sr = swing_ad * eff_crit_mult * items.sundered_sky_crit_ratio * basic_amp;
                }
                (sr, DamageClass::Physical, fht)
            };
            let swing_mit = mitigate_base(swing_raw, swing_cls);
            if swing_mit > 0.0 {
                events.push(InternalEvent {
                    time: st,
                    raw: swing_raw,
                    mitigated: swing_mit,
                    dmg_type: swing_cls,
                    source_kind: 1,
                    source_id: i as u32,
                    is_ability: false,
                    is_basic: true,
                    is_dot: false,
                    is_ult: false,
                    base_eff_armor,
                    base_eff_mr,
                    cc_kind: 0,
                    cc_duration: 0.0,
                    amp_exempt: false,
                    ..Default::default()
                });
                live_oh_hp = (live_oh_hp - swing_mit).max(0.0);
                // Champion passive basic-attack bonus true damage (Corki Hextech Munitions: 20% of raw!)
                if cfg.champ_basic_true_ratio > 0.0 {
                    let true_raw = swing_raw * cfg.champ_basic_true_ratio;
                    events.push(InternalEvent {
                        time: st,
                        raw: true_raw,
                        mitigated: true_raw,
                        dmg_type: DamageClass::True,
                        source_kind: 1,
                        source_id: 800 + i as u32,
                        is_ability: false,
                        is_basic: true,
                        is_dot: false,
                        is_ult: false,
                        base_eff_armor,
                        base_eff_mr,
                        ..Default::default()
                    });
                }
                // Champion passive critical-strike bonus magic damage (Yunara: +10% of crit damage as magic!)
                if cfg.champ_crit_magic_ratio > 0.0 && crit_chance > 0.0 {
                    let crit_magic_raw = live_swing_ad * eff_crit_mult * crit_chance * cfg.champ_crit_magic_ratio * basic_amp;
                    let crit_magic_mit = mitigate_base(crit_magic_raw, DamageClass::Magic);
                    events.push(InternalEvent {
                        time: st,
                        raw: crit_magic_raw,
                        mitigated: crit_magic_mit,
                        dmg_type: DamageClass::Magic,
                        source_kind: 1,
                        source_id: 850 + i as u32,
                        is_ability: false,
                        is_basic: true,
                        base_eff_armor,
                        base_eff_mr,
                        ..Default::default()
                    });
                }
            }
            if fh_true_raw > 0.0 {
                events.push(InternalEvent {
                    time: st,
                    raw: fh_true_raw,
                    mitigated: fh_true_raw,
                    dmg_type: DamageClass::True,
                    source_kind: 2,
                    source_id: 109,
                    is_ability: false,
                    is_basic: false,
                    is_dot: false,
                    is_ult: false,
                    base_eff_armor,
                    base_eff_mr,
                    ..Default::default()
                });
                live_oh_hp = (live_oh_hp - fh_true_raw).max(0.0);
            }
            if flat_true > 0.0 {
                events.push(InternalEvent {
                    time: st,
                    raw: flat_true,
                    mitigated: flat_true,
                    dmg_type: DamageClass::True,
                    source_kind: 2,
                    source_id: 102,
                    is_ability: false,
                    is_basic: false,
                    is_dot: false,
                    is_ult: false,
                    base_eff_armor,
                    base_eff_mr,
                    cc_kind: 0,
                    cc_duration: 0.0,
                    amp_exempt: false,
                    ..Default::default()
                });
                live_oh_hp = (live_oh_hp - flat_true).max(0.0);
            }
            // Champion passive / ability on-hits
            // Standard on-hits with stacks_required (e.g. Vayne W, Master Yi P) are ALREADY amortized in damage_per_hit
            // and apply on EVERY swing unless counts_ability_hits != 0 or on_hit_ramping != 0 (matching on_hit_layering.py:326-340).
            let hit_num = (i + 1) as i32;
            for (si, sl) in slots.iter().enumerate() {
                if sl.is_on_hit_passive == 0 {
                    continue;
                }
                // Ability-triggered / ramping on-hits (Bel'Veth R_onhit, Senna P, Aurora P, Xin Zhao P) are handled in Section 4b below!
                if sl.on_hit_counts_ability_hits != 0
                    || sl.on_hit_applies_on_ability_on_hits != 0
                    || sl.on_hit_slot_stack_slot_id >= 0
                {
                    continue;
                }
                if sl.on_hit_active_duration > 0.0 {
                    // proc_window (e.g. Master Yi E Wuju Style): anchored to the slot's cast time
                    let win_start = cast_times.iter().find(|&&(csi, _)| csi == si).map(|&(_, ct)| ct).unwrap_or(0.0);
                    let win_end = win_start + sl.on_hit_active_duration;
                    if st < win_start - EPS || st >= win_end - EPS {
                        continue;
                    }
                }
                let eff_max_procs = if slot_oh_armed_cap[si] >= 0 {
                    slot_oh_armed_cap[si]
                } else {
                    sl.on_hit_max_procs
                };
                if (slot_oh_armed_cap[si] == 0) || (eff_max_procs > 0 && slot_oh_procs[si] >= eff_max_procs) {
                    continue;
                }
                if sl.on_hit_proc_cd > 0.0 && st < slot_oh_ready[si] - EPS {
                    continue;
                }
                let discrete_every = if sl.on_hit_ramping != 0 {
                    sl.on_hit_every_n.max(1)
                } else {
                    1
                };
                if hit_num % discrete_every != 0 {
                    continue;
                }
                let ramp_extra = if sl.on_hit_stack_ramp_max > 0 && sl.on_hit_stack_ramp_per > 0.0 {
                    (slot_oh_procs[si].min(sl.on_hit_stack_ramp_max) as f64) * sl.on_hit_stack_ramp_per
                } else {
                    0.0
                };
                let missing_frac_oh = if target_max_hp > 0.0 {
                    ((target_max_hp - hp_before_swing) / target_max_hp).clamp(0.0, 1.0)
                } else {
                    0.0
                };
                let mut raw = sl.on_hit_raw * (discrete_every as f64) * (1.0 + sl.on_hit_missing_hp_amp * missing_frac_oh)
                    + ramp_extra
                    + sl.on_hit_max_hp_ratio * target_max_hp
                    + sl.on_hit_cur_hp_ratio * hp_before_swing;
                if sl.on_hit_min_dmg > 0.0 {
                    raw = raw.max(sl.on_hit_min_dmg);
                }
                if sl.on_hit_crit_eff > 0.0 && crit_chance > 0.0 {
                    raw *= 1.0 + crit_chance * (eff_crit_mult - 1.0) * sl.on_hit_crit_eff;
                }
                if raw > 0.0 {
                    let cls = dmg_class(sl.on_hit_dmg_type);
                    let mit = mitigate_base(raw, cls);
                    // Phantom hit (Guinsoo's) doubles non-proc_window champion on-hits too
                    let reps = if sl.on_hit_active_duration <= 0.0 && sl.on_hit_proc_cd <= 0.0 { oh_mult } else { 1 };
                    for _ in 0..reps {
                        // Static champion on-hits & current-HP on-hits (Jarvan IV P, Camille R) decay live_oh_hp
                        if (sl.on_hit_active_duration <= 0.0 && sl.armed_active == 0 && sl.on_hit_proc_cd <= 0.0)
                            || sl.on_hit_cur_hp_ratio > 0.0
                        {
                            live_oh_hp = (live_oh_hp - mit).max(0.0);
                        }
                        slot_oh_procs[si] += 1;
                        if sl.on_hit_proc_cd > 0.0 {
                            slot_oh_ready[si] = st + sl.on_hit_proc_cd;
                        }
                        events.push(InternalEvent {
                            time: st,
                            raw,
                            mitigated: mit,
                            dmg_type: cls,
                            source_kind: 2,
                            source_id: sl.slot_id,
                            is_ability: false,
                            is_basic: false,
                            is_dot: false,
                            is_ult: false,
                            base_eff_armor,
                            base_eff_mr,
                            cc_kind: 0,
                            cc_duration: 0.0,
                            amp_exempt: false,
                            cast_seq: i as u32,
                            ..Default::default()
                        });
                    }
                }
            }
            // BotRK current-HP on-hit using live auto+on-hit decaying HP (exact match for decaying_health_walk.py)
            if items.botrk_current_hp_ratio > 0.0 {
                for _ in 0..oh_mult {
                    let raw = (hp_before_swing * items.botrk_current_hp_ratio).max(items.botrk_min_damage) * auto_oh_eff;
                    let mit = mitigate_base(raw, DamageClass::Physical);
                    live_oh_hp = (live_oh_hp - mit).max(0.0);
                    events.push(InternalEvent {
                        time: st,
                        raw,
                        mitigated: mit,
                        dmg_type: DamageClass::Physical,
                        source_kind: 2,
                        source_id: 103,
                        is_ability: false,
                        is_basic: false,
                        is_dot: false,
                        is_ult: false,
                        base_eff_armor,
                        base_eff_mr,
                        ..Default::default()
                    });
                }
            }
            // Kraken Slayer 3rd-hit proc using live auto+on-hit decaying HP (exact match for decaying_health_walk.py)
            if items.kraken_base_damage > 0.0 {
                for _ in 0..oh_mult {
                    k_cnt += 1;
                    if k_cnt >= 3 {
                        k_cnt = 0;
                        let missing_frac = if target_max_hp > 0.0 {
                            ((target_max_hp - hp_before_swing) / target_max_hp).clamp(0.0, 1.0)
                        } else {
                            0.0
                        };
                        let raw = items.kraken_base_damage * (1.0 + items.kraken_missing_hp_amp_max * missing_frac) * auto_oh_eff * basic_amp;
                        let mit = mitigate_base(raw, DamageClass::Physical);
                        live_oh_hp = (live_oh_hp - mit).max(0.0);
                        events.push(InternalEvent {
                            time: st,
                            raw,
                            mitigated: mit,
                            dmg_type: DamageClass::Physical,
                            source_kind: 2,
                            source_id: 114,
                            is_ability: false,
                            is_basic: true,
                            is_dot: false,
                            is_ult: false,
                            base_eff_armor,
                            base_eff_mr,
                            cast_seq: i as u32,
                            ..Default::default()
                        });
                    }
                }
            }
            // Champion double-shot passive (Akshan / Lucian)
            if cfg.champ_double_shot_ratio > 0.0 && i < double_shot_cap {
                let ds_mit = per_auto_mit_base * cfg.champ_double_shot_ratio;
                let ds_raw = per_auto_raw_base * cfg.champ_double_shot_ratio;
                events.push(InternalEvent {
                    time: st,
                    raw: ds_raw,
                    mitigated: ds_mit,
                    dmg_type: DamageClass::Physical,
                    source_kind: 1,
                    source_id: 900 + i as u32,
                    is_ability: false,
                    is_basic: true,
                    is_dot: false,
                    is_ult: false,
                    base_eff_armor,
                    base_eff_mr,
                    cc_kind: 0,
                    cc_duration: 0.0,
                    amp_exempt: false,
                    ..Default::default()
                });
            }
        }
        let _ = (&mut flat_phys, &mut flat_magic, &mut flat_true);
        // Re-mitigate flat & botrk on-hits against base_eff_armor/mr (so Black Cleaver & Terminus apply)
        let emit_oh = |events: &mut Vec<InternalEvent>, raw_total: f64, cls: DamageClass, src_id: u32| {
            if raw_total <= 0.0 {
                return;
            }
            let per_raw = raw_total / n_swings;
            let per_mit = mitigate_base(per_raw, cls);
            for &st in &swing_times {
                events.push(InternalEvent {
                    time: st,
                    raw: per_raw,
                    mitigated: per_mit,
                    dmg_type: cls,
                    source_kind: 2,
                    source_id: src_id,
                    is_ability: false,
                    is_basic: false,
                    is_dot: false,
                    is_ult: false,
                    base_eff_armor,
                    base_eff_mr,
                    cc_kind: 0,
                    cc_duration: 0.0,
                    amp_exempt: false,
                    ..Default::default()
                });
            }
        };
        let ar_mult_orig = resist_multiplier(effective_resistance(ResistanceInput {
            opening_res: cfg.target_armor,
            bonus_res: if cfg.target_bonus_armor > 0.0 { Some(cfg.target_bonus_armor) } else { None },
            flat_reduction: 0.0,
            pct_reduction: 0.0,
            pct_pen: eff_armor_pen_with_term,
            pct_bonus_pen: eff_armor_pen_bonus_pct,
            flat_pen: stats.flat_armor_penetration,
        }));
        let mr_mult_orig = resist_multiplier(base_eff_mr);
        let to_raw = |mit: f64, m: f64| if m > EPS { mit / m } else { mit };
        emit_oh(&mut events, to_raw(auto_out.on_hit_physical, ar_mult_orig), DamageClass::Physical, 100);
        emit_oh(&mut events, to_raw(auto_out.on_hit_magic, mr_mult_orig), DamageClass::Magic, 101);
        emit_oh(&mut events, to_raw(auto_out.botrk_damage, ar_mult_orig), DamageClass::Physical, 103);
        emit_oh(&mut events, to_raw(auto_out.hullbreaker_damage, ar_mult_orig), DamageClass::Physical, 105);
    } else if items.kraken_base_damage > 0.0 {
        let mut k_cnt = 0i32;
        let mut k_ab_dealt = 0.0;
        for &(csi, ct) in &cast_times {
            let csl = &slots[csi];
            if csl.applies_item_on_hits == 0 {
                continue;
            }
            let n_h = csl.ability_on_hit_hits.max(1);
            let eff = if csl.on_hit_effectiveness > 0.0 { csl.on_hit_effectiveness } else { 1.0 };
            let p_start = csl.parts_offset as usize;
            let p_end = (p_start + csl.parts_len as usize).min(parts.len());
            let hit_iv = parts[p_start..p_end].first().map(|p| p.hit_interval).unwrap_or(0.0);
            for hi in 0..n_h {
                k_cnt += 1;
                if k_cnt >= 3 {
                    k_cnt = 0;
                    let ht = ct + (hi as f64) * hit_iv;
                    let prior_dealt: f64 = events
                        .iter()
                        .filter(|e| {
                            e.source_kind == 0
                                && ((e.source_id <= (csi as u32) && (e.is_untimed || e.time <= ht + EPS))
                                    || (e.source_id >= 1000 && e.time <= ht + EPS))
                        })
                        .map(|e| e.mitigated)
                        .sum();
                    let hp_now = (target_max_hp - prior_dealt - k_ab_dealt).max(0.0);
                    let missing_frac = if target_max_hp > 0.0 {
                        ((target_max_hp - hp_now) / target_max_hp).clamp(0.0, 1.0)
                    } else {
                        0.0
                    };
                    let raw = items.kraken_base_damage * (1.0 + items.kraken_missing_hp_amp_max * missing_frac) * eff * (1.0 + items.hexoptics_amp);
                    let mit = mitigate_base(raw, DamageClass::Physical);
                    k_ab_dealt += mit;
                    events.push(InternalEvent {
                        time: ht,
                        raw,
                        mitigated: mit,
                        dmg_type: DamageClass::Physical,
                        source_kind: 2,
                        source_id: 104,
                        is_ability: false,
                        is_basic: true,
                        is_dot: false,
                        is_ult: false,
                        base_eff_armor,
                        base_eff_mr,
                        ..Default::default()
                    });
                }
            }
        }
    }

    // 4b. Ability-coupled champion on-hits (Bel'Veth R_onhit, Senna P, Aurora P, Xin Zhao P — fire even at 0 autos!)
    {
        let total_ab_hits: i32 = cast_times
            .iter()
            .map(|&(si, _)| {
                let sl = &slots[si];
                let p_start = sl.parts_offset as usize;
                let p_end = (p_start + sl.parts_len as usize).min(parts.len());
                parts[p_start..p_end]
                    .iter()
                    .filter(|p| p.basic_damage != 2 && (p.amount > 0.0 || p.hp_scaled_kind != 0))
                    .map(|p| p.count.max(1))
                    .sum::<i32>()
            })
            .sum();
        let n_sw = swing_times.len() as i32;
        for sl in slots {
            if sl.is_on_hit_passive == 0 || sl.on_hit_raw <= 0.0 {
                continue;
            }
            if sl.on_hit_counts_ability_hits == 0
                && sl.on_hit_applies_on_ability_on_hits == 0
                && sl.on_hit_slot_stack_slot_id < 0
            {
                continue;
            }
            let cls = dmg_class(sl.on_hit_dmg_type);
            let crit_f = if sl.on_hit_crit_eff > 0.0 && crit_chance > 0.0 {
                1.0 + crit_chance * (eff_crit_mult - 1.0) * sl.on_hit_crit_eff
            } else {
                1.0
            };
            let raw_base = sl.on_hit_raw * crit_f;
            if sl.on_hit_applies_on_ability_on_hits != 0 {
                // Collect carrier (time, effectiveness) from ability_on_hit_hits + autos (Bel'Veth Q=4x1.0, E=6x0.18, autos=1.0)
                let mut carriers: Vec<(f64, f64)> = Vec::new();
                for &(csi, ct) in &cast_times {
                    let csl = &slots[csi];
                    if csl.applies_item_on_hits != 0 && csl.ability_on_hit_hits > 0 {
                        let e = if csl.on_hit_effectiveness > 0.0 { csl.on_hit_effectiveness } else { 1.0 };
                        let ps = csl.parts_offset as usize;
                        let pe = (ps + csl.parts_len as usize).min(parts.len());
                        let iv = parts[ps..pe].first().map(|p| p.hit_interval).unwrap_or(0.0);
                        for hi in 0..csl.ability_on_hit_hits {
                            carriers.push((ct + (hi as f64) * iv, e));
                        }
                    }
                }
                for &st in &swing_times {
                    carriers.push((st, 1.0));
                }
                for (k, &(ht, e)) in carriers.iter().enumerate() {
                    let r = if sl.on_hit_ramping != 0 && sl.on_hit_every_n <= 1 {
                        raw_base * e * ((k + 1) as f64)
                    } else {
                        raw_base * e
                    };
                    if r > 0.0 {
                        events.push(InternalEvent {
                            time: ht,
                            raw: r,
                            mitigated: mitigate_base(r, cls),
                            dmg_type: cls,
                            source_kind: 2,
                            source_id: sl.slot_id,
                            base_eff_armor,
                            base_eff_mr,
                            ..Default::default()
                        });
                    }
                }
            } else if sl.on_hit_counts_ability_hits != 0 {
                let every = sl.on_hit_every_n.max(1) as usize;
                let hits = (n_sw + total_ab_hits) as usize;
                let procs = hits / every;
                if procs > 0 {
                    let mut all_ts: Vec<f64> = Vec::with_capacity(hits);
                    all_ts.extend_from_slice(&swing_times);
                    for &(csi, ct) in &cast_times {
                        let csl = &slots[csi];
                        let ps = csl.parts_offset as usize;
                        let pe = (ps + csl.parts_len as usize).min(parts.len());
                        for p in &parts[ps..pe] {
                            if p.basic_damage != 2 && (p.amount > 0.0 || p.hp_scaled_kind != 0) {
                                for hi in 0..p.count.max(1) {
                                    all_ts.push(ct + p.time_offset + (hi as f64) * p.hit_interval);
                                }
                            }
                        }
                    }
                    all_ts.sort_by(|a, b| a.total_cmp(b));
                    let per_proc_raw = raw_base * (every as f64);
                    let per_proc_mit = mitigate_base(per_proc_raw, cls);
                    for pi in 0..procs {
                        let pt = all_ts.get((pi + 1) * every - 1).copied().unwrap_or(0.0);
                        events.push(InternalEvent {
                            time: pt,
                            raw: per_proc_raw,
                            mitigated: per_proc_mit,
                            dmg_type: cls,
                            source_kind: 2,
                            source_id: sl.slot_id,
                            base_eff_armor,
                            base_eff_mr,
                            ..Default::default()
                        });
                    }
                }
            } else {
                // ability_stack_slots (e.g. Xin Zhao passive: W grants 2 stacks, stamped chronologically!)
                let mut stack_ts: Vec<f64> = Vec::new();
                for &(csi, ct) in &cast_times {
                    if slots[csi].slot_id as i32 == sl.on_hit_slot_stack_slot_id {
                        for _ in 0..sl.on_hit_slot_stack_mult.max(1) {
                            stack_ts.push(ct);
                        }
                    }
                }
                stack_ts.extend_from_slice(&swing_times);
                if raw_base > 0.0 && !stack_ts.is_empty() {
                    let per_mit = mitigate_base(raw_base, cls);
                    for ht in stack_ts {
                        events.push(InternalEvent {
                            time: ht,
                            raw: raw_base,
                            mitigated: per_mit,
                            dmg_type: cls,
                            source_kind: 2,
                            source_id: sl.slot_id,
                            base_eff_armor,
                            base_eff_mr,
                            ..Default::default()
                        });
                    }
                }
            }
        }
    }

    // 5. Spellblade procs (exact match for spellblade.py:16-125)
    let ability_sb_carriers: Vec<(f64, f64)> = {
        let mut v = Vec::new();
        for &(si, ct) in &cast_times {
            let csl = &slots[si];
            if csl.applies_item_on_hits != 0 {
                let eff = if csl.on_hit_effectiveness > 0.0 { csl.on_hit_effectiveness } else { 1.0 };
                let n_h = csl.ability_on_hit_hits.max(1);
                for _ in 0..n_h {
                    v.push((ct, eff));
                }
            }
        }
        v
    };
    let sb_attacks = if !swing_times.is_empty() {
        swing_times.len() + forced_basic_attacks + ability_sb_carriers.len()
    } else {
        forced_swing_casts + ability_sb_carriers.len()
    };
    if items.spellblade_raw > 0.0 && !cast_times.is_empty() && sb_attacks > 0 {
        let eff_sb_cd = (items.spellblade_cd.max(1.5) + items.spellblade_weave_delay.max(0.0)).max(EPS);
        let max_by_dur = 1 + (duration / eff_sb_cd).floor() as usize;
        let procs = cast_times.len().min(max_by_dur).min(sb_attacks);
        let cls = dmg_class(items.spellblade_dmg_type);
        // Exact `_spellblade_proc_times` (spellblade.py:16-32)
        let mut sorted_casts: Vec<f64> = cast_times.iter().map(|&(_, ct)| ct).collect();
        sorted_casts.sort_by(|a, b| a.total_cmp(b));
        let mut sb_times: Vec<f64> = Vec::with_capacity(procs);
        let mut cd_ends = f64::NEG_INFINITY;
        for ct in sorted_casts {
            if sb_times.len() >= procs {
                break;
            }
            let armed = ct.max(cd_ends);
            let proc_t = ability_sb_carriers
                .iter()
                .map(|&(t_oh, _)| t_oh)
                .find(|&t_oh| t_oh >= armed - EPS)
                .unwrap_or(armed + items.spellblade_weave_delay.max(0.0));
            sb_times.push(proc_t);
            cd_ends = proc_t + items.spellblade_cd.max(1.5);
        }
        // Carrier effectiveness when 0 autos & 0 forced swings (Akshan E = 0.25) or auto_on_hit_eff (Azir W = 0.5)
        let carrier_eff = if swing_times.is_empty() && forced_swing_casts == 0 && !ability_sb_carriers.is_empty() {
            ability_sb_carriers[0].1
        } else if cfg.champ_auto_on_hit_eff > 0.0 {
            cfg.champ_auto_on_hit_eff
        } else {
            1.0
        };
        let sb_raw_eff = items.spellblade_raw * carrier_eff;
        let q2_true_sb_casts: usize = cast_times
            .iter()
            .filter(|&&(si, _)| slots[si].has_spellblade_true != 0)
            .count()
            .max(1);
        for pi in 0..procs {
            let proc_t = sb_times.get(pi).copied().unwrap_or((pi as f64) * eff_sb_cd);
            if clip_end && proc_t > duration + EPS {
                continue;
            }
            // Camille Q2 (`spellblade_true_ratio`): converts `ratio` of up to `q2_casts` procs to True damage (spellblade.py:111-125)
            let conv_ratio = if pi < q2_true_sb_casts && cfg.champ_spellblade_true_ratio > 0.0 && cfg.champ_spellblade_true_ratio <= 1.0 {
                cfg.champ_spellblade_true_ratio
            } else {
                0.0
            };
            let plain_raw = sb_raw_eff * (1.0 - conv_ratio);
            if plain_raw > 0.0 {
                let mit = mitigate_base(plain_raw, cls);
                events.push(InternalEvent {
                    time: proc_t,
                    raw: plain_raw,
                    mitigated: mit,
                    dmg_type: cls,
                    source_kind: 3,
                    source_id: 200 + pi as u32,
                    is_ability: false,
                    is_basic: false,
                    is_dot: false,
                    is_ult: false,
                    base_eff_armor,
                    base_eff_mr,
                    cc_kind: 0,
                    cc_duration: 0.0,
                    amp_exempt: false,
                    ..Default::default()
                });
            }
            if conv_ratio > 0.0 {
                let true_part = sb_raw_eff * conv_ratio;
                events.push(InternalEvent {
                    time: proc_t,
                    raw: true_part,
                    mitigated: true_part,
                    dmg_type: DamageClass::True,
                    source_kind: 3,
                    source_id: 250 + pi as u32,
                    is_ability: false,
                    is_basic: false,
                    is_dot: false,
                    is_ult: false,
                    base_eff_armor,
                    base_eff_mr,
                    cc_kind: 0,
                    cc_duration: 0.0,
                    amp_exempt: false,
                    ..Default::default()
                });
            }
            // Corki passive (`spellblade_bonus_true_ratio`): bonus true rider ON TOP of every Spellblade proc!
            if cfg.champ_spellblade_bonus_true_ratio > 0.0 {
                let rider_true = sb_raw_eff * cfg.champ_spellblade_bonus_true_ratio;
                events.push(InternalEvent {
                    time: proc_t,
                    raw: rider_true,
                    mitigated: rider_true,
                    dmg_type: DamageClass::True,
                    source_kind: 3,
                    source_id: 255 + pi as u32,
                    base_eff_armor,
                    base_eff_mr,
                    ..Default::default()
                });
            }
            // Dusk and Dawn double on-hit: triggers static item & champion on-hits one additional time per Spellblade proc
            if items.spellblade_double_on_hit != 0 {
                if items.flat_phys_on_hit > 0.0 {
                    let mit = mitigate_base(items.flat_phys_on_hit, DamageClass::Physical);
                    events.push(InternalEvent { time: proc_t, raw: items.flat_phys_on_hit, mitigated: mit, dmg_type: DamageClass::Physical, source_kind: 2, source_id: 260, base_eff_armor, base_eff_mr, ..Default::default() });
                }
                if items.flat_magic_on_hit > 0.0 {
                    let mit = mitigate_base(items.flat_magic_on_hit, DamageClass::Magic);
                    events.push(InternalEvent { time: proc_t, raw: items.flat_magic_on_hit, mitigated: mit, dmg_type: DamageClass::Magic, source_kind: 2, source_id: 261, base_eff_armor, base_eff_mr, ..Default::default() });
                }
                for sl in slots {
                    if sl.is_on_hit_passive != 0 && sl.on_hit_active_duration <= 0.0 && sl.on_hit_proc_cd <= 0.0 && sl.on_hit_raw > 0.0 {
                        let cls = dmg_class(sl.on_hit_dmg_type);
                        let mut raw = sl.on_hit_raw;
                        if sl.on_hit_crit_eff > 0.0 && crit_chance > 0.0 {
                            raw *= 1.0 + crit_chance * (eff_crit_mult - 1.0) * sl.on_hit_crit_eff;
                        }
                        let mit = mitigate_base(raw, cls);
                        events.push(InternalEvent { time: proc_t, raw, mitigated: mit, dmg_type: cls, source_kind: 2, source_id: 270 + sl.slot_id, base_eff_armor, base_eff_mr, ..Default::default() });
                    }
                }
            }
        }
    }

    // 6. Item burns & periodic auras (exact match for burns.py & ultimate_procs.py)
    let mut temp_lethality_windows: Vec<TempLethalityWindow> = Vec::new();
    let ult_cast_t = cast_times.iter().find(|&&(si, _)| slots[si].is_ultimate != 0).map(|&(_, t)| t);
    let r_cast_instances: i32 = slots
        .iter()
        .find(|sl| sl.is_ultimate != 0 && sl.is_passive == 0)
        .map(|sl| sl.cast_instances.max(1))
        .unwrap_or(1);
    let damaging_casts_count = cast_times
        .iter()
        .filter(|&&(si, _)| {
            let sl = &slots[si];
            let p_start = sl.parts_offset as usize;
            let p_end = (p_start + sl.parts_len as usize).min(parts.len());
            parts[p_start..p_end].iter().any(|p| p.amount > 0.0 || p.hp_scaled_kind != 0)
        })
        .count();
    let max_champ_dot_dur = slots.iter().map(|sl| sl.dot_duration).fold(0.0_f64, f64::max);
    let last_cast_t = cast_times.last().map(|&(_, t)| t).unwrap_or(0.0);

    for b in &items.burns[..(items.num_burns as usize).min(items.burns.len())] {
        if b.kind == 0 {
            continue;
        }
        let cls = dmg_class(b.damage_type);
        let interval = b.tick_interval.max(0.25);
        match b.kind {
            1 | 2 => {
                // Ability-triggered burn (Liandry / Blackfire / Fated Ashes)
                if damaging_casts_count == 0 {
                    continue;
                }
                let r_extra = if ult_cast_t.is_some() { (r_cast_instances - 1).max(0) as usize } else { 0 };
                let cast_spread = ((cast_times.len().saturating_sub(1) + r_extra) as f64) * 0.5;
                let mut dot_refresh_end = cast_spread.max(last_cast_t) + max_champ_dot_dur;
                if ult_cast_t.is_some() {
                    for ob in &items.burns[..(items.num_burns as usize).min(items.burns.len())] {
                        if ob.kind == 5 {
                            let r_start = cast_spread - (r_extra as f64) * 0.5;
                            dot_refresh_end = dot_refresh_end.max(r_start + ob.duration);
                        }
                    }
                }
                let mut eff_dur = dot_refresh_end + b.duration;
                if clip_end {
                    eff_dur = eff_dur.min(duration);
                }
                let mult = if eff_dur > b.duration { eff_dur / b.duration.max(EPS) } else { 1.0 };
                let total_raw = if b.kind == 1 {
                    (b.max_hp_ratio * target_max_hp) * mult
                } else {
                    (b.base + b.ap_ratio * live_ap) * mult
                };
                let ticks = ((eff_dur / interval).round() as usize).max(1);
                let per_raw = total_raw / (ticks as f64);
                let per_mit = mitigate_base(per_raw, cls);
                for ti in 0..ticks {
                    let tt = ((ti + 1) as f64) * interval;
                    if clip_end && tt > duration + EPS {
                        break;
                    }
                    events.push(InternalEvent {
                        time: tt,
                        raw: per_raw,
                        mitigated: per_mit,
                        dmg_type: cls,
                        source_kind: 4,
                        source_id: b.kind,
                        is_ability: false,
                        is_basic: false,
                        is_dot: true,
                        is_ult: false,
                        base_eff_armor,
                        base_eff_mr,
                        cc_kind: 0,
                        cc_duration: 0.0,
                        amp_exempt: false,
                        ..Default::default()
                    });
                }
            }
            3 => {
                // Immolate DPS (Bami's / Sunfire / Hollow Radiance)
                let dps = b.base + b.bonus_hp_ratio * stats.bonus_health;
                let total_raw = dps * duration;
                let ticks = ((duration / interval).floor() as usize).max(1);
                let per_raw = total_raw / (ticks as f64);
                let per_mit = mitigate_base(per_raw, cls);
                for ti in 0..ticks {
                    let tt = ((ti + 1) as f64) * interval;
                    events.push(InternalEvent {
                        time: tt,
                        raw: per_raw,
                        mitigated: per_mit,
                        dmg_type: cls,
                        source_kind: 4,
                        source_id: 3,
                        is_ability: false,
                        is_basic: false,
                        is_dot: true,
                        is_ult: false,
                        base_eff_armor,
                        base_eff_mr,
                        cc_kind: 0,
                        cc_duration: 0.0,
                        amp_exempt: false,
                        ..Default::default()
                    });
                }
            }
            4 => {
                // Periodic AoE (Unending Despair: fires every `interval` starting at `interval`)
                let raw = b.base + b.bonus_hp_ratio * stats.bonus_health;
                let mit = mitigate_base(raw, cls);
                let procs = if interval > 0.0 { (duration / interval).floor() as usize } else { 0 };
                for pi in 0..procs {
                    let tt = ((pi + 1) as f64) * interval;
                    events.push(InternalEvent {
                        time: tt,
                        raw,
                        mitigated: mit,
                        dmg_type: cls,
                        source_kind: 4,
                        source_id: 4,
                        is_ability: false,
                        is_basic: false,
                        is_dot: false,
                        is_ult: false,
                        base_eff_armor,
                        base_eff_mr,
                        cc_kind: 0,
                        cc_duration: 0.0,
                        amp_exempt: false,
                        ..Default::default()
                    });
                }
            }
            5 => {
                // Ultimate-triggered zone (Malignance / Zeke's) — exact match for ultimate_procs.py
                if let Some(ut) = ult_cast_t {
                    let r_dash_spread = ((r_cast_instances - 1).max(0) as f64) * 0.5;
                    let eff_dur = r_dash_spread + b.duration;
                    let mult = if b.duration > EPS { eff_dur / b.duration } else { 1.0 };
                    let total_raw = (b.base + b.ap_ratio * live_ap) * mult;
                    if b.mr_shred_flat > 0.0 {
                        // Malignance Hatefog MR shred applies to R, Hatefog, post-rotation procs (passive),
                        // and any magic event strictly after R's cast time (matching resists.py:56 ult_cast flag!)
                        let reduced_eff_mr = effective_resistance(ResistanceInput {
                            opening_res: cfg.target_mr - b.mr_shred_flat,
                            bonus_res: None,
                            flat_reduction: 0.0,
                            pct_reduction: 0.0,
                            pct_pen: eff_mpen_with_term,
                            pct_bonus_pen: 0.0,
                            flat_pen: stats.magic_penetration_flat,
                        });
                        let ult_ord = cast_times
                            .iter()
                            .find(|&&(si, _)| slots[si].is_ultimate != 0)
                            .map(|&(si, _)| si as u32)
                            .unwrap_or(0);
                        for ev in &mut events {
                            if ev.dmg_type == DamageClass::Magic {
                                // ability_rotation.py:253 marks ult_cast when R is walked in cast_order:
                                // slots before R keep base_mr across all casts; R, post-R slots, passives, and item procs use reduced_mr!
                                let post_ult = ev.is_ult
                                    || ev.source_kind != 0
                                    || ev.source_id >= 1000
                                    || ev.source_id >= ult_ord;
                                if post_ult {
                                    ev.mitigated = apply_resistance(ev.raw, reduced_eff_mr);
                                    ev.base_eff_mr = reduced_eff_mr;
                                }
                            }
                        }
                        let mit = apply_resistance(total_raw, reduced_eff_mr);
                        events.push(InternalEvent {
                            time: ut,
                            raw: total_raw,
                            mitigated: mit,
                            dmg_type: cls,
                            source_kind: 4,
                            source_id: 5,
                            is_ability: false,
                            is_basic: false,
                            is_dot: true,
                            is_ult: false,
                            base_eff_armor,
                            base_eff_mr: reduced_eff_mr,
                            ..Default::default()
                        });
                    } else {
                        let mit = mitigate_base(total_raw, cls);
                        events.push(InternalEvent {
                            time: ut,
                            raw: total_raw,
                            mitigated: mit,
                            dmg_type: cls,
                            source_kind: 4,
                            source_id: 5,
                            is_ability: false,
                            is_basic: false,
                            is_dot: true,
                            is_ult: false,
                            base_eff_armor,
                            base_eff_mr,
                            ..Default::default()
                        });
                    }
                }
            }
            _ => {}
        }
    }

    // 7. Cast / Hit Procs (Luden's, Stormsurge, Eclipse, Alternator, Zaz'Zak, Bastionbreaker)
    let hit_times: Vec<(f64, bool, u32)> = {
        let mut v: Vec<(f64, bool, u32)> = events
            .iter()
            .filter(|e| e.source_kind == 0 || e.source_kind == 1)
            .map(|e| (e.time, e.is_ability, e.source_id))
            .collect();
        v.sort_by(|a, b| a.0.total_cmp(&b.0).then_with(|| a.2.cmp(&b.2)));
        v
    };
    for p in &items.procs[..(items.num_procs as usize).min(items.procs.len())] {
        if p.kind == 0 {
            continue;
        }
        let cls = dmg_class(p.damage_type);
        let cd = effective_cooldown(p.cooldown.max(0.0), stats.item_haste);
        let raw = p.raw_damage + p.ap_ratio * live_ap + p.max_hp_ratio * target_max_hp;
        if raw <= 0.0 {
            continue;
        }
        match p.kind {
            1 | 4 => {
                // Cooldown-gated hit proc (Luden's / Alternator / Zaz'Zak / Bastionbreaker / Scout's Slingshot)
                let mut last_proc_t: Option<f64> = None;
                for &(ht, is_ab, src_id) in &hit_times {
                    if p.ability_only != 0 && !is_ab {
                        continue;
                    }
                    if let Some(lt) = last_proc_t {
                        if cd <= EPS {
                            break;
                        }
                        let mut elapsed = ht - lt;
                        if p.on_attack_cd_refund > 0.0 {
                            let attacks_between = swing_times.iter().filter(|&&st| st > lt + EPS && st <= ht + EPS).count();
                            elapsed += p.on_attack_cd_refund * (attacks_between as f64);
                        }
                        if elapsed + EPS < cd {
                            continue;
                        }
                    }
                    let mit = mitigate_base(raw, cls);
                    events.push(InternalEvent {
                        time: ht,
                        raw,
                        mitigated: mit,
                        dmg_type: cls,
                        source_kind: 5,
                        source_id: src_id,
                        is_ability: p.ability_only != 0,
                        is_basic: false,
                        is_dot: false,
                        is_ult: false,
                        base_eff_armor,
                        base_eff_mr,
                        cc_kind: 0,
                        cc_duration: 0.0,
                        amp_exempt: false,
                        ..Default::default()
                    });
                    last_proc_t = Some(ht);
                    if cd <= EPS {
                        break;
                    }
                }
            }
            2 => {
                // Eclipse: 2 separate non-DoT attacks or abilities within stack_window (2.0s), cooldown 6.0s
                let mut ec_hits: Vec<(f64, u32)> = Vec::new();
                for e in &events {
                    if e.source_kind == 1 {
                        ec_hits.push((e.time, e.source_id));
                    } else if e.source_kind == 0 && !e.is_dot {
                        let si = e.source_id as usize;
                        if si < slots.len() && slots[si].dot_duration > 0.0 {
                            continue;
                        }
                        let dup = ec_hits.iter().any(|&(t0, id0)| id0 == e.source_id && (t0 - e.time).abs() < 1e-4);
                        if !dup {
                            ec_hits.push((e.time, e.source_id));
                        }
                    }
                }
                ec_hits.sort_by(|a, b| a.0.total_cmp(&b.0).then_with(|| a.1.cmp(&b.1)));
                let mut ready_at = 0.0;
                let mut first_stack: Option<f64> = None;
                for &(ht, src_id) in &ec_hits {
                    if ht < ready_at - EPS {
                        continue;
                    }
                    match first_stack {
                        None => first_stack = Some(ht),
                        Some(fs) if ht - fs <= p.stack_window + EPS => {
                            let mit = mitigate_base(raw, cls);
                            events.push(InternalEvent {
                                time: ht,
                                raw,
                                mitigated: mit,
                                dmg_type: cls,
                                source_kind: 5,
                                source_id: src_id,
                                is_ability: false,
                                is_basic: false,
                                is_dot: false,
                                is_ult: false,
                                base_eff_armor,
                                base_eff_mr,
                                cc_kind: 0,
                                cc_duration: 0.0,
                                amp_exempt: false,
                                ..Default::default()
                            });
                            first_stack = None;
                            ready_at = ht + cd;
                        }
                        Some(_) => first_stack = Some(ht),
                    }
                }
            }
            3 => {
                // Stormsurge: fires once when cumulative damage >= threshold_ratio * target_max_hp
                let thresh = target_max_hp * p.damage_threshold_ratio.max(0.25);
                let total_so_far: f64 = events.iter().map(|e| e.mitigated).sum();
                if total_so_far >= thresh {
                    let trigger_t = hit_times.first().map(|x| x.0).unwrap_or(0.0);
                    let mit = mitigate_base(raw, cls);
                    events.push(InternalEvent {
                        time: trigger_t,
                        raw,
                        mitigated: mit,
                        dmg_type: cls,
                        source_kind: 5,
                        source_id: 999,
                        is_ability: true,
                        is_basic: false,
                        is_dot: false,
                        is_ult: false,
                        base_eff_armor,
                        base_eff_mr,
                        cc_kind: 0,
                        cc_duration: 0.0,
                        amp_exempt: false,
                        ..Default::default()
                    });
                }
            }
            _ => {}
        }
    }

    // 8. Muramana Shock on ability hits (cast_instances per damaging cast)
    if items.muramana_ability_raw > 0.0 {
        let mit = mitigate_base(items.muramana_ability_raw, DamageClass::Physical);
        for &(si, ct) in &cast_times {
            let sl = &slots[si];
            let p_start = sl.parts_offset as usize;
            let p_end = (p_start + sl.parts_len as usize).min(parts.len());
            if !parts[p_start..p_end].iter().any(|p| p.amount > 0.0 || p.hp_scaled_kind != 0) {
                continue;
            }
            let inst = sl.cast_instances.max(1);
            for _ in 0..inst {
                events.push(InternalEvent {
                    time: ct,
                    raw: items.muramana_ability_raw,
                    mitigated: mit,
                    dmg_type: DamageClass::Physical,
                    source_kind: 5,
                    source_id: 300,
                    is_ability: true,
                    is_basic: false,
                    is_dot: false,
                    is_ult: false,
                    base_eff_armor,
                    base_eff_mr,
                    cc_kind: 0,
                    cc_duration: 0.0,
                    amp_exempt: false,
                    ..Default::default()
                });
            }
        }
    }

    // 9. Active items (Hextech Rocketbelt, Gunblade, Ravenous/Profane/Stridebreaker/Tiamat, Titanic)
    if cfg.include_actives != 0 {
        for a in &items.actives[..(items.num_actives as usize).min(items.actives.len())] {
            let active_raw = a.raw_damage + a.total_ad_ratio * live_ad;
            if a.active == 0 || active_raw <= 0.0 {
                continue;
            }
            let cls = dmg_class(a.damage_type);
            let cd = effective_cooldown(a.cooldown.max(0.0), stats.item_haste);
            if a.is_auto_reset != 0 {
                // Auto-cooldown strike (Titanic Hydra): fires on swings separated by cooldown
                let mut ready = 0.0;
                for &st in &swing_times {
                    if st + EPS >= ready {
                        let mit = mitigate_base(active_raw, cls);
                        events.push(InternalEvent {
                            time: st,
                            raw: active_raw,
                            mitigated: mit,
                            dmg_type: cls,
                            source_kind: 6,
                            source_id: 401,
                            is_ability: false,
                            is_basic: false,
                            is_dot: false,
                            is_ult: false,
                            base_eff_armor,
                            base_eff_mr,
                            ..Default::default()
                        });
                        ready = st + cd;
                    }
                }
                continue;
            }
            // Item actives fire ONCE per fight at max(damaging_cast_times) (actives.py:12-30)
            let tt = last_cast_t;
            let raw = active_raw;
            let mit = mitigate_base(raw, cls);
            events.push(InternalEvent {
                time: tt,
                raw,
                mitigated: mit,
                dmg_type: cls,
                source_kind: 6,
                source_id: 400,
                is_ability: false,
                is_basic: false,
                is_dot: false,
                is_ult: false,
                base_eff_armor,
                base_eff_mr,
                cc_kind: 0,
                cc_duration: 0.0,
                amp_exempt: false,
                ..Default::default()
            });
        }
    }

    // 10. First-auto / charged strikes (Dead Man's Plate, Heartsteel, RFC, Statikk, Stormrazor, Voltaic)
    for fa in &items.first_autos[..(items.num_first_autos as usize).min(items.first_autos.len())] {
        if fa.active == 0 {
            continue;
        }
        let mut proc_times_fa: Vec<f64> = Vec::new();
        let mut ability_consumed = false;
        if fa.energized_ability_trigger != 0 && damaging_casts_count > 0 {
            let first_ab_t = events
                .iter()
                .filter(|e| e.source_kind == 0 && e.source_id < 1000 && e.mitigated > 0.0)
                .map(|e| e.time)
                .fold(f64::INFINITY, f64::min);
            if first_ab_t.is_finite() {
                proc_times_fa.push(first_ab_t);
                ability_consumed = true;
            }
        }
        if fa.energized_max_stacks > 0 && !swing_times.is_empty() {
            let mut stacks = if ability_consumed { 0 } else { fa.energized_max_stacks };
            for &st in &swing_times {
                if stacks >= fa.energized_max_stacks {
                    proc_times_fa.push(st);
                    stacks = 0;
                } else {
                    stacks += fa.energized_attack_stacks.max(1);
                    if stacks >= fa.energized_max_stacks {
                        proc_times_fa.push(st);
                        stacks = 0;
                    }
                }
            }
        } else if !ability_consumed && !swing_times.is_empty() {
            proc_times_fa.push(swing_times[0]);
        }
        for tt in proc_times_fa {
            if fa.temp_lethality > 0.0 && fa.temp_lethality_duration > 0.0 {
                temp_lethality_windows.push(TempLethalityWindow {
                    start: tt,
                    end: tt + fa.temp_lethality_duration,
                    amount: fa.temp_lethality,
                });
            }
            let cls = dmg_class(fa.damage_type);
            if fa.cur_hp_ratio > 0.0 {
                // Deferred current-HP evaluation at exact chronological proc time (e.g., Voltaic Cyclosword!)
                let init_raw = (fa.raw_damage + fa.cur_hp_ratio * target_max_hp).min(if fa.cap > 0.0 { fa.cap } else { f64::INFINITY });
                let mit = mitigate_base(init_raw, cls);
                events.push(InternalEvent {
                    time: tt,
                    raw: init_raw,
                    mitigated: mit,
                    dmg_type: cls,
                    source_kind: 2,
                    source_id: 500,
                    is_ability: false,
                    is_basic: false,
                    is_dot: false,
                    is_ult: false,
                    base_eff_armor,
                    base_eff_mr,
                    hp_scaled_kind: 20,
                    hp_scaled_base: fa.raw_damage,
                    hp_scaled_ratio: fa.cur_hp_ratio,
                    hp_scaled_cap: fa.cap,
                    crit_mult_factor: 1.0,
                    ..Default::default()
                });
            } else {
                let mut raw = fa.raw_damage;
                if fa.cap > 0.0 {
                    raw = raw.min(fa.cap);
                }
                if raw > 0.0 {
                    let mit = mitigate_base(raw, cls);
                    events.push(InternalEvent {
                        time: tt,
                        raw,
                        mitigated: mit,
                        dmg_type: cls,
                        source_kind: 2,
                        source_id: 500,
                        is_ability: false,
                        is_basic: false,
                        is_dot: false,
                        is_ult: false,
                        base_eff_armor,
                        base_eff_mr,
                        cc_kind: 0,
                        cc_duration: 0.0,
                        amp_exempt: false,
                        ..Default::default()
                    });
                }
            }
        }
    }

    // 11. Keystones (Hail of Blades true damage, Lethal Tempo bolts, Electrocute, Comet, Aery, Grasp, Dark Harvest)
    if runes.keystone_kind == 10 && !hail_active_indices.is_empty() {
        // Hail of Blades: bonus true damage using LIVE bonus AD & AP (post champion stat buffs!)
        let hob_raw = runes.ks_raw + runes.ks_bonus_ad_ratio * live_bonus_ad + runes.ks_ap_ratio * live_ap;
        if hob_raw > 0.0 {
            let cls = dmg_class(runes.ks_dmg_type);
            let mit = mitigate_base(hob_raw, cls);
            for &idx in &hail_active_indices {
                if let Some(&st) = swing_times.get(idx) {
                    events.push(InternalEvent {
                        time: st,
                        raw: hob_raw,
                        mitigated: mit,
                        dmg_type: cls,
                        source_kind: 7,
                        source_id: 10,
                        is_ability: false,
                        is_basic: false,
                        is_dot: false,
                        is_ult: false,
                        base_eff_armor,
                        base_eff_mr,
                        ..Default::default()
                    });
                }
            }
        }
    } else if runes.keystone_kind == 11 && runes.ks_bolt_raw > 0.0 && !lethal_bolt_indices.is_empty() {
        // Lethal Tempo adaptive bolt on attacks at max stacks (6)
        let cls = dmg_class(runes.ks_dmg_type);
        let max_bonus_as = live_bonus_as + (runes.ks_max_stacks as f64) * runes.ks_bonus_as_pct;
        let raw = runes.ks_bolt_raw * (1.0 + runes.ks_bolt_as_scale * max_bonus_as);
        let mit = if cfg.lethal_bolt_unmitigated != 0 { raw } else { mitigate_base(raw, cls) };
        for &idx in &lethal_bolt_indices {
            if let Some(&st) = swing_times.get(idx) {
                events.push(InternalEvent {
                    time: st,
                    raw,
                    mitigated: mit,
                    dmg_type: cls,
                    source_kind: 7,
                    source_id: 11,
                    is_ability: false,
                    is_basic: false,
                    is_dot: false,
                    is_ult: false,
                    base_eff_armor,
                    base_eff_mr,
                    ..Default::default()
                });
            }
        }
    } else if runes.keystone_kind == 1 && runes.ks_raw > 0.0 && !hit_times.is_empty() {
        // Electrocute: requires 3 distinct damaging hits within a 3.0s window
        let cls = dmg_class(runes.ks_dmg_type);
        let mit = mitigate_base(runes.ks_raw, cls);
        let cd = if runes.ks_cooldown > 0.0 { runes.ks_cooldown } else { f64::INFINITY };
        let mut next_t = -1.0_f64;
        let mut win: Vec<f64> = Vec::new();
        for &(ht, _, _) in &hit_times {
            if ht + EPS < next_t {
                continue;
            }
            win.retain(|&wt| ht - wt <= 3.0 + EPS);
            win.push(ht);
            if win.len() >= 3 {
                events.push(InternalEvent {
                    time: ht,
                    raw: runes.ks_raw,
                    mitigated: mit,
                    dmg_type: cls,
                    source_kind: 7,
                    source_id: 1,
                    base_eff_armor,
                    base_eff_mr,
                    ..Default::default()
                });
                win.clear();
                next_t = ht + cd;
                if one_rot {
                    break;
                }
            }
        }
    } else if matches!(runes.keystone_kind, 3 | 4 | 8) && runes.ks_raw > 0.0 && !hit_times.is_empty() {
        let cls = dmg_class(runes.ks_dmg_type);
        let mit = mitigate_base(runes.ks_raw, cls);
        let cd = if runes.ks_cooldown > 0.0 { runes.ks_cooldown } else { f64::INFINITY };
        let mut next_t = -1.0_f64;
        for &(ht, is_ab, _) in &hit_times {
            if runes.keystone_kind == 3 && !is_ab {
                continue;
            }
            if ht + EPS >= next_t {
                events.push(InternalEvent {
                    time: ht,
                    raw: runes.ks_raw,
                    mitigated: mit,
                    dmg_type: cls,
                    source_kind: 7,
                    source_id: runes.keystone_kind,
                    base_eff_armor,
                    base_eff_mr,
                    ..Default::default()
                });
                next_t = ht + cd;
                if one_rot {
                    break;
                }
            }
        }
    } else if runes.keystone_kind == 6 && runes.ks_raw > 0.0 && swing_times.len() >= 3 {
        // Press the Attack: 3rd auto attack triggers adaptive burst
        let cls = dmg_class(runes.ks_dmg_type);
        let mit = mitigate_base(runes.ks_raw, cls);
        events.push(InternalEvent {
            time: swing_times[2],
            raw: runes.ks_raw,
            mitigated: mit,
            dmg_type: cls,
            source_kind: 7,
            source_id: 6,
            base_eff_armor,
            base_eff_mr,
            ..Default::default()
        });
    } else if runes.keystone_kind == 9 && runes.ks_raw > 0.0 {
        // Aftershock: magic burst 2.5s after first immobilize
        if let Some(cc_t) = events.iter().filter(|e| e.cc_kind != 0).map(|e| e.time).reduce(f64::min) {
            let det_t = cc_t + 2.5;
            if !clip_end || det_t <= duration + EPS {
                let mit = mitigate_base(runes.ks_raw, DamageClass::Magic);
                events.push(InternalEvent {
                    time: det_t,
                    raw: runes.ks_raw,
                    mitigated: mit,
                    dmg_type: DamageClass::Magic,
                    source_kind: 7,
                    source_id: 9,
                    base_eff_armor,
                    base_eff_mr,
                    ..Default::default()
                });
            }
        }
    } else if runes.keystone_kind == 13 && runes.ks_raw > 0.0 {
        // Deathfire Touch: magic DoT on first ability hit
        if let Some(&(ht, _, _)) = hit_times.iter().find(|&&(_, is_ab, _)| is_ab) {
            let mit = mitigate_base(runes.ks_raw, DamageClass::Magic);
            events.push(InternalEvent {
                time: ht,
                raw: runes.ks_raw,
                mitigated: mit,
                dmg_type: DamageClass::Magic,
                source_kind: 7,
                source_id: 13,
                is_dot: true,
                base_eff_armor,
                base_eff_mr,
                ..Default::default()
            });
        }
    }
    // Minor rune procs (Sudden Impact, Cheap Shot, Scorch)
    if runes.sudden_impact_raw > 0.0 && !hit_times.is_empty() {
        let cd = if runes.sudden_impact_cd > 0.0 { runes.sudden_impact_cd } else { f64::INFINITY };
        let mut next_t = -1.0_f64;
        for &(ht, _, _) in &hit_times {
            if ht + EPS >= next_t {
                events.push(InternalEvent {
                    time: ht,
                    raw: runes.sudden_impact_raw,
                    mitigated: runes.sudden_impact_raw,
                    dmg_type: DamageClass::True,
                    source_kind: 7,
                    source_id: 20,
                    base_eff_armor,
                    base_eff_mr,
                    ..Default::default()
                });
                next_t = ht + cd;
                if one_rot {
                    break;
                }
            }
        }
    }
    if runes.cheap_shot_raw > 0.0 {
        if let Some(cc_t) = events.iter().filter(|e| e.cc_kind != 0).map(|e| e.time).reduce(f64::min) {
            if let Some(&(ht, _, _)) = hit_times.iter().find(|&&(t, _, _)| t >= cc_t - EPS) {
                events.push(InternalEvent {
                    time: ht,
                    raw: runes.cheap_shot_raw,
                    mitigated: runes.cheap_shot_raw,
                    dmg_type: DamageClass::True,
                    source_kind: 7,
                    source_id: 21,
                    base_eff_armor,
                    base_eff_mr,
                    ..Default::default()
                });
            }
        }
    }
    if runes.scorch_raw > 0.0 {
        let cd = if runes.scorch_cd > 0.0 { runes.scorch_cd } else { f64::INFINITY };
        let mut next_t = -1.0_f64;
        for &(ht, is_ab, _) in &hit_times {
            if !is_ab {
                continue;
            }
            if ht + EPS >= next_t {
                let det = ht + 1.0;
                if !clip_end || det <= duration + EPS {
                    let mit = mitigate_base(runes.scorch_raw, DamageClass::Magic);
                    events.push(InternalEvent {
                        time: det,
                        raw: runes.scorch_raw,
                        mitigated: mit,
                        dmg_type: DamageClass::Magic,
                        source_kind: 7,
                        source_id: 22,
                        base_eff_armor,
                        base_eff_mr,
                        ..Default::default()
                    });
                }
                next_t = ht + cd;
                if one_rot {
                    break;
                }
            }
        }
    }

    // 12. Sort events chronologically with exact phase ordering:
    // cast abilities & cast procs (0) -> autos/on-hits/spellblade (1) -> passives/burns/actives (2)
    let phase_rank = |e: &InternalEvent| -> u8 {
        if (e.source_kind == 0 && e.source_id < 1000) || e.source_kind == 5 {
            0
        } else if matches!(e.source_kind, 1 | 2 | 3) {
            1
        } else {
            2
        }
    };
    events.sort_by(|a, b| {
        a.time
            .total_cmp(&b.time)
            .then_with(|| phase_rank(a).cmp(&phase_rank(b)))
            .then_with(|| a.source_id.cmp(&b.source_id))
            .then_with(|| a.source_kind.cmp(&b.source_kind))
    });

    // Single-pass live HP-scaled + resistance shred + per-event amplifier evaluation
    // Bloodletter's Curse accrues in cast_order (ability_rotation.py:263), NOT chronological order!
    let mut bl_slot_stacks: Vec<i32> = vec![0; slots.len()];
    let mut bl_final_stacks = 0i32;
    if items.bloodletter_max_stacks > 0 && items.bloodletter_pct_per_stack > 0.0 {
        for (ord_i, sl) in slots.iter().enumerate() {
            if sl.is_passive != 0 {
                continue;
            }
            let was_cast = cast_times.iter().any(|&(si, _)| si == ord_i);
            let p_start = sl.parts_offset as usize;
            let p_end = (p_start + sl.parts_len as usize).min(parts.len());
            let has_magic = parts[p_start..p_end].iter().any(|p| dmg_class(p.damage_type) == DamageClass::Magic);
            if was_cast && has_magic {
                bl_final_stacks = (bl_final_stacks + 1).min(items.bloodletter_max_stacks);
            }
            bl_slot_stacks[ord_i] = bl_final_stacks;
        }
    }
    // Pre-collect untimed earlier-slot totals (Akshan Q -> R) & full earlier-slot totals (Kai'Sa W/Q -> R post_hit_proc!)
    let mut untimed_events_all: Vec<(u32, f64, f64)> = Vec::new(); // (source_id, time, mitigated)
    let mut all_slot_events_mit: Vec<(u32, f64)> = Vec::new(); // (source_id, mitigated)
    for ev in &events {
        if ev.source_kind == 0 && ev.source_id < 1000 && ev.hp_scaled_kind == 0 {
            all_slot_events_mit.push((ev.source_id, ev.mitigated));
            if ev.is_untimed {
                untimed_events_all.push((ev.source_id, ev.time, ev.mitigated));
            }
        }
    }
    let mut landed_ledger: Vec<(u32, u32, f64, f64, bool)> = Vec::with_capacity(64); // (source_id, cast_seq, time, mitigated, is_untimed)
    let mut hp_part_cache: Vec<(u32, f64)> = Vec::new(); // (hp_part_id, evaluated_raw)
    let mut same_cast_hp_mit: Vec<(u32, u32, f64)> = Vec::new(); // (cast_seq, hp_part_id, mitigated)
    let mut all_landed_dmg = 0.0;
    let mut prev_t = f64::NEG_INFINITY;
    let mut all_before_t = 0.0;
    let mut first_ability_ord: Option<u32> = None;
    let mut first_ability_damage = 0.0;
    let mut first_spellblade_time: Option<f64> = None;
    let mut immobilize_times: Vec<f64> = Vec::new();

    for ev in &mut events {
        if ev.time > prev_t + EPS {
            all_before_t = all_landed_dmg;
            prev_t = ev.time;
        }
        // Deferred chronological HP-scaled evaluation (exact match for ability_rotation.py:_landed_by + cast_parts.py:65-73)
        if ev.hp_scaled_kind != 0 {
            let new_raw = if ev.hp_part_id != 0 {
                if let Some(&(_, cached_raw)) = hp_part_cache.iter().find(|&&(pid, _)| pid == ev.hp_part_id) {
                    cached_raw
                } else {
                    let eval_t = ev.hp_eval_time;
                    let earlier_hp_in_cast: f64 = same_cast_hp_mit
                        .iter()
                        .filter(|&&(cseq, pid, _)| cseq == ev.cast_seq && pid < ev.hp_part_id)
                        .map(|x| x.2)
                        .sum();
                    let prior = if ev.source_id >= 1000 {
                        // post_hit_proc (Kai'Sa R passive_plasma): sees total damage of all strictly earlier cast slots + prior proc parts!
                        let parent_ord = ev.source_id - 1000;
                        let earlier_slots_sum: f64 = all_slot_events_mit
                            .iter()
                            .filter(|&&(sid, _)| sid < parent_ord)
                            .map(|x| x.1)
                            .sum();
                        earlier_slots_sum + ev.same_cast_prior_mit + earlier_hp_in_cast
                    } else {
                        let ledger_sum: f64 = landed_ledger
                            .iter()
                            .filter(|&&(sid, cseq, lt, _, untimed)| {
                                (sid < ev.source_id || (sid == ev.source_id && cseq < ev.cast_seq))
                                    && (untimed || lt < eval_t - EPS)
                            })
                            .map(|x| x.3)
                            .sum();
                        let future_untimed_sum: f64 = untimed_events_all
                            .iter()
                            .filter(|&&(sid, ut, _)| sid < ev.source_id && ut > ev.time + EPS)
                            .map(|x| x.2)
                            .sum();
                        ledger_sum + future_untimed_sum + ev.same_cast_prior_mit + earlier_hp_in_cast
                    };
                    let cur_hp_now = (cfg.target_health - prior).max(0.0);
                    let missing_ratio = if target_max_hp > 0.0 {
                        ((target_max_hp - cur_hp_now) / target_max_hp).clamp(0.0, 1.0)
                    } else {
                        0.0
                    };
                    let hits_mult = ev.hp_part_hits.max(1) as f64;
                    let r = match ev.hp_scaled_kind {
                        1 => {
                            let eff_r = if ev.hp_scaled_cap > 0.0 {
                                missing_ratio.min(ev.hp_scaled_cap)
                            } else {
                                missing_ratio
                            };
                            (ev.hp_scaled_base + ev.hp_scaled_ratio * eff_r).max(0.0) * ev.crit_mult_factor * hits_mult
                        }
                        2 => {
                            let val = (ev.hp_scaled_base + ev.hp_scaled_ratio * missing_ratio).max(ev.hp_scaled_cap);
                            val.max(0.0) * ev.crit_mult_factor * hits_mult
                        }
                        3 => {
                            let val = if missing_ratio >= ev.hp_scaled_cap - EPS {
                                ev.hp_scaled_step_val
                            } else {
                                ev.hp_scaled_base + ev.hp_scaled_ratio * missing_ratio
                            };
                            val.max(0.0) * ev.crit_mult_factor * hits_mult
                        }
                        _ => ev.raw,
                    };
                    hp_part_cache.push((ev.hp_part_id, r));
                    r
                }
            } else {
                let prior = match ev.hp_scaled_kind {
                    10 => landed_ledger.iter().filter(|&&(_, _, lt, _, _)| lt < ev.time - EPS).map(|x| x.3).sum::<f64>(),
                    20 => all_before_t,
                    _ => 0.0,
                };
                let cur_hp_now = (cfg.target_health - prior).max(0.0);
                let missing_ratio = if target_max_hp > 0.0 {
                    ((target_max_hp - cur_hp_now) / target_max_hp).clamp(0.0, 1.0)
                } else {
                    0.0
                };
                match ev.hp_scaled_kind {
                    10 => (ev.hp_scaled_base * (1.0 + ev.hp_scaled_ratio * missing_ratio)).max(0.0),
                    20 => {
                        let r = (ev.hp_scaled_base + ev.hp_scaled_ratio * cur_hp_now).max(0.0);
                        if ev.hp_scaled_cap > 0.0 { r.min(ev.hp_scaled_cap) } else { r }
                    }
                    _ => ev.raw,
                }
            };
            ev.raw = new_raw;
            ev.mitigated = mitigate_base(new_raw, ev.dmg_type);
        }
        if ev.dmg_type != DamageClass::True && !(ev.source_kind == 7 && ev.source_id == 11 && cfg.lethal_bolt_unmitigated != 0) {
            // Collect live champion shred windows & temporary lethality active at ev.time
            let mut flat_red = 0.0;
            let mut pct_red = if ev.dmg_type == DamageClass::Physical { bc_base_red } else { 0.0 };
            let mut extra_flat_pen = 0.0;
            let mut seen_non_ramp_ords: u64 = 0;
            for sw in &shred_windows {
                if sw.exclude_self && ev.source_kind == 0 && ev.source_id == sw.source_ord {
                    continue;
                }
                let after_shred = ev.time > sw.start + EPS
                    || ((ev.time - sw.start).abs() <= EPS && (ev.source_kind != 0 || ev.source_id > sw.source_ord));
                if after_shred && ev.time <= sw.end + EPS {
                    if !sw.is_ramp && sw.source_ord < 64 {
                        let bit = 1u64 << sw.source_ord;
                        if (seen_non_ramp_ords & bit) != 0 {
                            continue;
                        }
                        seen_non_ramp_ords |= bit;
                    }
                    if ev.dmg_type == DamageClass::Physical {
                        flat_red += sw.armor_flat;
                        pct_red = 1.0 - (1.0 - pct_red) * (1.0 - sw.armor_pct);
                    } else {
                        flat_red += sw.mr_flat;
                        pct_red = 1.0 - (1.0 - pct_red) * (1.0 - sw.mr_pct);
                    }
                }
            }
            if ev.dmg_type == DamageClass::Magic && items.bloodletter_max_stacks > 0 && bl_final_stacks > 0 {
                let st_for_ev = if ev.source_kind == 0 && (ev.source_id as usize) < bl_slot_stacks.len() {
                    bl_slot_stacks[ev.source_id as usize]
                } else {
                    bl_final_stacks
                };
                if st_for_ev > 0 {
                    let bl_pct = (st_for_ev as f64) * items.bloodletter_pct_per_stack;
                    pct_red = 1.0 - (1.0 - pct_red) * (1.0 - bl_pct);
                }
            }
            if ev.dmg_type == DamageClass::Physical {
                for tl in &temp_lethality_windows {
                    let in_tl = (ev.time > tl.start + EPS || (ev.source_kind == 2 && ev.source_id >= 500))
                        && ev.time <= tl.end + EPS;
                    if in_tl {
                        extra_flat_pen += tl.amount;
                    }
                }
            }
            let has_dynamic_shred = flat_red > 0.0
                || (ev.dmg_type == DamageClass::Magic && pct_red > 0.0)
                || (ev.dmg_type == DamageClass::Physical && (pct_red > bc_base_red + EPS || extra_flat_pen > 0.0));
            if has_dynamic_shred {
                let eff_res = if ev.dmg_type == DamageClass::Physical {
                    effective_resistance(ResistanceInput {
                        opening_res: cfg.target_armor,
                        bonus_res: Some(cfg.target_bonus_armor),
                        flat_reduction: flat_red,
                        pct_reduction: pct_red,
                        pct_pen: eff_armor_pen_with_term,
                        pct_bonus_pen: eff_armor_pen_bonus_pct,
                        flat_pen: stats.flat_armor_penetration + extra_flat_pen,
                    })
                } else {
                    effective_resistance(ResistanceInput {
                        opening_res: cfg.target_mr,
                        bonus_res: None,
                        flat_reduction: flat_red,
                        pct_reduction: pct_red,
                        pct_pen: eff_mpen_with_term,
                        pct_bonus_pen: 0.0,
                        flat_pen: stats.magic_penetration_flat,
                    })
                };
                ev.mitigated = apply_resistance(ev.raw, eff_res);
            }
        }

        // Per-event part amplifiers (Actualizer applies to ALL ability damage including True; Abyssal to Magic; Axiom to Ult)
        if !ev.amp_exempt {
            let mut mult = 1.0;
            if ev.dmg_type == DamageClass::Magic && items.abyssal_magic_amp > 0.0 {
                mult *= 1.0 + items.abyssal_magic_amp;
            }
            if ev.is_ability && ev.source_id < 1000 && items.actualizer_ability_amp > 0.0 && ev.time < items.actualizer_dur - EPS {
                mult *= 1.0 + items.actualizer_ability_amp;
            }
            if ev.is_ult && runes.axiom_ult_amp > 0.0 {
                mult *= 1.0 + runes.axiom_ult_amp;
            }
            ev.mitigated *= mult;
        }
        // Track first damaging ability (for Horizon Focus), first spellblade (for Bloodsong), and immobilizes (for Imperial Mandate)
        if ev.source_kind == 0 && ev.source_id < 1000 {
            if ev.mitigated > 0.0 {
                match first_ability_ord {
                    None => {
                        first_ability_ord = Some(ev.source_id);
                        first_ability_damage += ev.mitigated;
                    }
                    Some(ord) if ord == ev.source_id && ev.time <= EPS => {
                        first_ability_damage += ev.mitigated;
                    }
                    _ => {}
                }
            }
            landed_ledger.push((ev.source_id, ev.cast_seq, ev.time, ev.mitigated, ev.is_untimed));
        }
        if ev.source_kind == 0 && ev.hp_part_id != 0 {
            same_cast_hp_mit.push((ev.cast_seq, ev.hp_part_id, ev.mitigated));
        }
        if ev.source_kind == 3 && first_spellblade_time.is_none() {
            first_spellblade_time = Some(ev.time);
        }
        if ev.cc_kind != 0 {
            immobilize_times.push(ev.time);
        }
        all_landed_dmg += ev.mitigated;
    }

    // 12b. Exact independent DecayingTarget passes for champion HP-scaled on-hits (Viego Q, Camille R, Samira P)
    // and swing Kraken Slayer procs (matching on_hit_layering.py:177-190, 342-350 & decaying_health_walk.py:99-145)
    if !swing_times.is_empty() {
        let has_champ_hp_oh = slots.iter().any(|sl| {
            sl.is_on_hit_passive != 0
                && sl.on_hit_proc_cd <= 0.0
                && (sl.on_hit_cur_hp_ratio > 0.0 || sl.on_hit_missing_hp_amp > 0.0)
        });
        if items.kraken_base_damage > 0.0 || has_champ_hp_oh {
            let n_sw_f = swing_times.len() as f64;
            let auto_oh_eff = if cfg.champ_auto_on_hit_eff > 0.0 { cfg.champ_auto_on_hit_eff } else { 1.0 };
            let auto_dmg_per_hit: f64 = events
                .iter()
                .filter(|e| e.source_kind == 1 && e.source_id < 800)
                .map(|e| e.mitigated)
                .sum::<f64>()
                / n_sw_f;
            // Exact static_on_hit_per_hit from on_hit_layering.py:177-190, 342-350
            let mut static_oh_per_hit: f64 = events
                .iter()
                .filter(|e| e.source_kind == 2 && matches!(e.source_id, 100 | 101 | 102 | 103))
                .map(|e| e.mitigated)
                .sum::<f64>()
                / n_sw_f;
            for sl in slots {
                if sl.is_on_hit_passive == 0
                    || sl.on_hit_raw <= 0.0
                    || sl.on_hit_proc_cd > 0.0
                    || sl.on_hit_active_duration > 0.0
                    || sl.on_hit_missing_hp_amp > 0.0
                    || sl.on_hit_cur_hp_ratio > 0.0
                    || (sl.armed_flags & 64) != 0
                {
                    continue;
                }
                let cls = dmg_class(sl.on_hit_dmg_type);
                let crit_f = if sl.on_hit_crit_eff > 0.0 && crit_chance > 0.0 {
                    1.0 + crit_chance * (eff_crit_mult - 1.0) * sl.on_hit_crit_eff
                } else {
                    1.0
                };
                if sl.on_hit_max_procs > 0 || sl.armed_active != 0 || sl.on_hit_ramping != 0 || sl.on_hit_stack_ramp_per > 0.0 {
                    let slot_tot: f64 = events
                        .iter()
                        .filter(|e| e.source_kind == 2 && e.source_id == sl.slot_id)
                        .map(|e| e.mitigated)
                        .sum();
                    static_oh_per_hit += slot_tot / n_sw_f;
                } else {
                    static_oh_per_hit += mitigate_base(sl.on_hit_raw * crit_f * auto_oh_eff, cls);
                }
            }
            // Independent DecayingTarget pass for champion HP-scaled on-hits (Viego Q, Camille R, Samira P)
            for sl in slots {
                if sl.is_on_hit_passive == 0
                    || sl.on_hit_proc_cd > 0.0
                    || (sl.on_hit_cur_hp_ratio <= 0.0 && sl.on_hit_missing_hp_amp <= 0.0)
                {
                    continue;
                }
                let mut ch_hp = target_max_hp;
                for si in 0..swing_times.len() {
                    for ev in &mut events {
                        if ev.source_kind == 2 && ev.source_id == sl.slot_id && ev.cast_seq == si as u32 {
                            let mult = if ev.raw > EPS { ev.mitigated / ev.raw } else { resist_multiplier(base_eff_armor) };
                            let mut raw = if sl.on_hit_cur_hp_ratio > 0.0 {
                                (sl.on_hit_cur_hp_ratio * ch_hp).max(sl.on_hit_min_dmg)
                            } else {
                                let mf = if target_max_hp > 0.0 {
                                    ((target_max_hp - ch_hp) / target_max_hp).clamp(0.0, 1.0)
                                } else {
                                    1.0
                                };
                                sl.on_hit_raw * (1.0 + sl.on_hit_missing_hp_amp * mf)
                            };
                            raw *= auto_oh_eff;
                            if sl.on_hit_crit_eff > 0.0 && crit_chance > 0.0 {
                                raw *= 1.0 + crit_chance * (eff_crit_mult - 1.0) * sl.on_hit_crit_eff;
                            }
                            ev.raw = raw;
                            ev.mitigated = raw * mult;
                            ch_hp = (ch_hp - ev.mitigated).max(0.0);
                        }
                    }
                    ch_hp = (ch_hp - (auto_dmg_per_hit + static_oh_per_hit)).max(0.0);
                }
            }
            // Exact post-Section-12 evaluation for ability Kraken Slayer procs (source_id == 104, e.g. Viego R!)
            if items.kraken_base_damage > 0.0 {
                let b_amp = 1.0 + items.hexoptics_amp;
                let ab_totals: Vec<(u32, f64)> = events
                    .iter()
                    .filter(|e| e.source_kind == 0 && e.source_id < 1000)
                    .map(|e| (e.source_id, e.mitigated))
                    .collect();
                let mut k_ab_dealt = 0.0;
                for ev in &mut events {
                    if ev.source_kind == 2 && ev.source_id == 104 {
                        let csi = ev.cast_seq;
                        let eff = if ev.crit_mult_factor > 0.0 { ev.crit_mult_factor } else { 1.0 };
                        let ar_mult = if ev.raw > EPS { ev.mitigated / ev.raw } else { resist_multiplier(base_eff_armor) };
                        let prior_dealt: f64 = ab_totals.iter().filter(|&&(sid, _)| sid <= csi).map(|x| x.1).sum();
                        let hp_now = (target_max_hp - prior_dealt - k_ab_dealt).max(0.0);
                        let missing_frac = if target_max_hp > 0.0 {
                            ((target_max_hp - hp_now) / target_max_hp).clamp(0.0, 1.0)
                        } else {
                            0.0
                        };
                        ev.raw = items.kraken_base_damage * (1.0 + items.kraken_missing_hp_amp_max * missing_frac) * eff * b_amp;
                        ev.mitigated = ev.raw * ar_mult;
                        k_ab_dealt += ev.mitigated;
                    }
                }
            }
            // Exact DecayingTarget pass for swing Kraken Slayer procs (source_id == 114)
            if items.kraken_base_damage > 0.0 {
                let b_amp = 1.0 + items.hexoptics_amp;
                let mut k_hp = target_max_hp;
                for si in 0..swing_times.len() {
                    for ev in &mut events {
                        if ev.source_kind == 2 && ev.source_id == 114 && ev.cast_seq == si as u32 {
                            let ar_mult = if ev.raw > EPS { ev.mitigated / ev.raw } else { resist_multiplier(base_eff_armor) };
                            let missing_frac = if target_max_hp > 0.0 {
                                ((target_max_hp - k_hp) / target_max_hp).clamp(0.0, 1.0)
                            } else {
                                0.0
                            };
                            ev.raw = items.kraken_base_damage * (1.0 + items.kraken_missing_hp_amp_max * missing_frac) * auto_oh_eff * b_amp;
                            ev.mitigated = ev.raw * ar_mult;
                            k_hp = (k_hp - ev.mitigated).max(0.0);
                        }
                    }
                    k_hp = (k_hp - (auto_dmg_per_hit + static_oh_per_hit)).max(0.0);
                }
            }
        }
    }

    // 13. Live ShieldPools + Shadowflame Cinderbloom + Coup/CutDown + Collector Execute Walk
    let mut pools = ShieldPools::new(cfg.target_health.max(0.0), target_max_hp);
    let td = &cfg.target_defenses;
    let sr_mult = if items.shield_reaver_mult > 0.0 && items.shield_reaver_mult < 1.0 {
        items.shield_reaver_mult
    } else {
        1.0
    };
    pools.magic_shield = td.magic_shield.max(0.0) * sr_mult;
    pools.physical_shield = td.physical_shield.max(0.0) * sr_mult;
    pools.general_shield = td.general_shield.max(0.0) * sr_mult;
    if td.threshold_shield_amount > 0.0 {
        pools.threshold_shield = Some(ThresholdShield {
            amount: td.threshold_shield_amount * sr_mult,
            health_threshold: target_max_hp * td.threshold_shield_health_ratio,
            duration: td.threshold_shield_duration,
            kind: if td.threshold_shield_damage_type == 1 {
                ShieldPoolKind::Magic
            } else {
                ShieldPoolKind::General
            },
            triggered: false,
        });
    }
    if td.threshold_health_bonus > 0.0 {
        pools.threshold_health = Some(ThresholdHealth {
            bonus: td.threshold_health_bonus,
            heal: td.threshold_health_heal,
            health_ratio: td.threshold_health_ratio,
            duration: td.threshold_health_duration,
            triggered: false,
            expires_at: None,
            expired: false,
        });
    }

    let mut total_damage = 0.0;
    let mut ability_damage = 0.0;
    let mut auto_damage = 0.0;
    let mut shadowflame_bonus = 0.0;
    let mut execute_damage = 0.0;
    let mut coup_bonus = 0.0;
    let mut cut_down_bonus = 0.0;
    let mut dark_harvest_used = false;
    let mut dark_harvest_ev: Option<(f64, f64, f64, u32)> = None;

    for ev in &mut events {
        let mut amt = ev.mitigated;
        // Shadowflame Cinderbloom: +20% on Magic/True damage when target HP < 40% max HP
        if items.shadowflame_amp > 0.0
            && (ev.dmg_type == DamageClass::Magic || ev.dmg_type == DamageClass::True)
            && pools.max_health > 0.0
            && pools.health < pools.max_health * items.shadowflame_threshold
        {
            let delta = amt * items.shadowflame_amp;
            amt += delta;
            shadowflame_bonus += delta;
        }
        // Coup de Grace / Cut Down / Axiom Arcanist / PTA / First Strike
        if runes.axiom_ult_amp > 0.0 && ev.is_ult {
            amt *= 1.0 + runes.axiom_ult_amp;
        }
        if runes.coup_amp > 0.0 && pools.max_health > 0.0 && pools.health < pools.max_health * runes.coup_threshold {
            let d = amt * runes.coup_amp;
            coup_bonus += d;
            total_damage += d;
            let _ = pools.absorb(d, ev.dmg_type, ev.time);
        }
        if runes.cut_down_amp > 0.0 && pools.max_health > 0.0 && pools.health > pools.max_health * runes.cut_down_threshold {
            let d = amt * runes.cut_down_amp;
            cut_down_bonus += d;
            total_damage += d;
            let _ = pools.absorb(d, ev.dmg_type, ev.time);
        }
        if runes.keystone_kind == 6 && runes.ks_amp_pct > 0.0 && swing_times.len() >= 3 && ev.time > swing_times[2] + EPS {
            amt *= 1.0 + runes.ks_amp_pct;
        }
        if runes.keystone_kind == 7 && runes.ks_amp_pct > 0.0 && !hit_times.is_empty() {
            let fs_start = hit_times[0].0;
            if ev.time >= fs_start - EPS && ev.time <= fs_start + 3.0 + EPS {
                amt *= 1.0 + runes.ks_amp_pct;
            }
        }
        // Guardian's Horn flat champion / DoT damage reduction (post-resistance, never affects true damage)
        if ev.dmg_type != DamageClass::True {
            let flat_red = if ev.is_dot && cfg.target_defenses.champion_dot_damage_flat_reduction > 0.0 {
                cfg.target_defenses.champion_dot_damage_flat_reduction
            } else {
                cfg.target_defenses.champion_damage_flat_reduction
            };
            if flat_red > 0.0 {
                amt = (amt - flat_red).max(0.0);
            }
        }
        ev.mitigated = amt;
        let _out = pools.absorb(amt, ev.dmg_type, ev.time);
        total_damage += amt;
        if ev.source_kind == 0 {
            ability_damage += amt;
        } else if ev.source_kind == 1 {
            auto_damage += amt;
        }
        // Dark Harvest: triggers once when target HP drops below threshold (0.50)
        if runes.keystone_kind == 2 && runes.ks_raw > 0.0 && !dark_harvest_used && pools.max_health > 0.0 && pools.health < pools.max_health * runes.ks_threshold_ratio {
            dark_harvest_used = true;
            let dh_cls = dmg_class(runes.ks_dmg_type);
            let dh_mit = mitigate_base(runes.ks_raw, dh_cls);
            let _ = pools.absorb(dh_mit, dh_cls, ev.time);
            total_damage += dh_mit;
            dark_harvest_ev = Some((ev.time, runes.ks_raw, dh_mit, dmg_code(dh_cls)));
        }
        // Collector execute
        if items.collector_threshold > 0.0 && pools.health > 0.0 && pools.health < pools.max_health * items.collector_threshold {
            let ex = pools.execute_if_below(items.collector_threshold);
            execute_damage += ex;
            total_damage += ex;
        }
    }

    // 14. Post-walk delta amplifiers (matching amplifiers.py: Expose Weakness, Whole-Total, Imperial Mandate, Horizon Focus)
    // Bloodsong Expose Weakness: amplifies all events strictly after first Spellblade proc
    let mut expose_weakness_bonus = 0.0_f64;
    if items.expose_weakness_amp > 0.0 {
        if let Some(sb_t) = first_spellblade_time {
            let pool_sum: f64 = events
                .iter()
                .filter(|ev| ev.time > sb_t + EPS)
                .map(|ev| ev.mitigated)
                .sum();
            let bonus = pool_sum * items.expose_weakness_amp;
            expose_weakness_bonus = bonus;
            total_damage += bonus;
        }
    }

    // Whole-Total amplifiers (Haunting Guise, Liandry, Riftmaker, Spear of Shojin, Immortal Path, LDR)
    let mut whole_amp_sum = 0.0;
    if items.haunting_guise_amp_max > 0.0 && items.haunting_guise_amp_per_sec > 0.0 {
        let stacks = duration.min(items.haunting_guise_amp_max / items.haunting_guise_amp_per_sec);
        whole_amp_sum += items.haunting_guise_amp_per_sec * stacks / 2.0;
    }
    if items.riftmaker_amp_max > 0.0 && items.riftmaker_amp_per_sec > 0.0 {
        let stacks = duration.min(items.riftmaker_amp_max / items.riftmaker_amp_per_sec);
        whole_amp_sum += items.riftmaker_amp_per_sec * stacks / 2.0;
    }
    if items.shojin_max_stacks > 0 && items.shojin_amp_per_stack > 0.0 {
        let stacks = ((duration / 2.0).floor() as i32).max(1).min(items.shojin_max_stacks);
        whole_amp_sum += (stacks as f64) * items.shojin_amp_per_stack;
    }
    if items.immortal_path_amp > 0.0 {
        whole_amp_sum += items.immortal_path_amp;
    }
    if items.ldr_max_amp > 0.0 && items.ldr_bonus_hp_cap > 0.0 && cfg.target_bonus_health > 0.0 {
        whole_amp_sum += items.ldr_max_amp * (cfg.target_bonus_health / items.ldr_bonus_hp_cap).min(1.0);
    }
    if runes.last_stand_amp > 0.0 {
        whole_amp_sum += runes.last_stand_amp;
    }
    let mut whole_amp_bonus = 0.0_f64;
    if whole_amp_sum > 0.0 {
        whole_amp_bonus = total_damage * whole_amp_sum;
        total_damage += whole_amp_bonus;
    }

    // Imperial Mandate (POST_IMMOBILIZE: OPEN_CLOSED window (t_cc, t_cc + 4.0])
    let mut mandate_bonus = 0.0_f64;
    if items.imperial_mandate_amp > 0.0 && items.imperial_mandate_dur > 0.0 && !immobilize_times.is_empty() {
        let mandate_pool: f64 = events
            .iter()
            .filter(|ev| {
                immobilize_times
                    .iter()
                    .any(|&ct| ev.time > ct + EPS && ev.time <= ct + items.imperial_mandate_dur + EPS)
            })
            .map(|ev| ev.mitigated)
            .sum();
        mandate_bonus = mandate_pool * items.imperial_mandate_amp;
        total_damage += mandate_bonus;
    }

    // Horizon Focus (HYPERSHOT: amplifies total_damage - first_ability_damage)
    let mut horizon_bonus = 0.0_f64;
    if items.horizon_amp > 0.0 && first_ability_ord.is_some() {
        let amped = (total_damage - first_ability_damage).max(0.0);
        horizon_bonus = amped * items.horizon_amp;
        total_damage += horizon_bonus;
    }

    // Stored damage (e.g., Yone E Soul Unbound / Zed R Death Mark: stores damage from subsequent abilities + autos)
    let mut stored_records: Vec<(u32, f64, f64, f64, u32)> = Vec::new();
    for (sl_ord, sl) in slots.iter().enumerate() {
        if sl.stored_damage_ratio > 0.0 {
            let e_cast_t = cast_times
                .iter()
                .find(|&&(si, _)| si == sl_ord)
                .map(|&(_, ct)| ct)
                .unwrap_or(0.0);
            let win_end = if sl.stored_damage_delay > 0.0 { e_cast_t + sl.stored_damage_delay } else { f64::INFINITY };
            let stored_base: f64 = events
                .iter()
                .filter(|ev| {
                    let is_eligible_src = (ev.source_kind == 0 && ev.source_id < 1000) || ev.source_kind == 1;
                    if !is_eligible_src {
                        return false;
                    }
                    if ev.source_kind == 0 && ev.source_id == (sl_ord as u32) {
                        return false;
                    }
                    let after_e = if one_rot {
                        ev.source_kind == 1 || ev.source_id > (sl_ord as u32) || ev.time > e_cast_t + EPS
                    } else {
                        (ev.time > e_cast_t + EPS && ev.time <= win_end + EPS)
                            || ((ev.time - e_cast_t).abs() <= EPS && (ev.source_kind == 1 || ev.source_id > (sl_ord as u32)))
                    };
                    after_e
                })
                .map(|ev| ev.mitigated)
                .sum();
            let stored_raw = stored_base * sl.stored_damage_ratio;
            let cls = dmg_class(sl.stored_damage_type);
            let stored_mit = mitigate_base(stored_raw, cls);
            if stored_mit > 0.0 {
                let _ = pools.absorb(stored_mit, cls, sl.stored_damage_delay);
                total_damage += stored_mit;
                ability_damage += stored_mit;
                stored_records.push((sl_ord as u32, e_cast_t + sl.stored_damage_delay, stored_raw, stored_mit, dmg_code(cls)));
            }
        }
    }

    pools.expire_timed(duration);

    let mut phantom_hit_count = 0i32;
    if items.guinsoo_phantom_enabled != 0 && items.guinsoo_phantom_every > 0 {
        let req = items.guinsoo_stacks_required.max(0) as usize;
        let every = items.guinsoo_phantom_every as usize;
        for i in 0..swing_times.len() {
            if i >= req && (i - req) % every == 0 {
                phantom_hit_count += 1;
            }
        }
    }

    let mut written = 0u32;
    if let Some(buf) = events_out {
        let mut push_out = |row: FightEventOut| {
            if (written as usize) < buf.len() {
                buf[written as usize] = row;
                written += 1;
            }
        };
        for ev in &events {
            push_out(FightEventOut {
                time: ev.time,
                raw_damage: ev.raw,
                mitigated_damage: ev.mitigated,
                damage_type: dmg_code(ev.dmg_type),
                source_kind: ev.source_kind,
                source_id: ev.source_id,
                is_ability: if ev.is_ability { 1 } else { 0 },
                is_basic: if ev.is_basic { 1 } else { 0 },
                is_dot: if ev.is_dot { 1 } else { 0 },
                baseline_eff_armor: ev.base_eff_armor,
                baseline_eff_mr: ev.base_eff_mr,
                cc_kind: ev.cc_kind,
                cc_duration: ev.cc_duration,
            });
        }
        if let Some((t_dh, dh_raw, dh_mit, dh_dcode)) = dark_harvest_ev {
            push_out(FightEventOut {
                time: t_dh,
                raw_damage: dh_raw,
                mitigated_damage: dh_mit,
                damage_type: dh_dcode,
                source_kind: 7,
                source_id: 2,
                baseline_eff_armor: base_eff_armor,
                baseline_eff_mr: base_eff_mr,
                ..Default::default()
            });
        }
        if coup_bonus > 0.0 {
            push_out(FightEventOut {
                time: duration,
                raw_damage: coup_bonus,
                mitigated_damage: coup_bonus,
                damage_type: 2,
                source_kind: 7,
                source_id: 23,
                ..Default::default()
            });
        }
        if cut_down_bonus > 0.0 {
            push_out(FightEventOut {
                time: duration,
                raw_damage: cut_down_bonus,
                mitigated_damage: cut_down_bonus,
                damage_type: 2,
                source_kind: 7,
                source_id: 24,
                ..Default::default()
            });
        }
        if execute_damage > 0.0 {
            push_out(FightEventOut {
                time: duration,
                raw_damage: execute_damage,
                mitigated_damage: execute_damage,
                damage_type: 2,
                source_kind: 10,
                source_id: 1,
                baseline_eff_armor: base_eff_armor,
                baseline_eff_mr: base_eff_mr,
                ..Default::default()
            });
        }
        if expose_weakness_bonus > 0.0 {
            push_out(FightEventOut {
                time: first_spellblade_time.unwrap_or(0.0),
                raw_damage: expose_weakness_bonus,
                mitigated_damage: expose_weakness_bonus,
                damage_type: 2,
                source_kind: 8,
                source_id: 1,
                ..Default::default()
            });
        }
        if whole_amp_bonus > 0.0 {
            push_out(FightEventOut {
                time: duration,
                raw_damage: whole_amp_bonus,
                mitigated_damage: whole_amp_bonus,
                damage_type: 2,
                source_kind: 8,
                source_id: 2,
                ..Default::default()
            });
        }
        if mandate_bonus > 0.0 {
            push_out(FightEventOut {
                time: immobilize_times.first().copied().unwrap_or(0.0),
                raw_damage: mandate_bonus,
                mitigated_damage: mandate_bonus,
                damage_type: 1,
                source_kind: 8,
                source_id: 3,
                ..Default::default()
            });
        }
        if horizon_bonus > 0.0 {
            push_out(FightEventOut {
                time: duration,
                raw_damage: horizon_bonus,
                mitigated_damage: horizon_bonus,
                damage_type: 2,
                source_kind: 8,
                source_id: 4,
                ..Default::default()
            });
        }
        for (sl_ord, t_det, s_raw, s_mit, dcode) in stored_records {
            push_out(FightEventOut {
                time: t_det,
                raw_damage: s_raw,
                mitigated_damage: s_mit,
                damage_type: dcode,
                source_kind: 9,
                source_id: sl_ord,
                is_ability: 1,
                baseline_eff_armor: base_eff_armor,
                baseline_eff_mr: base_eff_mr,
                ..Default::default()
            });
        }
        for &(si, ct) in &cast_times {
            push_out(FightEventOut {
                time: ct,
                source_kind: 11,
                source_id: si as u32,
                ..Default::default()
            });
        }
        for w in &shred_windows {
            if w.armor_flat > 0.0 || w.armor_pct > 0.0 {
                push_out(FightEventOut {
                    time: w.start,
                    cc_duration: (w.end - w.start).max(0.0),
                    raw_damage: w.armor_flat,
                    mitigated_damage: w.armor_pct,
                    damage_type: 0,
                    source_kind: 12,
                    source_id: w.source_ord,
                    ..Default::default()
                });
            }
            if w.mr_flat > 0.0 || w.mr_pct > 0.0 {
                push_out(FightEventOut {
                    time: w.start,
                    cc_duration: (w.end - w.start).max(0.0),
                    raw_damage: w.mr_flat,
                    mitigated_damage: w.mr_pct,
                    damage_type: 1,
                    source_kind: 12,
                    source_id: w.source_ord,
                    ..Default::default()
                });
            }
        }
    }

    FightResultC {
        total_damage,
        ability_damage,
        auto_attack_damage: auto_damage,
        effective_armor: base_eff_armor,
        effective_mr: base_eff_mr,
        num_auto_attacks: swing_times.len() as i32,
        resource_spent,
        resource_remaining: cur_mana,
        ending_health: pools.health,
        shield_absorbed: pools.shield_absorbed,
        health_damage: pools.health_damage,
        overkill: pools.overkill,
        event_count: written,
        phantom_hit_count,
        shadowflame_bonus,
    }
}
