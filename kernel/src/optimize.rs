//! Native Rust batch build evaluator (`lcc_eval_build_batch`) for `optimize_build` and `bis`.
//!
//! Zero duplicated combat math: combines `stats::compute_total_stats` + linear ability part
//! scaling + item spec composition + `fight::run_fight_rust` for ALL 173 champions in both
//! 1-rotation and timed/sustained modes.

use crate::fight::{run_fight_rust, AbilitySlotC, DamagePartC, FightConfigC, ItemFightSpecC, RuneFightSpecC};
use crate::stats::{compute_total_stats, ChampionSpec, ComputedStats, ItemStatSpec, StatModifiersInput};

/// Linear stat derivatives for a single `DamagePartC` (extracted once per champion + level
/// by finite-difference probing of `parse_champion_abilities`).
#[repr(C)]
#[derive(Debug, Clone, Copy, Default)]
pub struct PartScalingC {
    pub base_amount: f64,
    pub bonus_ad_coeff: f64,
    pub ap_coeff: f64,
    pub bonus_hp_coeff: f64,
    pub bonus_armor_coeff: f64,
    pub bonus_mr_coeff: f64,
    pub bonus_mana_coeff: f64,
    pub bonus_as_coeff: f64,
    pub crit_coeff: f64,
    pub hp_base_ap_coeff: f64,
    pub hp_ratio_ap_coeff: f64,
    pub hp_base_bad_coeff: f64,
    pub hp_ratio_bad_coeff: f64,
}

/// Pre-compiled item entry in an optimizer candidate pool.
#[repr(C)]
#[derive(Debug, Clone, Copy, Default)]
pub struct PoolItemC {
    pub stat_spec: ItemStatSpec,
    pub fight_spec: ItemFightSpecC,
    /// Dynamic stat-dependent item coefficients resolved against live `ComputedStats`:
    pub spellblade_base_ad_ratio: f64,
    pub spellblade_ap_ratio: f64,
    pub spellblade_crit_bonus_max: f64,
    pub spellblade_mana_base_ad_ratio: f64,
    pub spellblade_mana_crit_ratio: f64,
    pub muramana_on_hit_mana_ratio: f64,
    pub muramana_ability_mana_ratio: f64,
    pub titanic_on_hit_hp_ratio: f64,
    pub titanic_active_hp_ratio: f64,
    pub active_ap_ratio: f64,
    pub active_total_ad_ratio: f64,
    pub shaped_charge_lethality_ratio: f64,
    pub actualizer_amp_per_100_bmana: f64,
    pub hullbreaker_base_ad_ratio: f64,
    pub hullbreaker_max_hp_ratio: f64,
    pub first_auto_max_hp_ratio: f64,
    pub first_auto_lethality_ratio: f64,
    pub gold: i32,
}

