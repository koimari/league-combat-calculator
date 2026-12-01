//! Complete League of Legends pre-combat stat engine in Rust.
//!
//! Single canonical home for level growth, item stat aggregation, multiplicative
//! penetration/tenacity stacking, passive stat conversions, adaptive force split,
//! champion conversions (Pyke HP->AD, Kai'Sa evolutions), role quests, and soft-capped MS.

use crate::math::{attack_speed, combine_multiplicative, resolve_move_speed, stat_growth};

#[inline]
fn round_even(x: f64) -> f64 {
    x.round_ties_even()
}

/// Champion base stats & metadata at level 1 + per-level growths.
#[repr(C)]
#[derive(Debug, Clone, Copy, Default)]
pub struct ChampionSpec {
    pub hp_flat: f64,
    pub hp_per_level: f64,
    pub ad_flat: f64,
    pub ad_per_level: f64,
    pub armor_flat: f64,
    pub armor_per_level: f64,
    pub mr_flat: f64,
    pub mr_per_level: f64,
    pub mana_flat: f64,
    pub mana_per_level: f64,
    pub mana_regen_flat: f64,
    pub mana_regen_per_level: f64,
    pub hp_regen_flat: f64,
    pub hp_regen_per_level: f64,
    pub as_flat: f64,
    pub as_ratio: f64,
    pub as_per_level: f64,
    pub move_speed_flat: f64,
    pub hp_to_ad_ratio: f64,
    pub is_melee: i32,
    pub takes_item_mana: i32,
    /// 0 = PHYSICAL_DAMAGE (AD default), 1 = MAGIC_DAMAGE (AP default)
    pub adaptive_is_ap: i32,
    pub is_kaisa: i32,
}

/// Flat compiled item stat + passive stat-conversion descriptor.
#[repr(C)]
#[derive(Debug, Clone, Copy, Default)]
pub struct ItemStatSpec {
    pub health: f64,
    pub attack_damage: f64,
    pub ability_power: f64,
    pub armor: f64,
    pub magic_resistance: f64,
    pub attack_speed_percent: f64,
    pub magic_penetration_flat: f64,
    pub magic_penetration_percent: f64,
    pub lethality: f64,
    pub armor_penetration_percent: f64,
    pub armor_penetration_bonus_percent: f64,
    pub critical_strike_chance: f64,
    pub mana: f64,
    pub ability_haste: f64,
    pub mana_regen_percent: f64,
    pub lifesteal_percent: f64,
    pub omnivamp_percent: f64,
    pub heal_and_shield_power_percent: f64,
    pub health_regen_flat: f64,
    pub health_regen_percent: f64,
    pub tenacity_percent: f64,
    pub gold_per_10: f64,
    pub critical_strike_damage_percent: f64,
    pub move_speed_flat: f64,
    pub move_speed_percent: f64,
    // Passive stat conversions & grants (deduplicated per unique item name via flags/slots)
    pub bonus_mana_to_ap_ratio: f64,
    pub bonus_mana_to_health_ratio: f64,
    pub bonus_mana_to_hsp_ratio: f64,
    pub max_mana_to_ad_ratio: f64,
    pub bonus_health_to_ap_ratio: f64,
    pub bonus_health_to_ad_ratio: f64,
    pub base_ad_to_ad_ratio: f64,
    pub item_bonus_health_multiplier_add: f64,
    pub ap_multiplier_add: f64,
    pub permanent_ap_multiplier_add: f64,
    pub ap_per_mana_regen_unit: f64,
    pub mana_regen_unit_threshold: f64,
    pub rapids_bonus_ap: f64,
    pub passive_as_melee: f64,
    pub passive_as_ranged: f64,
    pub passive_as_flat: f64,
    pub basic_ability_haste: f64,
    pub ultimate_haste: f64,
    pub adaptive_force_per_ms: f64,
    pub terminus_dark_max_stacks: f64,
    pub terminus_light_resist_min: f64,
    pub terminus_light_resist_max: f64,
    pub terminus_dark_pen_per_stack: f64,
    pub famine_base_ah: f64,
    pub famine_bonus_ad_to_ah_melee: f64,
    pub famine_bonus_ad_to_ah_ranged: f64,
    /// Unique identifier for deduplicating named passives (e.g. item ID or catalog index)
    pub unique_id: i32,
}

