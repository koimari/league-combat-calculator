"""Canonical Python -> Rust combat engine bridge (`liblcc_kernel.so`).

One home for all C-ABI struct mirrors, packers, and high-level entrypoints:
  - `compile_build_evaluator` (`lcc_eval_build_batch` -> `optimize.rs` -> `stats.rs` + `fight.rs`)
  - `run_fight_kernel` (`lcc_run_fight` -> `fight.rs`)
  - `run_survival_walk_kernel` (`lcc_run_survival_walk` -> `survival.rs`)
  - `compute_stats_kernel` (`lcc_compute_stats` -> `stats.rs`)
"""

from __future__ import annotations

import ctypes
import math
from collections.abc import Mapping, Sequence
from typing import TYPE_CHECKING, Any

from .attack_cadence import champion_windup
from .champions import get_champion_cast_echo, get_champion_cast_order, parse_champion_abilities
from .item_effects import (
    ITEM_EFFECTS,
    SLAY_OMNIVAMP_KEY,
    endless_hunger_input_omnivamp,
    entry_schema_keys,
    grouped_sustain_stat_percent,
    hubris_input_bonus_ad,
    input_option_crit_chance,
    input_option_retribution_bonus_ad,
    input_option_stat_bonuses,
    slay_takedown_omnivamp,
)
from .item_stat_block import champion_stat_conversion, get_item_stats, item_mana_reaches_pool
from .role_quests import MID_QUEST_AP_PERCENT, MID_QUEST_BONUS_AD_PERCENT
from .rune_effects import RUNE_EFFECTS, RunePage, rune_stat_grants
from .rust_kernel import _require_lib

if TYPE_CHECKING:
    from .fight_params import FightParams

_DMG_CODE = {"physical": 0, "magic": 1, "true": 2}
_IMMOB = frozenset(
    {
        "stun",
        "root",
        "snare",
        "airborne",
        "knockup",
        "knockback",
        "pull",
        "charm",
        "fear",
        "taunt",
        "suppression",
        "sleep",
        "berserk",
        "suspension",
        "stasis",
        "immobilize",
    }
)


# ── C-ABI Struct Mirrors ─────────────────────────────────────────────────────


class ChampionSpecC(ctypes.Structure):
    _fields_ = [
        ("hp_flat", ctypes.c_double),
        ("hp_per_level", ctypes.c_double),
        ("ad_flat", ctypes.c_double),
        ("ad_per_level", ctypes.c_double),
        ("armor_flat", ctypes.c_double),
        ("armor_per_level", ctypes.c_double),
        ("mr_flat", ctypes.c_double),
        ("mr_per_level", ctypes.c_double),
        ("mana_flat", ctypes.c_double),
        ("mana_per_level", ctypes.c_double),
        ("mana_regen_flat", ctypes.c_double),
        ("mana_regen_per_level", ctypes.c_double),
        ("hp_regen_flat", ctypes.c_double),
        ("hp_regen_per_level", ctypes.c_double),
        ("as_flat", ctypes.c_double),
        ("as_ratio", ctypes.c_double),
        ("as_per_level", ctypes.c_double),
        ("move_speed_flat", ctypes.c_double),
        ("hp_to_ad_ratio", ctypes.c_double),
        ("is_melee", ctypes.c_int32),
        ("takes_item_mana", ctypes.c_int32),
        ("adaptive_is_ap", ctypes.c_int32),
        ("is_kaisa", ctypes.c_int32),
    ]


class ItemStatSpecC(ctypes.Structure):
    _fields_ = [
        ("health", ctypes.c_double),
        ("attack_damage", ctypes.c_double),
        ("ability_power", ctypes.c_double),
        ("armor", ctypes.c_double),
        ("magic_resistance", ctypes.c_double),
        ("attack_speed_percent", ctypes.c_double),
        ("magic_penetration_flat", ctypes.c_double),
        ("magic_penetration_percent", ctypes.c_double),
        ("lethality", ctypes.c_double),
        ("armor_penetration_percent", ctypes.c_double),
        ("armor_penetration_bonus_percent", ctypes.c_double),
        ("critical_strike_chance", ctypes.c_double),
        ("mana", ctypes.c_double),
        ("ability_haste", ctypes.c_double),
        ("mana_regen_percent", ctypes.c_double),
        ("lifesteal_percent", ctypes.c_double),
        ("omnivamp_percent", ctypes.c_double),
        ("heal_and_shield_power_percent", ctypes.c_double),
        ("health_regen_flat", ctypes.c_double),
        ("health_regen_percent", ctypes.c_double),
        ("tenacity_percent", ctypes.c_double),
        ("gold_per_10", ctypes.c_double),
        ("critical_strike_damage_percent", ctypes.c_double),
        ("move_speed_flat", ctypes.c_double),
        ("move_speed_percent", ctypes.c_double),
        ("bonus_mana_to_ap_ratio", ctypes.c_double),
        ("bonus_mana_to_health_ratio", ctypes.c_double),
        ("bonus_mana_to_hsp_ratio", ctypes.c_double),
        ("max_mana_to_ad_ratio", ctypes.c_double),
        ("bonus_health_to_ap_ratio", ctypes.c_double),
        ("bonus_health_to_ad_ratio", ctypes.c_double),
        ("base_ad_to_ad_ratio", ctypes.c_double),
        ("item_bonus_health_multiplier_add", ctypes.c_double),
        ("ap_multiplier_add", ctypes.c_double),
        ("permanent_ap_multiplier_add", ctypes.c_double),
        ("ap_per_mana_regen_unit", ctypes.c_double),
        ("mana_regen_unit_threshold", ctypes.c_double),
        ("rapids_bonus_ap", ctypes.c_double),
        ("passive_as_melee", ctypes.c_double),
        ("passive_as_ranged", ctypes.c_double),
        ("passive_as_flat", ctypes.c_double),
        ("basic_ability_haste", ctypes.c_double),
        ("ultimate_haste", ctypes.c_double),
        ("adaptive_force_per_ms", ctypes.c_double),
        ("terminus_dark_max_stacks", ctypes.c_double),
        ("terminus_light_resist_min", ctypes.c_double),
        ("terminus_light_resist_max", ctypes.c_double),
        ("terminus_dark_pen_per_stack", ctypes.c_double),
        ("famine_base_ah", ctypes.c_double),
        ("famine_bonus_ad_to_ah_melee", ctypes.c_double),
        ("famine_bonus_ad_to_ah_ranged", ctypes.c_double),
        ("unique_id", ctypes.c_int32),
    ]


class StatModifiersInputC(ctypes.Structure):
    _fields_ = [
        ("level", ctypes.c_uint32),
        ("role_is_mid_quest", ctypes.c_int32),
        ("mid_quest_ap_percent", ctypes.c_double),
        ("mid_quest_bonus_ad_percent", ctypes.c_double),
        ("opt_bonus_health", ctypes.c_double),
        ("opt_bonus_mana", ctypes.c_double),
        ("opt_bonus_ap", ctypes.c_double),
        ("opt_crit_chance", ctypes.c_double),
        ("opt_move_speed_percent", ctypes.c_double),
        ("opt_hubris_ad", ctypes.c_double),
        ("opt_bonus_omnivamp", ctypes.c_double),
        ("opt_retribution_ad_ratio", ctypes.c_double),
        ("ext_ability_power", ctypes.c_double),
        ("ext_ability_haste", ctypes.c_double),
        ("ext_attack_speed_percent", ctypes.c_double),
        ("rune_adaptive_force", ctypes.c_double),
        ("rune_attack_speed_percent", ctypes.c_double),
        ("rune_lethality", ctypes.c_double),
        ("rune_magic_pen_flat", ctypes.c_double),
        ("rune_bonus_health", ctypes.c_double),
        ("rune_max_mana", ctypes.c_double),
        ("rune_armor", ctypes.c_double),
        ("rune_magic_resist", ctypes.c_double),
        ("rune_move_speed_flat", ctypes.c_double),
        ("rune_move_speed_percent", ctypes.c_double),
        ("rune_lifesteal_percent", ctypes.c_double),
        ("rune_heal_and_shield_power_percent", ctypes.c_double),
        ("rune_ability_haste", ctypes.c_double),
        ("rune_basic_ability_haste", ctypes.c_double),
        ("rune_ultimate_haste", ctypes.c_double),
        ("rune_item_haste", ctypes.c_double),
    ]


class ComputedStatsC(ctypes.Structure):
    _fields_ = [
        ("health", ctypes.c_double),
        ("attack_damage", ctypes.c_double),
        ("ability_power", ctypes.c_double),
        ("armor", ctypes.c_double),
        ("magic_resistance", ctypes.c_double),
        ("attack_speed", ctypes.c_double),
        ("attack_speed_ratio", ctypes.c_double),
        ("bonus_attack_speed", ctypes.c_double),
        ("magic_penetration_flat", ctypes.c_double),
        ("magic_penetration_percent", ctypes.c_double),
        ("base_attack_damage", ctypes.c_double),
        ("bonus_attack_damage", ctypes.c_double),
        ("bonus_health", ctypes.c_double),
        ("base_health", ctypes.c_double),
        ("bonus_armor", ctypes.c_double),
        ("bonus_magic_resistance", ctypes.c_double),
        ("lethality", ctypes.c_double),
        ("flat_armor_penetration", ctypes.c_double),
        ("armor_penetration_percent", ctypes.c_double),
        ("armor_penetration_bonus_percent", ctypes.c_double),
        ("critical_strike_chance", ctypes.c_double),
        ("max_mana", ctypes.c_double),
        ("bonus_mana", ctypes.c_double),
        ("resource_regen_per_second", ctypes.c_double),
        ("base_health_regen_per_five", ctypes.c_double),
        ("health_regen_per_five", ctypes.c_double),
        ("health_regen_per_second", ctypes.c_double),
        ("lifesteal_percent", ctypes.c_double),
        ("omnivamp_percent", ctypes.c_double),
        ("heal_and_shield_power_percent", ctypes.c_double),
        ("health_regen_percent", ctypes.c_double),
        ("tenacity_percent", ctypes.c_double),
        ("gold_per_10", ctypes.c_double),
        ("critical_strike_damage_percent", ctypes.c_double),
        ("ability_haste", ctypes.c_double),
        ("basic_ability_haste", ctypes.c_double),
        ("ultimate_haste", ctypes.c_double),
        ("item_haste", ctypes.c_double),
        ("level", ctypes.c_uint32),
        ("is_melee", ctypes.c_int32),
        ("move_speed", ctypes.c_double),
        ("move_speed_flat", ctypes.c_double),
        ("move_speed_percent", ctypes.c_double),
        ("evolution_attack_damage", ctypes.c_double),
        ("evolution_ability_power", ctypes.c_double),
        ("evolution_attack_speed_percent", ctypes.c_double),
        ("item_stat_type_count", ctypes.c_uint32),
    ]


class WindupSpecC(ctypes.Structure):
    _fields_ = [("percent", ctypes.c_double), ("modifier", ctypes.c_double), ("base_attack_speed", ctypes.c_double)]


class AsWindowSpecC(ctypes.Structure):
    _fields_ = [
        ("start", ctypes.c_double),
        ("end", ctypes.c_double),
        ("bonus_percent", ctypes.c_double),
        ("stack_group_id", ctypes.c_uint32),
    ]


class DecayingRampSpecC(ctypes.Structure):
    _fields_ = [
        ("active", ctypes.c_int32),
        ("per_stack", ctypes.c_double),
        ("first_stack", ctypes.c_double),
        ("max_stacks", ctypes.c_int32),
        ("stack_duration", ctypes.c_double),
        ("stacks_from_swings", ctypes.c_int32),
    ]


class RearmedWindowSpecC(ctypes.Structure):
    _fields_ = [
        ("active", ctypes.c_int32),
        ("bonus_percent", ctypes.c_double),
        ("duration", ctypes.c_double),
        ("cooldown", ctypes.c_double),
        ("attack_refund", ctypes.c_double),
        ("crit_refund", ctypes.c_double),
    ]


class ResolvedDefensesC(ctypes.Structure):
    _fields_ = [
        ("magic_shield", ctypes.c_double),
        ("physical_shield", ctypes.c_double),
        ("general_shield", ctypes.c_double),
        ("reactive_shield_amount", ctypes.c_double),
        ("reactive_shield_damage_type", ctypes.c_uint32),
        ("reactive_shield_duration", ctypes.c_double),
        ("reactive_shield_cooldown", ctypes.c_double),
        ("bloodthirster_shield_cap", ctypes.c_double),
        ("bloodthirster_starting_shield", ctypes.c_double),
        ("spell_shield_ready", ctypes.c_int32),
        ("basic_damage_multiplier", ctypes.c_double),
        ("incoming_damage_multiplier", ctypes.c_double),
        ("incoming_damage_linger", ctypes.c_double),
        ("incoming_damage_cooldown", ctypes.c_double),
        ("champion_damage_flat_reduction", ctypes.c_double),
        ("champion_dot_damage_flat_reduction", ctypes.c_double),
        ("basic_damage_flat_reduction", ctypes.c_double),
        ("basic_damage_flat_reduction_cap", ctypes.c_double),
        ("critical_strike_damage_multiplier", ctypes.c_double),
        ("healing_received_multiplier", ctypes.c_double),
        ("maw_lifeline_omnivamp_percent", ctypes.c_double),
        ("threshold_shield_amount", ctypes.c_double),
        ("threshold_shield_health_ratio", ctypes.c_double),
        ("threshold_shield_duration", ctypes.c_double),
        ("threshold_shield_damage_type", ctypes.c_uint32),
        ("threshold_health_bonus", ctypes.c_double),
        ("threshold_health_heal", ctypes.c_double),
        ("threshold_health_ratio", ctypes.c_double),
        ("threshold_health_duration", ctypes.c_double),
        ("revive_health_amount", ctypes.c_double),
        ("revive_delay", ctypes.c_double),
        ("revive_cooldown", ctypes.c_double),
        ("damage_deferral_fraction", ctypes.c_double),
        ("damage_deferral_duration", ctypes.c_double),
        ("damage_deferral_ticks", ctypes.c_int32),
        ("defy_window", ctypes.c_double),
        ("defy_heal_bonus_ad_ratio", ctypes.c_double),
        ("defy_heal_duration", ctypes.c_double),
        ("defy_heal_ticks", ctypes.c_int32),
        ("force_stack_duration", ctypes.c_double),
        ("force_max_stacks", ctypes.c_int32),
        ("force_stack_interval", ctypes.c_double),
        ("force_immobilize_stacks", ctypes.c_int32),
        ("force_bonus_magic_resistance", ctypes.c_double),
        ("force_bonus_move_speed_percent", ctypes.c_double),
        ("jaksho_stack_interval", ctypes.c_double),
        ("jaksho_max_stacks", ctypes.c_int32),
        ("jaksho_bonus_resistance_multiplier", ctypes.c_double),
        ("starting_stasis_duration", ctypes.c_double),
    ]