/// Combine 0..6 selected `PoolItemC`s into a single live `ItemFightSpecC` using `stats`.
pub fn combine_pool_items(items: &[&PoolItemC], stats: &ComputedStats) -> ItemFightSpecC {
    let mut out = ItemFightSpecC::default();
    let crit_frac = (stats.critical_strike_chance / 100.0).clamp(0.0, 1.0);
    let mut best_sb_raw = 0.0_f64;

    for &it in items {
        let f = &it.fight_spec;
        // Crit & auto modifiers
        out.crit_damage_bonus = out.crit_damage_bonus.max(f.crit_damage_bonus);
        out.navori_refund_pct = out.navori_refund_pct.max(f.navori_refund_pct);
        if f.sundered_sky_crit_ratio > out.sundered_sky_crit_ratio {
            out.sundered_sky_cd = f.sundered_sky_cd;
            out.sundered_sky_crit_ratio = f.sundered_sky_crit_ratio;
        }
        if f.fiendhunter_count > out.fiendhunter_count {
            out.fiendhunter_count = f.fiendhunter_count;
            out.fiendhunter_as_pct = f.fiendhunter_as_pct;
            out.fiendhunter_dur = f.fiendhunter_dur;
            out.fiendhunter_true_ratio = f.fiendhunter_true_ratio;
            out.fiendhunter_crit_ratio = f.fiendhunter_crit_ratio;
        }
        // Flat & scaling on-hits
        out.flat_phys_on_hit += f.flat_phys_on_hit
            + it.muramana_on_hit_mana_ratio * stats.max_mana
            + it.titanic_on_hit_hp_ratio * stats.health;
        out.flat_magic_on_hit += f.flat_magic_on_hit;
        out.flat_true_on_hit += f.flat_true_on_hit;
        out.magic_on_hit_bonus_ad_ratio += f.magic_on_hit_bonus_ad_ratio;
        out.magic_on_hit_ap_ratio += f.magic_on_hit_ap_ratio;
        if f.botrk_current_hp_ratio > out.botrk_current_hp_ratio {
            out.botrk_current_hp_ratio = f.botrk_current_hp_ratio;
            out.botrk_min_damage = f.botrk_min_damage;
        }
        if f.kraken_base_damage > out.kraken_base_damage {
            out.kraken_base_damage = f.kraken_base_damage;
            out.kraken_missing_hp_amp_max = f.kraken_missing_hp_amp_max;
        }
        if f.guinsoo_phantom_enabled != 0 {
            out.guinsoo_phantom_enabled = 1;
            out.guinsoo_stacks_required = f.guinsoo_stacks_required;
            out.guinsoo_phantom_every = f.guinsoo_phantom_every;
        }
        let hb_dmg = if it.hullbreaker_base_ad_ratio > 0.0 || it.hullbreaker_max_hp_ratio > 0.0 {
            it.hullbreaker_base_ad_ratio * stats.base_attack_damage + it.hullbreaker_max_hp_ratio * stats.health
        } else {
            f.hullbreaker_damage
        };
        if hb_dmg > out.hullbreaker_damage {
            out.hullbreaker_every = f.hullbreaker_every;
            out.hullbreaker_damage = hb_dmg;
        }
        if f.item_ramp.active != 0 && out.item_ramp.active == 0 {
            out.item_ramp = f.item_ramp;
        }
        if f.rearmed_window.active != 0 && out.rearmed_window.active == 0 {
            out.rearmed_window = f.rearmed_window;
        }
        // Spellblade (highest raw wins per Wiki unique passive rule)
        let sb_raw = if it.spellblade_base_ad_ratio > 0.0 || it.spellblade_ap_ratio > 0.0 || it.spellblade_crit_bonus_max > 0.0 {
            it.spellblade_base_ad_ratio * stats.base_attack_damage
                + it.spellblade_ap_ratio * stats.ability_power
                + it.spellblade_crit_bonus_max * crit_frac
        } else {
            f.spellblade_raw
        };
        if sb_raw > best_sb_raw {
            best_sb_raw = sb_raw;
            out.spellblade_raw = sb_raw;
            out.spellblade_dmg_type = f.spellblade_dmg_type;
            out.spellblade_cd = f.spellblade_cd;
            out.spellblade_weave_delay = f.spellblade_weave_delay;
            out.spellblade_double_on_hit = f.spellblade_double_on_hit;
            out.spellblade_mana_restore = if it.spellblade_mana_base_ad_ratio > 0.0 || it.spellblade_mana_crit_ratio > 0.0 {
                it.spellblade_mana_base_ad_ratio * stats.base_attack_damage + it.spellblade_mana_crit_ratio * crit_frac
            } else {
                f.spellblade_mana_restore
            };
            out.expose_weakness_amp = out.expose_weakness_amp.max(f.expose_weakness_amp);
        }
        // Muramana ability Shock
        out.muramana_ability_raw += f.muramana_ability_raw + it.muramana_ability_mana_ratio * stats.max_mana;
        // Burns
        for bi in 0..(f.num_burns as usize).min(f.burns.len()) {
            if (out.num_burns as usize) < out.burns.len() {
                out.burns[out.num_burns as usize] = f.burns[bi];
                out.num_burns += 1;
            }
        }
        // Cast / hit procs
        for pi in 0..(f.num_procs as usize).min(f.procs.len()) {
            if (out.num_procs as usize) < out.procs.len() {
                let mut pr = f.procs[pi];
                if pr.kind == 4 && it.shaped_charge_lethality_ratio > 0.0 {
                    pr.raw_damage += it.shaped_charge_lethality_ratio * stats.flat_armor_penetration;
                }
                out.procs[out.num_procs as usize] = pr;
                out.num_procs += 1;
            }
        }
        // First-auto / charged strikes
        for fi in 0..(f.num_first_autos as usize).min(f.first_autos.len()) {
            if (out.num_first_autos as usize) < out.first_autos.len() {
                let mut fa = f.first_autos[fi];
                if it.first_auto_max_hp_ratio > 0.0 {
                    fa.raw_damage += it.first_auto_max_hp_ratio * stats.health;
                }
                if it.first_auto_lethality_ratio > 0.0 {
                    fa.raw_damage += it.first_auto_lethality_ratio * stats.flat_armor_penetration;
                }
                out.first_autos[out.num_first_autos as usize] = fa;
                out.num_first_autos += 1;
            }
        }
        // Active items
        for ai in 0..(f.num_actives as usize).min(f.actives.len()) {
            if (out.num_actives as usize) < out.actives.len() {
                let mut ac = f.actives[ai];
                if it.active_ap_ratio > 0.0 {
                    ac.raw_damage += it.active_ap_ratio * stats.ability_power;
                }
                if it.titanic_active_hp_ratio > 0.0 {
                    ac.raw_damage += it.titanic_active_hp_ratio * stats.health;
                }
                out.actives[out.num_actives as usize] = ac;
                out.num_actives += 1;
            }
        }
        // Shreds
        if f.black_cleaver_max_stacks > out.black_cleaver_max_stacks {
            out.black_cleaver_pct_per_stack = f.black_cleaver_pct_per_stack;
            out.black_cleaver_max_stacks = f.black_cleaver_max_stacks;
        }
        if f.bloodletter_max_stacks > out.bloodletter_max_stacks {
            out.bloodletter_pct_per_stack = f.bloodletter_pct_per_stack;
            out.bloodletter_max_stacks = f.bloodletter_max_stacks;
        }
        if f.terminus_dark_max_stacks > out.terminus_dark_max_stacks {
            out.terminus_dark_pen_per_stack = f.terminus_dark_pen_per_stack;
            out.terminus_dark_max_stacks = f.terminus_dark_max_stacks;
        }
        // Amplifiers
        out.shadowflame_amp = out.shadowflame_amp.max(f.shadowflame_amp);
        if f.shadowflame_threshold > 0.0 {
            out.shadowflame_threshold = f.shadowflame_threshold;
        }
        out.horizon_amp = out.horizon_amp.max(f.horizon_amp);
        out.riftmaker_amp_per_sec = out.riftmaker_amp_per_sec.max(f.riftmaker_amp_per_sec);
        out.riftmaker_amp_max = out.riftmaker_amp_max.max(f.riftmaker_amp_max);
        out.haunting_guise_amp_per_sec = out.haunting_guise_amp_per_sec.max(f.haunting_guise_amp_per_sec);
        out.haunting_guise_amp_max = out.haunting_guise_amp_max.max(f.haunting_guise_amp_max);
        if f.shojin_max_stacks > out.shojin_max_stacks {
            out.shojin_amp_per_stack = f.shojin_amp_per_stack;
            out.shojin_max_stacks = f.shojin_max_stacks;
        }
        out.abyssal_magic_amp = out.abyssal_magic_amp.max(f.abyssal_magic_amp);
        let act_amp = if f.actualizer_ability_amp > 0.0 || it.actualizer_amp_per_100_bmana > 0.0 {
            f.actualizer_ability_amp + (stats.bonus_mana / 100.0) * it.actualizer_amp_per_100_bmana
        } else {
            0.0
        };
        if act_amp > out.actualizer_ability_amp {
            out.actualizer_ability_amp = act_amp;
            out.actualizer_dur = f.actualizer_dur;
            out.actualizer_cd_speed = f.actualizer_cd_speed;
            out.actualizer_mana_mult = f.actualizer_mana_mult;
        }
        out.hexoptics_amp = out.hexoptics_amp.max(f.hexoptics_amp);
        out.immortal_path_amp = out.immortal_path_amp.max(f.immortal_path_amp);
        if f.imperial_mandate_amp > out.imperial_mandate_amp {
            out.imperial_mandate_amp = f.imperial_mandate_amp;
            out.imperial_mandate_dur = f.imperial_mandate_dur;
        }
        out.immobilize_haste += f.immobilize_haste;
        if f.ldr_max_amp > out.ldr_max_amp {
            out.ldr_max_amp = f.ldr_max_amp;
            out.ldr_bonus_hp_cap = f.ldr_bonus_hp_cap;
        }
        out.collector_threshold = out.collector_threshold.max(f.collector_threshold);
        if f.shield_reaver_mult > 0.0 && (out.shield_reaver_mult <= 0.0 || f.shield_reaver_mult < out.shield_reaver_mult) {
            out.shield_reaver_mult = f.shield_reaver_mult;
        }
    }
    out
}