/// External, rune, option, and role-quest stat inputs for a single calculation.
#[repr(C)]
#[derive(Debug, Clone, Copy, Default)]
pub struct StatModifiersInput {
    pub level: u32,
    pub role_is_mid_quest: i32,
    pub mid_quest_ap_percent: f64,
    pub mid_quest_bonus_ad_percent: f64,
    // Input options (Mejai's, Dark Seal, Heartsteel, Hubris, Yun Tal, RoA, Endless Hunger, Bloodmail Retribution)
    pub opt_bonus_health: f64,
    pub opt_bonus_mana: f64,
    pub opt_bonus_ap: f64,
    pub opt_crit_chance: f64,
    pub opt_move_speed_percent: f64,
    pub opt_hubris_ad: f64,
    pub opt_bonus_omnivamp: f64,
    pub opt_retribution_ad_ratio: f64,
    // External / ally stat bonuses
    pub ext_ability_power: f64,
    pub ext_ability_haste: f64,
    pub ext_attack_speed_percent: f64,
    // Rune stat grants
    pub rune_adaptive_force: f64,
    pub rune_attack_speed_percent: f64,
    pub rune_lethality: f64,
    pub rune_magic_pen_flat: f64,
    pub rune_bonus_health: f64,
    pub rune_max_mana: f64,
    pub rune_armor: f64,
    pub rune_magic_resist: f64,
    pub rune_move_speed_flat: f64,
    pub rune_move_speed_percent: f64,
    pub rune_lifesteal_percent: f64,
    pub rune_heal_and_shield_power_percent: f64,
    pub rune_ability_haste: f64,
    pub rune_basic_ability_haste: f64,
    pub rune_ultimate_haste: f64,
    pub rune_item_haste: f64,
}

/// Complete output stat block matching `calculate_total_stats` field-for-field.
#[repr(C)]
#[derive(Debug, Clone, Copy, Default)]
pub struct ComputedStats {
    pub health: f64,
    pub attack_damage: f64,
    pub ability_power: f64,
    pub armor: f64,
    pub magic_resistance: f64,
    pub attack_speed: f64,
    pub attack_speed_ratio: f64,
    pub bonus_attack_speed: f64,
    pub magic_penetration_flat: f64,
    pub magic_penetration_percent: f64,
    pub base_attack_damage: f64,
    pub bonus_attack_damage: f64,
    pub bonus_health: f64,
    pub base_health: f64,
    pub bonus_armor: f64,
    pub bonus_magic_resistance: f64,
    pub lethality: f64,
    pub flat_armor_penetration: f64,
    pub armor_penetration_percent: f64,
    pub armor_penetration_bonus_percent: f64,
    pub critical_strike_chance: f64,
    pub max_mana: f64,
    pub bonus_mana: f64,
    pub resource_regen_per_second: f64,
    pub base_health_regen_per_five: f64,
    pub health_regen_per_five: f64,
    pub health_regen_per_second: f64,
    pub lifesteal_percent: f64,
    pub omnivamp_percent: f64,
    pub heal_and_shield_power_percent: f64,
    pub health_regen_percent: f64,
    pub tenacity_percent: f64,
    pub gold_per_10: f64,
    pub critical_strike_damage_percent: f64,
    pub ability_haste: f64,
    pub basic_ability_haste: f64,
    pub ultimate_haste: f64,
    pub item_haste: f64,
    pub level: u32,
    pub is_melee: i32,
    pub move_speed: f64,
    pub move_speed_flat: f64,
    pub move_speed_percent: f64,
    pub evolution_attack_damage: f64,
    pub evolution_ability_power: f64,
    pub evolution_attack_speed_percent: f64,
    pub item_stat_type_count: u32,
}

#[inline]
fn adaptive_force_split(force: f64, bonus_ad: f64, bonus_ap: f64, default_ap: bool) -> (f64, f64) {
    if force == 0.0 {
        return (0.0, 0.0);
    }
    let grant_ap = if bonus_ap > bonus_ad {
        true
    } else if bonus_ad > bonus_ap {
        false
    } else {
        default_ap
    };
    if grant_ap {
        (0.0, force)
    } else {
        (force * 0.6, 0.0)
    }
}