class DamagePartC(ctypes.Structure):
    _fields_ = [
        ("damage_type", ctypes.c_uint32),
        ("amount", ctypes.c_double),
        ("count", ctypes.c_int32),
        ("time_offset", ctypes.c_double),
        ("hit_interval", ctypes.c_double),
        ("hp_scaled_kind", ctypes.c_uint32),
        ("hp_scaled_ratio", ctypes.c_double),
        ("hp_scaled_base", ctypes.c_double),
        ("hp_scaled_cap", ctypes.c_double),
        ("hp_scaled_step_val", ctypes.c_double),
        ("crit_effectiveness", ctypes.c_double),
        ("basic_damage", ctypes.c_int32),
        ("cc_kind", ctypes.c_uint32),
        ("cc_duration", ctypes.c_double),
        ("bonus_ad_ratio", ctypes.c_double),
        ("dot_stack_scaled", ctypes.c_int32),
        ("stack_scaled_kind", ctypes.c_uint32),
        ("stack_scaled_base", ctypes.c_double),
        ("stack_scaled_per", ctypes.c_double),
    ]


class AbilitySlotC(ctypes.Structure):
    _fields_ = [
        ("slot_id", ctypes.c_uint32),
        ("is_ultimate", ctypes.c_int32),
        ("is_passive", ctypes.c_int32),
        ("is_recast", ctypes.c_int32),
        ("parent_slot_id", ctypes.c_int32),
        ("cooldown", ctypes.c_double),
        ("cast_time", ctypes.c_double),
        ("resource_cost", ctypes.c_double),
        ("resource_kind", ctypes.c_uint32),
        ("max_charges", ctypes.c_int32),
        ("charge_recharge", ctypes.c_double),
        ("charge_gap", ctypes.c_double),
        ("parts_offset", ctypes.c_uint32),
        ("parts_len", ctypes.c_uint32),
        ("dot_duration", ctypes.c_double),
        ("dot_tick_interval", ctypes.c_double),
        ("empowers_next_auto", ctypes.c_int32),
        ("empowers_auto_count", ctypes.c_int32),
        ("empowers_auto_delay", ctypes.c_double),
        ("applies_item_on_hits", ctypes.c_int32),
        ("on_hit_effectiveness", ctypes.c_double),
        ("is_on_hit_passive", ctypes.c_int32),
        ("on_hit_raw", ctypes.c_double),
        ("on_hit_dmg_type", ctypes.c_uint32),
        ("on_hit_every_n", ctypes.c_int32),
        ("on_hit_max_procs", ctypes.c_int32),
        ("on_hit_crit_eff", ctypes.c_double),
        ("on_hit_proc_cd", ctypes.c_double),
        ("on_hit_min_dmg", ctypes.c_double),
        ("on_hit_max_hp_ratio", ctypes.c_double),
        ("on_hit_cur_hp_ratio", ctypes.c_double),
        ("on_hit_missing_hp_ratio", ctypes.c_double),
        ("on_hit_active_duration", ctypes.c_double),
        ("area_damage", ctypes.c_int32),
        ("skillshot", ctypes.c_int32),
        ("proc_count", ctypes.c_int32),
        ("requires_swings", ctypes.c_int32),
        ("total_ticks", ctypes.c_int32),
        ("stat_buff_as_pct", ctypes.c_double),
        ("stat_buff_ad", ctypes.c_double),
        ("stat_buff_ap", ctypes.c_double),
        ("stat_buff_crit_pct", ctypes.c_double),
        ("stat_buff_armor_pen_pct", ctypes.c_double),
        ("stat_buff_mpen_pct", ctypes.c_double),
        ("stat_buff_duration", ctypes.c_double),
        ("stat_buff_start_offset", ctypes.c_double),
        ("crit_chance_mult", ctypes.c_double),
        ("crit_dmg_factor", ctypes.c_double),
        ("excess_crit_ad_per_pct", ctypes.c_double),
        ("debuff_armor_flat", ctypes.c_double),
        ("debuff_armor_pct", ctypes.c_double),
        ("debuff_mr_flat", ctypes.c_double),
        ("debuff_mr_pct", ctypes.c_double),
        ("debuff_amp_pct", ctypes.c_double),
        ("debuff_duration", ctypes.c_double),
        ("debuff_max_stacks", ctypes.c_int32),
        ("debuff_threshold_hits", ctypes.c_int32),
        ("stored_damage_ratio", ctypes.c_double),
        ("stored_damage_delay", ctypes.c_double),
        ("stored_damage_type", ctypes.c_uint32),
        ("execute_threshold_ratio", ctypes.c_double),
        ("swing_ramp", DecayingRampSpecC),
        ("stacking_dot_per_stack", ctypes.c_double),
        ("stacking_dot_max_stacks", ctypes.c_int32),
        ("stacking_dot_duration", ctypes.c_double),
        ("stacking_dot_interval", ctypes.c_double),
        ("stacking_dot_dmg_type", ctypes.c_uint32),
        ("stacking_dot_extra_eff", ctypes.c_double),
        ("stacking_dot_bonus_ad_ratio", ctypes.c_double),
        ("stacking_dot_applied_by_autos", ctypes.c_int32),
        ("stacking_dot_starting_stacks", ctypes.c_int32),
        ("applies_dot_stack", ctypes.c_int32),
        ("stack_buff_trigger_stacks", ctypes.c_int32),
        ("stack_buff_duration", ctypes.c_double),
        ("stack_buff_bonus_ad", ctypes.c_double),
        ("swing_cd_refund_flat", ctypes.c_double),
        ("swing_cd_refund_pct", ctypes.c_double),
        ("cast_instances", ctypes.c_int32),
        ("on_hit_counts_ability_hits", ctypes.c_int32),
        ("on_hit_ramping", ctypes.c_int32),
        ("on_hit_applies_on_ability_on_hits", ctypes.c_int32),
        ("on_hit_stack_ramp_per", ctypes.c_double),
        ("on_hit_stack_ramp_max", ctypes.c_int32),
        ("on_hit_slot_stack_slot_id", ctypes.c_int32),
        ("on_hit_slot_stack_mult", ctypes.c_int32),
        ("armed_active", ctypes.c_int32),
        ("armed_requested", ctypes.c_int32),
        ("armed_at_start", ctypes.c_int32),
        ("armed_max_stacks", ctypes.c_int32),
        ("armed_hits_required", ctypes.c_int32),
        ("armed_per_cast", ctypes.c_int32),
        ("armed_cd", ctypes.c_double),
        ("armed_cd_refund_per_cast", ctypes.c_double),
        ("armed_stack_seconds", ctypes.c_double),
        ("armed_flags", ctypes.c_uint32),
        ("armed_slot_mask", ctypes.c_uint32),
        ("auto_stack_every", ctypes.c_int32),
        ("requires_auto_coupling", ctypes.c_int32),
        ("ability_on_hit_hits", ctypes.c_int32),
        ("echo_delay", ctypes.c_double),
        ("is_untimed_slot", ctypes.c_int32),
        ("auto_conv_active", ctypes.c_int32),
        ("auto_conv_bonus_raw", ctypes.c_double),
        ("auto_conv_dmg_type", ctypes.c_uint32),
        ("auto_conv_count", ctypes.c_int32),
        ("cast_requires_stacks", ctypes.c_int32),
        ("on_hit_missing_hp_amp", ctypes.c_double),
        ("stack_cd_table", ctypes.c_double * 4),
        ("has_spellblade_true", ctypes.c_int32),
        ("empowers_burst_as", ctypes.c_double),
        ("empowers_rides_auto", ctypes.c_int32),
    ]


class BurnSpecC(ctypes.Structure):
    _fields_ = [
        ("kind", ctypes.c_uint32),
        ("base", ctypes.c_double),
        ("max_hp_ratio", ctypes.c_double),
        ("ap_ratio", ctypes.c_double),
        ("bonus_hp_ratio", ctypes.c_double),
        ("duration", ctypes.c_double),
        ("tick_interval", ctypes.c_double),
        ("cooldown", ctypes.c_double),
        ("damage_type", ctypes.c_uint32),
        ("mr_shred_flat", ctypes.c_double),
    ]


class CastProcSpecC(ctypes.Structure):
    _fields_ = [
        ("kind", ctypes.c_uint32),
        ("raw_damage", ctypes.c_double),
        ("max_hp_ratio", ctypes.c_double),
        ("damage_type", ctypes.c_uint32),
        ("cooldown", ctypes.c_double),
        ("stack_required", ctypes.c_int32),
        ("stack_window", ctypes.c_double),
        ("ability_only", ctypes.c_int32),
        ("damage_threshold_ratio", ctypes.c_double),
        ("on_attack_cd_refund", ctypes.c_double),
        ("ap_ratio", ctypes.c_double),
    ]


class FirstAutoSpecC(ctypes.Structure):
    _fields_ = [
        ("active", ctypes.c_int32),
        ("raw_damage", ctypes.c_double),
        ("cur_hp_ratio", ctypes.c_double),
        ("cap", ctypes.c_double),
        ("damage_type", ctypes.c_uint32),
        ("energized_ability_trigger", ctypes.c_int32),
        ("temp_lethality", ctypes.c_double),
        ("temp_lethality_duration", ctypes.c_double),
        ("energized_max_stacks", ctypes.c_int32),
        ("energized_attack_stacks", ctypes.c_int32),
    ]


class ActiveItemSpecC(ctypes.Structure):
    _fields_ = [
        ("active", ctypes.c_int32),
        ("raw_damage", ctypes.c_double),
        ("low_hp_mult", ctypes.c_double),
        ("low_hp_threshold", ctypes.c_double),
        ("damage_type", ctypes.c_uint32),
        ("cooldown", ctypes.c_double),
        ("is_auto_reset", ctypes.c_int32),
        ("total_ad_ratio", ctypes.c_double),
    ]


class ItemFightSpecC(ctypes.Structure):
    _fields_ = [
        ("crit_damage_bonus", ctypes.c_double),
        ("navori_refund_pct", ctypes.c_double),
        ("sundered_sky_cd", ctypes.c_double),
        ("sundered_sky_crit_ratio", ctypes.c_double),
        ("fiendhunter_count", ctypes.c_int32),
        ("fiendhunter_as_pct", ctypes.c_double),
        ("fiendhunter_dur", ctypes.c_double),
        ("fiendhunter_true_ratio", ctypes.c_double),
        ("fiendhunter_crit_ratio", ctypes.c_double),
        ("flat_phys_on_hit", ctypes.c_double),
        ("flat_magic_on_hit", ctypes.c_double),
        ("flat_true_on_hit", ctypes.c_double),
        ("magic_on_hit_bonus_ad_ratio", ctypes.c_double),
        ("magic_on_hit_ap_ratio", ctypes.c_double),
        ("botrk_current_hp_ratio", ctypes.c_double),
        ("botrk_min_damage", ctypes.c_double),
        ("kraken_base_damage", ctypes.c_double),
        ("kraken_missing_hp_amp_max", ctypes.c_double),
        ("guinsoo_phantom_enabled", ctypes.c_int32),
        ("guinsoo_stacks_required", ctypes.c_int32),
        ("guinsoo_phantom_every", ctypes.c_int32),
        ("hullbreaker_every", ctypes.c_int32),
        ("hullbreaker_damage", ctypes.c_double),
        ("item_ramp", DecayingRampSpecC),
        ("rearmed_window", RearmedWindowSpecC),
        ("spellblade_raw", ctypes.c_double),
        ("spellblade_dmg_type", ctypes.c_uint32),
        ("spellblade_cd", ctypes.c_double),
        ("spellblade_weave_delay", ctypes.c_double),
        ("spellblade_double_on_hit", ctypes.c_int32),
        ("spellblade_mana_restore", ctypes.c_double),
        ("expose_weakness_amp", ctypes.c_double),
        ("muramana_ability_raw", ctypes.c_double),
        ("burns", BurnSpecC * 6),
        ("num_burns", ctypes.c_uint32),
        ("procs", CastProcSpecC * 6),
        ("num_procs", ctypes.c_uint32),
        ("first_autos", FirstAutoSpecC * 4),
        ("num_first_autos", ctypes.c_uint32),
        ("actives", ActiveItemSpecC * 3),
        ("num_actives", ctypes.c_uint32),
        ("black_cleaver_pct_per_stack", ctypes.c_double),
        ("black_cleaver_max_stacks", ctypes.c_int32),
        ("bloodletter_pct_per_stack", ctypes.c_double),
        ("bloodletter_max_stacks", ctypes.c_int32),
        ("terminus_dark_pen_per_stack", ctypes.c_double),
        ("terminus_dark_max_stacks", ctypes.c_int32),
        ("shadowflame_amp", ctypes.c_double),
        ("shadowflame_threshold", ctypes.c_double),
        ("horizon_amp", ctypes.c_double),
        ("riftmaker_amp_per_sec", ctypes.c_double),
        ("riftmaker_amp_max", ctypes.c_double),
        ("haunting_guise_amp_per_sec", ctypes.c_double),
        ("haunting_guise_amp_max", ctypes.c_double),
        ("shojin_amp_per_stack", ctypes.c_double),
        ("shojin_max_stacks", ctypes.c_int32),
        ("abyssal_magic_amp", ctypes.c_double),
        ("actualizer_ability_amp", ctypes.c_double),
        ("actualizer_dur", ctypes.c_double),
        ("actualizer_cd_speed", ctypes.c_double),
        ("actualizer_mana_mult", ctypes.c_double),
        ("hexoptics_amp", ctypes.c_double),
        ("immortal_path_amp", ctypes.c_double),
        ("imperial_mandate_amp", ctypes.c_double),
        ("imperial_mandate_dur", ctypes.c_double),
        ("immobilize_haste", ctypes.c_double),
        ("ldr_max_amp", ctypes.c_double),
        ("ldr_bonus_hp_cap", ctypes.c_double),
        ("collector_threshold", ctypes.c_double),
        ("shield_reaver_mult", ctypes.c_double),
    ]


