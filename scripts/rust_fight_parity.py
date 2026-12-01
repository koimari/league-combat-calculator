"""Measure exact numerical parity & speedup of kernel/src/fight.rs (lcc_run_fight)
against scripts/golden_baseline.json across ALL 173 champions, 324 items, and keystones.

Zero Python deleted — pure Phase 1 measurement & refinement harness.
"""

from __future__ import annotations

import ctypes
import json
import math
import sys
import time
from collections import Counter
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))

from scripts.rust_parity_report import ComputedStats, LIB
from src.calculator.attack_cadence import champion_windup
from src.calculator.auto_attack_policy import resolve_auto_attack_policy
from src.calculator.champions import get_champion_cast_order, parse_champion_abilities
from src.calculator.fight_params import FightParams
from src.calculator.fight_request_bounds import ONE_ROTATION_DURATION
from src.calculator.rotation_resolver import resolve_cast_order
from src.calculator.stats import calculate_total_stats

# ── C ABI Struct Mirrors ─────────────────────────────────────────────────────


class WindupSpec(ctypes.Structure):
    _fields_ = [("percent", ctypes.c_double), ("modifier", ctypes.c_double), ("base_attack_speed", ctypes.c_double)]


class AsWindowSpec(ctypes.Structure):
    _fields_ = [
        ("start", ctypes.c_double),
        ("end", ctypes.c_double),
        ("bonus_percent", ctypes.c_double),
        ("stack_group_id", ctypes.c_uint32),
    ]


class DecayingRampSpec(ctypes.Structure):
    _fields_ = [
        ("active", ctypes.c_int32),
        ("per_stack", ctypes.c_double),
        ("first_stack", ctypes.c_double),
        ("max_stacks", ctypes.c_int32),
        ("stack_duration", ctypes.c_double),
        ("stacks_from_swings", ctypes.c_int32),
    ]


class RearmedWindowSpec(ctypes.Structure):
    _fields_ = [
        ("active", ctypes.c_int32),
        ("bonus_percent", ctypes.c_double),
        ("duration", ctypes.c_double),
        ("cooldown", ctypes.c_double),
        ("refund_per_attack", ctypes.c_double),
        ("refund_per_crit", ctypes.c_double),
    ]


class ResolvedDefenses(ctypes.Structure):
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
        ("stack_scaled_kind", ctypes.c_int32),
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
        ("swing_ramp", DecayingRampSpec),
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
        ("item_ramp", DecayingRampSpec),
        ("rearmed_window", RearmedWindowSpec),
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
        ("target_defenses", ResolvedDefenses),
        ("windup", WindupSpec),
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
        ("extra_as_windows", AsWindowSpec * 4),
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
    ]


class FightEventOut(ctypes.Structure):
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
    ]


LIB.lcc_run_fight.argtypes = [
    ctypes.POINTER(ComputedStats),
    ctypes.POINTER(AbilitySlotC),
    ctypes.c_size_t,
    ctypes.POINTER(DamagePartC),
    ctypes.c_size_t,
    ctypes.POINTER(ItemFightSpecC),
    ctypes.POINTER(RuneFightSpecC),
    ctypes.POINTER(FightConfigC),
    ctypes.POINTER(FightEventOut),
    ctypes.c_size_t,
    ctypes.POINTER(FightResultC),
]
LIB.lcc_run_fight.restype = ctypes.c_int32

_DMG_CODE = {"physical": 0, "magic": 1, "true": 2}
_SLOT_ID = {"Q": 0, "W": 1, "E": 2, "R": 3, "passive": 4, "P": 4}


def pack_stats(st: dict[str, Any], level: int) -> ComputedStats:
    return ComputedStats(
        health=float(st.get("health", 0.0)),
        attack_damage=float(st.get("attack_damage", 0.0)),
        ability_power=float(st.get("ability_power", 0.0)),
        armor=float(st.get("armor", 0.0)),
        magic_resistance=float(st.get("magic_resistance", 0.0)),
        attack_speed=float(st.get("attack_speed", 0.625)),
        attack_speed_ratio=float(st.get("attack_speed_ratio", st.get("attack_speed", 0.625))),
        bonus_attack_speed=float(st.get("bonus_attack_speed", 0.0)),
        magic_penetration_flat=float(st.get("magic_penetration_flat", 0.0)),
        magic_penetration_percent=float(st.get("magic_penetration_percent", 0.0)),
        base_attack_damage=float(st.get("base_attack_damage", 0.0)),
        bonus_attack_damage=float(st.get("bonus_attack_damage", 0.0)),
        bonus_health=float(st.get("bonus_health", 0.0)),
        base_health=float(st.get("base_health", 0.0)),
        bonus_armor=float(st.get("bonus_armor", 0.0)),
        bonus_magic_resistance=float(st.get("bonus_magic_resistance", 0.0)),
        lethality=float(st.get("lethality", 0.0)),
        flat_armor_penetration=float(st.get("flat_armor_penetration", st.get("lethality", 0.0))),
        armor_penetration_percent=float(st.get("armor_penetration_percent", 0.0)),
        armor_penetration_bonus_percent=float(st.get("armor_penetration_bonus_percent", 0.0)),
        critical_strike_chance=float(st.get("critical_strike_chance", 0.0)),
        max_mana=float(st.get("max_mana", 0.0)),
        bonus_mana=float(st.get("bonus_mana", 0.0)),
        resource_regen_per_second=float(st.get("resource_regen_per_second", 0.0)),
        base_health_regen_per_five=float(st.get("base_health_regen_per_five", 0.0)),
        health_regen_per_five=float(st.get("health_regen_per_five", 0.0)),
        health_regen_per_second=float(st.get("health_regen_per_second", 0.0)),
        lifesteal_percent=float(st.get("lifesteal_percent", 0.0)),
        omnivamp_percent=float(st.get("omnivamp_percent", 0.0)),
        heal_and_shield_power_percent=float(st.get("heal_and_shield_power_percent", 0.0)),
        health_regen_percent=float(st.get("health_regen_percent", 0.0)),
        tenacity_percent=float(st.get("tenacity_percent", 0.0)),
        gold_per_10=float(st.get("gold_per_10", 0.0)),
        critical_strike_damage_percent=float(st.get("critical_strike_damage_percent", 0.0)),
        ability_haste=float(st.get("ability_haste", 0.0)),
        basic_ability_haste=float(st.get("basic_ability_haste", 0.0)),
        ultimate_haste=float(st.get("ultimate_haste", 0.0)),
        item_haste=float(st.get("item_haste", 0.0)),
        level=level,
        is_melee=(1 if st.get("is_melee") else 0),
        move_speed=float(st.get("move_speed", 330.0)),
        move_speed_flat=float(st.get("move_speed_flat", 0.0)),
        move_speed_percent=float(st.get("move_speed_percent", 0.0)),
    )


from src.calculator.item_effects import ITEM_EFFECTS
from src.calculator.rune_effects import RUNE_EFFECTS