/// Evaluate a batch of `num_builds` builds using the single canonical Rust combat engine.
///
/// Objectives:
/// - `0`: `total_damage`
/// - `1`: `dps` (`total_damage / duration`)
/// - `2`: `damage_per_gold` (`total_damage / max(1, gold)`)
/// - `3`: `effective_health` (`health * (1 + (armor + mr) / 200)`)
/// - `4`: `total_damage` with explicit kill-margin + EHP tiebreakers
pub fn eval_build_batch(
    champ: &ChampionSpec,
    base_slots: &[AbilitySlotC],
    base_parts: &[DamagePartC],
    part_scalings: &[PartScalingC],
    pool: &[PoolItemC],
    stat_mods: &StatModifiersInput,
    runes_fight: &RuneFightSpecC,
    cfg: &FightConfigC,
    build_indices: &[i32],
    build_stride: usize,
    num_builds: usize,
    objective: u32,
    out_scores: &mut [f64],
) {
    let mut item_stat_buf: Vec<ItemStatSpec> = Vec::with_capacity(build_stride.max(6));
    let mut item_ref_buf: Vec<&PoolItemC> = Vec::with_capacity(build_stride.max(6));
    let mut scaled_parts: Vec<DamagePartC> = base_parts.to_vec();

    for b in 0..num_builds {
        item_stat_buf.clear();
        item_ref_buf.clear();
        let mut gold: i32 = 0;
        let row_off = b * build_stride;
        for k in 0..build_stride {
            let idx = build_indices[row_off + k];
            if idx >= 0 && (idx as usize) < pool.len() {
                let it = &pool[idx as usize];
                item_stat_buf.push(it.stat_spec);
                item_ref_buf.push(it);
                gold += it.gold;
            }
        }
        let stats = compute_total_stats(champ, &item_stat_buf, stat_mods);
        let item_fight = combine_pool_items(&item_ref_buf, &stats);

        for (dst, (src, sc)) in scaled_parts.iter_mut().zip(base_parts.iter().zip(part_scalings.iter())) {
            *dst = *src;
            if src.hp_scaled_kind == 0 {
                dst.amount = sc.base_amount
                    + sc.bonus_ad_coeff * stats.bonus_attack_damage
                    + sc.ap_coeff * stats.ability_power
                    + sc.bonus_hp_coeff * stats.bonus_health
                    + sc.bonus_armor_coeff * stats.bonus_armor
                    + sc.bonus_mr_coeff * stats.bonus_magic_resistance
                    + sc.bonus_mana_coeff * stats.bonus_mana
                    + sc.bonus_as_coeff * stats.bonus_attack_speed
                    + sc.crit_coeff * stats.critical_strike_chance;
            } else {
                dst.hp_scaled_base = src.hp_scaled_base
                    + sc.hp_base_ap_coeff * stats.ability_power
                    + sc.hp_base_bad_coeff * stats.bonus_attack_damage;
                dst.hp_scaled_ratio = src.hp_scaled_ratio
                    + sc.hp_ratio_ap_coeff * stats.ability_power
                    + sc.hp_ratio_bad_coeff * stats.bonus_attack_damage;
            }
        }

        let res = run_fight_rust(&stats, base_slots, &scaled_parts, &item_fight, runes_fight, cfg, None);
        let ehp = stats.health * (1.0 + (stats.armor + stats.magic_resistance) / 200.0);
        out_scores[b] = match objective {
            1 => {
                if cfg.duration > 0.0 {
                    res.total_damage / cfg.duration
                } else {
                    res.total_damage
                }
            }
            2 => res.total_damage / (gold.max(1) as f64),
            3 => ehp,
            4 => {
                let kill_margin = (res.total_damage - cfg.target_health).max(0.0);
                res.total_damage + kill_margin * 1e-4 + ehp * 1e-9
            }
            _ => res.total_damage,
        };
    }
}