class RuneFightSpecC(ctypes.Structure):
    _fields_ = [
        ("keystone_kind", ctypes.c_uint32),
        ("ks_raw", ctypes.c_double),
        ("ks_dmg_type", ctypes.c_uint32),
        ("ks_cooldown", ctypes.c_double),
        ("ks_bonus_as_pct", ctypes.c_double),
        ("ks_initial_stacks", ctypes.c_int32),
        ("ks_max_stacks", ctypes.c_int32),
        ("ks_stack_duration", ctypes.c_double),
        ("ks_expiry_step", ctypes.c_double),
        ("ks_amp_pct", ctypes.c_double),
        ("ks_adaptive_per_stack", ctypes.c_double),
        ("ks_bolt_raw", ctypes.c_double),
        ("ks_bolt_as_scale", ctypes.c_double),
        ("ks_threshold_ratio", ctypes.c_double),
        ("ks_bonus_ad_ratio", ctypes.c_double),
        ("ks_ap_ratio", ctypes.c_double),
        ("coup_amp", ctypes.c_double),
        ("coup_threshold", ctypes.c_double),
        ("cut_down_amp", ctypes.c_double),
        ("cut_down_threshold", ctypes.c_double),
        ("last_stand_amp", ctypes.c_double),
        ("sudden_impact_raw", ctypes.c_double),
        ("sudden_impact_cd", ctypes.c_double),
        ("cheap_shot_raw", ctypes.c_double),
        ("cheap_shot_cd", ctypes.c_double),
        ("scorch_raw", ctypes.c_double),
        ("scorch_cd", ctypes.c_double),
        ("axiom_ult_amp", ctypes.c_double),
    ]


class FightConfigC(ctypes.Structure):
    _fields_ = [
        ("level", ctypes.c_uint32),
        ("duration", ctypes.c_double),
        ("one_rotation", ctypes.c_int32),
        ("auto_attacks_only", ctypes.c_int32),
        ("auto_attack_uptime", ctypes.c_double),
        ("deterministic", ctypes.c_int32),
        ("clip_to_window", ctypes.c_int32),
        ("include_actives", ctypes.c_int32),
        ("enforce_resource_limits", ctypes.c_int32),
        ("target_health", ctypes.c_double),
        ("target_max_health", ctypes.c_double),
        ("target_missing_health", ctypes.c_double),
        ("target_bonus_health", ctypes.c_double),
        ("target_armor", ctypes.c_double),
        ("target_bonus_armor", ctypes.c_double),
        ("target_mr", ctypes.c_double),
        ("target_bonus_mr", ctypes.c_double),
        ("target_defenses", ResolvedDefensesC),
        ("windup", WindupSpecC),
        ("base_attack_speed", ctypes.c_double),
        ("champ_crit_dmg_mult", ctypes.c_double),
        ("champ_basic_true_ratio", ctypes.c_double),
        ("champ_spellblade_true_ratio", ctypes.c_double),
        ("champ_double_shot_chance", ctypes.c_double),
        ("champ_double_shot_ratio", ctypes.c_double),
        ("champ_auto_override_ratio", ctypes.c_double),
        ("champ_auto_override_dmg_type", ctypes.c_uint32),
        ("champ_auto_override_ad_ratio", ctypes.c_double),
        ("champ_auto_override_replace_raw", ctypes.c_double),
        ("champ_auto_override_crit_as_bonus", ctypes.c_int32),
        ("champ_auto_override_win_start", ctypes.c_double),
        ("champ_auto_override_win_end", ctypes.c_double),
        ("num_extra_as_windows", ctypes.c_uint32),
        ("extra_as_windows", AsWindowSpecC * 4),
        ("lethal_bolt_unmitigated", ctypes.c_int32),
        ("champ_double_shot_per_cast", ctypes.c_int32),
        ("champ_auto_on_hit_eff", ctypes.c_double),
        ("stat_ramp_per_stack_ad", ctypes.c_double),
        ("stat_ramp_max_stacks", ctypes.c_int32),
        ("stat_ramp_duration", ctypes.c_double),
        ("stat_ramp_flags", ctypes.c_uint32),
        ("stat_ramp_filled_mult", ctypes.c_double),
        ("champ_spellblade_bonus_true_ratio", ctypes.c_double),
        ("champ_crit_magic_ratio", ctypes.c_double),
        ("use_authored_casts", ctypes.c_int32),
        ("num_authored_casts", ctypes.c_uint32),
        ("authored_slot_ord", ctypes.c_uint32 * 32),
        ("authored_time", ctypes.c_double * 32),
    ]


class FightEventOutC(ctypes.Structure):
    _fields_ = [
        ("time", ctypes.c_double),
        ("raw_damage", ctypes.c_double),
        ("mitigated_damage", ctypes.c_double),
        ("damage_type", ctypes.c_uint32),
        ("source_kind", ctypes.c_uint32),
        ("source_id", ctypes.c_uint32),
        ("is_ability", ctypes.c_int32),
        ("is_basic", ctypes.c_int32),
        ("is_dot", ctypes.c_int32),
        ("baseline_eff_armor", ctypes.c_double),
        ("baseline_eff_mr", ctypes.c_double),
        ("cc_kind", ctypes.c_uint32),
        ("cc_duration", ctypes.c_double),
    ]


class FightResultC(ctypes.Structure):
    _fields_ = [
        ("total_damage", ctypes.c_double),
        ("ability_damage", ctypes.c_double),
        ("auto_attack_damage", ctypes.c_double),
        ("effective_armor", ctypes.c_double),
        ("effective_mr", ctypes.c_double),
        ("num_auto_attacks", ctypes.c_int32),
        ("resource_spent", ctypes.c_double),
        ("resource_remaining", ctypes.c_double),
        ("ending_health", ctypes.c_double),
        ("shield_absorbed", ctypes.c_double),
        ("health_damage", ctypes.c_double),
        ("overkill", ctypes.c_double),
        ("event_count", ctypes.c_uint32),
        ("phantom_hit_count", ctypes.c_int32),
        ("shadowflame_bonus", ctypes.c_double),
    ]


class PartScalingC(ctypes.Structure):
    _fields_ = [
        ("base_amount", ctypes.c_double),
        ("bonus_ad_coeff", ctypes.c_double),
        ("ap_coeff", ctypes.c_double),
        ("bonus_hp_coeff", ctypes.c_double),
        ("bonus_armor_coeff", ctypes.c_double),
        ("bonus_mr_coeff", ctypes.c_double),
        ("bonus_mana_coeff", ctypes.c_double),
        ("bonus_as_coeff", ctypes.c_double),
        ("crit_coeff", ctypes.c_double),
        ("hp_base_ap_coeff", ctypes.c_double),
        ("hp_ratio_ap_coeff", ctypes.c_double),
        ("hp_base_bad_coeff", ctypes.c_double),
        ("hp_ratio_bad_coeff", ctypes.c_double),
    ]


class PoolItemC(ctypes.Structure):
    _fields_ = [
        ("stat_spec", ItemStatSpecC),
        ("fight_spec", ItemFightSpecC),
        ("spellblade_base_ad_ratio", ctypes.c_double),
        ("spellblade_ap_ratio", ctypes.c_double),
        ("spellblade_crit_bonus_max", ctypes.c_double),
        ("spellblade_mana_base_ad_ratio", ctypes.c_double),
        ("spellblade_mana_crit_ratio", ctypes.c_double),
        ("muramana_on_hit_mana_ratio", ctypes.c_double),
        ("muramana_ability_mana_ratio", ctypes.c_double),
        ("titanic_on_hit_hp_ratio", ctypes.c_double),
        ("titanic_active_hp_ratio", ctypes.c_double),
        ("active_ap_ratio", ctypes.c_double),
        ("active_total_ad_ratio", ctypes.c_double),
        ("shaped_charge_lethality_ratio", ctypes.c_double),
        ("actualizer_amp_per_100_bmana", ctypes.c_double),
        ("hullbreaker_base_ad_ratio", ctypes.c_double),
        ("hullbreaker_max_hp_ratio", ctypes.c_double),
        ("first_auto_max_hp_ratio", ctypes.c_double),
        ("first_auto_lethality_ratio", ctypes.c_double),
        ("gold", ctypes.c_int32),
    ]


_BOUND_LIB: ctypes.CDLL | None = None


def _get_lib() -> ctypes.CDLL:
    global _BOUND_LIB
    if _BOUND_LIB is not None:
        return _BOUND_LIB
    lib = _require_lib()
    lib.lcc_compute_stats.argtypes = (
        ctypes.POINTER(ChampionSpecC),
        ctypes.POINTER(ItemStatSpecC),
        ctypes.c_size_t,
        ctypes.POINTER(StatModifiersInputC),
        ctypes.POINTER(ComputedStatsC),
    )
    lib.lcc_compute_stats.restype = ctypes.c_int32
    lib.lcc_run_fight.argtypes = (
        ctypes.POINTER(ComputedStatsC),
        ctypes.POINTER(AbilitySlotC),
        ctypes.c_size_t,
        ctypes.POINTER(DamagePartC),
        ctypes.c_size_t,
        ctypes.POINTER(ItemFightSpecC),
        ctypes.POINTER(RuneFightSpecC),
        ctypes.POINTER(FightConfigC),
        ctypes.POINTER(FightEventOutC),
        ctypes.c_size_t,
        ctypes.POINTER(FightResultC),
    )
    lib.lcc_run_fight.restype = ctypes.c_int32
    lib.lcc_eval_build_batch.argtypes = (
        ctypes.POINTER(ChampionSpecC),
        ctypes.POINTER(AbilitySlotC),
        ctypes.c_size_t,
        ctypes.POINTER(DamagePartC),
        ctypes.POINTER(PartScalingC),
        ctypes.c_size_t,
        ctypes.POINTER(PoolItemC),
        ctypes.c_size_t,
        ctypes.POINTER(StatModifiersInputC),
        ctypes.POINTER(RuneFightSpecC),
        ctypes.POINTER(FightConfigC),
        ctypes.POINTER(ctypes.c_int32),
        ctypes.c_size_t,
        ctypes.c_size_t,
        ctypes.c_uint32,
        ctypes.POINTER(ctypes.c_double),
    )
    lib.lcc_eval_build_batch.restype = ctypes.c_int32
    _BOUND_LIB = lib
    return lib


# ── Packers ──────────────────────────────────────────────────────────────────


def pack_champion_spec(cdata: Mapping[str, Any]) -> ChampionSpecC:
    s = cdata["stats"]
    conv = champion_stat_conversion(cdata)
    hp_to_ad = float(getattr(conv, "attack_damage_ratio", 0.0)) if conv is not None else 0.0
    return ChampionSpecC(
        hp_flat=float(s["health"]["flat"]),
        hp_per_level=float(s["health"]["perLevel"]),
        ad_flat=float(s["attackDamage"]["flat"]),
        ad_per_level=float(s["attackDamage"]["perLevel"]),
        armor_flat=float(s["armor"]["flat"]),
        armor_per_level=float(s["armor"]["perLevel"]),
        mr_flat=float(s["magicResistance"]["flat"]),
        mr_per_level=float(s["magicResistance"]["perLevel"]),
        mana_flat=float(s.get("mana", {}).get("flat", 0.0)),
        mana_per_level=float(s.get("mana", {}).get("perLevel", 0.0)),
        mana_regen_flat=float(s.get("manaRegen", {}).get("flat", 0.0)),
        mana_regen_per_level=float(s.get("manaRegen", {}).get("perLevel", 0.0)),
        hp_regen_flat=float(s.get("healthRegen", {}).get("flat", 0.0)),
        hp_regen_per_level=float(s.get("healthRegen", {}).get("perLevel", 0.0)),
        as_flat=float(s["attackSpeed"]["flat"]),
        as_ratio=float(s.get("attackSpeedRatio", {}).get("flat", s["attackSpeed"]["flat"])),
        as_per_level=float(s["attackSpeed"]["perLevel"]),
        move_speed_flat=float(s["movespeed"]["flat"]),
        hp_to_ad_ratio=hp_to_ad,
        is_melee=(1 if cdata.get("attackType", "MELEE") == "MELEE" else 0),
        takes_item_mana=(1 if item_mana_reaches_pool(cdata) else 0),
        adaptive_is_ap=(1 if cdata.get("adaptiveType") == "MAGIC_DAMAGE" else 0),
        is_kaisa=(1 if cdata.get("name") == "Kai'Sa" else 0),
    )


def pack_item_stat_spec(item: Mapping[str, Any], uid: int) -> ItemStatSpecC:
    st = get_item_stats(item)
    name = str(item.get("name", ""))
    eff = ITEM_EFFECTS.get(name) if isinstance(ITEM_EFFECTS.get(name), dict) else {}
    t = eff.get("type")
    spec = ItemStatSpecC(
        health=float(st.get("health", 0.0)),
        attack_damage=float(st.get("attack_damage", 0.0)),
        ability_power=float(st.get("ability_power", 0.0)),
        armor=float(st.get("armor", 0.0)),
        magic_resistance=float(st.get("magic_resistance", 0.0)),
        attack_speed_percent=float(st.get("attack_speed_percent", 0.0)),
        magic_penetration_flat=float(st.get("magic_penetration_flat", 0.0)),
        magic_penetration_percent=float(st.get("magic_penetration_percent", 0.0)),
        lethality=float(st.get("lethality", 0.0)),
        armor_penetration_percent=float(st.get("armor_penetration_percent", 0.0)),
        armor_penetration_bonus_percent=float(st.get("armor_penetration_bonus_percent", 0.0)),
        critical_strike_chance=float(st.get("critical_strike_chance", 0.0)),
        mana=float(st.get("mana", 0.0)),
        ability_haste=float(st.get("ability_haste", 0.0)),
        mana_regen_percent=float(st.get("mana_regen_percent", 0.0)),
        lifesteal_percent=float(grouped_sustain_stat_percent((item,), "lifesteal_percent")),
        omnivamp_percent=float(st.get("omnivamp_percent", 0.0)),
        heal_and_shield_power_percent=float(st.get("heal_and_shield_power_percent", 0.0)),
        health_regen_flat=float(st.get("health_regen_flat", 0.0)),
        health_regen_percent=float(st.get("health_regen_percent", 0.0)),
        tenacity_percent=float(st.get("tenacity_percent", 0.0)),
        gold_per_10=float(st.get("gold_per_10", 0.0)),
        critical_strike_damage_percent=float(st.get("critical_strike_damage_percent", 0.0)),
        move_speed_flat=float(st.get("move_speed_flat", 0.0)),
        move_speed_percent=float(st.get("move_speed_percent", 0.0)),
        unique_id=uid,
    )
    if eff:
        if "ap_percent_increase" in eff:
            spec.ap_multiplier_add = float(eff["ap_percent_increase"])
            if name == "Rabadon's Deathcap":
                spec.permanent_ap_multiplier_add = float(eff["ap_percent_increase"])
        if name == "Blackfire Torch" and "ap_amp_per_target" in eff:
            spec.ap_multiplier_add = float(eff["ap_amp_per_target"])
        spec.bonus_mana_to_ap_ratio = float(eff.get("bonus_mana_to_ap_ratio", 0.0))
        spec.bonus_mana_to_health_ratio = float(eff.get("bonus_mana_to_health_ratio", 0.0))
        spec.bonus_mana_to_hsp_ratio = float(eff.get("bonus_mana_to_heal_shield_power_ratio", 0.0))
        if name == "Muramana":
            spec.max_mana_to_ad_ratio = float(eff.get("max_mana_to_ad_ratio", 0.0))
        spec.bonus_health_to_ap_ratio = float(eff.get("bonus_health_to_ap_ratio", 0.0))
        spec.bonus_health_to_ad_ratio = float(eff.get("bonus_health_to_ad_ratio", 0.0))
        spec.base_ad_to_ad_ratio = float(eff.get("base_ad_to_bonus_ad_ratio", eff.get("base_ad_to_ad_ratio", 0.0)))
        spec.item_bonus_health_multiplier_add = float(eff.get("item_bonus_health_ratio", eff.get("bonus_health_percent_increase", 0.0)))
        if "ap_per_mana_regen_unit" in eff:
            spec.ap_per_mana_regen_unit = float(eff["ap_per_mana_regen_unit"])
            spec.mana_regen_unit_threshold = float(eff.get("mana_regen_unit_threshold", 100.0))
        spec.rapids_bonus_ap = float(eff.get("rapids_bonus_ap", 0.0))
        spec.basic_ability_haste = float(eff.get("basic_ability_haste", 0.0))
        spec.ultimate_haste = float(eff.get("ultimate_haste", 0.0))
        spec.adaptive_force_per_ms = float(eff.get("adaptive_force_per_total_move_speed", eff.get("adaptive_force_per_move_speed", 0.0)))
        if t == "conditional_attack_speed":
            spec.passive_as_flat = float(eff.get("bonus_attack_speed_percent", 0.0))
        if "bonus_attack_speed_melee" in eff:
            spec.passive_as_melee = float(eff["bonus_attack_speed_melee"])
            spec.passive_as_ranged = float(eff.get("bonus_attack_speed_ranged", 0.0))
        if eff.get("dark_max_stacks"):
            spec.terminus_dark_max_stacks = float(eff["dark_max_stacks"])
            spec.terminus_dark_pen_per_stack = float(eff.get("dark_pen_per_stack", 0.1))
            spec.terminus_light_resist_min = float(eff.get("light_resist_min", 0.0))
            spec.terminus_light_resist_max = float(eff.get("light_resist_max", 0.0))
        if "famine_base_ability_haste" in eff:
            spec.famine_base_ah = float(eff["famine_base_ability_haste"])
            spec.famine_bonus_ad_to_ah_melee = float(eff.get("famine_bonus_ad_to_ability_haste_melee", 0.0))
            spec.famine_bonus_ad_to_ah_ranged = float(eff.get("famine_bonus_ad_to_ability_haste_ranged", 0.0))
    return spec


