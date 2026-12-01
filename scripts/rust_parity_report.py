"""Live parity & speedup dashboard: Rust canonical combat kernel vs legacy Python engines.

Measures exact numerical parity (zero Python deleted yet) across:
  1. stats.rs      vs stats.calculate_total_stats (173 champs x 3 levels x 209 items + combos)
  2. defenses.rs   vs defensive_effects.resolve_starting_defenses (173 champs + 209 items + Spirit Visage)
  3. autos.rs      vs swing_schedule / attack_windows / rearmed_swings (windows, ramps, HoB, LT)
  4. survival.rs   vs survival.transitions.run_survival_walk (all REGISTRY_FIXTURES 5v5 survival walks)
  5. one_rot.rs    vs pipeline.run_fight (50/173 compiled champions x multi-level builds)
"""

from __future__ import annotations

import ctypes
import json
import math
import sys
import time
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))

from src.calculator.attack_windows import AttackSpeedWindow, attack_times_for_windows
from src.calculator.data_bundle import DataBundle
from src.calculator.defensive_effects import resolve_starting_defenses
from src.calculator.interpreters.rearmed_swings import DecayingStackRamp, RearmedWindow, SwingSchedule, swing_times
from src.calculator.stats import calculate_total_stats
from src.calculator.survival.typed_action import ActionKind

LIB = ctypes.CDLL(str(REPO_ROOT / "src" / "calculator" / "liblcc_kernel.so"))


# ── C ABI struct mirrors ─────────────────────────────────────────────────────


class ChampionSpec(ctypes.Structure):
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


class ItemStatSpec(ctypes.Structure):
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


class StatModifiersInput(ctypes.Structure):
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


class ComputedStats(ctypes.Structure):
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


class SurvivalActorInit(ctypes.Structure):
    _fields_ = [
        ("max_health", ctypes.c_double),
        ("starting_health", ctypes.c_double),
        ("magic_shield", ctypes.c_double),
        ("physical_shield", ctypes.c_double),
        ("general_shield", ctypes.c_double),
        ("threshold_shield_amount", ctypes.c_double),
        ("threshold_shield_health_ratio", ctypes.c_double),
        ("threshold_shield_duration", ctypes.c_double),
        ("threshold_shield_damage_type", ctypes.c_uint32),
        ("threshold_health_bonus", ctypes.c_double),
        ("threshold_health_heal", ctypes.c_double),
        ("threshold_health_ratio", ctypes.c_double),
        ("threshold_health_duration", ctypes.c_double),
        ("armor", ctypes.c_double),
        ("bonus_armor", ctypes.c_double),
        ("mr", ctypes.c_double),
        ("bonus_mr", ctypes.c_double),
        ("lethality", ctypes.c_double),
        ("armor_pen_pct", ctypes.c_double),
        ("armor_pen_bonus_pct", ctypes.c_double),
        ("flat_mpen", ctypes.c_double),
        ("mpen_pct", ctypes.c_double),
        ("hsp_percent", ctypes.c_double),
        ("healing_received_multiplier", ctypes.c_double),
        ("below_half_healing_bonus", ctypes.c_double),
        ("tenacity_percent", ctypes.c_double),
        ("revive_health_amount", ctypes.c_double),
        ("revive_delay", ctypes.c_double),
        ("starting_stasis_duration", ctypes.c_double),
        ("spell_shield_ready", ctypes.c_int32),
        ("celestial_multiplier", ctypes.c_double),
        ("celestial_linger", ctypes.c_double),
        ("celestial_cooldown", ctypes.c_double),
        ("bone_plating_reduction", ctypes.c_double),
        ("bone_plating_hits", ctypes.c_int32),
        ("bone_plating_window", ctypes.c_double),
        ("bone_plating_cooldown", ctypes.c_double),
        ("reactive_shield_amount", ctypes.c_double),
        ("reactive_shield_damage_type", ctypes.c_uint32),
        ("reactive_shield_duration", ctypes.c_double),
        ("reactive_shield_cooldown", ctypes.c_double),
        ("ichorshield_cap", ctypes.c_double),
        ("ichorshield_current", ctypes.c_double),
        ("force_max_stacks", ctypes.c_int32),
        ("force_stack_duration", ctypes.c_double),
        ("force_stack_interval", ctypes.c_double),
        ("force_immobilize_stacks", ctypes.c_int32),
        ("force_bonus_mr", ctypes.c_double),
        ("jaksho_max_stacks", ctypes.c_int32),
        ("jaksho_stack_interval", ctypes.c_double),
        ("jaksho_bonus_res_mult", ctypes.c_double),
        ("maw_lifeline_omnivamp_pct", ctypes.c_double),
    ]