def pack_items(items: list[dict[str, Any]], st: dict[str, Any], level: int) -> ItemFightSpecC:
    """Pack ALL offensive items from ITEM_EFFECTS into ItemFightSpecC."""
    spec = ItemFightSpecC()
    is_melee = bool(st.get("is_melee"))
    ad = float(st.get("attack_damage", 0.0))
    ap = float(st.get("ability_power", 0.0))
    base_ad = float(st.get("base_attack_damage", 0.0))
    bonus_ad = float(st.get("bonus_attack_damage", 0.0))
    max_hp = float(st.get("health", 0.0))
    bonus_hp = float(st.get("bonus_health", 0.0))
    max_mana = float(st.get("max_mana", 0.0))
    bonus_mana = float(st.get("bonus_mana", 0.0))
    lethality = float(st.get("lethality", 0.0))
    crit_frac = min(1.0, max(0.0, float(st.get("critical_strike_chance", 0.0)) / 100.0))
    seen: set[str] = set()

    for it in items:
        name = str(it.get("name", ""))
        if not name or name in seen:
            continue
        seen.add(name)
        eff = ITEM_EFFECTS.get(name)
        if name == "Imperial Mandate":
            spec.imperial_mandate_amp = 0.07
            spec.imperial_mandate_dur = 4.0
            spec.immobilize_haste = 20.0
        if not isinstance(eff, dict):
            continue
        t = eff.get("type")

        if t == "crit_modifier":
            if "bonus_crit_damage" in eff:
                spec.crit_damage_bonus += float(eff["bonus_crit_damage"])
            if "cd_refund_percent" in eff:
                spec.navori_refund_pct = max(spec.navori_refund_pct, float(eff["cd_refund_percent"]))
        elif t == "on_hit":
            formula = eff.get("formula")
            dt = _DMG_CODE.get(str(eff.get("damage_type", "physical")), 0)
            if formula == "current_hp":
                spec.botrk_current_hp_ratio = float(eff["current_hp_ratio_melee"] if is_melee else eff["current_hp_ratio_ranged"])
                spec.botrk_min_damage = float(eff.get("min_damage", 0.0))
            elif formula == "max_mana":
                oh = float(eff.get("max_mana_ratio_on_hit", 0.0)) * max_mana
                spec.flat_phys_on_hit += oh
                ab_r = float(eff["max_mana_ratio_ability_melee"] if is_melee else eff["max_mana_ratio_ability_ranged"])
                spec.muramana_ability_raw = max_mana * ab_r
            elif formula == "max_hp":
                r = float(eff["max_hp_ratio_melee"] if is_melee else eff["max_hp_ratio_ranged"])
                spec.flat_phys_on_hit += r * max_hp
                # Titanic Hydra active subtracts passive on-hit (actives.py:126-128)
                ar = float(eff.get("active_max_hp_ratio_melee" if is_melee else "active_max_hp_ratio_ranged", 0.0))
                net_ar = max(0.0, ar - r)
                if net_ar > 0.0 and spec.num_actives < 3:
                    spec.actives[spec.num_actives] = ActiveItemSpecC(
                        active=1,
                        raw_damage=net_ar * max_hp,
                        damage_type=0,
                        cooldown=float(eff.get("active_cooldown", 10.0)),
                        is_auto_reset=1,
                    )
                    spec.num_actives += 1
            else:
                base_oh = float(eff.get("base", 0.0))
                ap_r = float(eff.get("ap_ratio", 0.0))
                bad_r = float(eff.get("bonus_ad_ratio", 0.0))
                if dt == 0:
                    spec.flat_phys_on_hit += base_oh + ap_r * ap + bad_r * bonus_ad
                elif dt == 1:
                    spec.flat_magic_on_hit += base_oh
                    spec.magic_on_hit_ap_ratio += ap_r
                    spec.magic_on_hit_bonus_ad_ratio += bad_r
                else:
                    spec.flat_true_on_hit += base_oh + ap_r * ap + bad_r * bonus_ad
                if eff.get("phantom_hit"):
                    spec.guinsoo_phantom_enabled = 1
                    spec.guinsoo_stacks_required = int(eff.get("stacking_autos", 5))
                    spec.guinsoo_phantom_every = int(eff.get("phantom_interval", 3))
                    spec.item_ramp = DecayingRampSpec(
                        active=1,
                        per_stack=float(eff.get("seething_attack_speed_per_stack", 0.08)),
                        first_stack=-1.0,
                        max_stacks=int(eff.get("seething_max_stacks", 4)),
                        stack_duration=float(eff.get("seething_duration", 3.0)),
                        stacks_from_swings=1,
                    )
                if eff.get("dark_max_stacks"):
                    spec.terminus_dark_pen_per_stack = float(eff.get("dark_pen_per_stack", 0.1))
                    spec.terminus_dark_max_stacks = int(eff.get("dark_max_stacks", 3))
        elif t == "on_hit_stacking":
            formula = eff.get("formula")
            if formula == "level_missing_hp":
                base = float(eff["base_melee"] if is_melee else eff["base_ranged"])
                per = float(eff["per_level_melee"] if is_melee else eff["per_level_ranged"])
                start = int(eff.get("scaling_start_level", 9)) - 1
                spec.kraken_base_damage = base + per * max(0, level - start)
                spec.kraken_missing_hp_amp_max = float(eff.get("missing_hp_bonus_max", 0.75))
            elif formula == "base_ad_max_hp":
                br = float(eff["base_ad_ratio_melee"] if is_melee else eff["base_ad_ratio_ranged"])
                hr = float(eff["max_hp_ratio_melee"] if is_melee else eff["max_hp_ratio_ranged"])
                spec.hullbreaker_every = int(eff.get("hits_required", 5))
                spec.hullbreaker_damage = br * base_ad + hr * max_hp
        elif t == "spellblade":
            dt = _DMG_CODE.get(str(eff.get("damage_type", "physical")), 0)
            raw = float(eff.get("base_ad_ratio", 0.0)) * base_ad + float(eff.get("ap_ratio", 0.0)) * ap
            if eff.get("formula") == "base_ad_crit":
                raw += float(eff.get("crit_bonus_max", 50.0)) * crit_frac
            if raw > spec.spellblade_raw:
                spec.spellblade_raw = raw
                spec.spellblade_dmg_type = dt
                spec.spellblade_cd = float(eff.get("cooldown", 1.5))
                spec.spellblade_weave_delay = float(eff.get("weave_delay", 1.5))
                spec.spellblade_double_on_hit = 1 if eff.get("double_on_hit") else 0
                if eff.get("mana_restore_base_ad_ratio") or eff.get("mana_restore_crit_ratio"):
                    spec.spellblade_mana_restore = (
                        float(eff.get("mana_restore_base_ad_ratio", 0.0)) * base_ad
                        + float(eff.get("mana_restore_crit_ratio", 0.0)) * crit_frac
                    )
                if "expose_weakness_melee" in eff:
                    spec.expose_weakness_amp = float(eff["expose_weakness_melee"] if is_melee else eff["expose_weakness_ranged"])
        elif t == "burn" and spec.num_burns < 6:
            f = eff.get("formula")
            if f == "max_hp":
                spec.burns[spec.num_burns] = BurnSpecC(
                    kind=1,
                    max_hp_ratio=float(eff["max_hp_ratio_total"]),
                    duration=float(eff["duration"]),
                    tick_interval=float(eff.get("tick_interval", 0.5)),
                    damage_type=1,
                )
                spec.num_burns += 1
                if eff.get("damage_amp_max"):
                    spec.haunting_guise_amp_per_sec = max(spec.haunting_guise_amp_per_sec, float(eff["damage_amp_per_second"]))
                    spec.haunting_guise_amp_max = max(spec.haunting_guise_amp_max, float(eff["damage_amp_max"]))
            else:
                spec.burns[spec.num_burns] = BurnSpecC(
                    kind=2,
                    base=float(eff.get("base_total", 0.0)),
                    ap_ratio=float(eff.get("ap_ratio_total", 0.0)),
                    duration=float(eff["duration"]),
                    tick_interval=float(eff.get("tick_interval", 0.5)),
                    damage_type=1,
                )
                spec.num_burns += 1
        elif t == "immolate" and spec.num_burns < 6:
            spec.burns[spec.num_burns] = BurnSpecC(
                kind=3,
                base=float(eff.get("base_per_second", 0.0)),
                bonus_hp_ratio=float(eff.get("bonus_hp_ratio_per_second", 0.0)),
                tick_interval=float(eff.get("event_interval", 1.0)),
                damage_type=1,
            )
            spec.num_burns += 1
        elif t == "periodic_aoe" and spec.num_burns < 6:
            spec.burns[spec.num_burns] = BurnSpecC(
                kind=4,
                bonus_hp_ratio=float(eff.get("bonus_hp_ratio", 0.0)),
                tick_interval=float(eff.get("interval", 4.0)),
                damage_type=1,
            )
            spec.num_burns += 1
        elif t == "ult_proc" and spec.num_burns < 6:
            spec.burns[spec.num_burns] = BurnSpecC(
                kind=5,
                base=float(eff.get("base", 0.0)),
                ap_ratio=float(eff.get("ap_ratio", 0.0)),
                duration=float(eff.get("duration", 3.0)),
                tick_interval=float(eff.get("tick_interval", 0.5)),
                cooldown=float(eff.get("cooldown", 0.0)),
                damage_type=1,
                mr_shred_flat=float(eff.get("mr_reduction", 0.0)),
            )
            spec.num_burns += 1
        elif t == "proc" and spec.num_procs < 6:
            dt = _DMG_CODE.get(str(eff.get("damage_type", "magic")), 1)
            trig = eff.get("trigger")
            f = eff.get("formula")
            if f == "charged_ap":
                st_mult = float(eff.get("single_target_multiplier", 1.0))
                spec.procs[spec.num_procs] = CastProcSpecC(
                    kind=1,
                    raw_damage=float(eff["base_per_charge"]) * st_mult,
                    ap_ratio=float(eff["ap_ratio_per_charge"]) * st_mult,
                    damage_type=dt,
                    cooldown=float(eff.get("cooldown", 12.0)),
                    ability_only=1,
                )
            elif trig == "damage_threshold":
                spec.procs[spec.num_procs] = CastProcSpecC(
                    kind=3,
                    raw_damage=float(eff.get("base", 0.0)),
                    ap_ratio=float(eff.get("ap_ratio", 0.0)),
                    damage_type=dt,
                    cooldown=float(eff.get("cooldown", 30.0)),
                    damage_threshold_ratio=float(eff.get("damage_threshold_ratio", 0.25)),
                )
            else:
                spec.procs[spec.num_procs] = CastProcSpecC(
                    kind=1,
                    raw_damage=float(eff.get("base", 0.0)),
                    ap_ratio=float(eff.get("ap_ratio", 0.0)),
                    max_hp_ratio=float(eff.get("target_max_hp_ratio", 0.0)),
                    damage_type=dt,
                    cooldown=float(eff.get("cooldown", 0.0)),
                    ability_only=(1 if trig == "ability_damage" else 0),
                    on_attack_cd_refund=float(eff.get("on_attack_cooldown_refund", 0.0)),
                )
            spec.num_procs += 1
        elif t == "max_hp_proc" and spec.num_procs < 6:
            r = float(eff["target_max_hp_ratio_melee"] if is_melee else eff["target_max_hp_ratio_ranged"])
            spec.procs[spec.num_procs] = CastProcSpecC(
                kind=2,
                max_hp_ratio=r,
                damage_type=_DMG_CODE.get(str(eff.get("damage_type", "physical")), 0),
                cooldown=float(eff.get("cooldown", 6.0)),
                stack_required=int(eff.get("stack_required", 2)),
                stack_window=float(eff.get("stack_window", 2.0)),
            )
            spec.num_procs += 1
        elif t == "shaped_charge" and spec.num_procs < 6:
            base = float(eff["base_melee"] if is_melee else eff["base_ranged"])
            lr = float(eff["lethality_ratio_melee"] if is_melee else eff["lethality_ratio_ranged"])
            spec.procs[spec.num_procs] = CastProcSpecC(
                kind=4, raw_damage=base + lr * lethality, damage_type=2, cooldown=float(eff.get("cooldown", 20.0))
            )
            spec.num_procs += 1
        elif t == "active" and spec.num_actives < 3:
            dt = _DMG_CODE.get(str(eff.get("damage_type", "physical")), 0)
            f = eff.get("formula")
            if f == "level_ap":
                bmin = float(eff["base_min"])
                bmax = float(eff["base_max"])
                raw = bmin + (bmax - bmin) * ((level - 1) / 19.0) + float(eff.get("ap_ratio", 0.0)) * ap
            elif f == "flat_ap":
                raw = float(eff.get("base", 0.0)) + float(eff.get("ap_ratio", 0.0)) * ap
            elif f == "total_ad":
                spec.actives[spec.num_actives] = ActiveItemSpecC(
                    active=1,
                    raw_damage=0.0,
                    damage_type=dt,
                    cooldown=float(eff.get("cooldown", 0.0)),
                    total_ad_ratio=float(eff.get("total_ad_ratio", 0.0)),
                )
                spec.num_actives += 1
                continue
            else:
                raw = float(eff.get("base", 0.0))
            spec.actives[spec.num_actives] = ActiveItemSpecC(
                active=1, raw_damage=raw, damage_type=dt, cooldown=float(eff.get("cooldown", 0.0))
            )
            spec.num_actives += 1
        elif t == "on_hit_once" and spec.num_first_autos < 4:
            if name == "Umbral Glaive":
                continue  # Requires unseen state
            dt = _DMG_CODE.get(str(eff.get("damage_type", "physical")), 0)
            f = eff.get("formula")
            raw = 0.0
            cur_r = 0.0
            cap = float(eff.get("damage_cap", 0.0))
            if f == "flat_base_ad":
                raw = float(eff.get("base", 0.0)) + float(eff.get("base_ad_ratio", 0.0)) * base_ad
            elif f == "flat_max_hp":
                raw = float(eff.get("base", 0.0)) + float(eff.get("max_hp_ratio", 0.0)) * max_hp
            elif f == "flat_plus_lethality":
                raw = float(eff.get("base", 0.0)) + float(eff.get("lethality_ratio", 0.0)) * lethality
            elif f == "current_hp":
                cur_r = float(eff["current_hp_ratio_melee"] if is_melee else eff["current_hp_ratio_ranged"])
            else:
                raw = float(eff.get("base", 0.0))
            spec.first_autos[spec.num_first_autos] = FirstAutoSpecC(
                active=1,
                raw_damage=raw,
                cur_hp_ratio=cur_r,
                cap=cap,
                damage_type=dt,
                energized_ability_trigger=(1 if eff.get("energized_ability_trigger") else 0),
                temp_lethality=float(eff.get("temporary_lethality_melee" if is_melee else "temporary_lethality_ranged", 0.0)),
                temp_lethality_duration=float(eff.get("temporary_lethality_duration", 0.0)),
                energized_max_stacks=int(eff.get("energized_max_stacks", 0) or 0),
                energized_attack_stacks=int(eff.get("energized_attack_stacks", 0) or 0),
            )
            spec.num_first_autos += 1
        elif t == "armor_reduction":
            spec.black_cleaver_pct_per_stack = float(eff["reduction_per_stack"])
            spec.black_cleaver_max_stacks = int(eff["max_stacks"])
        elif t == "mr_reduction_stacking":
            spec.bloodletter_pct_per_stack = float(eff["mr_reduction_per_stack"])
            spec.bloodletter_max_stacks = int(eff["max_stacks"])
        elif t == "magic_true_crit":
            spec.shadowflame_amp = float(eff["crit_multiplier"]) - 1.0
            spec.shadowflame_threshold = float(eff["health_threshold"])
        elif t == "hypershot_amp":
            spec.horizon_amp = float(eff["amp"])
        elif t == "magic_damage_amp":
            spec.abyssal_magic_amp = float(eff["magic_amp"])
        elif t == "ability_damage_amp":
            spec.actualizer_ability_amp = float(eff["base_amp"]) + (bonus_mana / 100.0) * float(eff["amp_per_100_bonus_mana"])
            spec.actualizer_dur = float(eff.get("mana_made_real_duration", 8.0))
            spec.actualizer_cd_speed = float(eff.get("basic_cooldown_progress_multiplier", 1.3))
            spec.actualizer_mana_mult = float(eff.get("mana_cost_multiplier", 2.0))
        elif t == "basic_damage_amp":
            max_dist = float(eff.get("max_distance", 500.0))
            dist = float(eff.get("melee_assumed_distance", 100.0)) if is_melee else float(st.get("attack_range", 550.0))
            spec.hexoptics_amp = float(eff.get("max_amp", 0.1)) * min(1.0, max(0.0, dist / max_dist))
        elif t == "damage_amp":
            if "amp_per_second" in eff:
                if name == "Riftmaker":
                    spec.riftmaker_amp_per_sec = float(eff["amp_per_second"])
                    spec.riftmaker_amp_max = float(eff["amp_max"])
                else:
                    spec.haunting_guise_amp_per_sec = max(spec.haunting_guise_amp_per_sec, float(eff["amp_per_second"]))
                    spec.haunting_guise_amp_max = max(spec.haunting_guise_amp_max, float(eff["amp_max"]))
            elif "amp_per_stack" in eff:
                spec.shojin_amp_per_stack = float(eff["amp_per_stack"])
                spec.shojin_max_stacks = int(eff["max_stacks"])
            elif "health_state_damage_amp_above_half" in eff:
                spec.immortal_path_amp = float(eff["health_state_damage_amp_above_half"])
            elif "bonus_hp_cap" in eff:
                spec.ldr_max_amp = float(eff["max_amp"])
                spec.ldr_bonus_hp_cap = float(eff["bonus_hp_cap"])
        elif t == "execute":
            spec.collector_threshold = float(eff["threshold"])
        elif t == "shield_reduction":
            spec.shield_reaver_mult = 1.0 - float(eff["shield_reduction_melee"] if is_melee else eff["shield_reduction_ranged"])
        elif t == "first_auto_crit":
            spec.sundered_sky_cd = float(eff.get("cooldown", 10.0))
            spec.sundered_sky_crit_ratio = float(eff.get("reduced_crit_ratio", 0.8))
        elif t == "ult_empowered_autos":
            spec.fiendhunter_count = int(eff.get("empowered_auto_count", 3))
            spec.fiendhunter_as_pct = float(eff.get("bonus_attack_speed_percent", 50.0))
            spec.fiendhunter_dur = float(eff.get("duration", 8.0))
            spec.fiendhunter_true_ratio = float(eff.get("natural_crit_true_damage_ratio", 0.15))
            spec.fiendhunter_crit_ratio = float(eff.get("reduced_crit_ratio", 0.8))
        elif t == "conditional_attack_speed":
            spec.rearmed_window = RearmedWindowSpec(
                active=1,
                bonus_percent=float(eff["bonus_attack_speed_percent"]),
                duration=float(eff["duration"]),
                cooldown=float(eff["cooldown"]),
                refund_per_attack=float(eff.get("attack_refund_base", 1.0)),
                refund_per_crit=float(eff.get("attack_refund_crit", 2.0)),
            )
    return spec