def compute_stats_dict(
    champion_data: Mapping[str, Any],
    level: int,
    items: Sequence[Mapping[str, Any]],
    *,
    item_options: Mapping[str, Mapping[str, int]] | None = None,
    role: str = "",
    role_quest_complete: bool = False,
    external_stat_bonuses: Mapping[str, float] | None = None,
    rune_page: RunePage | None = None,
) -> dict[str, Any]:
    """Compute pre-combat stats via the single canonical Rust `lcc_compute_stats` kernel."""
    lib = _get_lib()
    champ_spec = pack_champion_spec(champion_data)
    is_melee = champ_spec.is_melee != 0
    uid_map: dict[str, int] = {}
    packed_items: list[ItemStatSpecC] = []
    for item in items:
        iname = str(item.get("name", ""))
        uid = uid_map.setdefault(iname, len(uid_map) + 1) if iname else 0
        packed_items.append(pack_item_stat_spec(item, uid))
    n_items = len(packed_items)
    items_arr = (ItemStatSpecC * n_items)(*packed_items) if n_items else None

    items_list = list(items)
    input_bonuses = input_option_stat_bonuses(items_list, item_options)
    opt_crit = input_option_crit_chance(items_list, item_options, is_melee=is_melee)
    opt_hubris = hubris_input_bonus_ad(items_list, item_options)
    eq_names = {str(it.get("name", "")) for it in items_list}
    opt_omni = endless_hunger_input_omnivamp(items_list, item_options) + sum(
        slay_takedown_omnivamp(items_list, item_options, name) for name in eq_names if SLAY_OMNIVAMP_KEY in entry_schema_keys(name)
    )
    opt_retrib_ratio = input_option_retribution_bonus_ad(items_list, item_options, total_attack_damage=1.0)
    ext = external_stat_bonuses or {}

    mods = StatModifiersInputC(
        level=int(level),
        role_is_mid_quest=(1 if role == "mid" and role_quest_complete else 0),
        mid_quest_ap_percent=float(MID_QUEST_AP_PERCENT),
        mid_quest_bonus_ad_percent=float(MID_QUEST_BONUS_AD_PERCENT),
        opt_bonus_health=float(input_bonuses.bonus_health),
        opt_bonus_mana=float(input_bonuses.bonus_mana),
        opt_bonus_ap=float(input_bonuses.bonus_ap),
        opt_crit_chance=float(opt_crit),
        opt_move_speed_percent=float(input_bonuses.move_speed_percent),
        opt_hubris_ad=float(opt_hubris),
        opt_bonus_omnivamp=float(opt_omni),
        opt_retribution_ad_ratio=float(opt_retrib_ratio),
        ext_ability_power=float(ext.get("ability_power", 0.0)),
        ext_ability_haste=float(ext.get("ability_haste", 0.0)),
        ext_attack_speed_percent=float(ext.get("attack_speed_percent", 0.0)),
    )
    out = ComputedStatsC()
    if rune_page is not None:
        lib.lcc_compute_stats(ctypes.byref(champ_spec), items_arr, n_items, ctypes.byref(mods), ctypes.byref(out))
        runes = rune_stat_grants(rune_page, level=int(level), is_melee=is_melee, item_stat_types=int(out.item_stat_type_count))
        mods.rune_adaptive_force = float(runes.adaptive_force)
        mods.rune_attack_speed_percent = float(runes.attack_speed_percent)
        mods.rune_lethality = float(runes.lethality)
        mods.rune_magic_pen_flat = float(runes.magic_penetration_flat)
        mods.rune_bonus_health = float(runes.bonus_health)
        mods.rune_max_mana = float(runes.max_mana)
        mods.rune_armor = float(runes.armor)
        mods.rune_magic_resist = float(runes.magic_resist)
        mods.rune_move_speed_flat = float(runes.move_speed_flat)
        mods.rune_move_speed_percent = float(runes.move_speed_percent)
        mods.rune_lifesteal_percent = float(runes.lifesteal_percent)
        mods.rune_heal_and_shield_power_percent = float(runes.heal_and_shield_power_percent)
        mods.rune_ability_haste = float(runes.ability_haste)
        mods.rune_basic_ability_haste = float(runes.basic_ability_haste)
        mods.rune_ultimate_haste = float(runes.ultimate_haste)
        mods.rune_item_haste = float(runes.item_haste)

    lib.lcc_compute_stats(ctypes.byref(champ_spec), items_arr, n_items, ctypes.byref(mods), ctypes.byref(out))
    if not math.isfinite(out.resource_regen_per_second):
        raise ValueError(f"resource_regen_per_second is not finite at level {level}")

    result: dict[str, Any] = {
        "health": int(out.health),
        "attack_damage": int(out.attack_damage),
        "ability_power": int(out.ability_power),
        "armor": int(out.armor),
        "magic_resistance": int(out.magic_resistance),
        "attack_speed": float(out.attack_speed),
        "attack_speed_ratio": float(out.attack_speed_ratio),
        "bonus_attack_speed": float(out.bonus_attack_speed),
        "magic_penetration_flat": float(out.magic_penetration_flat),
        "magic_penetration_percent": float(out.magic_penetration_percent),
        "base_attack_damage": int(out.base_attack_damage),
        "bonus_attack_damage": int(out.bonus_attack_damage),
        "bonus_health": int(out.bonus_health),
        "base_health": int(out.base_health),
        "bonus_armor": int(out.bonus_armor),
        "bonus_magic_resistance": int(out.bonus_magic_resistance),
        "lethality": float(out.lethality),
        "flat_armor_penetration": float(out.flat_armor_penetration),
        "armor_penetration_percent": float(out.armor_penetration_percent),
        "armor_penetration_bonus_percent": float(out.armor_penetration_bonus_percent),
        "critical_strike_chance": float(out.critical_strike_chance),
        "max_mana": int(out.max_mana),
        "bonus_mana": int(out.bonus_mana),
        "resource_regen_per_second": float(out.resource_regen_per_second),
        "base_health_regen_per_five": float(out.base_health_regen_per_five),
        "health_regen_per_five": float(out.health_regen_per_five),
        "health_regen_per_second": float(out.health_regen_per_second),
        "lifesteal_percent": float(out.lifesteal_percent),
        "omnivamp_percent": float(out.omnivamp_percent),
        "heal_and_shield_power_percent": float(out.heal_and_shield_power_percent),
        "health_regen_percent": float(out.health_regen_percent),
        "tenacity_percent": float(out.tenacity_percent),
        "gold_per_10": float(out.gold_per_10),
        "critical_strike_damage_percent": float(out.critical_strike_damage_percent),
        "ability_haste": float(out.ability_haste),
        "basic_ability_haste": float(out.basic_ability_haste),
        "ultimate_haste": float(out.ultimate_haste),
        "item_haste": float(out.item_haste),
        "level": int(out.level),
        "is_melee": bool(out.is_melee),
        "move_speed": float(out.move_speed),
        "move_speed_flat": float(out.move_speed_flat),
        "move_speed_percent": float(out.move_speed_percent),
    }
    if champ_spec.is_kaisa:
        result["evolution_attack_damage"] = float(out.evolution_attack_damage)
        result["evolution_ability_power"] = float(out.evolution_ability_power)
        result["evolution_attack_speed_percent"] = float(out.evolution_attack_speed_percent)
    return result


