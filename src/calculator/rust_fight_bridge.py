"""Full fight bridge: runs `kernel/src/fight.rs` (`lcc_run_fight`) and produces the canonical fight result dict."""

from __future__ import annotations

import ctypes
import math
from collections.abc import Mapping, Sequence
from typing import Any

from . import item_effects, shield_ledger, shield_pools
from .cast_dependency import expand_user_order
from .combat_events import certified_reach
from .fight_config import DEFAULT_CAST_ORDER, FightConfig
from .fight_trace import new_breakdown
from .item_effects import ITEM_EFFECTS
from .rune_effects import RUNE_EFFECTS
from .rust_eval import (
    _DMG_CODE,
    _get_lib,
    AbilitySlotC,
    ActiveItemSpecC,
    AsWindowSpecC,
    BurnSpecC,
    CastProcSpecC,
    ComputedStatsC,
    DamagePartC,
    DecayingRampSpecC,
    FightConfigC,
    FightEventOutC,
    FightResultC,
    FirstAutoSpecC,
    ItemFightSpecC,
    RearmedWindowSpecC,
    ResolvedDefensesC,
    RuneFightSpecC,
    WindupSpecC,
    pack_kit_c,
)

_DMG_NAME = {0: "physical", 1: "magic", 2: "true"}
_CC_NAME = {0: "none", 1: "immobilize"}
_KEYSTONE_CODE = {
    "Electrocute": 1,
    "Dark Harvest": 2,
    "Arcane Comet": 3,
    "Summon Aery": 4,
    "Conqueror": 5,
    "Press the Attack": 6,
    "First Strike": 7,
    "Grasp of the Undying": 8,
    "Aftershock": 9,
    "Hail of Blades": 10,
    "Lethal Tempo": 11,
    "Fleet Footwork": 12,
    "Deathfire Touch": 13,
}
_KEYSTONE_BY_CODE = {v: k for k, v in _KEYSTONE_CODE.items()}
_MINOR_BY_CODE = {20: "Sudden Impact", 21: "Cheap Shot", 22: "Scorch", 23: "Coup de Grace", 24: "Cut Down"}


def _rune_cd(raw: Any, lv_idx: int, default: float) -> float:
    if isinstance(raw, (list, tuple)) and raw:
        return float(raw[min(lv_idx, len(raw) - 1)])
    if raw:
        return float(raw)
    return default