def pack_runes(keystone: str, st: dict[str, Any], level: int) -> RuneFightSpecC:
    spec = RuneFightSpecC()
    if not keystone or keystone not in RUNE_EFFECTS:
        return spec
    row = RUNE_EFFECTS[keystone]
    eff = row.get("effects") or {}
    is_melee = bool(st.get("is_melee"))
    idx = 0 if is_melee else 1
    bonus_ad = float(st.get("bonus_attack_damage", 0.0))
    ap = float(st.get("ability_power", 0.0))
    lv_idx = max(0, min(level - 1, 19))
    if keystone == "Hail of Blades":
        base = float(eff["leveling"][0][lv_idx])
        spec.keystone_kind = 10
        spec.ks_raw = base
        spec.ks_bonus_ad_ratio = float(eff.get("bonus_ad_ratio", 0.0))
        spec.ks_ap_ratio = float(eff.get("ap_ratio", 0.0))
        spec.ks_dmg_type = 2
        spec.ks_bonus_as_pct = float(eff["hail_bonus_attack_speed_melee_ranged"][idx])
        spec.ks_initial_stacks = int(eff.get("hail_initial_stacks", 2))
        spec.ks_stack_duration = float(eff.get("hail_stack_duration_seconds", 3.0))
        spec.ks_cooldown = float(row.get("cooldown") or 10.0)
    elif keystone == "Lethal Tempo":
        bolt_table = eff["lethal_tempo_bolt_damage_melee_by_level" if is_melee else "lethal_tempo_bolt_damage_ranged_by_level"]
        spec.keystone_kind = 11
        spec.ks_dmg_type = 0 if bonus_ad >= ap else 1
        spec.ks_bonus_as_pct = float(eff["lethal_tempo_attack_speed_percent_melee_ranged"][idx])
        spec.ks_max_stacks = int(eff.get("max_stacks", 6))
        spec.ks_stack_duration = float(eff.get("lethal_tempo_stack_duration_seconds", 6.0))
        spec.ks_expiry_step = float(eff.get("lethal_tempo_expiry_step_seconds", 0.5))
        spec.ks_bolt_raw = float(bolt_table[lv_idx])
        spec.ks_bolt_as_scale = float(eff["lethal_tempo_bolt_damage_increase_ratio_melee_ranged"][idx])
    return spec