def pack_pool_item(item: Mapping[str, Any], uid: int, *, level: int, is_melee: bool, attack_range: float) -> PoolItemC:
    """Compile one shop item into a static + dynamic `PoolItemC` for Rust batch evaluation."""
    stat_spec = pack_item_stat_spec(item, uid)
    fs = ItemFightSpecC()
    pi = PoolItemC(stat_spec=stat_spec, gold=int((item.get("shop") or {}).get("prices", {}).get("total", 0) or 0))
    name = str(item.get("name", ""))
    if name == "Imperial Mandate":
        fs.imperial_mandate_amp = 0.07
        fs.imperial_mandate_dur = 4.0
        fs.immobilize_haste = 20.0
    eff = ITEM_EFFECTS.get(name)
    if not isinstance(eff, dict):
        pi.fight_spec = fs
        return pi

    t = eff.get("type")
    if t == "crit_modifier":
        if "bonus_crit_damage" in eff:
            fs.crit_damage_bonus = float(eff["bonus_crit_damage"])
        if "cd_refund_percent" in eff:
            fs.navori_refund_pct = float(eff["cd_refund_percent"])
    elif t == "on_hit":
        formula = eff.get("formula")
        dt = _DMG_CODE.get(str(eff.get("damage_type", "physical")), 0)
        if formula == "current_hp":
            fs.botrk_current_hp_ratio = float(eff["current_hp_ratio_melee"] if is_melee else eff["current_hp_ratio_ranged"])
            fs.botrk_min_damage = float(eff.get("min_damage", 0.0))
        elif formula == "max_mana":
            pi.muramana_on_hit_mana_ratio = float(eff.get("max_mana_ratio_on_hit", 0.0))
            pi.muramana_ability_mana_ratio = float(
                eff["max_mana_ratio_ability_melee"] if is_melee else eff["max_mana_ratio_ability_ranged"]
            )
        elif formula == "max_hp":
            r = float(eff["max_hp_ratio_melee"] if is_melee else eff["max_hp_ratio_ranged"])
            pi.titanic_on_hit_hp_ratio = r
            ar = float(eff.get("active_max_hp_ratio_melee" if is_melee else "active_max_hp_ratio_ranged", 0.0))
            net_ar = max(0.0, ar - r)
            if net_ar > 0.0:
                pi.titanic_active_hp_ratio = net_ar
                fs.actives[0] = ActiveItemSpecC(
                    active=1, raw_damage=0.0, damage_type=0, cooldown=float(eff.get("active_cooldown", 10.0)), is_auto_reset=1
                )
                fs.num_actives = 1
        else:
            base_oh = float(eff.get("base", 0.0))
            ap_r = float(eff.get("ap_ratio", 0.0))
            bad_r = float(eff.get("bonus_ad_ratio", 0.0))
            if dt == 0:
                fs.flat_phys_on_hit = base_oh
            elif dt == 1:
                fs.flat_magic_on_hit = base_oh
                fs.magic_on_hit_ap_ratio = ap_r
                fs.magic_on_hit_bonus_ad_ratio = bad_r
            else:
                fs.flat_true_on_hit = base_oh
            if eff.get("phantom_hit"):
                fs.guinsoo_phantom_enabled = 1
                fs.guinsoo_stacks_required = int(eff.get("stacking_autos", 5))
                fs.guinsoo_phantom_every = int(eff.get("phantom_interval", 3))
                fs.item_ramp = DecayingRampSpecC(
                    active=1,
                    per_stack=float(eff.get("seething_attack_speed_per_stack", 0.08)),
                    first_stack=-1.0,
                    max_stacks=int(eff.get("seething_max_stacks", 4)),
                    stack_duration=float(eff.get("seething_duration", 3.0)),
                    stacks_from_swings=1,
                )
            if eff.get("dark_max_stacks"):
                fs.terminus_dark_pen_per_stack = float(eff.get("dark_pen_per_stack", 0.1))
                fs.terminus_dark_max_stacks = int(eff.get("dark_max_stacks", 3))
    elif t == "on_hit_stacking":
        formula = eff.get("formula")
        if formula == "level_missing_hp":
            base = float(eff["base_melee"] if is_melee else eff["base_ranged"])
            per = float(eff["per_level_melee"] if is_melee else eff["per_level_ranged"])
            start = int(eff.get("scaling_start_level", 9)) - 1
            fs.kraken_base_damage = base + per * max(0, level - start)
            fs.kraken_missing_hp_amp_max = float(eff.get("missing_hp_bonus_max", 0.75))
        elif formula == "base_ad_max_hp":
            fs.hullbreaker_every = int(eff.get("hits_required", 5))
            pi.hullbreaker_base_ad_ratio = float(eff["base_ad_ratio_melee"] if is_melee else eff["base_ad_ratio_ranged"])
            pi.hullbreaker_max_hp_ratio = float(eff["max_hp_ratio_melee"] if is_melee else eff["max_hp_ratio_ranged"])
    elif t == "spellblade":
        fs.spellblade_dmg_type = _DMG_CODE.get(str(eff.get("damage_type", "physical")), 0)
        pi.spellblade_base_ad_ratio = float(eff.get("base_ad_ratio", 0.0))
        pi.spellblade_ap_ratio = float(eff.get("ap_ratio", 0.0))
        if eff.get("formula") == "base_ad_crit":
            pi.spellblade_crit_bonus_max = float(eff.get("crit_bonus_max", 50.0))
        fs.spellblade_cd = float(eff.get("cooldown", 1.5))
        fs.spellblade_weave_delay = float(eff.get("weave_delay", 1.5))
        fs.spellblade_double_on_hit = 1 if eff.get("double_on_hit") else 0
        pi.spellblade_mana_base_ad_ratio = float(eff.get("mana_restore_base_ad_ratio", 0.0))
        pi.spellblade_mana_crit_ratio = float(eff.get("mana_restore_crit_ratio", 0.0))
        if "expose_weakness_melee" in eff:
            fs.expose_weakness_amp = float(eff["expose_weakness_melee"] if is_melee else eff["expose_weakness_ranged"])
    elif t == "burn":
        if eff.get("formula") == "max_hp":
            fs.burns[0] = BurnSpecC(
                kind=1,
                max_hp_ratio=float(eff["max_hp_ratio_total"]),
                duration=float(eff["duration"]),
                tick_interval=float(eff.get("tick_interval", 0.5)),
                damage_type=1,
            )
            fs.num_burns = 1
            if eff.get("damage_amp_max"):
                fs.haunting_guise_amp_per_sec = float(eff["damage_amp_per_second"])
                fs.haunting_guise_amp_max = float(eff["damage_amp_max"])
        else:
            fs.burns[0] = BurnSpecC(
                kind=2,
                base=float(eff.get("base_total", 0.0)),
                ap_ratio=float(eff.get("ap_ratio_total", 0.0)),
                duration=float(eff["duration"]),
                tick_interval=float(eff.get("tick_interval", 0.5)),
                damage_type=1,
            )
            fs.num_burns = 1
    elif t == "immolate":
        fs.burns[0] = BurnSpecC(
            kind=3,
            base=float(eff.get("base_per_second", 0.0)),
            bonus_hp_ratio=float(eff.get("bonus_hp_ratio_per_second", 0.0)),
            tick_interval=float(eff.get("event_interval", 1.0)),
            damage_type=1,
        )
        fs.num_burns = 1
    elif t == "periodic_aoe":
        fs.burns[0] = BurnSpecC(
            kind=4, bonus_hp_ratio=float(eff.get("bonus_hp_ratio", 0.0)), tick_interval=float(eff.get("interval", 4.0)), damage_type=1
        )
        fs.num_burns = 1
    elif t == "ult_proc":
        fs.burns[0] = BurnSpecC(
            kind=5,
            base=float(eff.get("base", 0.0)),
            ap_ratio=float(eff.get("ap_ratio", 0.0)),
            duration=float(eff.get("duration", 3.0)),
            tick_interval=float(eff.get("tick_interval", 0.5)),
            cooldown=float(eff.get("cooldown", 0.0)),
            damage_type=1,
            mr_shred_flat=float(eff.get("mr_reduction", 0.0)),
        )
        fs.num_burns = 1
    elif t == "proc":
        dt = _DMG_CODE.get(str(eff.get("damage_type", "magic")), 1)
        trig = eff.get("trigger")
        f = eff.get("formula")
        if f == "charged_ap":
            st_mult = float(eff.get("single_target_multiplier", 1.0))
            fs.procs[0] = CastProcSpecC(
                kind=1,
                raw_damage=float(eff["base_per_charge"]) * st_mult,
                ap_ratio=float(eff["ap_ratio_per_charge"]) * st_mult,
                damage_type=dt,
                cooldown=float(eff.get("cooldown", 12.0)),
                ability_only=1,
            )
        elif trig == "damage_threshold":
            fs.procs[0] = CastProcSpecC(
                kind=3,
                raw_damage=float(eff.get("base", 0.0)),
                ap_ratio=float(eff.get("ap_ratio", 0.0)),
                damage_type=dt,
                cooldown=float(eff.get("cooldown", 30.0)),
                damage_threshold_ratio=float(eff.get("damage_threshold_ratio", 0.25)),
            )
        else:
            fs.procs[0] = CastProcSpecC(
                kind=1,
                raw_damage=float(eff.get("base", 0.0)),
                ap_ratio=float(eff.get("ap_ratio", 0.0)),
                max_hp_ratio=float(eff.get("target_max_hp_ratio", 0.0)),
                damage_type=dt,
                cooldown=float(eff.get("cooldown", 0.0)),
                ability_only=(1 if trig == "ability_damage" else 0),
                on_attack_cd_refund=float(eff.get("on_attack_cooldown_refund", 0.0)),
            )
        fs.num_procs = 1
    elif t == "max_hp_proc":
        r = float(eff["target_max_hp_ratio_melee"] if is_melee else eff["target_max_hp_ratio_ranged"])
        fs.procs[0] = CastProcSpecC(
            kind=2,
            max_hp_ratio=r,
            damage_type=_DMG_CODE.get(str(eff.get("damage_type", "physical")), 0),
            cooldown=float(eff.get("cooldown", 6.0)),
            stack_required=int(eff.get("stack_required", 2)),
            stack_window=float(eff.get("stack_window", 2.0)),
        )
        fs.num_procs = 1
    elif t == "shaped_charge":
        base = float(eff["base_melee"] if is_melee else eff["base_ranged"])
        pi.shaped_charge_lethality_ratio = float(eff["lethality_ratio_melee"] if is_melee else eff["lethality_ratio_ranged"])
        fs.procs[0] = CastProcSpecC(kind=4, raw_damage=base, damage_type=2, cooldown=float(eff.get("cooldown", 20.0)))
        fs.num_procs = 1
    elif t == "active":
        dt = _DMG_CODE.get(str(eff.get("damage_type", "physical")), 0)
        f = eff.get("formula")
        if f == "level_ap":
            bmin, bmax = float(eff["base_min"]), float(eff["base_max"])
            base = bmin + (bmax - bmin) * ((level - 1) / 19.0)
            pi.active_ap_ratio = float(eff.get("ap_ratio", 0.0))
            fs.actives[0] = ActiveItemSpecC(active=1, raw_damage=base, damage_type=dt, cooldown=float(eff.get("cooldown", 0.0)))
        elif f == "flat_ap":
            pi.active_ap_ratio = float(eff.get("ap_ratio", 0.0))
            fs.actives[0] = ActiveItemSpecC(
                active=1, raw_damage=float(eff.get("base", 0.0)), damage_type=dt, cooldown=float(eff.get("cooldown", 0.0))
            )
        elif f == "total_ad":
            fs.actives[0] = ActiveItemSpecC(
                active=1,
                raw_damage=0.0,
                damage_type=dt,
                cooldown=float(eff.get("cooldown", 0.0)),
                total_ad_ratio=float(eff.get("total_ad_ratio", 0.0)),
            )
        else:
            fs.actives[0] = ActiveItemSpecC(
                active=1, raw_damage=float(eff.get("base", 0.0)), damage_type=dt, cooldown=float(eff.get("cooldown", 0.0))
            )
        fs.num_actives = 1
    elif t == "on_hit_once" and name != "Umbral Glaive":
        dt = _DMG_CODE.get(str(eff.get("damage_type", "physical")), 0)
        f = eff.get("formula")
        raw = float(eff.get("base", 0.0))
        cur_r = 0.0
        if f == "flat_max_hp":
            pi.first_auto_max_hp_ratio = float(eff.get("max_hp_ratio", 0.0))
        elif f == "flat_plus_lethality":
            pi.first_auto_lethality_ratio = float(eff.get("lethality_ratio", 0.0))
        elif f == "current_hp":
            cur_r = float(eff["current_hp_ratio_melee"] if is_melee else eff["current_hp_ratio_ranged"])
            raw = 0.0
        fs.first_autos[0] = FirstAutoSpecC(
            active=1,
            raw_damage=raw,
            cur_hp_ratio=cur_r,
            cap=float(eff.get("damage_cap", 0.0)),
            damage_type=dt,
            energized_ability_trigger=(1 if eff.get("energized_ability_trigger") else 0),
            temp_lethality=float(eff.get("temporary_lethality_melee" if is_melee else "temporary_lethality_ranged", 0.0)),
            temp_lethality_duration=float(eff.get("temporary_lethality_duration", 0.0)),
            energized_max_stacks=int(eff.get("energized_max_stacks", 0) or 0),
            energized_attack_stacks=int(eff.get("energized_attack_stacks", 0) or 0),
        )
        fs.num_first_autos = 1
    elif t == "armor_reduction":
        fs.black_cleaver_pct_per_stack = float(eff["reduction_per_stack"])
        fs.black_cleaver_max_stacks = int(eff["max_stacks"])
    elif t == "mr_reduction_stacking":
        fs.bloodletter_pct_per_stack = float(eff["mr_reduction_per_stack"])
        fs.bloodletter_max_stacks = int(eff["max_stacks"])
    elif t == "magic_true_crit":
        fs.shadowflame_amp = float(eff["crit_multiplier"]) - 1.0
        fs.shadowflame_threshold = float(eff["health_threshold"])
    elif t == "hypershot_amp":
        fs.horizon_amp = float(eff["amp"])
    elif t == "magic_damage_amp":
        fs.abyssal_magic_amp = float(eff["magic_amp"])
    elif t == "ability_damage_amp":
        fs.actualizer_ability_amp = float(eff["base_amp"])
        pi.actualizer_amp_per_100_bmana = float(eff["amp_per_100_bonus_mana"])
        fs.actualizer_dur = float(eff.get("mana_made_real_duration", 8.0))
        fs.actualizer_cd_speed = float(eff.get("basic_cooldown_progress_multiplier", 1.3))
        fs.actualizer_mana_mult = float(eff.get("mana_cost_multiplier", 2.0))
    elif t == "basic_damage_amp":
        max_dist = float(eff.get("max_distance", 500.0))
        dist = float(eff.get("melee_assumed_distance", 100.0)) if is_melee else attack_range
        fs.hexoptics_amp = float(eff.get("max_amp", 0.1)) * min(1.0, max(0.0, dist / max_dist))
    elif t == "damage_amp":
        if "amp_per_second" in eff:
            if name == "Riftmaker":
                fs.riftmaker_amp_per_sec = float(eff["amp_per_second"])
                fs.riftmaker_amp_max = float(eff["amp_max"])
            else:
                fs.haunting_guise_amp_per_sec = float(eff["amp_per_second"])
                fs.haunting_guise_amp_max = float(eff["amp_max"])
        elif "amp_per_stack" in eff:
            fs.shojin_amp_per_stack = float(eff["amp_per_stack"])
            fs.shojin_max_stacks = int(eff["max_stacks"])
        elif "health_state_damage_amp_above_half" in eff:
            fs.immortal_path_amp = float(eff["health_state_damage_amp_above_half"])
        elif "bonus_hp_cap" in eff:
            fs.ldr_max_amp = float(eff["max_amp"])
            fs.ldr_bonus_hp_cap = float(eff["bonus_hp_cap"])
    elif t == "execute":
        fs.collector_threshold = float(eff["threshold"])
    elif t == "shield_reduction":
        fs.shield_reaver_mult = 1.0 - float(eff["shield_reduction_melee"] if is_melee else eff["shield_reduction_ranged"])
    elif t == "first_auto_crit":
        fs.sundered_sky_cd = float(eff.get("cooldown", 10.0))
        fs.sundered_sky_crit_ratio = float(eff.get("reduced_crit_ratio", 0.8))
    elif t == "ult_empowered_autos":
        fs.fiendhunter_count = int(eff.get("empowered_auto_count", 3))
        fs.fiendhunter_as_pct = float(eff.get("bonus_attack_speed_percent", 50.0))
        fs.fiendhunter_dur = float(eff.get("duration", 8.0))
        fs.fiendhunter_true_ratio = float(eff.get("natural_crit_true_damage_ratio", 0.15))
        fs.fiendhunter_crit_ratio = float(eff.get("reduced_crit_ratio", 0.8))
    elif t == "conditional_attack_speed":
        fs.rearmed_window = RearmedWindowSpecC(
            active=1,
            bonus_percent=float(eff["bonus_attack_speed_percent"]),
            duration=float(eff.get("duration", 6.0)),
            cooldown=float(eff.get("cooldown", 30.0)),
            attack_refund=float(eff.get("attack_cooldown_refund", 1.0)),
            crit_refund=float(eff.get("crit_cooldown_refund", 2.0)),
        )
    pi.fight_spec = fs
    return pi


def _probe_hp_scaled(fn: Any) -> tuple[int, float, float, float, float]:
    """Probe DamagePart.hp_scaled_damage(missing_hp_ratio) -> (kind, base, slope, cap_or_floor_or_thresh, step_val)."""
    try:
        v0 = float(fn(0.0))
        v1 = float(fn(0.1))
        v6 = float(fn(0.6))
        v10 = float(fn(1.0))
    except Exception:
        return (0, 0.0, 0.0, 1.0, 0.0)
    slope = (v1 - v0) / 0.1
    if slope < -1e-6:
        return (2, v0, slope, v10, 0.0)
    if v6 > v0 + slope * 0.6 + 1.0:
        return (3, v0, slope, 0.6, v10)
    if slope <= 1e-9:
        return (1, v0, v10 - v0, 1.0, 0.0)
    cap_ratio = max(0.0, min(1.0, (v10 - v0) / slope)) if v10 < v0 + slope - 1e-4 else 1.0
    return (1, v0, slope, cap_ratio, 0.0)


_SLOT_ID = {"Q": 0, "W": 1, "E": 2, "R": 3, "passive": 4, "P": 4}