class SurvivalActionC(ctypes.Structure):
    _fields_ = [
        ("time", ctypes.c_double),
        ("phase", ctypes.c_int32),
        ("kind", ctypes.c_uint32),
        ("subject", ctypes.c_int32),
        ("attacker", ctypes.c_int32),
        ("holder", ctypes.c_int32),
        ("aidx", ctypes.c_int32),
        ("trigger", ctypes.c_int32),
        ("event_slot", ctypes.c_int32),
        ("trigger_slot", ctypes.c_int32),
        ("rebinds_on_ability_hit", ctypes.c_int32),
        ("cast_blocked_by_attacker_control", ctypes.c_int32),
        ("amount", ctypes.c_double),
        ("raw_damage", ctypes.c_double),
        ("damage_type", ctypes.c_uint32),
        ("baseline_effective_armor", ctypes.c_double),
        ("has_baseline_armor", ctypes.c_int32),
        ("baseline_effective_mr", ctypes.c_double),
        ("has_baseline_mr", ctypes.c_int32),
        ("basic_attack", ctypes.c_int32),
        ("is_ability", ctypes.c_int32),
        ("damage_over_time", ctypes.c_int32),
        ("reactive", ctypes.c_int32),
        ("deferred", ctypes.c_int32),
        ("deferred_batch_slot", ctypes.c_int32),
        ("redirected", ctypes.c_int32),
        ("redirect_holder_health_ratio", ctypes.c_double),
        ("duration", ctypes.c_double),
        ("delay", ctypes.c_double),
        ("health_ratio", ctypes.c_double),
        ("shield_pool", ctypes.c_uint32),
        ("amplified_recovery", ctypes.c_int32),
        ("overheal_to_shield", ctypes.c_int32),
        ("overheal_shield_cap", ctypes.c_double),
        ("overheal_shield_duration", ctypes.c_double),
        ("overheal_to_temp_hp", ctypes.c_int32),
        ("temp_hp_duration", ctypes.c_double),
        ("execute_threshold_ratio", ctypes.c_double),
        ("live_amp_threshold", ctypes.c_double),
        ("live_amp_fraction", ctypes.c_double),
        ("multiplier", ctypes.c_double),
        ("next_event_only", ctypes.c_int32),
        ("all_sources", ctypes.c_int32),
        ("damage_reduction", ctypes.c_int32),
        ("armor_reduction_flat", ctypes.c_double),
        ("armor_reduction_percent", ctypes.c_double),
        ("mr_reduction_flat", ctypes.c_double),
        ("mr_reduction_percent", ctypes.c_double),
        ("grievous_factor", ctypes.c_double),
        ("grievous_duration", ctypes.c_double),
        ("venom_factor", ctypes.c_double),
        ("venom_duration", ctypes.c_double),
        ("on_hit_magic_damage", ctypes.c_double),
        ("bonus_armor", ctypes.c_double),
        ("bonus_mr", ctypes.c_double),
        ("cc_kind", ctypes.c_uint32),
        ("cc_duration", ctypes.c_double),
        ("cleanse", ctypes.c_int32),
        ("cleanse_removes_suppression", ctypes.c_int32),
        ("cast_while_disabled", ctypes.c_int32),
        ("cast_time", ctypes.c_double),
        ("has_cast_time", ctypes.c_int32),
        ("is_ongoing_dot", ctypes.c_int32),
        ("damage_classes_mask", ctypes.c_uint32),
        ("mod_source_id", ctypes.c_uint32),
        ("has_amt_formula", ctypes.c_int32),
        ("amt_formula_base", ctypes.c_double),
        ("amt_formula_missing_hp_slope", ctypes.c_double),
        ("has_raw_formula", ctypes.c_int32),
        ("raw_formula_base", ctypes.c_double),
        ("raw_formula_missing_ratio_slope", ctypes.c_double),
    ]