pub fn compute_total_stats(
    champ: &ChampionSpec,
    items: &[ItemStatSpec],
    mods: &StatModifiersInput,
) -> ComputedStats {
    let level = mods.level;
    let is_melee = champ.is_melee != 0;
    let base_hp = stat_growth(champ.hp_flat, champ.hp_per_level, level);
    let base_ad = stat_growth(champ.ad_flat, champ.ad_per_level, level);
    let base_armor = stat_growth(champ.armor_flat, champ.armor_per_level, level);
    let base_mr = stat_growth(champ.mr_flat, champ.mr_per_level, level);
    let base_mana = stat_growth(champ.mana_flat, champ.mana_per_level, level);
    let base_mana_regen = stat_growth(champ.mana_regen_flat, champ.mana_regen_per_level, level);
    let base_hp_regen = stat_growth(champ.hp_regen_flat, champ.hp_regen_per_level, level);
    let level_as_bonus = stat_growth(0.0, champ.as_per_level, level);

    let mut s_hp = 0.0;
    let mut s_ad = 0.0;
    let mut s_ap = 0.0;
    let mut s_armor = 0.0;
    let mut s_mr = 0.0;
    let mut s_as = 0.0;
    let mut s_mpen_flat = 0.0;
    let mut s_mpen_pct = 0.0;
    let mut s_leth = 0.0;
    let mut s_apen_pct = 0.0;
    let mut s_apen_bonus_pct = 0.0;
    let mut s_crit = 0.0;
    let mut s_mana = 0.0;
    let mut s_ah = 0.0;
    let mut s_mana_regen_pct = 0.0;
    let mut s_lifesteal = 0.0;
    let mut s_omnivamp = 0.0;
    let mut s_hsp = 0.0;
    let mut s_hp_regen_flat = 0.0;
    let mut s_hp_regen_pct = 0.0;
    let mut s_tenacity = 0.0;
    let mut s_gp10 = 0.0;
    let mut s_crit_dmg = 0.0;
    let mut s_ms_flat = 0.0;
    let mut s_ms_pct = 0.0;

    // Deduplicated passive accumulators (by unique_id)
    let mut seen_ids: Vec<i32> = Vec::with_capacity(items.len());
    let mut bmana_to_ap = 0.0;
    let mut bmana_to_hp = 0.0;
    let mut bmana_to_hsp = 0.0;
    let mut mmana_to_ad = 0.0;
    let mut bhp_to_ap = 0.0;
    let mut bhp_to_ad = 0.0;
    let mut base_ad_to_ad = 0.0;
    let mut item_bhp_mult_add = 0.0;
    let mut ap_mult_add = 0.0;
    let mut perm_ap_mult_add = 0.0;
    let mut ap_per_mr_unit = 0.0;
    let mut mr_unit_thresh = 0.0;
    let mut rapids_ap = 0.0;
    let mut passive_as = 0.0;
    let mut basic_ah = 0.0;
    let mut ult_ah = 0.0;
    let mut adaptive_per_ms = 0.0;
    let mut terminus_resists = 0.0;
    let mut terminus_pen = 0.0;
    let mut has_famine = false;
    let mut famine_base_ah = 0.0;
    let mut famine_ratio = 0.0;

    for it in items {
        s_hp += it.health;
        s_ad += it.attack_damage;
        s_ap += it.ability_power;
        s_armor += it.armor;
        s_mr += it.magic_resistance;
        s_as += it.attack_speed_percent;
        s_mpen_flat += it.magic_penetration_flat;
        if it.magic_penetration_percent != 0.0 {
            s_mpen_pct = combine_multiplicative(s_mpen_pct / 100.0, it.magic_penetration_percent / 100.0) * 100.0;
        }
        s_leth += it.lethality;
        if it.armor_penetration_percent != 0.0 {
            s_apen_pct = combine_multiplicative(s_apen_pct / 100.0, it.armor_penetration_percent / 100.0) * 100.0;
        }
        if it.armor_penetration_bonus_percent != 0.0 {
            s_apen_bonus_pct =
                combine_multiplicative(s_apen_bonus_pct / 100.0, it.armor_penetration_bonus_percent / 100.0) * 100.0;
        }
        s_crit += it.critical_strike_chance;
        s_mana += it.mana;
        s_ah += it.ability_haste;
        s_mana_regen_pct += it.mana_regen_percent;
        s_lifesteal += it.lifesteal_percent;
        s_omnivamp += it.omnivamp_percent;
        s_hsp += it.heal_and_shield_power_percent;
        s_hp_regen_flat += it.health_regen_flat;
        s_hp_regen_pct += it.health_regen_percent;
        if it.tenacity_percent != 0.0 {
            s_tenacity = combine_multiplicative(s_tenacity / 100.0, it.tenacity_percent / 100.0) * 100.0;
        }
        s_gp10 += it.gold_per_10;
        s_crit_dmg += it.critical_strike_damage_percent;
        s_ms_flat += it.move_speed_flat;
        s_ms_pct += it.move_speed_percent;

        if it.unique_id == 0 || !seen_ids.contains(&it.unique_id) {
            if it.unique_id != 0 {
                seen_ids.push(it.unique_id);
            }
            bmana_to_ap += it.bonus_mana_to_ap_ratio;
            bmana_to_hp += it.bonus_mana_to_health_ratio;
            bmana_to_hsp += it.bonus_mana_to_hsp_ratio;
            mmana_to_ad += it.max_mana_to_ad_ratio;
            bhp_to_ap += it.bonus_health_to_ap_ratio;
            bhp_to_ad += it.bonus_health_to_ad_ratio;
            base_ad_to_ad += it.base_ad_to_ad_ratio;
            item_bhp_mult_add += it.item_bonus_health_multiplier_add;
            ap_mult_add += it.ap_multiplier_add;
            perm_ap_mult_add += it.permanent_ap_multiplier_add;
            if it.ap_per_mana_regen_unit > 0.0 && it.mana_regen_unit_threshold > 0.0 {
                ap_per_mr_unit = it.ap_per_mana_regen_unit;
                mr_unit_thresh = it.mana_regen_unit_threshold;
            }
            rapids_ap += it.rapids_bonus_ap;
            passive_as += if is_melee { it.passive_as_melee } else { it.passive_as_ranged } + it.passive_as_flat;
            basic_ah += it.basic_ability_haste;
            ult_ah += it.ultimate_haste;
            adaptive_per_ms += it.adaptive_force_per_ms;
            if it.terminus_dark_max_stacks > 0.0 {
                let cl = (level.clamp(1, 18) - 1) as f64;
                let res_per = it.terminus_light_resist_min
                    + (it.terminus_light_resist_max - it.terminus_light_resist_min) * cl / 17.0;
                terminus_resists = res_per * it.terminus_dark_max_stacks;
                terminus_pen = it.terminus_dark_pen_per_stack * it.terminus_dark_max_stacks * 100.0;
            }
            if it.famine_base_ah > 0.0 || it.famine_bonus_ad_to_ah_melee > 0.0 {
                has_famine = true;
                famine_base_ah = it.famine_base_ah;
                famine_ratio = if is_melee {
                    it.famine_bonus_ad_to_ah_melee
                } else {
                    it.famine_bonus_ad_to_ah_ranged
                };
            }
        }
    }

    s_hp += mods.opt_bonus_health;
    s_mana += mods.opt_bonus_mana;
    s_crit += mods.opt_crit_chance;
    s_ap += mods.ext_ability_power;
    s_ah += mods.ext_ability_haste;
    s_as += mods.ext_attack_speed_percent;

    // Count distinct item stat types (Jack of All Trades)
    let mut stat_types: u32 = 0;
    for flag in [
        s_hp != 0.0,
        s_ad != 0.0,
        s_ap != 0.0,
        s_armor != 0.0,
        s_mr != 0.0,
        s_as != 0.0,
        s_mpen_flat != 0.0,
        s_mpen_pct != 0.0,
        s_leth != 0.0,
        s_apen_pct != 0.0 || s_apen_bonus_pct != 0.0,
        s_crit != 0.0,
        s_mana != 0.0,
        s_ah != 0.0,
        s_mana_regen_pct != 0.0,
        s_lifesteal != 0.0,
        s_omnivamp != 0.0,
        s_hsp != 0.0,
        s_hp_regen_flat != 0.0 || s_hp_regen_pct != 0.0,
        s_tenacity != 0.0,
        s_gp10 != 0.0,
        s_crit_dmg != 0.0,
        s_ms_flat != 0.0 || s_ms_pct != 0.0,
    ] {
        if flag {
            stat_types += 1;
        }
    }

    let pool_takes_mana = champ.takes_item_mana != 0;
    let pool_item_mana = if pool_takes_mana { s_mana } else { 0.0 };
    let pool_rune_mana = if pool_takes_mana { mods.rune_max_mana } else { 0.0 };
    let pool_bonus_mana = pool_item_mana + pool_rune_mana;
    let pool_mana_regen_pct = if pool_takes_mana { s_mana_regen_pct } else { 0.0 };
    let total_mana = base_mana + pool_bonus_mana;
    let resource_regen_per_sec = base_mana_regen * (1.0 + pool_mana_regen_pct / 100.0) / 5.0;
    let hp_regen_per_five = (base_hp_regen + s_hp_regen_flat) * (1.0 + s_hp_regen_pct / 100.0);
    let hp_regen_per_sec = hp_regen_per_five / 5.0;

    let ms_flat = champ.move_speed_flat + s_ms_flat + mods.rune_move_speed_flat;
    let ms_pct = s_ms_pct + mods.opt_move_speed_percent + mods.rune_move_speed_percent;
    let final_ms = resolve_move_speed(ms_flat, ms_pct);

    let health_mult = 1.0 + item_bhp_mult_add;
    let mana_bonus_ap = bmana_to_ap * pool_bonus_mana;
    let mana_bonus_hp = bmana_to_hp * pool_bonus_mana;
    let eff_item_bhp = (s_hp + mana_bonus_hp) * health_mult;
    let dawncore_ap = if ap_per_mr_unit > 0.0 && mr_unit_thresh > 0.0 {
        (pool_mana_regen_pct / mr_unit_thresh) * ap_per_mr_unit
    } else {
        0.0
    };
    let void_infusion_ap = bhp_to_ap * eff_item_bhp;
    let perm_bonus_ap = mana_bonus_ap + dawncore_ap + mods.opt_bonus_ap + void_infusion_ap;
    let bonus_ap = perm_bonus_ap + rapids_ap;
    let awe_ad = mmana_to_ad * total_mana;
    let perm_bonus_ad = awe_ad + bhp_to_ad * eff_item_bhp + base_ad_to_ad * base_ad;
    let bonus_ad = perm_bonus_ad + mods.opt_hubris_ad;
    let famine_ah = if has_famine {
        famine_base_ah + (s_ad + bonus_ad).max(0.0) * famine_ratio
    } else {
        0.0
    };
    let harmony_hsp = bmana_to_hsp * pool_bonus_mana;
    let swiftmarch_af = final_ms.max(0.0) * adaptive_per_ms;

    let ap_mult = 1.0 + ap_mult_add;
    let perm_ap_mult = 1.0 + perm_ap_mult_add;
    let quest_ap_mult = if mods.role_is_mid_quest != 0 {
        mods.mid_quest_ap_percent / 100.0
    } else {
        0.0
    };
    let quest_bad_mult = if mods.role_is_mid_quest != 0 {
        1.0 + mods.mid_quest_bonus_ad_percent / 100.0
    } else {
        1.0
    };

    let adaptive_excl_ap = rapids_ap + void_infusion_ap + mana_bonus_ap;
    let adaptive_excl_ad = awe_ad;
    let (adaptive_ad, adaptive_ap) = adaptive_force_split(
        swiftmarch_af + mods.rune_adaptive_force,
        (s_ad + bonus_ad) * quest_bad_mult - adaptive_excl_ad,
        (s_ap + bonus_ap) * (ap_mult + quest_ap_mult) - adaptive_excl_ap,
        champ.adaptive_is_ap != 0,
    );

    let raw_ap = s_ap + bonus_ap + adaptive_ap;
    let final_ap = raw_ap * (ap_mult + quest_ap_mult);

    let total_as_bonus = level_as_bonus + s_as + passive_as + mods.rune_attack_speed_percent;
    let final_as = attack_speed(champ.as_flat, champ.as_ratio, total_as_bonus, f64::INFINITY);

    let lethality = s_leth + mods.rune_lethality;
    let mut eff_bhp = eff_item_bhp + mods.rune_bonus_health;
    let mut converted_bad = 0.0;
    if champ.hp_to_ad_ratio > 0.0 {
        converted_bad = eff_bhp * champ.hp_to_ad_ratio;
        eff_bhp = 0.0;
    }
    let total_hp = base_hp + eff_bhp;

    let raw_bad = s_ad + bonus_ad + adaptive_ad + converted_bad;
    let mut final_bad = raw_bad * quest_bad_mult;
    let mut total_ad = base_ad + final_bad;
    if mods.opt_retribution_ad_ratio > 0.0 {
        let retrib = total_ad * mods.opt_retribution_ad_ratio;
        final_bad += retrib;
        total_ad += retrib;
    }

    let level_ad_growth = base_ad - champ.ad_flat;
    let evo_ad = level_ad_growth + s_ad + perm_bonus_ad;
    let item_flat_ap = s_ap - mods.ext_ability_power;
    let evo_ap = (item_flat_ap + perm_bonus_ap) * perm_ap_mult;
    let evo_as = level_as_bonus + s_as;

    let final_armor = round_even(base_armor + s_armor + terminus_resists + mods.rune_armor);
    let final_mr = round_even(base_mr + s_mr + terminus_resists + mods.rune_magic_resist);
    let final_apen_pct = combine_multiplicative(s_apen_pct / 100.0, terminus_pen / 100.0) * 100.0;
    let final_mpen_pct = combine_multiplicative(s_mpen_pct / 100.0, terminus_pen / 100.0) * 100.0;
    let r_total_hp = round_even(total_hp);
    let r_eff_bhp = round_even(eff_bhp);

    ComputedStats {
        health: r_total_hp,
        attack_damage: round_even(total_ad),
        ability_power: round_even(final_ap),
        armor: final_armor,
        magic_resistance: final_mr,
        attack_speed: final_as,
        attack_speed_ratio: champ.as_ratio,
        bonus_attack_speed: total_as_bonus,
        magic_penetration_flat: s_mpen_flat + mods.rune_magic_pen_flat,
        magic_penetration_percent: final_mpen_pct,
        base_attack_damage: round_even(base_ad),
        bonus_attack_damage: round_even(final_bad),
        bonus_health: r_eff_bhp,
        base_health: r_total_hp - r_eff_bhp,
        bonus_armor: round_even(s_armor + terminus_resists + mods.rune_armor),
        bonus_magic_resistance: round_even(s_mr + terminus_resists + mods.rune_magic_resist),
        lethality,
        flat_armor_penetration: lethality,
        armor_penetration_percent: final_apen_pct,
        armor_penetration_bonus_percent: s_apen_bonus_pct,
        critical_strike_chance: s_crit,
        max_mana: round_even(total_mana),
        bonus_mana: round_even(pool_bonus_mana),
        resource_regen_per_second: resource_regen_per_sec,
        base_health_regen_per_five: base_hp_regen,
        health_regen_per_five: hp_regen_per_five,
        health_regen_per_second: hp_regen_per_sec,
        lifesteal_percent: s_lifesteal + mods.rune_lifesteal_percent,
        omnivamp_percent: s_omnivamp + mods.opt_bonus_omnivamp,
        heal_and_shield_power_percent: s_hsp + harmony_hsp * 100.0 + mods.rune_heal_and_shield_power_percent,
        health_regen_percent: s_hp_regen_pct,
        tenacity_percent: s_tenacity,
        gold_per_10: s_gp10,
        critical_strike_damage_percent: s_crit_dmg,
        ability_haste: s_ah + famine_ah + mods.rune_ability_haste,
        basic_ability_haste: basic_ah + mods.rune_basic_ability_haste,
        ultimate_haste: ult_ah + mods.rune_ultimate_haste,
        item_haste: mods.rune_item_haste,
        level,
        is_melee: champ.is_melee,
        move_speed: final_ms,
        move_speed_flat: ms_flat,
        move_speed_percent: ms_pct,
        evolution_attack_damage: evo_ad,
        evolution_ability_power: evo_ap,
        evolution_attack_speed_percent: evo_as,
        item_stat_type_count: stat_types,
    }
}