def pack_kit_c(
    ab: Mapping[str, Any], order: Sequence[str], cname: str = ""
) -> tuple[list[AbilitySlotC], list[DamagePartC], dict[str, Any]]:
    """Compile parsed champion abilities into flat Rust `AbilitySlotC[]` + `DamagePartC[]`."""
    slots: list[AbilitySlotC] = []
    parts: list[DamagePartC] = []
    slot_id_map: dict[str, int] = dict(_SLOT_ID)
    seen: set[str] = set()
    kit_meta: dict[str, Any] = {
        "basic_true_ratio": 0.0,
        "spellblade_true_ratio": 0.0,
        "spellblade_bonus_true_ratio": 0.0,
        "crit_magic_ratio": 0.0,
        "double_shot_ratio": 0.0,
        "double_shot_per_cast": 0,
        "ao_ratio": 0.0,
        "ao_dmg_type": 0,
        "ao_ad_ratio": 0.0,
        "ao_replace_raw": 0.0,
        "ao_crit_as_bonus": 0,
        "ao_win_start": 0.0,
        "ao_win_end": 0.0,
        "ao_oh_eff": 0.0,
        "sr_ad": 0.0,
        "sr_max": 0,
        "sr_dur": 0.0,
        "sr_flags": 0,
        "sr_mult": 1.0,
    }
    if isinstance(ab.get("passive"), dict) and ab["passive"].get("basic_attack_true_ratio"):
        kit_meta["basic_true_ratio"] = float(ab["passive"]["basic_attack_true_ratio"])
    slot_flat_refund: dict[str, float] = {}
    for v_sb in ab.values():
        if not isinstance(v_sb, dict):
            continue
        if v_sb.get("spellblade_true_ratio"):
            kit_meta["spellblade_true_ratio"] = max(kit_meta["spellblade_true_ratio"], float(v_sb["spellblade_true_ratio"]))
        if v_sb.get("spellblade_bonus_true_ratio"):
            kit_meta["spellblade_bonus_true_ratio"] = max(
                kit_meta["spellblade_bonus_true_ratio"], float(v_sb["spellblade_bonus_true_ratio"])
            )
        if v_sb.get("critical_strike_magic_ratio"):
            kit_meta["crit_magic_ratio"] = max(kit_meta["crit_magic_ratio"], float(v_sb["critical_strike_magic_ratio"]))
        if isinstance(v_sb.get("swing_cooldown_refund"), dict):
            scr = v_sb["swing_cooldown_refund"]
            sec_pa = float(scr.get("seconds_per_attack", scr.get("flat_seconds", 0.0)) or 0.0)
            for sname in scr.get("slots") or ():
                slot_flat_refund[str(sname)] = max(slot_flat_refund.get(str(sname), 0.0), sec_pa)
    if isinstance(ab.get("passive_double_shot"), dict):
        kit_meta["double_shot_ratio"] = float(
            ab["passive_double_shot"].get("second_shot_ad_ratio", ab["passive_double_shot"].get("damage_ratio", 0.5)) or 0.5
        )
    elif isinstance(ab.get("passive"), dict) and isinstance(ab["passive"].get("double_shot"), dict):
        ds = ab["passive"]["double_shot"]
        kit_meta["double_shot_ratio"] = float(ds.get("ad_ratio", ds.get("second_shot_ad_ratio", 0.5)) or 0.5)
        kit_meta["double_shot_per_cast"] = 1
    for k_ao, v_ao in ab.items():
        if k_ao not in order and k_ao in ("Q", "W", "E", "R"):
            continue
        if not isinstance(v_ao, dict):
            continue
        ao_d = v_ao.get("auto_attack_override")
        if isinstance(ao_d, dict):
            if ao_d.get("damage_ratio"):
                kit_meta["ao_ratio"] = float(ao_d["damage_ratio"])
            if ao_d.get("ad_ratio"):
                kit_meta["ao_ad_ratio"] = float(ao_d["ad_ratio"])
            if ao_d.get("replace_raw") is not None:
                kit_meta["ao_replace_raw"] = float(ao_d["replace_raw"])
            if ao_d.get("damage_type"):
                kit_meta["ao_dmg_type"] = _DMG_CODE.get(str(ao_d["damage_type"]), 0)
            if ao_d.get("crit_as_bonus"):
                kit_meta["ao_crit_as_bonus"] = 1
            if ao_d.get("active_duration"):
                kit_meta["ao_win_end"] = float(ao_d["active_duration"])
            if ao_d.get("on_hit_effectiveness"):
                kit_meta["ao_oh_eff"] = float(ao_d["on_hit_effectiveness"])
        srmp = v_ao.get("stat_ramp")
        if isinstance(srmp, dict):
            per_st = srmp.get("per_stack") or {}
            if per_st.get("bonus_attack_damage"):
                kit_meta["sr_ad"] = float(per_st["bonus_attack_damage"])
                kit_meta["sr_max"] = int(srmp.get("max_stacks", 0) or 0)
                kit_meta["sr_dur"] = float(srmp.get("stack_duration", 0.0) or 0.0)
                kit_meta["sr_flags"] = (1 if srmp.get("stacks_from_swings") else 0) | (2 if srmp.get("stacks_from_ability_casts") else 0)
                kit_meta["sr_mult"] = float(srmp.get("filled_multiplier", 1.0) or 1.0)

    cast_echo = get_champion_cast_echo(cname) if cname else None
    echo_slot = None
    echo_delay_val = 0.0
    if cast_echo is not None:
        from .champions.cast_echo import echoed_casts

        ef = echoed_casts(cast_echo, {k: (0.0,) for k in order}, order)
        for ek, flags in ef.items():
            if any(flags):
                echo_slot = ek
                echo_delay_val = float(cast_echo.delay_seconds)
                break

    extras = [
        k
        for k, v in ab.items()
        if k not in order
        and isinstance(v, dict)
        and (
            k in ("passive", "tibbers_attacks", "voidling_attacks")
            or v.get("on_hit")
            or (v.get("stat_buff") and (k not in ("Q", "W", "E", "R") or v.get("off_rotation_grant")))
            or v.get("crit_modifier")
            or v.get("proc_count")
            or v.get("stacking_dot")
            or v.get("swing_ramp")
            or v.get("armed_procs")
            or v.get("auto_attack_conversion")
        )
    ]
    for key in list(order) + extras:
        if key in seen or key not in ab or not isinstance(ab[key], dict):
            continue
        seen.add(key)
        info = ab[key]
        is_cast_slot = key in order
        emp = info.get("empowers_next_auto")
        emp_kind, emp_hits, emp_burst_as, emp_rides_auto = 0, 1, 0.0, 0
        extra_swing_parts: tuple[Any, ...] = ()
        if emp:
            emp_kind = 1
            if isinstance(emp, dict):
                emp_hits = int(emp.get("hits", emp.get("count", 1)) or 1)
                emp_burst_as = float(emp.get("attack_speed", 0.0) or 0.0)
                emp_rides_auto = 1 if emp.get("rides_scheduled_auto") else 0
                if "swing_parts" in emp:
                    emp_kind = 2
                    extra_swing_parts = tuple(emp["swing_parts"])
        p_off = len(parts)
        php = info.get("post_hit_proc")
        post_parts: tuple[Any, ...] = tuple(php["parts"]) if isinstance(php, dict) and php.get("parts") else ()
        slot_cc_kind, slot_cc_dur = 0, 0.0
        direct_cc = str(info.get("cc_kind") or "").lower()
        if direct_cc in _IMMOB:
            slot_cc_kind = 1
            slot_cc_dur = float(info.get("cc_duration") or 0.0)
        else:
            for cev in info.get("control_events") or ():
                raw_k = getattr(cev, "kind", "")
                if str(getattr(raw_k, "value", raw_k) or "").lower() in _IMMOB:
                    slot_cc_kind = 1
                    slot_cc_dur = float(getattr(cev, "duration", 0.0) or 0.0)
                    break
        passive_evs = (info.get("damage_events") or ()) if not is_cast_slot else ()
        passive_used_evs = False
        if not is_cast_slot and passive_evs and not info.get("armed_procs") and not info.get("stack_window") and info.get("parts"):
            raw_parts_p = tuple(info.get("parts") or ())
            if raw_parts_p and all(getattr(p, "hp_scaled_damage", None) is None for p in raw_parts_p):
                p0_p = raw_parts_p[0]
                tot_p_raw = sum(float(p.amount) * int(p.count) for p in raw_parts_p) * max(1, int(info.get("proc_count") or 1))
                ev_weights = [float(ev_d.get("damage", 0.0) or 0.0) for ev_d in passive_evs]
                sum_w = sum(ev_weights)
                dt_p = _DMG_CODE.get(str(p0_p.damage_type), 0)
                for ev_d, ew in zip(passive_evs, ev_weights):
                    ev_amt = (tot_p_raw * ew / sum_w) if sum_w > 0.0 else (tot_p_raw / len(passive_evs))
                    ev_dt = _DMG_CODE.get(str(ev_d.get("damage_type", p0_p.damage_type)), dt_p)
                    parts.append(
                        DamagePartC(
                            damage_type=ev_dt,
                            amount=ev_amt,
                            count=1,
                            time_offset=float(ev_d.get("time", 0.0) or 0.0),
                            crit_effectiveness=float(p0_p.crit_effectiveness or 0.0),
                            basic_damage=(1 if p0_p.basic_damage else 0),
                        )
                    )
                passive_used_evs = True
        if not passive_used_evs and not is_cast_slot and info.get("dot_duration") and info.get("dot_tick_interval") and info.get("parts"):
            d_dur = float(info["dot_duration"])
            d_iv = float(info["dot_tick_interval"])
            n_t = max(1, int(round(d_dur / d_iv)))
            for pi_idx, p in enumerate(tuple(info.get("parts") or ())):
                dt_p = _DMG_CODE.get(str(p.damage_type), 0)
                if pi_idx == 0 and int(p.count) > 1 and p.time_offset is None:
                    for _ in range(int(p.count)):
                        parts.append(
                            DamagePartC(
                                damage_type=dt_p,
                                amount=float(p.amount) / n_t,
                                count=n_t,
                                time_offset=d_iv,
                                hit_interval=d_iv,
                                crit_effectiveness=float(p.crit_effectiveness or 0.0),
                            )
                        )
                else:
                    parts.append(
                        DamagePartC(
                            damage_type=dt_p,
                            amount=float(p.amount),
                            count=int(p.count),
                            time_offset=float(p.time_offset if p.time_offset is not None else (2.0 if pi_idx > 0 else 0.0)),
                            hit_interval=float(p.hit_interval or 0.0),
                            crit_effectiveness=float(p.crit_effectiveness or 0.0),
                        )
                    )
            passive_used_evs = True
        n_base_parts = len(tuple(info.get("parts") or ()))
        for pi_idx, p in enumerate(() if passive_used_evs else (tuple(info.get("parts") or ()) + post_parts)):
            is_pp = pi_idx >= n_base_parts
            hp_k, hp_b, hp_r, hp_c, hp_sv = (
                _probe_hp_scaled(p.hp_scaled_damage) if getattr(p, "hp_scaled_damage", None) is not None else (0, 0.0, 0.0, 1.0, 0.0)
            )
            ss_k, ss_b, ss_per = (0, 0.0, 0.0)
            if getattr(p, "stack_scaled_damage", None) is not None:
                try:
                    s0, s1 = float(p.stack_scaled_damage(0)), float(p.stack_scaled_damage(1))
                    ss_k, ss_b, ss_per = (1, s0, s1 - s0)
                except Exception:
                    pass
            p_cc_raw = getattr(p, "cc_kind", None)
            p_cc_str = str(getattr(p_cc_raw, "value", p_cc_raw) or "").lower()
            p_cc_kind = 1 if p_cc_str in _IMMOB else (slot_cc_kind if pi_idx == 0 else 0)
            p_cc_dur = float(getattr(p, "cc_duration", 0.0) or 0.0) if p_cc_str in _IMMOB else (slot_cc_dur if pi_idx == 0 else 0.0)
            parts.append(
                DamagePartC(
                    damage_type=_DMG_CODE.get(str(p.damage_type), 0),
                    amount=float(p.amount),
                    count=int(p.count),
                    time_offset=float(p.time_offset or 0.0),
                    hit_interval=float(p.hit_interval or 0.0),
                    hp_scaled_kind=hp_k,
                    hp_scaled_ratio=hp_r,
                    hp_scaled_base=hp_b,
                    hp_scaled_cap=hp_c,
                    hp_scaled_step_val=hp_sv,
                    crit_effectiveness=float(p.crit_effectiveness or 0.0),
                    basic_damage=(3 if is_pp else (1 if p.basic_damage else 0)),
                    cc_kind=p_cc_kind,
                    cc_duration=p_cc_dur,
                    bonus_ad_ratio=float(getattr(p, "bonus_ad_ratio", 0.0) or 0.0),
                    dot_stack_scaled=(1 if getattr(p, "dot_stack_scaled", False) else 0),
                    stack_scaled_kind=ss_k,
                    stack_scaled_base=ss_b,
                    stack_scaled_per=ss_per,
                )
            )
        for p in extra_swing_parts:
            parts.append(
                DamagePartC(
                    damage_type=_DMG_CODE.get(str(p.damage_type), 0),
                    amount=float(p.amount),
                    count=int(p.count),
                    time_offset=float(p.time_offset or 0.0),
                    hit_interval=float(p.hit_interval or 0.0),
                    crit_effectiveness=float(p.crit_effectiveness or 0.0),
                    basic_damage=2,
                )
            )
        p_len = len(parts) - p_off
        res_type = str(info.get("resource_type") or "").upper()
        res_kind = 1 if res_type == "MANA" else (2 if res_type == "ENERGY" else 0)
        has_lockout = bool(info.get("cast_resource_lockout"))
        sb = {} if has_lockout else (info.get("stat_buff") or {})
        db = info.get("target_debuff") or {}
        oh = None if has_lockout else info.get("on_hit")
        oh_raw, oh_dt, oh_every, oh_max, oh_crit, oh_cd, oh_min, oh_cur_hp, oh_dur = 0.0, 0, 1, 0, 0.0, 0.0, 0.0, 0.0, 0.0
        oh_sr_per, oh_sr_max, oh_slot_id, oh_slot_mult = 0.0, 0, -1, 0
        if isinstance(oh, dict):
            oh_raw = float(oh.get("damage_per_hit", oh.get("raw", oh.get("amount", 0.0))) or 0.0)
            oh_dt = _DMG_CODE.get(str(oh.get("damage_type", "physical")), 0)
            oh_every = int(oh.get("stacks_required", oh.get("every_n", oh.get("every", 1))) or 1)
            oh_max = int(oh.get("max_procs", 0) or 0)
            oh_crit = float(oh.get("crit_effectiveness", 0.0) or 0.0)
            oh_cd = float(oh.get("proc_cooldown", 0.0) or 0.0)
            oh_min = float(oh.get("min_damage", 0.0) or 0.0)
            oh_cur_hp = float(oh.get("current_health_percent", 0.0) or 0.0) / 100.0
            oh_dur = float(oh.get("proc_window", 0.0) or 0.0)
            if isinstance(oh.get("stack_ramp"), dict):
                oh_sr_per = float(oh["stack_ramp"].get("damage_per_stack", 0.0) or 0.0)
                oh_sr_max = int(oh["stack_ramp"].get("max_stacks", 0) or 0)
            if isinstance(oh.get("ability_stack_slots"), dict):
                for s_k, s_v in oh["ability_stack_slots"].items():
                    if str(s_k) in slot_id_map:
                        oh_slot_id = slot_id_map[str(s_k)]
                        oh_slot_mult = int(s_v or 1)
                        break
        armed_active, armed_requested, armed_at_start, armed_max_stacks, armed_hits_required, armed_per_cast = 0, 0, 0, 1, 0, 0
        armed_cd, armed_cd_refund, armed_stack_sec, armed_flags, armed_slot_mask, req_swings = 0.0, 0.0, 0.0, 0, 0, 0
        armed = info.get("armed_procs") or info.get("stack_window")
        if isinstance(armed, dict):
            armed_active = 1
            armed_requested = 1 if armed.get("requested") else 0
            armed_at_start = 1 if armed.get("armed_at_start", True) else 0
            armed_max_stacks = int(armed.get("max_stacks", 1) or 1)
            armed_hits_required = int(armed.get("hits_required", 0) or 0)
            armed_per_cast = int(armed.get("per_cast", 0) or 0)
            armed_cd = float(armed.get("cooldown", 0.0) or 0.0)
            armed_cd_refund = float(armed.get("cooldown_reduction_per_cast", 0.0) or 0.0)
            armed_stack_sec = float(armed.get("stack_seconds", 0.0) or 0.0)
            if armed.get("stacks_from_swings"):
                armed_flags |= 1
            if armed.get("stacks_from_ability_hits"):
                armed_flags |= 2
            if armed.get("consumed_by_swing"):
                armed_flags |= 4
            if armed.get("spent_by_ability_hits"):
                armed_flags |= 8
            if armed.get("retained_at_threshold"):
                armed_flags |= 16
            if armed.get("collects_after_cast"):
                armed_flags |= 32
            for sl_name in armed.get("arming_slots") or ():
                sl_idx = slot_id_map.get(str(sl_name), -1)
                if 0 <= sl_idx < 32:
                    armed_slot_mask |= 1 << sl_idx
            if not armed.get("requested"):
                if armed.get("hits_required", 0) > 0 and armed.get("stacks_from_swings") and not armed.get("stacks_from_ability_hits"):
                    req_swings = 1
                elif armed.get("per_cast", 0) > 0 and armed.get("arming_slots") and not info.get("damage_events"):
                    req_swings = 1
        elif isinstance(oh, dict) and isinstance(oh.get("empower_window"), dict):
            ew = oh["empower_window"]
            armed_active = 1
            armed_per_cast = int(ew.get("charges_per_arm", 1) or 1)
            armed_max_stacks = int(ew.get("max_charges", armed_per_cast) or armed_per_cast)
            armed_stack_sec = float(ew.get("duration", 0.0) or 0.0)
            consumed_by = set(ew.get("consumed_by") or ("auto",))
            armed_flags |= 64
            if "auto" in consumed_by:
                armed_flags |= 4
            if "ability_hit" in consumed_by:
                armed_flags |= 8
            for sl_name in ew.get("armed_by") or ():
                sl_idx = slot_id_map.get(str(sl_name), -1)
                if 0 <= sl_idx < 32:
                    armed_slot_mask |= 1 << sl_idx
        ao = info.get("auto_attack_override") or {}
        as_dur = float(ao.get("active_duration", 0.0) or 0.0) if isinstance(ao, dict) else 0.0
        cm = info.get("crit_modifier") or {}
        sr_raw = info.get("swing_ramp") or {}
        swing_ramp_c = DecayingRampSpecC()
        if isinstance(sr_raw, dict) and sr_raw.get("per_stack"):
            sw_from_sw = 1 if sr_raw.get("stacks_from_swings", True) is not False else 0
            sw_from_ab = (
                2
                if (
                    sr_raw.get("stacks_from_ability_hits")
                    or sr_raw.get("stacks_from_ability_casts")
                    or sr_raw.get("stacks_from_swings") is False
                )
                else 0
            )
            swing_ramp_c = DecayingRampSpecC(
                active=1,
                per_stack=float(sr_raw["per_stack"]),
                first_stack=float(sr_raw["first_stack"]) if sr_raw.get("first_stack") is not None else -1.0,
                max_stacks=int(sr_raw.get("max_stacks", 1)),
                stack_duration=float(sr_raw.get("stack_duration", 2.5)),
                stacks_from_swings=(sw_from_sw | sw_from_ab),
            )
        sd_raw = info.get("stored_damage") or {}
        sdot = info.get("stacking_dot") or {}
        sbuff = info.get("stack_triggered_buff") or {}
        aoh = info.get("applies_item_on_hits")
        sid = slot_id_map.setdefault(key, 10 + len(slots))
        recast_of = info.get("recast_of")
        parent_sid = slot_id_map.get(recast_of, -1) if recast_of else -1
        is_passive_flag = 0 if is_cast_slot else 1
        proc_cnt = int(info.get("proc_count") or 0)
        aconv = info.get("auto_attack_conversion") or {}
        aconv_active = 1 if isinstance(aconv, dict) and aconv else 0
        if (
            is_passive_flag
            and oh is None
            and proc_cnt <= 0
            and not sb
            and not cm
            and swing_ramp_c.active == 0
            and not sdot
            and armed_active == 0
            and aconv_active == 0
        ):
            continue
        raw_parts_t = tuple(info.get("parts") or ())
        timing_is_authored = bool(raw_parts_t) and all(
            p.time_offset is not None and (p.count <= 1 or p.hit_interval is not None) for p in raw_parts_t
        )
        has_dyn = any(getattr(p, "hp_scaled_damage", None) is not None for p in raw_parts_t)
        is_single_cert = (
            info.get("event_order_certified") == "single_hit" and len(raw_parts_t) == 1 and raw_parts_t[0].count == 1 and not emp
        )
        is_untimed = (
            1 if (is_cast_slot and raw_parts_t and not timing_is_authored and not has_dyn and not is_single_cert and not post_parts) else 0
        )
        sscd = info.get("stack_scaled_cooldown") or {}
        by_st = list(sscd.get("by_stacks") or ()) if isinstance(sscd, dict) else []
        scd_arr = (ctypes.c_double * 4)(*[float(by_st[i]) if i < len(by_st) else (float(by_st[-1]) if by_st else 0.0) for i in range(4)])
        slots.append(
            AbilitySlotC(
                slot_id=sid,
                is_ultimate=(1 if key.startswith("R") and is_cast_slot else 0),
                is_passive=is_passive_flag,
                is_recast=(1 if recast_of else 0),
                parent_slot_id=parent_sid,
                cooldown=float(info.get("cooldown") or 0.0),
                cast_time=float(info.get("cast_time") or 0.0),
                resource_cost=float(info.get("resource_cost") or 0.0),
                resource_kind=res_kind,
                max_charges=int(info.get("charge_pool") or 1),
                charge_recharge=float(info.get("cooldown") or 0.0),
                charge_gap=float(info.get("charge_between_casts") or 0.0),
                parts_offset=p_off,
                parts_len=p_len,
                dot_duration=float(info.get("dot_duration") or 0.0),
                dot_tick_interval=float(info.get("dot_tick_interval") or 0.0),
                empowers_next_auto=emp_kind,
                empowers_auto_count=emp_hits,
                applies_item_on_hits=(1 if aoh else 0),
                on_hit_effectiveness=(float(aoh.get("effectiveness", 1.0) or 1.0) if isinstance(aoh, dict) else 1.0),
                is_on_hit_passive=(1 if oh is not None else 0),
                on_hit_raw=oh_raw,
                on_hit_dmg_type=oh_dt,
                on_hit_every_n=oh_every,
                on_hit_max_procs=oh_max,
                on_hit_crit_eff=oh_crit,
                on_hit_proc_cd=oh_cd,
                on_hit_min_dmg=oh_min,
                on_hit_cur_hp_ratio=oh_cur_hp,
                on_hit_active_duration=oh_dur,
                proc_count=(1 if passive_used_evs else (proc_cnt if (proc_cnt > 0 or armed_active == 1) else 1)),
                requires_swings=req_swings,
                total_ticks=int(info.get("total_ticks") or 0),
                stat_buff_as_pct=float(sb.get("bonus_attack_speed", sb.get("attack_speed_percent", 0.0)) or 0.0),
                stat_buff_ad=float(sb.get("bonus_attack_damage", 0.0) or 0.0),
                stat_buff_ap=float(sb.get("ability_power", 0.0) or 0.0),
                stat_buff_crit_pct=float(sb.get("critical_strike_chance", 0.0) or 0.0),
                stat_buff_armor_pen_pct=float(sb.get("armor_penetration_percent", 0.0) or 0.0),
                stat_buff_mpen_pct=float(sb.get("magic_penetration_percent", 0.0) or 0.0),
                stat_buff_duration=as_dur,
                crit_chance_mult=float(cm.get("crit_chance_multiplier", 0.0) or 0.0) if isinstance(cm, dict) else 0.0,
                crit_dmg_factor=float(cm.get("crit_damage_multiplier_factor", 0.0) or 0.0) if isinstance(cm, dict) else 0.0,
                excess_crit_ad_per_pct=float(cm.get("excess_crit_bonus_ad_per_percent", 0.0) or 0.0) if isinstance(cm, dict) else 0.0,
                debuff_armor_flat=float(db.get("armor_reduction_flat", 0.0) or 0.0),
                debuff_armor_pct=float(db.get("armor_reduction_percent", 0.0) or 0.0) / 100.0,
                debuff_mr_flat=float(db.get("mr_reduction_flat", 0.0) or 0.0),
                debuff_mr_pct=float(db.get("mr_reduction_percent", 0.0) or 0.0) / 100.0,
                debuff_duration=float(db.get("duration", 0.0) or 0.0),
                debuff_max_stacks=int(db.get("stacks", 0) or 0),
                debuff_threshold_hits=int(db.get("threshold_hits", 0) or 0),
                stored_damage_ratio=float(sd_raw.get("ratio", 0.0) or 0.0) if isinstance(sd_raw, dict) else 0.0,
                stored_damage_delay=float(sd_raw.get("duration", 0.0) or 0.0) if isinstance(sd_raw, dict) else 0.0,
                stored_damage_type=_DMG_CODE.get(str(sd_raw.get("damage_type", "true")), 2) if isinstance(sd_raw, dict) else 2,
                swing_ramp=swing_ramp_c,
                stacking_dot_per_stack=float(sdot.get("single_stack_raw", 0.0) or 0.0) if isinstance(sdot, dict) else 0.0,
                stacking_dot_max_stacks=int(sdot.get("max_stacks", 0) or 0) if isinstance(sdot, dict) else 0,
                stacking_dot_duration=float(sdot.get("duration", 0.0) or 0.0) if isinstance(sdot, dict) else 0.0,
                stacking_dot_interval=float(sdot.get("tick_interval", 0.5) or 0.5) if isinstance(sdot, dict) else 0.5,
                stacking_dot_dmg_type=_DMG_CODE.get(str(sdot.get("damage_type", "physical")), 0) if isinstance(sdot, dict) else 0,
                stacking_dot_extra_eff=float(sdot.get("extra_stack_effectiveness", 0.0) or 0.0) if isinstance(sdot, dict) else 0.0,
                stacking_dot_bonus_ad_ratio=float(sdot.get("single_stack_bonus_ad_ratio", 0.0) or 0.0) if isinstance(sdot, dict) else 0.0,
                stacking_dot_applied_by_autos=(1 if isinstance(sdot, dict) and sdot.get("applied_by_autos") else 0),
                stacking_dot_starting_stacks=int(sdot.get("starting_stacks", 0) or 0) if isinstance(sdot, dict) else 0,
                applies_dot_stack=(1 if info.get("applies_dot_stack") else 0),
                stack_buff_trigger_stacks=int(sbuff.get("trigger_stacks", 0) or 0) if isinstance(sbuff, dict) else 0,
                stack_buff_duration=float(sbuff.get("duration", 0.0) or 0.0) if isinstance(sbuff, dict) else 0.0,
                stack_buff_bonus_ad=float(sbuff.get("bonus_attack_damage", 0.0) or 0.0) if isinstance(sbuff, dict) else 0.0,
                swing_cd_refund_flat=slot_flat_refund.get(key, 0.0),
                cast_instances=int(info.get("cast_instances") or 1),
                on_hit_counts_ability_hits=(1 if isinstance(oh, dict) and oh.get("count_ability_hits") else 0),
                on_hit_ramping=(1 if isinstance(oh, dict) and oh.get("ramping") else 0),
                on_hit_applies_on_ability_on_hits=(1 if isinstance(oh, dict) and oh.get("applies_on_ability_on_hits") else 0),
                on_hit_stack_ramp_per=oh_sr_per,
                on_hit_stack_ramp_max=oh_sr_max,
                on_hit_slot_stack_slot_id=oh_slot_id,
                on_hit_slot_stack_mult=oh_slot_mult,
                armed_active=armed_active,
                armed_requested=armed_requested,
                armed_at_start=armed_at_start,
                armed_max_stacks=armed_max_stacks,
                armed_hits_required=armed_hits_required,
                armed_per_cast=armed_per_cast,
                armed_cd=armed_cd,
                armed_cd_refund_per_cast=armed_cd_refund,
                armed_stack_seconds=armed_stack_sec,
                armed_flags=armed_flags,
                armed_slot_mask=armed_slot_mask,
                auto_stack_every=(int(info.get("auto_stack_every") or 0) if info.get("event_order_certified") == "auto_stack_proc" else 0),
                requires_auto_coupling=(1 if info.get("requires_auto_timeline_coupling") else 0),
                ability_on_hit_hits=(int(aoh.get("hits", 1) or 1) if isinstance(aoh, dict) else (1 if aoh else 0)),
                echo_delay=(echo_delay_val if key == echo_slot else 0.0),
                is_untimed_slot=is_untimed,
                auto_conv_active=aconv_active,
                auto_conv_bonus_raw=float(aconv.get("bonus_raw", 0.0) or 0.0) if aconv_active else 0.0,
                auto_conv_dmg_type=_DMG_CODE.get(str(aconv.get("damage_type", "magic")), 1) if aconv_active else 0,
                auto_conv_count=int(aconv.get("count", 0) or 0) if aconv_active else 0,
                cast_requires_stacks=(
                    int((info.get("cast_requires_stacks") or {}).get("stacks_required", 0) or 0)
                    if isinstance(info.get("cast_requires_stacks"), dict)
                    else 0
                ),
                on_hit_missing_hp_amp=float(oh.get("missing_health_amp", 0.0) or 0.0) if isinstance(oh, dict) else 0.0,
                stack_cd_table=scd_arr,
                has_spellblade_true=(1 if info.get("spellblade_true_ratio") else 0),
                empowers_burst_as=emp_burst_as,
                empowers_rides_auto=emp_rides_auto,
            )
        )
    return slots, parts, kit_meta