from src.calculator.champions import get_champion_cast_echo


def _probe_hp_scaled(fn: Any) -> tuple[int, float, float, float, float]:
    """Probe DamagePart.hp_scaled_damage(missing_hp_ratio) -> (kind, base, slope, cap_or_floor_or_thresh, step_val)."""
    try:
        v0 = float(fn(0.0))
        v1 = float(fn(0.1))
        v5 = float(fn(0.5))
        v6 = float(fn(0.6))
        v10 = float(fn(1.0))
    except Exception:
        return (0, 0.0, 0.0, 1.0, 0.0)
    slope = (v1 - v0) / 0.1
    # Decreasing current-HP curve with optional floor (Dr. Mundo Q, Xin Zhao R)
    if slope < -1e-6:
        return (2, v0, slope, v10, 0.0)
    # Step-capped curve (Kog'Maw R: linear below 0.60, jumps to 2x at >= 0.60)
    if v6 > v0 + slope * 0.6 + 1.0:
        return (3, v0, slope, 0.6, v10)
    if slope <= 1e-9:
        slope = v10 - v0
        return (1, v0, slope, 1.0, 0.0)
    if v10 < v0 + slope - 1e-4:
        cap_ratio = max(0.0, min(1.0, (v10 - v0) / slope))
    else:
        cap_ratio = 1.0
    return (1, v0, slope, cap_ratio, 0.0)