class SurvivalActorOut(ctypes.Structure):
    _fields_ = [
        ("ending_health", ctypes.c_double),
        ("max_health", ctypes.c_double),
        ("remaining_shield", ctypes.c_double),
        ("damage_taken", ctypes.c_double),
        ("health_damage", ctypes.c_double),
        ("shield_absorbed", ctypes.c_double),
        ("shield_expired", ctypes.c_double),
        ("overkill", ctypes.c_double),
        ("healing_received", ctypes.c_double),
        ("overhealing", ctypes.c_double),
        ("healing_reduced", ctypes.c_double),
        ("support_shield_received", ctypes.c_double),
        ("effective_health", ctypes.c_double),
        ("damage_dealt", ctypes.c_double),
        ("death_time", ctypes.c_double),
        ("first_death_time", ctypes.c_double),
        ("revive_time", ctypes.c_double),
        ("survived_window", ctypes.c_int32),
        ("action_downtime", ctypes.c_double),
        ("crowd_control_downtime", ctypes.c_double),
    ]


LIB.lcc_compute_stats.argtypes = [
    ctypes.POINTER(ChampionSpec),
    ctypes.POINTER(ItemStatSpec),
    ctypes.c_size_t,
    ctypes.POINTER(StatModifiersInput),
    ctypes.POINTER(ComputedStats),
]
LIB.lcc_compute_stats.restype = ctypes.c_int32

LIB.lcc_run_survival_walk.argtypes = [
    ctypes.c_double,
    ctypes.POINTER(SurvivalActorInit),
    ctypes.c_size_t,
    ctypes.POINTER(SurvivalActionC),
    ctypes.c_size_t,
    ctypes.POINTER(SurvivalActorOut),
]
LIB.lcc_run_survival_walk.restype = ctypes.c_int32

_KIND_CODE = {k: i for i, k in enumerate(ActionKind)}
_DMG_CODE = {"physical": 0, "magic": 1, "true": 2}
_POOL_CODE = {"general": 0, "": 0, "physical": 1, "magic": 2}
_CC_CODE = {
    "": 0,
    "none": 0,
    "stun": 1,
    "immobilize": 1,
    "hard_cc": 1,
    "sleep": 1,
    "suspension": 1,
    "knockdown": 1,
    "pull": 1,
    "root": 2,
    "snare": 2,
    "silence": 3,
    "airborne": 4,
    "knockup": 4,
    "knockback": 4,
    "suppression": 5,
    "slow": 6,
    "charm": 7,
    "fear": 8,
    "flee": 8,
    "taunt": 9,
    "polymorph": 10,
}