# ── Universal Rust Build Evaluator (All 173 Champions, 1-Rot + Timed) ────────


class RustBuildEvaluator:
    """Batch & single-build evaluator backed directly by `kernel/src/optimize.rs` (`lcc_eval_build_batch`)."""

    __slots__ = (
        "_lib",
        "_champ_spec",
        "_slots_arr",
        "_n_slots",
        "_parts_arr",
        "_scalings_arr",
        "_n_parts",
        "_pool_arr",
        "_n_pool",
        "_name_to_idx",
        "_stat_mods",
        "_runes_fight",
        "_cfg",
        "_objective",
        "_base_exact",
        "_base_coarse",
        "_single_idx",
        "_single_out",
    )

    def __init__(
        self,
        *,
        champ_spec: ChampionSpecC,
        slots: Sequence[AbilitySlotC],
        parts: Sequence[DamagePartC],
        scalings: Sequence[PartScalingC],
        pool_items: Sequence[tuple[str, PoolItemC]],
        stat_mods: StatModifiersInputC,
        runes_fight: RuneFightSpecC,
        cfg: FightConfigC,
        objective: int,
        base_exact: frozenset[str],
        base_coarse: frozenset[str],
    ) -> None:
        self._lib = _get_lib()
        self._champ_spec = champ_spec
        self._n_slots = len(slots)
        self._slots_arr = (AbilitySlotC * self._n_slots)(*slots) if slots else None
        self._n_parts = len(parts)
        self._parts_arr = (DamagePartC * self._n_parts)(*parts) if parts else None
        self._scalings_arr = (PartScalingC * self._n_parts)(*scalings) if scalings else None
        self._n_pool = len(pool_items)
        self._pool_arr = (PoolItemC * self._n_pool)(*(pi for _, pi in pool_items)) if pool_items else None
        self._name_to_idx = {name: i for i, (name, _) in enumerate(pool_items)}
        self._stat_mods = stat_mods
        self._runes_fight = runes_fight
        self._cfg = cfg
        self._objective = objective
        self._base_exact = base_exact
        self._base_coarse = base_coarse
        self._single_idx = (ctypes.c_int32 * 8)()
        self._single_out = (ctypes.c_double * 1)()

    @property
    def compilable_names(self) -> frozenset[str]:
        return frozenset(self._name_to_idx.keys())

    def eval_items(self, items: Sequence[Mapping[str, Any]]) -> float | None:
        n = len(items)
        if n > 8:
            return None
        buf = self._single_idx
        for i, item in enumerate(items):
            idx = self._name_to_idx.get(str(item.get("name", "")))
            if idx is None:
                return None
            buf[i] = idx
        rc = self._lib.lcc_eval_build_batch(
            ctypes.byref(self._champ_spec),
            self._slots_arr,
            self._n_slots,
            self._parts_arr,
            self._scalings_arr,
            self._n_parts,
            self._pool_arr,
            self._n_pool,
            ctypes.byref(self._stat_mods),
            ctypes.byref(self._runes_fight),
            ctypes.byref(self._cfg),
            buf if n > 0 else None,
            n,
            1,
            self._objective,
            self._single_out,
        )
        return float(self._single_out[0]) if rc == 1 else None

    def eval_batch(self, builds: Sequence[Sequence[Mapping[str, Any]]]) -> list[float] | None:
        num = len(builds)
        if num == 0:
            return []
        stride = max((len(b) for b in builds), default=0)
        flat = [-1] * (num * stride)
        name_to_idx = self._name_to_idx
        for bi, b in enumerate(builds):
            base = bi * stride
            for k, item in enumerate(b):
                idx = name_to_idx.get(str(item.get("name", "")))
                if idx is None:
                    return None
                flat[base + k] = idx
        idx_arr = (ctypes.c_int32 * len(flat))(*flat) if flat else None
        out_arr = (ctypes.c_double * num)()
        rc = self._lib.lcc_eval_build_batch(
            ctypes.byref(self._champ_spec),
            self._slots_arr,
            self._n_slots,
            self._parts_arr,
            self._scalings_arr,
            self._n_parts,
            self._pool_arr,
            self._n_pool,
            ctypes.byref(self._stat_mods),
            ctypes.byref(self._runes_fight),
            ctypes.byref(self._cfg),
            idx_arr,
            stride,
            num,
            self._objective,
            out_arr,
        )
        return [float(out_arr[i]) for i in range(num)] if rc == num else None

    def coverage_for(self, items: Sequence[Mapping[str, Any]]) -> tuple[frozenset[str], frozenset[str], bool]:
        return self._base_exact, self._base_coarse, not bool(self._base_coarse)