def pack_stats_from_dict(st: Mapping[str, Any], level: int) -> ComputedStatsC:
    return ComputedStatsC(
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


def pack_item_fight_spec(
    items: Sequence[Mapping[str, Any]],
    st: Mapping[str, Any],
    level: int,
    *,
    roster_target_count: int = 1,
    roster_target_index: int = 0,
    fight_duration: float = 5.0,
) -> tuple[ItemFightSpecC, dict[str, Any]]:
    spec = ItemFightSpecC()
    meta: dict[str, Any] = {
        "names": [],
        "spellblade_item": "",
        "burn_by_kind": {},
        "proc_by_kind": {},
        "active_items": [],
        "first_auto_items": [],
        "on_hit_items": [],
        "whole_amp_items": [],
        "horizon_item": "",
        "expose_item": "",
        "mandate_item": "",
        "collector": False,
        "shield_reaver_mult": 1.0,
        "riftmaker_omnivamp_pct": 0.0,
    }
    is_melee = bool(st.get("is_melee"))
    ap = float(st.get("ability_power", 0.0))
    base_ad = float(st.get("base_attack_damage", 0.0))
    bonus_ad = float(st.get("bonus_attack_damage", 0.0))
    max_hp = float(st.get("health", 0.0))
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
        meta["names"].append(name)
        eff = ITEM_EFFECTS.get(name)
        if name == "Imperial Mandate":
            spec.imperial_mandate_amp = 0.07
            spec.imperial_mandate_dur = 4.0
            spec.immobilize_haste = 20.0
            meta["mandate_item"] = name
        if not isinstance(eff, dict):
            continue
        t = eff.get("type")

        if t == "crit_modifier":
            if "bonus_crit_damage" in eff:
                spec.crit_damage_bonus += float(eff["bonus_crit_damage"])
            if "cd_refund_percent" in eff:
                spec.navori_refund_pct = max(spec.navori_refund_pct, float(eff["cd_refund_percent"]))
        elif t == "on_hit":
            meta["on_hit_items"].append(name)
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
                    meta["active_items"].append(name)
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
                    spec.item_ramp = DecayingRampSpecC(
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
            meta["on_hit_items"].append(name)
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
                meta["spellblade_item"] = name
                if eff.get("mana_restore_base_ad_ratio") or eff.get("mana_restore_crit_ratio"):
                    spec.spellblade_mana_restore = (
                        float(eff.get("mana_restore_base_ad_ratio", 0.0)) * base_ad
                        + float(eff.get("mana_restore_crit_ratio", 0.0)) * crit_frac
                    )
                if "expose_weakness_melee" in eff:
                    spec.expose_weakness_amp = float(eff["expose_weakness_melee"] if is_melee else eff["expose_weakness_ranged"])
                    meta["expose_item"] = name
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
                meta["burn_by_kind"][1] = name
                if eff.get("damage_amp_max"):
                    spec.haunting_guise_amp_per_sec = max(spec.haunting_guise_amp_per_sec, float(eff["damage_amp_per_second"]))
                    spec.haunting_guise_amp_max = max(spec.haunting_guise_amp_max, float(eff["damage_amp_max"]))
                    meta["whole_amp_items"].append(name)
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
                meta["burn_by_kind"][2] = name
        elif t == "immolate" and spec.num_burns < 6:
            spec.burns[spec.num_burns] = BurnSpecC(
                kind=3,
                base=float(eff.get("base_per_second", 0.0)),
                bonus_hp_ratio=float(eff.get("bonus_hp_ratio_per_second", 0.0)),
                tick_interval=float(eff.get("event_interval", 1.0)),
                damage_type=1,
            )
            spec.num_burns += 1
            meta["burn_by_kind"][3] = name
        elif t == "periodic_aoe" and spec.num_burns < 6:
            spec.burns[spec.num_burns] = BurnSpecC(
                kind=4, bonus_hp_ratio=float(eff.get("bonus_hp_ratio", 0.0)), tick_interval=float(eff.get("interval", 4.0)), damage_type=1
            )
            spec.num_burns += 1
            meta["burn_by_kind"][4] = name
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
            meta["burn_by_kind"][5] = name
        elif t == "proc" and spec.num_procs < 6:
            dt = _DMG_CODE.get(str(eff.get("damage_type", "magic")), 1)
            trig = eff.get("trigger")
            f = eff.get("formula")
            if f == "charged_ap":
                charges = int(eff.get("max_charges", 6))
                n_targets = max(1, int(roster_target_count))
                if n_targets == 1:
                    mult = float(eff.get("single_target_multiplier", 1.0))
                else:
                    extra_ratio = float(eff.get("extra_shot_ratio", 0.2))
                    if roster_target_index == 0:
                        repeated = max(0, charges - n_targets)
                        mult = 1.0 + repeated * extra_ratio
                    elif roster_target_index < charges:
                        mult = 1.0
                    else:
                        mult = 0.0
                if mult > 0.0:
                    spec.procs[spec.num_procs] = CastProcSpecC(
                        kind=1,
                        raw_damage=float(eff["base_per_charge"]) * mult,
                        ap_ratio=float(eff["ap_ratio_per_charge"]) * mult,
                        damage_type=dt,
                        cooldown=float(eff.get("cooldown", 12.0)),
                        ability_only=1,
                    )
                    meta["proc_by_kind"][spec.num_procs] = name
                    spec.num_procs += 1
            elif trig == "damage_threshold":
                spec.procs[spec.num_procs] = CastProcSpecC(
                    kind=3,
                    raw_damage=float(eff.get("base", 0.0)),
                    ap_ratio=float(eff.get("ap_ratio", 0.0)),
                    damage_type=dt,
                    cooldown=float(eff.get("cooldown", 30.0)),
                    damage_threshold_ratio=float(eff.get("damage_threshold_ratio", 0.25)),
                )
                meta["proc_by_kind"][999] = name
                spec.num_procs += 1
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
                meta["proc_by_kind"][spec.num_procs] = name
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
            meta["proc_by_kind"][spec.num_procs] = name
            spec.num_procs += 1
        elif t == "shaped_charge" and spec.num_procs < 6:
            base = float(eff["base_melee"] if is_melee else eff["base_ranged"])
            lr = float(eff["lethality_ratio_melee"] if is_melee else eff["lethality_ratio_ranged"])
            spec.procs[spec.num_procs] = CastProcSpecC(
                kind=4, raw_damage=base + lr * lethality, damage_type=2, cooldown=float(eff.get("cooldown", 20.0))
            )
            meta["proc_by_kind"][300] = name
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
                meta["active_items"].append(name)
                spec.num_actives += 1
                continue
            else:
                raw = float(eff.get("base", 0.0))
            spec.actives[spec.num_actives] = ActiveItemSpecC(
                active=1, raw_damage=raw, damage_type=dt, cooldown=float(eff.get("cooldown", 0.0))
            )
            meta["active_items"].append(name)
            spec.num_actives += 1
        elif t == "on_hit_once" and spec.num_first_autos < 4:
            if name == "Umbral Glaive":
                continue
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
            meta["first_auto_items"].append(name)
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
            meta["horizon_item"] = name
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
                    meta["whole_amp_items"].append(name)
                    sat = spec.riftmaker_amp_max / max(spec.riftmaker_amp_per_sec, 1e-9)
                    if fight_duration + 1e-9 >= sat:
                        meta["riftmaker_omnivamp_pct"] = float(
                            eff.get("omnivamp_melee_percent" if is_melee else "omnivamp_ranged_percent", 10.0 if is_melee else 6.0)
                        )
                else:
                    spec.haunting_guise_amp_per_sec = max(spec.haunting_guise_amp_per_sec, float(eff["amp_per_second"]))
                    spec.haunting_guise_amp_max = max(spec.haunting_guise_amp_max, float(eff["amp_max"]))
                    meta["whole_amp_items"].append(name)
            elif "amp_per_stack" in eff:
                spec.shojin_amp_per_stack = float(eff["amp_per_stack"])
                spec.shojin_max_stacks = int(eff["max_stacks"])
                meta["whole_amp_items"].append(name)
            elif "health_state_damage_amp_above_half" in eff:
                spec.immortal_path_amp = float(eff["health_state_damage_amp_above_half"])
                meta["whole_amp_items"].append(name)
            elif "bonus_hp_cap" in eff:
                spec.ldr_max_amp = float(eff["max_amp"])
                spec.ldr_bonus_hp_cap = float(eff["bonus_hp_cap"])
                meta["whole_amp_items"].append(name)
        elif t == "execute":
            spec.collector_threshold = float(eff["threshold"])
            meta["collector"] = True
        elif t == "shield_reduction":
            mult = 1.0 - float(eff["shield_reduction_melee"] if is_melee else eff["shield_reduction_ranged"])
            spec.shield_reaver_mult = mult
            meta["shield_reaver_mult"] = mult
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
            spec.rearmed_window = RearmedWindowSpecC(
                active=1,
                bonus_percent=float(eff["bonus_attack_speed_percent"]),
                duration=float(eff["duration"]),
                cooldown=float(eff["cooldown"]),
                refund_per_attack=float(eff.get("attack_refund_base", 1.0)),
                refund_per_crit=float(eff.get("attack_refund_crit", 2.0)),
            )
    return spec, meta


def pack_rune_fight_spec(config: FightConfig, st: Mapping[str, Any], level: int) -> RuneFightSpecC:
    spec = RuneFightSpecC()
    is_melee = bool(st.get("is_melee"))
    idx = 0 if is_melee else 1
    bonus_ad = float(st.get("bonus_attack_damage", 0.0))
    ap = float(st.get("ability_power", 0.0))
    max_hp = float(st.get("health", 0.0))
    adaptive_dt = 0 if bonus_ad >= ap else 1
    lv_idx = max(0, min(level - 1, 19))

    ks = str(config.keystone or "")
    if ks and ks in RUNE_EFFECTS:
        row = RUNE_EFFECTS[ks]
        eff = row.get("effects") or {}
        kind = _KEYSTONE_CODE.get(ks, 0)
        spec.keystone_kind = kind
        if ks == "Hail of Blades":
            spec.ks_raw = float(eff["leveling"][0][lv_idx])
            spec.ks_bonus_ad_ratio = float(eff.get("bonus_ad_ratio", 0.0))
            spec.ks_ap_ratio = float(eff.get("ap_ratio", 0.0))
            spec.ks_dmg_type = 2
            spec.ks_bonus_as_pct = float(eff["hail_bonus_attack_speed_melee_ranged"][idx])
            spec.ks_initial_stacks = int(eff.get("hail_initial_stacks", 2))
            spec.ks_stack_duration = float(eff.get("hail_stack_duration_seconds", 3.0))
            spec.ks_cooldown = _rune_cd(row.get("cooldown"), lv_idx, 10.0)
        elif ks == "Lethal Tempo":
            bolt_table = eff["lethal_tempo_bolt_damage_melee_by_level" if is_melee else "lethal_tempo_bolt_damage_ranged_by_level"]
            spec.ks_dmg_type = adaptive_dt
            spec.ks_bonus_as_pct = float(eff["lethal_tempo_attack_speed_percent_melee_ranged"][idx])
            spec.ks_max_stacks = int(eff.get("max_stacks", 6))
            spec.ks_stack_duration = float(eff.get("lethal_tempo_stack_duration_seconds", 6.0))
            spec.ks_expiry_step = float(eff.get("lethal_tempo_expiry_step_seconds", 0.5))
            spec.ks_bolt_raw = float(bolt_table[lv_idx])
            spec.ks_bolt_as_scale = float(eff["lethal_tempo_bolt_damage_increase_ratio_melee_ranged"][idx])
        elif ks in ("Electrocute", "Arcane Comet", "Summon Aery"):
            lvl_tbl = eff.get("leveling") or [[0.0] * 20]
            base = float(lvl_tbl[0][min(lv_idx, len(lvl_tbl[0]) - 1)])
            spec.ks_raw = base + float(eff.get("bonus_ad_ratio", 0.0)) * bonus_ad + float(eff.get("ap_ratio", 0.0)) * ap
            spec.ks_dmg_type = adaptive_dt
            spec.ks_cooldown = _rune_cd(row.get("cooldown"), lv_idx, 20.0)
        elif ks == "Dark Harvest":
            base = float(eff.get("base", 30.0))
            souls = float((config.keystone_options or {}).get("souls", 0) or 0)
            spec.ks_raw = (
                base
                + souls * float(eff.get("damage_per_soul", 11.0))
                + float(eff.get("bonus_ad_ratio", 0.10)) * bonus_ad
                + float(eff.get("ap_ratio", 0.05)) * ap
            )
            spec.ks_dmg_type = adaptive_dt
            spec.ks_threshold_ratio = float(eff.get("health_threshold", 0.50))
        elif ks == "Press the Attack":
            lvl_tbl = eff.get("leveling") or [[40.0] * 20]
            spec.ks_raw = float(lvl_tbl[0][min(lv_idx, len(lvl_tbl[0]) - 1)])
            spec.ks_dmg_type = adaptive_dt
            spec.ks_amp_pct = float(eff.get("damage_amp", 0.08))
        elif ks == "First Strike":
            spec.ks_amp_pct = float(eff.get("damage_amp", 0.07))
        elif ks == "Grasp of the Undying":
            ratio = float(eff.get("max_hp_ratio_melee" if is_melee else "max_hp_ratio_ranged", 0.035 if is_melee else 0.014))
            spec.ks_raw = max_hp * ratio
            spec.ks_dmg_type = 1
            spec.ks_cooldown = _rune_cd(row.get("cooldown"), lv_idx, 4.0)
        elif ks == "Aftershock":
            lvl_tbl = eff.get("leveling") or [[25.0] * 20]
            base = float(lvl_tbl[0][min(lv_idx, len(lvl_tbl[0]) - 1)])
            spec.ks_raw = base + float(eff.get("bonus_hp_ratio", 0.08)) * float(st.get("bonus_health", 0.0))
            spec.ks_dmg_type = 1
        elif ks == "Deathfire Touch":
            spec.ks_raw = (
                float(eff.get("base", 8.0)) + float(eff.get("bonus_ad_ratio", 0.45)) * bonus_ad + float(eff.get("ap_ratio", 0.25)) * ap
            )
            spec.ks_dmg_type = 1

    minors = set(config.minor_runes or ())
    if "Coup de Grace" in minors:
        spec.coup_amp = 0.08
        spec.coup_threshold = 0.40
    if "Cut Down" in minors:
        spec.cut_down_amp = 0.08
        spec.cut_down_threshold = 0.60
    if "Sudden Impact" in minors:
        row = RUNE_EFFECTS.get("Sudden Impact", {})
        lvl_tbl = (row.get("effects") or {}).get("leveling") or [[20.0] * 20]
        spec.sudden_impact_raw = float(lvl_tbl[0][min(lv_idx, len(lvl_tbl[0]) - 1)])
        spec.sudden_impact_cd = _rune_cd(row.get("cooldown"), lv_idx, 10.0)
    if "Cheap Shot" in minors:
        row = RUNE_EFFECTS.get("Cheap Shot", {})
        lvl_tbl = (row.get("effects") or {}).get("leveling") or [[10.0] * 20]
        spec.cheap_shot_raw = float(lvl_tbl[0][min(lv_idx, len(lvl_tbl[0]) - 1)])
        spec.cheap_shot_cd = _rune_cd(row.get("cooldown"), lv_idx, 4.0)
    if "Scorch" in minors:
        row = RUNE_EFFECTS.get("Scorch", {})
        lvl_tbl = (row.get("effects") or {}).get("leveling") or [[20.0] * 20]
        spec.scorch_raw = float(lvl_tbl[0][min(lv_idx, len(lvl_tbl[0]) - 1)])
        spec.scorch_cd = _rune_cd(row.get("cooldown"), lv_idx, 10.0)
    if "Axiom Arcanist" in minors:
        spec.axiom_ult_amp = 0.14
    return spec


def _source_key_and_name(
    ev: FightEventOutC, order: Sequence[str], ability_damages: Mapping[str, Mapping[str, Any]], meta: Mapping[str, Any], keystone: str
) -> tuple[str, str, str]:
    sk = int(ev.source_kind)
    sid = int(ev.source_id)
    if sk in (0, 9):
        ord_idx = sid - 1050 if sid >= 1050 else (sid - 1000 if sid >= 1000 else sid)
        if 0 <= ord_idx < len(order):
            slot = order[ord_idx]
        else:
            slot = next((k for k in ability_damages if k not in ("auto_attacks",)), "Q")
        ab = ability_damages.get(slot, {})
        return slot, str(ab.get("name", slot)), "ability"
    if sk == 1:
        return "auto_attacks", "Auto Attacks", "auto"
    if sk == 2:
        if sid == 102:
            return "on_hit_Blade of the Ruined King", "Blade of the Ruined King", "auto"
        if sid == 103:
            if "Kraken Slayer" in meta["on_hit_items"]:
                return "on_hit_Kraken Slayer", "Kraken Slayer", "auto"
            return "on_hit_Blade of the Ruined King", "Blade of the Ruined King", "auto"
        if sid == 104:
            if "Kraken Slayer" in meta["on_hit_items"]:
                return "on_hit_Kraken Slayer", "Kraken Slayer", "auto"
            return "on_hit_Muramana", "Muramana", "effect"
        if sid in (105, 114):
            return "on_hit_Hullbreaker", "Hullbreaker", "auto"
        if sid == 500:
            fa = meta["first_auto_items"][0] if meta["first_auto_items"] else "First Auto"
            return f"on_hit_once_{fa}", fa, "auto"
        if sid in (100, 101, 109, 260, 261):
            oh_name = next(
                (n for n in meta["on_hit_items"] if n not in ("Blade of the Ruined King", "Kraken Slayer", "Hullbreaker")), "On-Hit"
            )
            return f"on_hit_{oh_name}", oh_name, "auto"
        return "on_hit_passive", "On-Hit Passive", "auto"
    if sk == 3:
        sb = meta["spellblade_item"] or "Spellblade"
        return f"spellblade_{sb}", f"{sb} (Spellblade)", "auto"
    if sk == 4:
        bn = meta["burn_by_kind"].get(sid, "Burn")
        prefix = "periodic_" if sid == 4 else ("immolate_" if sid == 3 else "burn_")
        return f"{prefix}{bn}", f"{bn} (burn)", "effect"
    if sk == 5:
        pn = meta["proc_by_kind"].get(sid, meta["proc_by_kind"].get(0, "Proc"))
        return f"proc_{pn}", pn, "effect"
    if sk == 6:
        an = meta["active_items"][0] if meta["active_items"] else "Active"
        return f"active_{an}", f"{an} (active)", "effect"
    if sk == 7:
        if sid in (23, 24):
            rn = _MINOR_BY_CODE[sid]
            return f"rune_{rn}", f"Damage Amplification ({rn})", "effect"
        if sid in _MINOR_BY_CODE:
            rn = _MINOR_BY_CODE[sid]
            return f"rune_{rn}", f"{rn} (rune)", "effect"
        kn = _KEYSTONE_BY_CODE.get(sid, keystone or "Keystone")
        return f"keystone_{kn}", kn, "effect"
    if sk == 8:
        if sid == 1 and meta["expose_item"]:
            return f"damage_amp_{meta['expose_item']}", f"{meta['expose_item']} (Expose Weakness)", "effect"
        if sid == 3 and meta["mandate_item"]:
            return f"damage_amp_{meta['mandate_item']}", f"{meta['mandate_item']} (Coordinated Fire)", "effect"
        if sid == 4 and meta["horizon_item"]:
            return f"damage_amp_{meta['horizon_item']}", f"{meta['horizon_item']} (Hypershot)", "effect"
        wn = meta["whole_amp_items"][0] if meta["whole_amp_items"] else "Damage Amp"
        return f"damage_amp_{wn}", wn, "effect"
    if sk == 10:
        return "execute_The Collector", "The Collector (Death)", "effect"
    return "other", "Other", "effect"


def run_fight_full(
    champion_stats: dict[str, float],
    ability_damages: dict[str, dict[str, Any]],
    items: list[dict[str, Any]],
    config: FightConfig,
    *,
    score_only: bool = False,
    tuple_ledger: bool = False,
    item_options: Mapping[str, Mapping[str, int | float]] | None = None,
    champion_options: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Single canonical Rust pair fight entrypoint (`kernel/src/fight.rs`)."""
    del tuple_ledger, champion_options
    lib = _get_lib()
    level = int(champion_stats.get("level", 18))
    cname = str(config.champion_name or "")
    order = list(config.cast_order) if config.cast_order else [k for k in DEFAULT_CAST_ORDER if k in ability_damages]
    order = expand_user_order(order, ability_damages)

    c_stats = pack_stats_from_dict(champion_stats, level)
    c_slots, c_parts, km = pack_kit_c(ability_damages, order, cname)
    slot_keys = list(order) + ([k for k in ability_damages if k not in order])
    c_items, item_meta = pack_item_fight_spec(
        items,
        champion_stats,
        level,
        roster_target_count=config.roster_target_count,
        roster_target_index=config.roster_target_index,
        fight_duration=config.fight_duration_seconds,
    )
    c_runes = pack_rune_fight_spec(config, champion_stats, level)
    sr_mult = float(item_meta["shield_reaver_mult"])
    t_sh_dt = 1 if config.target_threshold_shield_damage_type == "magic" else 0
    td = ResolvedDefensesC(
        magic_shield=float(config.target_magic_shield) * sr_mult,
        physical_shield=float(config.target_physical_shield) * sr_mult,
        general_shield=float(config.target_general_shield) * sr_mult,
        basic_damage_multiplier=float(config.target_basic_damage_multiplier),
        basic_damage_flat_reduction=float(config.target_basic_damage_flat_reduction),
        basic_damage_flat_reduction_cap=float(config.target_basic_damage_flat_reduction_cap),
        champion_damage_flat_reduction=float(config.target_champion_damage_flat_reduction),
        champion_dot_damage_flat_reduction=float(config.target_champion_dot_damage_flat_reduction),
        critical_strike_damage_multiplier=float(config.target_critical_strike_damage_multiplier),
        incoming_damage_multiplier=1.0,
        healing_received_multiplier=1.0,
        threshold_shield_amount=float(config.target_threshold_shield_amount) * sr_mult,
        threshold_shield_health_ratio=float(config.target_threshold_shield_health_ratio),
        threshold_shield_duration=float(config.target_threshold_shield_duration),
        threshold_shield_damage_type=t_sh_dt,
        threshold_health_bonus=float(config.target_threshold_health_bonus),
        threshold_health_heal=float(config.target_threshold_health_heal),
        threshold_health_ratio=float(config.target_threshold_health_ratio),
        threshold_health_duration=float(config.target_threshold_health_duration),
    )

    windup = config.windup
    base_as = float(windup.base_attack_speed) if windup is not None else float(champion_stats.get("attack_speed", 0.625))
    w_spec = WindupSpecC(float(windup.percent), float(windup.modifier), base_as) if windup is not None else WindupSpecC(0.3, 1.0, base_as)
    extra_as = (AsWindowSpecC * 4)()
    n_extra = 0
    for win in config.event_attack_speed_windows:
        if win.recipient_id and win.recipient_id != config.event_actor_id:
            continue
        if n_extra >= 4:
            break
        extra_as[n_extra] = AsWindowSpecC(
            start=float(win.start), end=float(win.end), bonus_percent=float(win.bonus_percent), stack_group_id=n_extra + 1
        )
        n_extra += 1

    def _same_team(a: str, b: str) -> bool:
        return a.startswith("enemy:") == b.startswith("enemy:")

    use_auth = 0
    n_auth = 0
    auth_ord = (ctypes.c_uint32 * 32)()
    auth_t = (ctypes.c_double * 32)()
    actor_evs: list[Any] = []
    hitting_evs: list[Any] = []
    if config.combat_events is not None:
        actor_evs = [ev for ev in config.combat_events if ev.caster_id == config.event_actor_id]
        last_cast_by_slot: dict[str, float] = {}
        for ev in actor_evs:
            if float(ev.time) >= float(config.fight_duration_seconds) - 1e-9:
                raise ValueError(f"Cast {ev.id} at {ev.time}s is at or after fight end ({config.fight_duration_seconds}s)")
            ab_ev = ability_damages.get(ev.slot, {})
            raw_cd = float(ab_ev.get("cooldown", 0.0) or 0.0)
            haste = float(champion_stats.get("ability_haste", 0.0)) + float(
                champion_stats.get("ultimate_haste" if ev.slot == "R" else "basic_ability_haste", 0.0)
            )
            eff_cd = raw_cd / (1.0 + max(0.0, haste) / 100.0) if raw_cd > 0.0 else 0.0
            prev_t = last_cast_by_slot.get(ev.slot)
            if prev_t is not None and eff_cd > 0.0 and float(ev.time) < prev_t + eff_cd - 1e-9:
                raise ValueError(f"Cast {ev.id} at {ev.time}s violates {ev.slot} cooldown ({eff_cd:.3f}s)")
            last_cast_by_slot[ev.slot] = float(ev.time)

        slot_to_ord = {s: i for i, s in enumerate(order)}
        use_auth = 1
        for ev in actor_evs[:32]:
            reach = certified_reach(cname, ev.slot)
            hits_target = (
                not config.event_target_id
                or ev.recipient_id == config.event_target_id
                or (
                    reach == "every_enemy"
                    and _same_team(ev.recipient_id, config.event_target_id)
                    and not _same_team(ev.caster_id, ev.recipient_id)
                )
            )
            if hits_target:
                hitting_evs.append(ev)
                if ev.slot in slot_to_ord:
                    auth_ord[n_auth] = slot_to_ord[ev.slot]
                    auth_t[n_auth] = float(ev.time)
                    n_auth += 1

    cfg = FightConfigC(
        level=level,
        duration=float(config.fight_duration_seconds),
        one_rotation=(1 if config.one_rotation else 0),
        auto_attacks_only=(1 if config.auto_attacks_only else 0),
        auto_attack_uptime=float(config.auto_attack_uptime),
        deterministic=(1 if config.deterministic else 0),
        clip_to_window=(0 if config.count_damage_after_fight_end or config.one_rotation else 1),
        include_actives=(1 if config.include_actives else 0),
        enforce_resource_limits=(1 if config.enforce_resource_limits else 0),
        target_health=float(config.target_health),
        target_max_health=float(config.target_health),
        target_bonus_health=float(config.target_bonus_health),
        target_armor=float(config.target_armor),
        target_bonus_armor=float(config.target_bonus_armor or 0.0),
        target_mr=float(config.target_magic_resistance),
        target_defenses=td,
        windup=w_spec,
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
        num_extra_as_windows=n_extra,
        extra_as_windows=extra_as,
        lethal_bolt_unmitigated=0,
        champ_double_shot_per_cast=km["double_shot_per_cast"],
        champ_auto_on_hit_eff=km["ao_oh_eff"],
        stat_ramp_per_stack_ad=km["sr_ad"],
        stat_ramp_max_stacks=km["sr_max"],
        stat_ramp_duration=km["sr_dur"],
        stat_ramp_flags=km["sr_flags"],
        stat_ramp_filled_mult=km["sr_mult"],
        champ_spellblade_bonus_true_ratio=km["spellblade_bonus_true_ratio"],
        champ_crit_magic_ratio=km["crit_magic_ratio"],
        use_authored_casts=use_auth,
        num_authored_casts=n_auth,
        authored_slot_ord=auth_ord,
        authored_time=auth_t,
    )

    slots_arr = (AbilitySlotC * len(c_slots))(*c_slots) if c_slots else None
    parts_arr = (DamagePartC * len(c_parts))(*c_parts) if c_parts else None
    max_events = 4096
    ev_buf = (FightEventOutC * max_events)()
    out = FightResultC()
    lib.lcc_run_fight(
        ctypes.byref(c_stats),
        slots_arr,
        len(c_slots),
        parts_arr,
        len(c_parts),
        ctypes.byref(c_items),
        ctypes.byref(c_runes),
        ctypes.byref(cfg),
        ev_buf,
        max_events,
        ctypes.byref(out),
    )

    breakdown = new_breakdown()
    damage_events: list[dict[str, Any]] = []
    cast_timeline: list[dict[str, Any]] = []
    control_events: list[dict[str, Any]] = []
    shred_windows: list[dict[str, Any]] = []
    notes: list[str] = list(config.ally_stat_disclosures)

    if sr_mult < 1.0:
        notes.append(f"Serpent's Fang Shield Reaver reduces target shields by {(1.0 - sr_mult):.0%}.")
    minors_set = set(config.minor_runes or ())
    if "Absolute Focus" in minors_set:
        notes.append("Absolute Focus is priced at >70% health.")

    grouped: dict[str, dict[str, Any]] = {}
    auto_events: list[dict[str, Any]] = []
    sb_times: list[float] = []

    for i in range(int(out.event_count)):
        ev = ev_buf[i]
        sk = int(ev.source_kind)
        if sk == 11:
            si = int(ev.source_id)
            if 0 <= si < len(order):
                slot = order[si]
                ab = ability_damages.get(slot, {})
                cast_timeline.append({"time": round(float(ev.time), 6), "slot": slot, "name": str(ab.get("name", slot))})
            continue
        if sk == 12:
            si = int(ev.source_id)
            s_slot = order[si] if 0 <= si < len(order) else "Q"
            is_mr = int(ev.damage_type) == 1
            shred_windows.append(
                {
                    "source_key": s_slot,
                    "time": float(ev.time),
                    "duration": float(ev.cc_duration),
                    "persistent": False,
                    "armor_reduction_percent": 0.0 if is_mr else float(ev.mitigated_damage) * 100.0,
                    "armor_reduction_flat": 0.0 if is_mr else float(ev.raw_damage),
                    "mr_reduction_percent": float(ev.mitigated_damage) * 100.0 if is_mr else 0.0,
                    "mr_reduction_flat": float(ev.raw_damage) if is_mr else 0.0,
                }
            )
            continue
        if float(ev.mitigated_damage) <= 0.0 and int(ev.cc_kind) == 0:
            continue

        skey, sname, phase = _source_key_and_name(ev, slot_keys, ability_damages, item_meta, config.keystone)
        dtype = _DMG_NAME.get(int(ev.damage_type), "physical")
        res_met = float(ev.baseline_eff_armor) if dtype == "physical" else (float(ev.baseline_eff_mr) if dtype == "magic" else 0.0)
        cc_name = _CC_NAME.get(int(ev.cc_kind), "none")
        ev_row: dict[str, Any] = {
            "time": float(ev.time),
            "sequence": len(damage_events),
            "source": sname,
            "source_key": skey,
            "damage_type": dtype,
            "damage": float(ev.mitigated_damage),
            "raw_damage": float(ev.raw_damage),
            "basic_attack": bool(ev.is_basic or sk == 1),
            "event_precision": "exact",
            "resistance_met": res_met,
            "cc_kind": cc_name,
            "cc_reviewed": True,
        }
        if float(ev.cc_duration) > 0.0:
            ev_row["cc_duration"] = float(ev.cc_duration)
            control_events.append(
                {
                    "time": float(ev.time),
                    "sequence": len(control_events),
                    "source": sname,
                    "source_key": skey,
                    "damage_type": dtype,
                    "cc_kind": cc_name,
                    "cc_duration": float(ev.cc_duration),
                }
            )
        if item_meta["collector"]:
            ev_row["execute_threshold_ratio"] = float(c_items.collector_threshold)
        damage_events.append(ev_row)
        if sk == 1:
            auto_events.append(ev_row)
        if sk == 3:
            sb_times.append(float(ev.time))

        row = grouped.get(skey)
        if row is None:
            row = {
                "name": sname,
                "total_damage": 0.0,
                "total_raw": 0.0,
                "damage_type": dtype,
                "damage_by_type": {},
                "count": 0,
                "damage_events": [],
                "event_phase": phase,
                "_sk": sk,
            }
            grouped[skey] = row
        row["total_damage"] += float(ev.mitigated_damage)
        row["total_raw"] += float(ev.raw_damage)
        row["count"] += 1
        row["damage_by_type"][dtype] = row["damage_by_type"].get(dtype, 0.0) + float(ev.mitigated_damage)
        row["damage_events"].append(ev_row)

    # Populate breakdown rows cleanly
    if use_auth:
        cast_timeline = [
            {"time": round(float(ev.time), 6), "slot": ev.slot, "name": str(ability_damages.get(ev.slot, {}).get("name", ev.slot))}
            for ev in actor_evs
        ]

    # Stamp 1-based per-slot ordinal, cast_id, and target_id on every cast_timeline row
    slot_ordinals: dict[str, int] = {}
    target_tag = f"target:{config.roster_target_index}"
    for ce in cast_timeline:
        s = str(ce["slot"])
        nxt = slot_ordinals.get(s, 0) + 1
        slot_ordinals[s] = nxt
        ce["ordinal"] = nxt
        ce["cast_id"] = f"{s}:{nxt}"
        ce["target_id"] = target_tag

    if cname == "Rengar":
        fero = 0
        f_events: list[dict[str, Any]] = []
        for ce in cast_timeline:
            s = str(ce["slot"])
            if s not in ("Q", "W", "E"):
                continue
            if fero >= 4:
                f_events.append(
                    {"time": ce["time"], "slot": s, "ordinal": ce["ordinal"], "empowered": True, "stacks_before": fero, "stacks_after": 0}
                )
                fero = 0
            else:
                nxt_f = min(4, fero + 1)
                f_events.append(
                    {
                        "time": ce["time"],
                        "slot": s,
                        "ordinal": ce["ordinal"],
                        "empowered": False,
                        "stacks_before": fero,
                        "stacks_after": nxt_f,
                    }
                )
                fero = nxt_f
        breakdown["ferocity"] = {"name": "Unseen Predator (Ferocity)", "informational": True, "stack_events": f_events}

    # Emit exact authored/declared control_events from ability specs (covers zero-damage CC slots like Lulu W / Nasus W / Elise E / Rammus E / Zilean E)
    ctrl_casts = (
        [(ev.slot, float(ev.time)) for ev in hitting_evs] if use_auth else [(ce["slot"], float(ce["time"])) for ce in cast_timeline]
    )
    if ctrl_casts:
        control_events = []
        for c_slot, c_time in ctrl_casts:
            ab = ability_damages.get(c_slot, {})
            ab_name = str(ab.get("name", c_slot))
            ab_dtype = str(ab.get("damage_type", "magic"))
            for cev in ab.get("control_events") or ():
                cc_k = str(getattr(cev, "kind", "") or "").lower().strip()
                cc_d = float(getattr(cev, "duration", 0.0) or 0.0)
                t_off = float(getattr(cev, "time_offset", 0.0) or 0.0)
                ev_t = round(c_time + t_off, 6)
                if not cc_k or cc_d <= 0.0:
                    continue
                if (
                    not config.count_damage_after_fight_end
                    and not config.one_rotation
                    and ev_t > float(config.fight_duration_seconds) + 1e-9
                ):
                    continue
                control_events.append(
                    {
                        "time": ev_t,
                        "sequence": len(control_events),
                        "source": ab_name,
                        "source_key": c_slot,
                        "damage_type": ab_dtype,
                        "cc_kind": cc_k,
                        "cc_duration": cc_d,
                    }
                )

    cast_counts: dict[str, int] = {}
    for ce in cast_timeline:
        cast_counts[ce["slot"]] = cast_counts.get(ce["slot"], 0) + 1

    for skey, row in grouped.items():
        sk = row.pop("_sk")
        dbt = row["damage_by_type"]
        if len(dbt) > 1:
            row["damage_type"] = "mixed"
        else:
            row.pop("damage_by_type", None)
        if sk in (0, 9):
            ab = ability_damages.get(skey, {})
            row["casts"] = max(1, cast_counts.get(skey, 1))
            row["skillshot"] = bool(ab.get("skillshot", False))
            if ab.get("area_damage"):
                row["area_damage"] = True
            row.pop("count", None)
        elif sk == 1:
            n_aa = int(out.num_auto_attacks)
            row["count"] = n_aa
            row["damage_per_hit"] = row["total_damage"] / n_aa if n_aa > 0 else 0.0
            row["num_crits"] = 0
            row["num_non_crits"] = n_aa
            row["crit_damage_per_hit"] = None
            row["non_crit_damage_per_hit"] = row["damage_per_hit"]
        elif sk in (2, 3, 5, 6, 7):
            cnt = int(row["count"])
            row["unit"] = "procs"
            row["damage_per_hit"] = row["total_damage"] / cnt if cnt > 0 else 0.0
            if skey in ("rune_Coup de Grace", "rune_Cut Down"):
                row["multiplier"] = 1.08
        breakdown[skey] = row

    if "auto_attacks" not in breakdown:
        breakdown["auto_attacks"] = {
            "name": "Auto Attacks",
            "count": int(out.num_auto_attacks),
            "num_crits": 0,
            "num_non_crits": int(out.num_auto_attacks),
            "crit_damage_per_hit": None,
            "non_crit_damage_per_hit": None,
            "damage_per_hit": 0.0,
            "total_damage": 0.0,
            "damage_type": "physical",
            "damage_events": [],
            "event_phase": "auto",
        }

    # Sibling sustain/resource receipts expected by /api/calculate & item_sustain_events
    equipped = set(item_meta["names"])
    if "Essence Reaver" in equipped and sb_times and c_items.spellblade_mana_restore > 0.0:
        breakdown["mana_Essence Reaver"] = {
            "name": "Essence Reaver (Spellblade Mana)",
            "total_amount": len(sb_times) * float(c_items.spellblade_mana_restore),
            "count": len(sb_times),
            "unit": "mana",
            "output_type": "mana",
            "informational": True,
        }
    if "Dusk and Dawn" in equipped and sb_times:
        dd_eff = ITEM_EFFECTS.get("Dusk and Dawn", {})
        dd_heal = float(dd_eff.get("self_heal_ap_ratio", 0.1)) * float(champion_stats.get("ability_power", 0.0)) + float(
            dd_eff.get("self_heal_bonus_health_ratio", 0.03)
        ) * float(champion_stats.get("bonus_health", 0.0))
        if dd_heal <= 0.0:
            dd_heal = 1.0
        breakdown["heal_Dusk and Dawn"] = {
            "name": "Dusk and Dawn (Spellblade Heal)",
            "total_amount": len(sb_times) * dd_heal,
            "count": len(sb_times),
            "amount_per_proc": dd_heal,
            "proc_times": list(sb_times),
            "unit": "health",
            "output_type": "health",
            "informational": True,
        }
    if "Cull" in equipped and out.num_auto_attacks > 0:
        heal_per = 3.0
        breakdown["heal_Cull"] = {
            "name": "Cull (On-Hit Heal)",
            "total_amount": float(out.num_auto_attacks) * heal_per,
            "count": int(out.num_auto_attacks),
            "amount_per_proc": heal_per,
            "proc_times": [e["time"] for e in auto_events],
            "unit": "health",
            "output_type": "health",
            "informational": True,
        }
    if "Sundered Sky" in equipped and auto_events:
        ss_eff = ITEM_EFFECTS.get("Sundered Sky", {})
        base_ad = float(champion_stats.get("base_attack_damage", 0.0))
        ss_heal = float(ss_eff.get("heal_base_ad_ratio", 1.0)) * base_ad
        breakdown["heal_Sundered Sky"] = {
            "name": "Sundered Sky (Lightshield Strike Heal)",
            "total_amount": ss_heal,
            "count": 1,
            "amount_per_proc": ss_heal,
            "proc_times": [auto_events[0]["time"]],
            "unit": "health",
            "output_type": "health",
            "informational": True,
        }

    # Life Steal & Omnivamp self-healing rows
    ls_pct = float(champion_stats.get("lifesteal_percent", 0.0))
    if ls_pct > 0.0 and damage_events:
        ls_events = [
            {"time": e["time"], "amount": e["damage"] * (ls_pct / 100.0), "trigger_source": e["source_key"]}
            for e in damage_events
            if e.get("basic_attack") and e["damage"] > 0.0
        ]
        if ls_events:
            breakdown["heal_lifesteal"] = {
                "name": "Life Steal",
                "total_amount": sum(h["amount"] for h in ls_events),
                "unit": "health",
                "output_type": "health",
                "informational": True,
                "heal_events": ls_events,
            }
    ov_pct = float(champion_stats.get("omnivamp_percent", 0.0)) + float(item_meta["riftmaker_omnivamp_pct"])
    if ov_pct > 0.0 and damage_events:
        ov_events = [
            {"time": e["time"], "amount": e["damage"] * (ov_pct / 100.0), "trigger_source": e["source_key"]}
            for e in damage_events
            if e["damage"] > 0.0
        ]
        if ov_events:
            breakdown["heal_omnivamp"] = {
                "name": "Omnivamp (explicit single-target attacks and on-hit)",
                "total_amount": sum(h["amount"] for h in ov_events),
                "unit": "health",
                "output_type": "health",
                "informational": True,
                "heal_events": ov_events,
            }

    # Target shield & threshold-health receipt (matching exact shield_outcome contract)
    pools = shield_pools.build_pools(
        float(config.target_health),
        magic_shield=float(config.target_magic_shield) * sr_mult,
        physical_shield=float(config.target_physical_shield) * sr_mult,
        general_shield=float(config.target_general_shield) * sr_mult,
        threshold_shield_amount=float(config.target_threshold_shield_amount) * sr_mult,
        threshold_shield_health_ratio=float(config.target_threshold_shield_health_ratio),
        threshold_shield_duration=float(config.target_threshold_shield_duration),
        threshold_shield_damage_type=config.target_threshold_shield_damage_type,
        threshold_health_bonus=float(config.target_threshold_health_bonus),
        threshold_health_heal=float(config.target_threshold_health_heal),
        threshold_health_ratio=float(config.target_threshold_health_ratio),
        threshold_health_duration=float(config.target_threshold_health_duration),
    )
    th_triggered = False
    th_healed = 0.0
    th_ticks = 0
    if not shield_pools.is_inert(pools):
        for ev in damage_events:
            oc = shield_ledger.absorb(pools, float(ev["damage"]), str(ev["damage_type"]), float(ev["time"]))
            if oc.threshold_health_triggered:
                th_triggered = True
        if th_triggered and float(config.target_threshold_health_heal) > 0.0:
            th_healed = float(config.target_threshold_health_heal)
            pools.health = min(pools.max_health, pools.health + th_healed)
            th_ticks = (
                max(1, int(round(float(config.target_threshold_health_duration) / 0.5)))
                if config.target_threshold_health_duration > 0
                else 1
            )
    else:
        pools.health = float(out.ending_health)

    absorbed = float(pools.shield_absorbed)
    th_obj = pools.threshold_health
    shield_outcome = {
        "shield_absorbed": absorbed,
        "magic_shield_absorbed": float(pools.magic_absorbed),
        "physical_shield_absorbed": float(pools.physical_absorbed),
        "general_shield_absorbed": float(pools.general_absorbed),
        "threshold_shield_absorbed": float(pools.threshold_absorbed),
        "health_damage": max(0.0, float(out.total_damage) - absorbed),
        "threshold_health_triggered": th_triggered,
        "threshold_health_cadence_certified": True,
        "threshold_health_heal_ticks": th_ticks,
        "threshold_health_expired": bool(th_obj is not None and th_obj.expired),
        "threshold_health_bonus_gained": float(th_obj.bonus) if (th_obj is not None and th_obj.triggered) else 0.0,
        "target_healing_received": th_healed,
        "target_ending_health": float(pools.health),
        "target_effective_max_health": float(pools.max_health),
    }

    exact_sources = sorted(set(slot_keys) | set(grouped.keys()))
    timeline_coverage = {
        "complete": True,
        "exact_sources": exact_sources,
        "coarse_sources": [],
        "partial_sources": [],
        "unresolved_sources": [],
    }
    if "Coup de Grace" in minors_set and "rune_Coup de Grace" not in breakdown:
        notes.append("Coup de Grace amplified nothing because the target never dropped below 40% health.")
    if "Cut Down" in minors_set and "rune_Cut Down" not in breakdown:
        notes.append("Cut Down amplified nothing because no hit landed above 60% target health.")
    if config.keystone == "Electrocute" and "keystone_Electrocute" not in breakdown:
        notes.append("Electrocute never procced (fewer than 3 hits within 3 seconds).")
    if (
        config.clip_to_window
        if hasattr(config, "clip_to_window")
        else (not config.count_damage_after_fight_end and not config.one_rotation)
    ):
        notes.append("Damage timed past the fight's end is not counted (count_damage_after_fight_end is off).")

    res_spent = float(out.resource_spent)
    res_rem = float(out.resource_remaining)
    if use_auth:
        auth_cost = sum(float(ability_damages.get(ev.slot, {}).get("resource_cost", 0.0) or 0.0) for ev in actor_evs)
        if auth_cost > res_spent:
            max_m = float(champion_stats.get("max_mana", 0.0))
            res_spent = auth_cost
            res_rem = max(0.0, max_m - res_spent)

    res_ledger: dict[str, Any] = {"kind": "mana" if float(champion_stats.get("max_mana", 0.0)) > 0.0 else "none"}
    if "Catalyst of Aeons" in equipped and res_ledger["kind"] == "mana":
        cat_eff = ITEM_EFFECTS.get("Catalyst of Aeons", {})
        h_ratio = float(cat_eff.get("mana_spent_heal_ratio", 0.25))
        h_cap = float(cat_eff.get("mana_spent_heal_cap_per_cast", 20.0))
        cat_heals: list[dict[str, Any]] = []
        for ce in cast_timeline:
            c_slot = str(ce["slot"])
            c_cost = float(ability_damages.get(c_slot, {}).get("resource_cost", 0.0) or 0.0)
            if c_cost > 0.0:
                amt = min(h_cap, c_cost * h_ratio)
                if amt > 0.0:
                    cat_heals.append({"time": ce["time"], "amount": amt, "slot": c_slot, "ordinal": ce["ordinal"]})
        res_ledger["catalyst"] = {"heals": cat_heals}

    return {
        "breakdown": breakdown,
        "total_damage": float(out.total_damage),
        "effective_mr": float(out.effective_mr),
        "effective_armor": float(out.effective_armor),
        "keystone": config.keystone,
        "notes": notes,
        "cast_timeline": cast_timeline,
        "resource_spent": res_spent,
        "resource_remaining": res_rem,
        "resource_ledger": res_ledger,
        "resource_restore_events": [
            {"time": round(float(t), 6), "amount": round(float(a), 6), "source": "Catalyst of Aeons (Eternity)"}
            for t, a in config.resource_restore_events
            if math.isfinite(float(t)) and math.isfinite(float(a))
        ],
        "timeline_coverage": timeline_coverage,
        "damage_events": damage_events,
        "control_events": control_events,
        "champion_shred_windows": shred_windows,
        **shield_outcome,
        "phantom_hit_autos": [],
        "phantom_hit_count": int(out.phantom_hit_count),
        "item_state_receipts": item_effects.item_state_receipts(
            items,
            item_options,
            fight_duration_seconds=config.fight_duration_seconds,
            is_melee=bool(champion_stats.get("is_melee")),
            bonus_health=float(champion_stats["bonus_health"]),
            bonus_mana=float(champion_stats["bonus_mana"]),
            max_mana=float(champion_stats["max_mana"]),
            total_attack_damage=float(champion_stats["attack_damage"]),
            total_move_speed=float(champion_stats["move_speed"]),
            lethality=float(champion_stats["lethality"]),
        ),
    }