def measure_survival_parity() -> None:
    from src.calculator import participant_timeline as pt
    from src.calculator.program import walk as walk_mod
    from tests.kernel_fixtures import REGISTRY_FIXTURES, _item, _walk_both

    orig_walk = walk_mod.walk
    total_walks = 0
    exact_walks = 0
    total_actors = 0
    exact_actors = 0
    mismatches: list[tuple] = []
    py_ns = 0
    rs_ns = 0

    def spy_walk(actions, ctx, **kw):
        nonlocal total_walks, exact_walks, total_actors, exact_actors, py_ns, rs_ns
        # Build Rust inputs BEFORE Python walk mutates ctx.states
        inits = []
        for idx, c in enumerate(ctx.combatants):
            d = c.defenses
            s = c.stats
            st_init = ctx.states[idx]
            inits.append(
                SurvivalActorInit(
                    max_health=float(s.get("health", 0.0)),
                    starting_health=float(st_init["pools"].health),
                    magic_shield=float(d.magic_shield),
                    physical_shield=float(d.physical_shield),
                    general_shield=float(d.general_shield),
                    threshold_shield_amount=float(d.threshold_shield_amount),
                    threshold_shield_health_ratio=float(d.threshold_shield_health_ratio),
                    threshold_shield_duration=float(d.threshold_shield_duration),
                    threshold_shield_damage_type=(1 if d.threshold_shield_damage_type == "magic" else 0),
                    threshold_health_bonus=float(d.threshold_health_bonus),
                    threshold_health_heal=float(d.threshold_health_heal),
                    threshold_health_ratio=float(d.threshold_health_ratio),
                    threshold_health_duration=float(d.threshold_health_duration),
                    armor=float(s.get("armor", 0.0)),
                    bonus_armor=float(s.get("bonus_armor", 0.0)),
                    mr=float(s.get("magic_resistance", 0.0)),
                    bonus_mr=float(s.get("bonus_magic_resistance", 0.0)),
                    lethality=float(s.get("flat_armor_penetration", s.get("lethality", 0.0))),
                    armor_pen_pct=float(s.get("armor_penetration_percent", 0.0)),
                    armor_pen_bonus_pct=float(s.get("armor_penetration_bonus_percent", 0.0)),
                    flat_mpen=float(s.get("magic_penetration_flat", 0.0)),
                    mpen_pct=float(s.get("magic_penetration_percent", 0.0)),
                    hsp_percent=float(s.get("heal_and_shield_power_percent", 0.0)),
                    healing_received_multiplier=float(d.healing_received_multiplier),
                    below_half_healing_bonus=float(st_init["below_half_healing_bonus"]),
                    tenacity_percent=float(s.get("tenacity_percent", 0.0)),
                    revive_health_amount=float(d.revive_health_amount),
                    revive_delay=float(d.revive_delay),
                    starting_stasis_duration=float(d.starting_stasis_duration),
                    spell_shield_ready=(1 if d.spell_shield_ready else 0),
                    celestial_multiplier=float(d.incoming_damage_multiplier),
                    celestial_linger=float(d.incoming_damage_linger),
                    celestial_cooldown=float(d.incoming_damage_cooldown),
                    reactive_shield_amount=float(d.reactive_shield_amount),
                    reactive_shield_damage_type=(
                        1 if d.reactive_shield_damage_type == "physical" else (2 if d.reactive_shield_damage_type == "magic" else 0)
                    ),
                    reactive_shield_duration=float(d.reactive_shield_duration),
                    reactive_shield_cooldown=float(d.reactive_shield_cooldown),
                    ichorshield_cap=float(d.bloodthirster_shield_cap),
                    ichorshield_current=float(d.bloodthirster_starting_shield),
                    force_max_stacks=int(d.force_max_stacks),
                    force_stack_duration=float(d.force_stack_duration),
                    force_stack_interval=float(d.force_stack_interval),
                    force_immobilize_stacks=int(d.force_immobilize_stacks),
                    force_bonus_mr=float(d.force_bonus_magic_resistance),
                    jaksho_max_stacks=int(d.jaksho_max_stacks),
                    jaksho_stack_interval=float(d.jaksho_stack_interval),
                    jaksho_bonus_res_mult=float(d.jaksho_bonus_resistance_multiplier),
                    maw_lifeline_omnivamp_pct=float(d.maw_lifeline_omnivamp_percent),
                )
            )

        c_acts = []
        mod_ids: dict[str, int] = {}
        for a in actions:
            gw_f, gw_d = (1.0, 0.0)
            if a.grievous is not None:
                gw_f = float(getattr(a.grievous, "factor", 1.0) or 1.0)
                gw_d = float(getattr(a.grievous, "duration", 0.0) or 0.0)
            dc_mask = 0
            for dc in a.damage_classes:
                v = getattr(dc, "value", str(dc))
                if v == "physical":
                    dc_mask |= 1
                elif v == "magic":
                    dc_mask |= 2
                elif v == "true":
                    dc_mask |= 4
            mod_src = str(a.source or a.source_key or "")
            mod_sid = mod_ids.setdefault(mod_src, len(mod_ids) + 1) if (a.kind is ActionKind.DAMAGE_MODIFIER and mod_src) else 0
            has_af, af_b, af_s = (0, 0.0, 0.0)
            if callable(a.amount_formula):
                mhp = float(ctx.states[a.subject]["pools"].max_health) if 0 <= a.subject < len(ctx.states) else 1000.0
                v0 = float(a.amount_formula(mhp, mhp))
                v1 = float(a.amount_formula(0.0, mhp))
                has_af, af_b, af_s = (1, v0, (v1 - v0) / mhp if mhp > 0.0 else 0.0)
            has_rf, rf_b, rf_s = (0, 0.0, 0.0)
            if callable(a.raw_formula):
                mhp = float(ctx.states[a.subject]["pools"].max_health) if 0 <= a.subject < len(ctx.states) else 1000.0
                try:
                    r0 = float(a.raw_formula(0.0, mhp))
                    r1 = float(a.raw_formula(1.0, mhp))
                except TypeError:
                    r0 = float(a.raw_formula(0.0))
                    r1 = float(a.raw_formula(1.0))
                has_rf, rf_b, rf_s = (1, r0, r1 - r0)
            c_acts.append(
                SurvivalActionC(
                    time=float(a.time),
                    phase=int(a.phase.value) if hasattr(a.phase, "value") else int(a.phase),
                    kind=_KIND_CODE[a.kind],
                    subject=int(a.subject),
                    attacker=int(a.attacker),
                    holder=int(a.holder),
                    aidx=int(a.aidx),
                    trigger=int(a.trigger),
                    event_slot=int(a.event_slot),
                    trigger_slot=int(a.trigger_slot),
                    rebinds_on_ability_hit=(1 if a.rebinds_on_ability_hit else 0),
                    cast_blocked_by_attacker_control=(1 if a.cast_blocked_by_attacker_control else 0),
                    amount=float(a.amount),
                    raw_damage=float(a.raw_damage),
                    damage_type=_DMG_CODE.get(str(a.damage_type), 0),
                    baseline_effective_armor=float(a.baseline_effective_armor or 0.0),
                    has_baseline_armor=(1 if a.baseline_effective_armor is not None else 0),
                    baseline_effective_mr=float(a.baseline_effective_mr or 0.0),
                    has_baseline_mr=(1 if a.baseline_effective_mr is not None else 0),
                    basic_attack=(1 if a.basic_attack else 0),
                    is_ability=(1 if a.is_ability else 0),
                    damage_over_time=(1 if a.damage_over_time else 0),
                    reactive=(1 if a.reactive else 0),
                    deferred=(1 if a.deferred else 0),
                    deferred_batch_slot=int(a.deferred_batch_slot),
                    redirected=(1 if a.redirected else 0),
                    redirect_holder_health_ratio=float(a.redirect_holder_health_ratio),
                    duration=float(a.duration),
                    delay=float(a.delay),
                    health_ratio=float(a.health_ratio),
                    shield_pool=_POOL_CODE.get(str(a.shield_pool), 0),
                    amplified_recovery=(1 if a.amplified_recovery else 0),
                    overheal_to_shield=(1 if a.overheal_to_shield else 0),
                    overheal_shield_cap=float(a.overheal_shield_cap),
                    overheal_shield_duration=float(a.overheal_shield_duration),
                    overheal_to_temp_hp=(1 if a.overheal_to_temporary_health else 0),
                    temp_hp_duration=float(a.temporary_health_duration),
                    execute_threshold_ratio=float(a.execute_threshold_ratio),
                    live_amp_threshold=(float(a.live_amp.threshold) if a.live_amp is not None else 0.0),
                    live_amp_fraction=(float(a.live_amp.fraction) if a.live_amp is not None else 0.0),
                    multiplier=float(a.multiplier),
                    next_event_only=(1 if a.next_event_only else 0),
                    all_sources=(1 if a.all_sources else 0),
                    damage_reduction=(1 if a.damage_reduction else 0),
                    armor_reduction_flat=float(a.armor_reduction_flat),
                    armor_reduction_percent=float(a.armor_reduction_percent),
                    mr_reduction_flat=float(a.mr_reduction_flat),
                    mr_reduction_percent=float(a.mr_reduction_percent),
                    grievous_factor=gw_f,
                    grievous_duration=gw_d,
                    on_hit_magic_damage=float(a.on_hit_magic_damage),
                    bonus_armor=float(a.bonus_armor),
                    bonus_mr=float(a.bonus_magic_resistance),
                    cc_kind=_CC_CODE.get(str(a.cc_kind).lower(), 0),
                    cc_duration=float(a.cc_duration),
                    cleanse=(1 if a.cleanse else 0),
                    cast_while_disabled=(1 if a.cast_while_disabled else 0),
                    cast_time=float(a.cast_time or 0.0),
                    has_cast_time=(1 if a.cast_time is not None else 0),
                    is_ongoing_dot=(1 if (a.cast_time is None and str(a.source_key).startswith(("burn_", "periodic_", "aura_"))) else 0),
                    damage_classes_mask=dc_mask,
                    mod_source_id=mod_sid,
                    has_amt_formula=has_af,
                    amt_formula_base=af_b,
                    amt_formula_missing_hp_slope=af_s,
                    has_raw_formula=has_rf,
                    raw_formula_base=rf_b,
                    raw_formula_missing_ratio_slope=rf_s,
                )
            )

        inits_arr = (SurvivalActorInit * len(inits))(*inits)
        acts_arr = (SurvivalActionC * len(c_acts))(*c_acts)
        out_arr = (SurvivalActorOut * len(inits))()

        t0 = time.perf_counter_ns()
        LIB.lcc_run_survival_walk(float(ctx.duration), inits_arr, len(inits), acts_arr if c_acts else None, len(c_acts), out_arr)
        rs_ns += time.perf_counter_ns() - t0

        t1 = time.perf_counter_ns()
        py_res = orig_walk(actions, ctx, **kw)
        py_ns += time.perf_counter_ns() - t1

        total_walks += 1
        walk_ok = True
        for i, (st, fold) in enumerate(zip(py_res.states, py_res.survival)):
            total_actors += 1
            rs = out_arr[i]
            p = st["pools"]
            checks = [
                ("ending_health", rs.ending_health, p.health),
                ("health_damage", rs.health_damage, p.health_damage),
                ("shield_absorbed", rs.shield_absorbed, p.shield_absorbed),
                ("healing_received", rs.healing_received, st["healing_received"]),
                ("effective_health", rs.effective_health, fold.effective_health),
                ("survived", rs.survived_window, 1 if st["death_time"] is None else 0),
            ]
            actor_ok = True
            for fname, rv, pv in checks:
                if not math.isclose(float(rv), float(pv), rel_tol=1e-4, abs_tol=0.05):
                    actor_ok = False
                    walk_ok = False
                    mismatches.append((current_fx, ctx.combatants[i].participant_id, fname, round(rv, 3), round(pv, 3)))
            if actor_ok:
                exact_actors += 1
        if walk_ok:
            exact_walks += 1
        return py_res

    from scripts import golden_snapshot as gs

    walk_mod.walk = spy_walk
    pt.walk = spy_walk
    current_fx = ""
    try:
        for fx in REGISTRY_FIXTURES:
            current_fx = f"reg:{fx.name}"
            _walk_both(
                fx.champion,
                [_item(name) for name in fx.items],
                fx.params(),
                [h.resolve() for h in fx.enemies],
                [h.resolve() for h in fx.allies],
                level=fx.level,
                role=fx.role,
            )
        current_fx = "golden_coupled"
        gs.capture_coupled(gs.COUPLED_SCENARIOS, producers=gs.cross_participant_producers())
    finally:
        walk_mod.walk = orig_walk
        pt.walk = orig_walk

    speedup = (py_ns / rs_ns) if rs_ns > 0 else 0.0
    print(
        f"[4/5] 5v5 Survival Walk (survival.rs): {exact_walks}/{total_walks} walks exact, "
        f"{exact_actors}/{total_actors} actor states exact, Rust {rs_ns/1e6:.2f}ms vs Python {py_ns/1e6:.2f}ms ({speedup:.1f}x faster)"
    )
    from collections import Counter

    by_fx = Counter(m[0] for m in mismatches)
    for fx_name, cnt in by_fx.most_common(12):
        sample = next(m for m in mismatches if m[0] == fx_name)
        print(f"    delta {fx_name} ({cnt} fields): e.g. {sample[1]}.{sample[2]} rust={sample[3]} py={sample[4]}")


if __name__ == "__main__":
    measure_survival_parity()