def compile_build_evaluator(
    champion_data: dict[str, Any], level: int, params: FightParams, item_pool: Sequence[dict[str, Any]], *, objective: str = "total_damage"
) -> RustBuildEvaluator | None:
    """Compile a universal Rust batch evaluator for any of the 173 champions (1-rot or timed)."""
    has_runes = bool(
        params.keystone
        or (params.rune_page is not None and (params.rune_page.keystone or params.rune_page.minor_runes or params.rune_page.stat_shards))
    )
    if (
        params.combat_events is not None
        or has_runes
        or params.item_options
        or getattr(params, "external_stat_bonuses", None)
        or params.target_class != "champion"
        or params.target_magic_shield > 0.0
        or params.target_physical_shield > 0.0
        or params.target_general_shield > 0.0
        or params.target_threshold_shield_amount > 0.0
        or params.target_threshold_health_bonus > 0.0
        or params.target_basic_damage_multiplier != 1.0
        or params.target_critical_strike_damage_multiplier != 1.0
        or getattr(params, "target_incoming_damage_multiplier", 1.0) != 1.0
        or params.role_quest_complete
        or objective not in {"total_damage", "dps", "damage_per_gold", "effective_health"}
    ):
        return None
    obj_code = {"total_damage": 0, "dps": 1, "damage_per_gold": 2, "effective_health": 3}[objective]
    cname = str(champion_data.get("name", ""))
    if cname == "Kai'Sa":
        # Kai'Sa evolutions flip missile/stack counts nonlinearly at 100 bonus AD / AP
        return None
    champ_opts = dict(params.champion_options or {})
    if not params.one_rotation:
        champ_opts["fight_duration_seconds"] = params.fight_duration_seconds
        champ_opts["auto_attack_uptime"] = params.auto_attack_uptime
        champ_opts["auto_attacks_only"] = params.auto_attacks_only
    target_stats = params.target_stats()
    st0 = compute_stats_dict(champion_data, level, [])
    ab0 = parse_champion_abilities(
        champion_data,
        level,
        st0["ability_power"],
        ability_ranks=params.ability_ranks,
        champion_stats=st0,
        target_stats=target_stats,
        champion_options=champ_opts or None,
    )
    if params.cast_order is not None:
        order = list(params.cast_order)
    else:
        from .rotation_resolver import resolve_cast_order

        order, _ = resolve_cast_order(
            cname, ab0, champion_data=champion_data, certified_order=get_champion_cast_order(cname), champion_options=champ_opts or None
        )
    slots0, parts0, km = pack_kit_c(ab0, order, cname)

    # Probe linear stat derivatives once across all 8 basis stats
    probes: list[tuple[str, float, list[DamagePartC]]] = []
    for stat_key, delta in (
        ("bonus_attack_damage", 100.0),
        ("ability_power", 100.0),
        ("bonus_health", 1000.0),
        ("bonus_armor", 100.0),
        ("bonus_magic_resistance", 100.0),
        ("bonus_mana", 1000.0),
        ("bonus_attack_speed", 100.0),
        ("critical_strike_chance", 50.0),
    ):
        st_p = dict(st0)
        st_p[stat_key] = float(st_p.get(stat_key, 0.0)) + delta
        if stat_key == "bonus_attack_damage":
            st_p["attack_damage"] = float(st_p.get("attack_damage", 0.0)) + delta
        elif stat_key == "bonus_health":
            st_p["health"] = float(st_p.get("health", 0.0)) + delta
        elif stat_key == "bonus_armor":
            st_p["armor"] = float(st_p.get("armor", 0.0)) + delta
        elif stat_key == "bonus_magic_resistance":
            st_p["magic_resistance"] = float(st_p.get("magic_resistance", 0.0)) + delta
        elif stat_key == "bonus_mana":
            st_p["max_mana"] = float(st_p.get("max_mana", 0.0)) + delta
        ab_p = parse_champion_abilities(
            champion_data,
            level,
            st_p["ability_power"],
            ability_ranks=params.ability_ranks,
            champion_stats=st_p,
            target_stats=target_stats,
            champion_options=champ_opts or None,
        )
        _, parts_p, _ = pack_kit_c(ab_p, order, cname)
        if len(parts_p) != len(parts0):
            return None
        probes.append((stat_key, delta, parts_p))

    scalings: list[PartScalingC] = []
    by_key = {k: (d, ps) for k, d, ps in probes}
    for i, p0 in enumerate(parts0):
        sc = PartScalingC(base_amount=p0.amount)
        if p0.hp_scaled_kind == 0:
            sc.bonus_ad_coeff = (by_key["bonus_attack_damage"][1][i].amount - p0.amount) / by_key["bonus_attack_damage"][0]
            sc.ap_coeff = (by_key["ability_power"][1][i].amount - p0.amount) / by_key["ability_power"][0]
            sc.bonus_hp_coeff = (by_key["bonus_health"][1][i].amount - p0.amount) / by_key["bonus_health"][0]
            sc.bonus_armor_coeff = (by_key["bonus_armor"][1][i].amount - p0.amount) / by_key["bonus_armor"][0]
            sc.bonus_mr_coeff = (by_key["bonus_magic_resistance"][1][i].amount - p0.amount) / by_key["bonus_magic_resistance"][0]
            sc.bonus_mana_coeff = (by_key["bonus_mana"][1][i].amount - p0.amount) / by_key["bonus_mana"][0]
            sc.bonus_as_coeff = (by_key["bonus_attack_speed"][1][i].amount - p0.amount) / by_key["bonus_attack_speed"][0]
            sc.crit_coeff = (by_key["critical_strike_chance"][1][i].amount - p0.amount) / by_key["critical_strike_chance"][0]
        else:
            p_ap = by_key["ability_power"][1][i]
            p_ad = by_key["bonus_attack_damage"][1][i]
            sc.hp_base_ap_coeff = (p_ap.hp_scaled_base - p0.hp_scaled_base) / by_key["ability_power"][0]
            sc.hp_ratio_ap_coeff = (p_ap.hp_scaled_ratio - p0.hp_scaled_ratio) / by_key["ability_power"][0]
            sc.hp_base_bad_coeff = (p_ad.hp_scaled_base - p0.hp_scaled_base) / by_key["bonus_attack_damage"][0]
            sc.hp_ratio_bad_coeff = (p_ad.hp_scaled_ratio - p0.hp_scaled_ratio) / by_key["bonus_attack_damage"][0]
        scalings.append(sc)

    is_melee = champion_data.get("attackType", "MELEE") == "MELEE"
    atk_range = float(champion_data["stats"].get("attackRange", {}).get("flat", 550.0))
    seen_names: set[str] = set()
    compiled_pool: list[tuple[str, PoolItemC]] = []
    for it in item_pool:
        iname = str(it.get("name", ""))
        if not iname or iname in seen_names:
            continue
        seen_names.add(iname)
        compiled_pool.append((iname, pack_pool_item(it, len(compiled_pool) + 1, level=level, is_melee=is_melee, attack_range=atk_range)))

    windup_py = champion_windup(champion_data)
    base_as = float(champion_data["stats"]["attackSpeed"]["flat"])
    td = ResolvedDefensesC(
        basic_damage_multiplier=params.target_basic_damage_multiplier,
        critical_strike_damage_multiplier=params.target_critical_strike_damage_multiplier,
        incoming_damage_multiplier=getattr(params, "target_incoming_damage_multiplier", 1.0),
        healing_received_multiplier=1.0,
    )
    uptime = (
        0.0
        if (params.one_rotation and params.include_auto_attacks is False)
        else (0.0 if params.one_rotation else params.auto_attack_uptime)
    )
    cfg = FightConfigC(
        level=level,
        duration=params.fight_duration_seconds,
        one_rotation=(1 if params.one_rotation else 0),
        auto_attacks_only=(1 if params.auto_attacks_only else 0),
        auto_attack_uptime=uptime,
        deterministic=1,
        include_actives=(1 if params.include_actives else 0),
        enforce_resource_limits=(1 if params.enforce_resource_limits else 0),
        clip_to_window=(0 if params.count_damage_after_fight_end or params.one_rotation else 1),
        target_health=params.target_health,
        target_max_health=params.target_health,
        target_bonus_health=params.target_bonus_health,
        target_armor=params.target_armor,
        target_bonus_armor=float(params.target_bonus_armor or 0.0),
        target_mr=params.target_magic_resistance,
        target_defenses=td,
        windup=WindupSpecC(windup_py.percent, windup_py.modifier, base_as),
        base_attack_speed=base_as,
        champ_basic_true_ratio=km["basic_true_ratio"],
        champ_spellblade_true_ratio=km["spellblade_true_ratio"],
        champ_double_shot_ratio=km["double_shot_ratio"],
        champ_auto_override_ratio=km["ao_ratio"],
        champ_auto_override_dmg_type=km["ao_dmg_type"],
        champ_auto_override_ad_ratio=km["ao_ad_ratio"],
        champ_auto_override_replace_raw=km["ao_replace_raw"],
        champ_auto_override_crit_as_bonus=km["ao_crit_as_bonus"],
        champ_auto_override_win_start=km["ao_win_start"],
        champ_auto_override_win_end=km["ao_win_end"],
        lethal_bolt_unmitigated=1,
        champ_double_shot_per_cast=km["double_shot_per_cast"],
        champ_auto_on_hit_eff=km["ao_oh_eff"],
        stat_ramp_per_stack_ad=km["sr_ad"],
        stat_ramp_max_stacks=km["sr_max"],
        stat_ramp_duration=km["sr_dur"],
        stat_ramp_flags=km["sr_flags"],
        stat_ramp_filled_mult=km["sr_mult"],
        champ_spellblade_bonus_true_ratio=km["spellblade_bonus_true_ratio"],
        champ_crit_magic_ratio=km["crit_magic_ratio"],
    )
    return RustBuildEvaluator(
        champ_spec=pack_champion_spec(champion_data),
        slots=slots0,
        parts=parts0,
        scalings=scalings,
        pool_items=compiled_pool,
        stat_mods=StatModifiersInputC(level=level),
        runes_fight=RuneFightSpecC(),
        cfg=cfg,
        objective=obj_code,
        base_exact=frozenset(order),
        base_coarse=frozenset(),
    )