def pack_kit(ab: dict[str, Any], order: list[str], cname: str = "") -> tuple[list[AbilitySlotC], list[DamagePartC], dict[str, Any]]:
    slots: list[AbilitySlotC] = []
    parts: list[DamagePartC] = []
    seen: set[str] = set()
    slot_id_map = dict(_SLOT_ID)
    kit_meta: dict[str, Any] = {
        "double_shot_ratio": 0.0,
        "double_shot_per_cast": 0,
        "basic_true_ratio": 0.0,
        "spellblade_true_ratio": 0.0,
        "spellblade_bonus_true_ratio": 0.0,
        "crit_magic_ratio": 0.0,
        "ao_ratio": 0.0,
        "ao_ad_ratio": 0.0,
        "ao_replace_raw": 0.0,
        "ao_dmg_type": 0,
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
        if isinstance(v_sb, dict) and v_sb.get("spellblade_true_ratio"):
            kit_meta["spellblade_true_ratio"] = max(kit_meta["spellblade_true_ratio"], float(v_sb["spellblade_true_ratio"]))
        if isinstance(v_sb, dict) and v_sb.get("spellblade_bonus_true_ratio"):
            kit_meta["spellblade_bonus_true_ratio"] = max(kit_meta["spellblade_bonus_true_ratio"], float(v_sb["spellblade_bonus_true_ratio"]))
        if isinstance(v_sb, dict) and v_sb.get("critical_strike_magic_ratio"):
            kit_meta["crit_magic_ratio"] = max(kit_meta["crit_magic_ratio"], float(v_sb["critical_strike_magic_ratio"]))
        if isinstance(v_sb, dict) and isinstance(v_sb.get("swing_cooldown_refund"), dict):
            scr = v_sb["swing_cooldown_refund"]
            sec_pa = float(scr.get("seconds_per_attack", 0.0) or 0.0)
            for sname in (scr.get("slots") or ()):
                slot_flat_refund[str(sname)] = max(slot_flat_refund.get(str(sname), 0.0), sec_pa)
    if isinstance(ab.get("passive_double_shot"), dict):
        kit_meta["double_shot_ratio"] = float(ab["passive_double_shot"].get("second_shot_ad_ratio", ab["passive_double_shot"].get("damage_ratio", 0.5)) or 0.5)
    elif isinstance(ab.get("passive"), dict) and isinstance(ab["passive"].get("double_shot"), dict):
        ds = ab["passive"]["double_shot"]
        kit_meta["double_shot_ratio"] = float(ds.get("ad_ratio", ds.get("second_shot_ad_ratio", 0.5)) or 0.5)
        kit_meta["double_shot_per_cast"] = 1
    # Scan for champion-wide auto_attack_override (Azir W, Graves, Xayah W, etc.) — ONLY cast slots in order or passive!
    for k_ao, v_ao in ab.items():
        if k_ao not in order and k_ao in ("Q", "W", "E", "R"):
            continue
        if isinstance(v_ao, dict) and isinstance(v_ao.get("auto_attack_override"), dict):
            ao_d = v_ao["auto_attack_override"]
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
        if isinstance(v_ao, dict) and isinstance(v_ao.get("stat_ramp"), dict):
            srmp = v_ao["stat_ramp"]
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
        # In 1-rotation/opening combo, find which basic slot echoes (Seraphine: E in ['R', 'E', 'Q', 'W'])
        from src.calculator.champions.cast_echo import echoed_casts
        ef = echoed_casts(cast_echo, {k: (0.0,) for k in order}, order)
        for ek, flags in ef.items():
            if any(flags):
                echo_slot = ek
                echo_delay_val = float(cast_echo.delay_seconds)
                break
    # Build ordered sequence: cast_order first, then passive & top-level pet/proc/on_hit/stacking_dot entries
    # Never pull uncast Q/W/E/R active slots (e.g. Ashe Q when not in cast_order) unless off_rotation_grant is True (Kai'Sa E)!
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
    seq = list(order) + extras
    for key in seq:
        if key in seen or key not in ab or not isinstance(ab[key], dict):
            continue
        seen.add(key)
        info = ab[key]
        is_cast_slot = key in order
        emp = info.get("empowers_next_auto")
        emp_kind = 0
        emp_hits = 1
        emp_burst_as = 0.0
        emp_rides_auto = 0
        extra_swing_parts = ()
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
        post_parts: tuple[Any, ...] = ()
        php = info.get("post_hit_proc")
        if isinstance(php, dict) and php.get("parts"):
            post_parts = tuple(php["parts"])
        _IMMOB = {"stun", "root", "snare", "airborne", "knockup", "knockback", "pull", "charm", "fear", "taunt", "suppression", "sleep", "berserk", "suspension", "stasis", "immobilize"}
        slot_cc_kind = 0
        slot_cc_dur = 0.0
        direct_cc = str(info.get("cc_kind") or "").lower()
        if direct_cc in _IMMOB:
            slot_cc_kind = 1
            slot_cc_dur = float(info.get("cc_duration") or 0.0)
        else:
            for cev in (info.get("control_events") or ()):
                raw_k = getattr(cev, "kind", "")
                k = str(getattr(raw_k, "value", raw_k) or "").lower()
                if k in _IMMOB:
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
                            hit_interval=0.0,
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
            hp_k, hp_b, hp_r, hp_c, hp_sv = (0, 0.0, 0.0, 1.0, 0.0)
            if getattr(p, "hp_scaled_damage", None) is not None:
                hp_k, hp_b, hp_r, hp_c, hp_sv = _probe_hp_scaled(p.hp_scaled_damage)
            ss_k, ss_b, ss_per = (0, 0.0, 0.0)
            if getattr(p, "stack_scaled_damage", None) is not None:
                try:
                    s0 = float(p.stack_scaled_damage(0))
                    s1 = float(p.stack_scaled_damage(1))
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
        oh_raw = 0.0
        oh_dt = 0
        oh_every = 1
        oh_max = 0
        oh_crit = 0.0
        oh_cd = 0.0
        oh_min = 0.0
        oh_cur_hp = 0.0
        oh_dur = 0.0
        oh_sr_per = 0.0
        oh_sr_max = 0
        oh_slot_id = -1
        oh_slot_mult = 0
        if isinstance(oh, dict):
            oh_raw = float(oh.get("damage_per_hit", oh.get("raw", oh.get("amount", 0.0))) or 0.0)
            oh_dt = _DMG_CODE.get(str(oh.get("damage_type", "physical")), 0)
            oh_every = int(oh.get("stacks_required", oh.get("every_n", oh.get("every", 1))) or 1)
            oh_max = int(oh.get("max_procs", 0) or 0)
            oh_crit = float(oh.get("crit_effectiveness", 0.0) or 0.0)
            oh_cd = float(oh.get("proc_cooldown", 0.0) or 0.0)
            oh_min = float(oh.get("min_damage", 0.0) or 0.0)
            oh_cur_hp = float(oh.get("current_health_percent", 0.0) or 0.0) / 100.0
            raw_dur = oh.get("proc_window")
            oh_dur = float(raw_dur or 0.0)
            sr_oh = oh.get("stack_ramp")
            if isinstance(sr_oh, dict):
                oh_sr_per = float(sr_oh.get("damage_per_stack", 0.0) or 0.0)
                oh_sr_max = int(sr_oh.get("max_stacks", 0) or 0)
            ass = oh.get("ability_stack_slots")
            if isinstance(ass, dict) and ass:
                first_k, first_v = next(iter(ass.items()))
                oh_slot_id = slot_id_map.get(str(first_k), -1)
                oh_slot_mult = int(first_v or 1)
        armed = info.get("armed_procs") or info.get("stack_window")
        req_swings = 0
        armed_active = 0
        armed_requested = 0
        armed_at_start = 0
        armed_max_stacks = 1
        armed_hits_required = 0
        armed_per_cast = 0
        armed_cd = 0.0
        armed_cd_refund = 0.0
        armed_stack_sec = 0.0
        armed_flags = 0
        armed_slot_mask = 0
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
            for sl_name in (armed.get("arming_slots") or ()):
                sl_idx = slot_id_map.get(str(sl_name), -1)
                if 0 <= sl_idx < 32:
                    armed_slot_mask |= (1 << sl_idx)
            if not armed.get("requested"):
                if armed.get("hits_required", 0) > 0 and armed.get("stacks_from_swings") and not armed.get("stacks_from_ability_hits"):
                    req_swings = 1
                elif armed.get("per_cast", 0) > 0 and armed.get("arming_slots") and not info.get("damage_events"):
                    req_swings = 1
        elif isinstance(oh, dict) and isinstance(oh.get("empower_window"), dict):
            ew = oh["empower_window"]
            armed_active = 1
            armed_requested = 0
            armed_at_start = 0
            armed_per_cast = int(ew.get("charges_per_arm", 1) or 1)
            armed_max_stacks = int(ew.get("max_charges", armed_per_cast) or armed_per_cast)
            armed_stack_sec = float(ew.get("duration", 0.0) or 0.0)
            consumed_by = set(ew.get("consumed_by") or ("auto",))
            armed_flags |= 64  # empower_window (excluded from static_on_hit_per_hit: on_hit_layering.py:179)
            if "auto" in consumed_by:
                armed_flags |= 4
            if "ability_hit" in consumed_by:
                armed_flags |= 8
            for sl_name in (ew.get("armed_by") or ()):
                sl_idx = slot_id_map.get(str(sl_name), -1)
                if 0 <= sl_idx < 32:
                    armed_slot_mask |= (1 << sl_idx)
        ao = info.get("auto_attack_override") or {}
        as_dur = float(ao.get("active_duration", 0.0) or 0.0) if isinstance(ao, dict) else 0.0
        cm = info.get("crit_modifier") or {}
        sr_raw = info.get("swing_ramp") or {}
        swing_ramp_c = DecayingRampSpec()
        if isinstance(sr_raw, dict) and sr_raw.get("per_stack"):
            sw_from_sw = 1 if sr_raw.get("stacks_from_swings", True) is not False else 0
            sw_from_ab = 2 if (
                sr_raw.get("stacks_from_ability_hits")
                or sr_raw.get("stacks_from_ability_casts")
                or sr_raw.get("stacks_from_swings") is False
            ) else 0
            swing_ramp_c = DecayingRampSpec(
                active=1,
                per_stack=float(sr_raw["per_stack"]),
                first_stack=float(sr_raw["first_stack"]) if sr_raw.get("first_stack") is not None else -1.0,
                max_stacks=int(sr_raw.get("max_stacks", 1)),
                stack_duration=float(sr_raw.get("stack_duration", 2.5)),
                stacks_from_swings=(sw_from_sw | sw_from_ab),
            )
        sd_raw = info.get("stored_damage") or {}
        sd_ratio = float(sd_raw.get("ratio", 0.0) or 0.0) if isinstance(sd_raw, dict) else 0.0
        sd_delay = float(sd_raw.get("duration", 0.0) or 0.0) if isinstance(sd_raw, dict) else 0.0
        sd_dtype = _DMG_CODE.get(str(sd_raw.get("damage_type", "true")), 2) if isinstance(sd_raw, dict) else 2
        sdot = info.get("stacking_dot") or {}
        sbuff = info.get("stack_triggered_buff") or {}
        aoh = info.get("applies_item_on_hits")
        aoh_flag = 1 if aoh else 0
        aoh_eff = float(aoh.get("effectiveness", 1.0) or 1.0) if isinstance(aoh, dict) else 1.0
        aoh_hits = int(aoh.get("hits", 1) or 1) if isinstance(aoh, dict) else (1 if aoh else 0)
        sid = slot_id_map.setdefault(key, 10 + len(slots))
        recast_of = info.get("recast_of")
        parent_sid = slot_id_map.get(recast_of, -1) if recast_of else -1
        is_passive_flag = 0 if is_cast_slot else 1
        proc_cnt = int(info.get("proc_count") or 0)
        aconv = info.get("auto_attack_conversion") or {}
        aconv_active = 1 if isinstance(aconv, dict) and aconv else 0
        if is_passive_flag and oh is None and proc_cnt <= 0 and not sb and not cm and swing_ramp_c.active == 0 and not sdot and armed_active == 0 and aconv_active == 0:
            continue
        raw_parts_t = tuple(info.get("parts") or ())
        timing_is_authored = bool(raw_parts_t) and all(
            p.time_offset is not None and (p.count <= 1 or p.hit_interval is not None) for p in raw_parts_t
        )
        has_dyn = any(getattr(p, "hp_scaled_damage", None) is not None for p in raw_parts_t)
        is_single_cert = (
            info.get("event_order_certified") == "single_hit"
            and len(raw_parts_t) == 1
            and raw_parts_t[0].count == 1
            and not emp
        )
        is_untimed = 1 if (is_cast_slot and raw_parts_t and not timing_is_authored and not has_dyn and not is_single_cert and not post_parts) else 0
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
                applies_item_on_hits=aoh_flag,
                on_hit_effectiveness=aoh_eff,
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
                stored_damage_ratio=sd_ratio,
                stored_damage_delay=sd_delay,
                stored_damage_type=sd_dtype,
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
                ability_on_hit_hits=aoh_hits,
                echo_delay=(echo_delay_val if key == echo_slot else 0.0),
                is_untimed_slot=is_untimed,
                auto_conv_active=aconv_active,
                auto_conv_bonus_raw=float(aconv.get("bonus_raw", 0.0) or 0.0) if aconv_active else 0.0,
                auto_conv_dmg_type=_DMG_CODE.get(str(aconv.get("damage_type", "magic")), 1) if aconv_active else 0,
                auto_conv_count=int(aconv.get("count", 0) or 0) if aconv_active else 0,
                cast_requires_stacks=int((info.get("cast_requires_stacks") or {}).get("stacks_required", 0) or 0) if isinstance(info.get("cast_requires_stacks"), dict) else 0,
                on_hit_missing_hp_amp=float(oh.get("missing_health_amp", 0.0) or 0.0) if isinstance(oh, dict) else 0.0,
                stack_cd_table=scd_arr,
                has_spellblade_true=(1 if info.get("spellblade_true_ratio") else 0),
                empowers_burst_as=emp_burst_as,
                empowers_rides_auto=emp_rides_auto,
            )
        )
    return slots, parts, kit_meta


def run_one_fight_rust(
    cdata: dict[str, Any],
    lvl: int,
    bitems: list[dict[str, Any]],
    *,
    one_rotation: bool,
    auto_attack_uptime: float,
    duration: float = ONE_ROTATION_DURATION,
    keystone: str = "",
) -> tuple[FightResultC, int]:
    cname = cdata["name"]
    windup_py = champion_windup(cdata)
    base_as = float(cdata["stats"]["attackSpeed"]["flat"])
    params = FightParams(
        target_health=2000.0,
        target_bonus_health=0.0,
        target_armor=50.0,
        target_magic_resistance=40.0,
        fight_duration_seconds=duration,
        auto_attack_uptime=auto_attack_uptime,
        one_rotation=one_rotation,
    )
    target_stats = params.target_stats()
    st = calculate_total_stats(cdata, lvl, bitems)
    st["crit_damage_bonus"] = 0.30 if any(it["name"] == "Infinity Edge" for it in bitems) else 0.0
    champ_opts = None if one_rotation else {
        "fight_duration_seconds": duration,
        "auto_attack_uptime": auto_attack_uptime,
        "auto_attacks_only": False,
    }
    ab = parse_champion_abilities(
        cdata, lvl, st["ability_power"], champion_stats=st, target_stats=target_stats, champion_options=champ_opts
    )
    order, _ = resolve_cast_order(
        cname, ab, champion_data=cdata, certified_order=get_champion_cast_order(cname), champion_options=champ_opts
    )
    c_stats = pack_stats(st, lvl)
    c_slots, c_parts, kit_meta = pack_kit(ab, order, cname)
    c_items = pack_items(bitems, st, lvl)
    c_runes = pack_runes(keystone, st, lvl)
    slots_arr = (AbilitySlotC * len(c_slots))(*c_slots) if c_slots else None
    parts_arr = (DamagePartC * len(c_parts))(*c_parts) if c_parts else None
    td = ResolvedDefenses(
        basic_damage_multiplier=1.0,
        critical_strike_damage_multiplier=1.0,
        incoming_damage_multiplier=1.0,
        healing_received_multiplier=1.0,
    )
    cfg = FightConfigC(
        level=lvl,
        duration=duration,
        one_rotation=(1 if one_rotation else 0),
        auto_attack_uptime=auto_attack_uptime,
        deterministic=1,
        include_actives=1,
        enforce_resource_limits=1,
        target_health=2000.0,
        target_max_health=2000.0,
        target_armor=50.0,
        target_mr=40.0,
        target_defenses=td,
        windup=WindupSpec(windup_py.percent, windup_py.modifier, base_as),
        base_attack_speed=base_as,
        champ_basic_true_ratio=kit_meta["basic_true_ratio"],
        champ_spellblade_true_ratio=kit_meta["spellblade_true_ratio"],
        champ_double_shot_ratio=kit_meta["double_shot_ratio"],
        champ_auto_override_ratio=kit_meta["ao_ratio"],
        champ_auto_override_dmg_type=kit_meta["ao_dmg_type"],
        champ_auto_override_ad_ratio=kit_meta["ao_ad_ratio"],
        champ_auto_override_replace_raw=kit_meta["ao_replace_raw"],
        champ_auto_override_crit_as_bonus=kit_meta["ao_crit_as_bonus"],
        champ_auto_override_win_start=kit_meta["ao_win_start"],
        champ_auto_override_win_end=kit_meta["ao_win_end"],
        lethal_bolt_unmitigated=1,
        champ_double_shot_per_cast=kit_meta["double_shot_per_cast"],
        champ_auto_on_hit_eff=kit_meta["ao_oh_eff"],
        stat_ramp_per_stack_ad=kit_meta["sr_ad"],
        stat_ramp_max_stacks=kit_meta["sr_max"],
        stat_ramp_duration=kit_meta["sr_dur"],
        stat_ramp_flags=kit_meta["sr_flags"],
        stat_ramp_filled_mult=kit_meta["sr_mult"],
        champ_spellblade_bonus_true_ratio=kit_meta["spellblade_bonus_true_ratio"],
        champ_crit_magic_ratio=kit_meta["crit_magic_ratio"],
    )
    out = FightResultC()
    t0 = time.perf_counter_ns()
    LIB.lcc_run_fight(
        ctypes.byref(c_stats),
        slots_arr,
        len(c_slots),
        parts_arr,
        len(c_parts),
        ctypes.byref(c_items),
        ctypes.byref(c_runes),
        ctypes.byref(cfg),
        None,
        0,
        ctypes.byref(out),
    )
    return out, time.perf_counter_ns() - t0


def main() -> None:
    golden = json.load(open(REPO_ROOT / "scripts" / "golden_baseline.json"))
    champs_raw = json.load(open(REPO_ROOT / "data" / "champions.json"))
    champs = {c["name"]: c for c in (champs_raw.values() if isinstance(champs_raw, dict) else champs_raw)}
    items_raw = json.load(open(REPO_ROOT / "data" / "items.json"))
    items_by_name = {it["name"]: it for it in (items_raw.values() if isinstance(items_raw, dict) else items_raw)}

    builds = {
        "no_items": [],
        "physical_build": [items_by_name[n] for n in ("Kraken Slayer", "Infinity Edge", "Lord Dominik's Regards")],
        "magic_build": [items_by_name[n] for n in ("Luden's Echo", "Shadowflame", "Rabadon's Deathcap")],
        "spellblade_build": [items_by_name[n] for n in ("Trinity Force", "Infinity Edge", "Berserker's Greaves")],
    }

    # 1. registered_champion_fights (2,768)
    reg = golden["registered_champion_fights"]
    rs_ns = 0
    by_arm_ok: Counter[str] = Counter()
    by_arm_tot: Counter[str] = Counter()
    mismatches_1rot: list[tuple] = []
    mismatches_sust: list[tuple] = []
    for cname, levels in reg.items():
        cdata = champs[cname]
        for lvl_str, bmap in levels.items():
            lvl = int(lvl_str)
            for bname, bitems in builds.items():
                exp1 = float(bmap[bname]["total_damage"])
                out1, dt1 = run_one_fight_rust(cdata, lvl, bitems, one_rotation=True, auto_attack_uptime=0.0)
                rs_ns += dt1
                by_arm_tot[f"1rot:{bname}"] += 1
                if math.isclose(round(out1.total_damage, 2), exp1, rel_tol=1e-3, abs_tol=0.5):
                    by_arm_ok[f"1rot:{bname}"] += 1
                else:
                    mismatches_1rot.append((cname, lvl, bname, round(out1.total_damage, 2), exp1))

                exp2 = float(bmap["sustained"][bname]["total_damage"])
                out2, dt2 = run_one_fight_rust(cdata, lvl, bitems, one_rotation=False, auto_attack_uptime=1.0)
                rs_ns += dt2
                by_arm_tot[f"sust:{bname}"] += 1
                if math.isclose(round(out2.total_damage, 2), exp2, rel_tol=1e-3, abs_tol=0.5):
                    by_arm_ok[f"sust:{bname}"] += 1
                else:
                    mismatches_sust.append((cname, lvl, bname, round(out2.total_damage, 2), exp2))

    reg_ok = sum(by_arm_ok.values())
    reg_tot = sum(by_arm_tot.values())
    print(f"=== registered_champion_fights: {reg_ok}/{reg_tot} ({100*reg_ok/reg_tot:.2f}%) in {rs_ns/1e6:.2f} ms ({rs_ns/reg_tot/1e3:.2f} us/fight) ===")
    for k in sorted(by_arm_tot):
        print(f"  {k:22s}: {by_arm_ok[k]:3d}/{by_arm_tot[k]:3d} ({100*by_arm_ok[k]/by_arm_tot[k]:5.1f}%)")
    bad_1rot_champs = sorted({m[0] for m in mismatches_1rot if m[2] == "no_items"})
    bad_sust_champs = sorted({m[0] for m in mismatches_sust if m[2] == "no_items"})
    print(f"  1rot no_items mismatching champs ({len(bad_1rot_champs)}): {bad_1rot_champs}")
    print(f"  sust no_items mismatching champs ({len(bad_sust_champs)}): {bad_sust_champs}")

    # 2. keystone_fights (24)
    ks_ok = 0
    ks_tot = 0
    ks_miss = []
    ks_ns = 0
    phys = builds["physical_build"]
    for cname, levels in golden["keystone_fights"].items():
        cdata = champs[cname]
        for lvl_str, arms in levels.items():
            lvl = int(lvl_str)
            for arm_key, entry in arms.items():
                dur = 12.0 if arm_key.endswith("_12s") else 5.0
                if arm_key.startswith("hail_of_blades"):
                    ks = "Hail of Blades"
                elif arm_key.startswith("lethal_tempo"):
                    ks = "Lethal Tempo"
                else:
                    ks = ""
                out, dt = run_one_fight_rust(cdata, lvl, phys, one_rotation=False, auto_attack_uptime=1.0, duration=dur, keystone=ks)
                ks_ns += dt
                ks_tot += 1
                exp = float(entry["total_damage"])
                if math.isclose(round(out.total_damage, 2), exp, rel_tol=1e-3, abs_tol=0.5):
                    ks_ok += 1
                else:
                    ks_miss.append((cname, lvl, arm_key, round(out.total_damage, 2), exp))
    print(f"\n=== keystone_fights: {ks_ok}/{ks_tot} ({100*ks_ok/ks_tot:.1f}%) in {ks_ns/1e6:.2f} ms ===")
    for m in ks_miss[:12]:
        print("  MISS:", m)

    # 3. item_sweep (1,296)
    sw_ok = 0
    sw_tot = 0
    sw_ns = 0
    sw_arm_ok: Counter[str] = Counter()
    sw_arm_tot: Counter[str] = Counter()
    sw_miss: dict[str, list[tuple]] = {}
    sweep_arms = [
        ("ahri", champs["Ahri"], True, 5.0),
        ("vayne", champs["Vayne"], True, 5.0),
        ("ziggs_12s", champs["Ziggs"], False, 12.0),
        ("ziggs_30s", champs["Ziggs"], False, 30.0),
    ]
    for item_name, arms in golden["item_sweep"].items():
        it = items_by_name.get(item_name)
        if it is None:
            continue
        for arm_name, cdata, one_rot, dur in sweep_arms:
            exp = float(arms[arm_name]["total_damage"])
            out, dt = run_one_fight_rust(cdata, 11, [it], one_rotation=one_rot, auto_attack_uptime=1.0, duration=dur)
            sw_ns += dt
            sw_tot += 1
            sw_arm_tot[arm_name] += 1
            if math.isclose(round(out.total_damage, 2), exp, rel_tol=1e-3, abs_tol=0.5):
                sw_ok += 1
                sw_arm_ok[arm_name] += 1
            else:
                sw_miss.setdefault(item_name, []).append((arm_name, round(out.total_damage, 2), exp))
    print(f"\n=== item_sweep: {sw_ok}/{sw_tot} ({100*sw_ok/sw_tot:.2f}%) in {sw_ns/1e6:.2f} ms ({sw_ns/sw_tot/1e3:.2f} us/fight) ===")
    for k in ("ahri", "vayne", "ziggs_12s", "ziggs_30s"):
        print(f"  {k:12s}: {sw_arm_ok[k]:3d}/{sw_arm_tot[k]:3d} ({100*sw_arm_ok[k]/sw_arm_tot[k]:5.1f}%)")
    print(f"  Distinct items with >=1 mismatch: {len(sw_miss)} / {len(golden['item_sweep'])}")
    for iname in sorted(sw_miss)[:30]:
        print(f"    {iname}: {sw_miss[iname]}")


if __name__ == "__main__":
    main()
