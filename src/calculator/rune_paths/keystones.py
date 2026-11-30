from collections.abc import Callable, Mapping
from types import MappingProxyType
from typing import Any

from ..ability_spec import Disposition, ZeroPolicy
from ..item_effects import DamageInputs
from ..rune_effects import (
    KeystoneAeryEffect, KeystoneAftershockEffect, KeystoneConquerorEffect, KeystoneDarkHarvestEffect, KeystoneDeathfireEffect,
    KeystoneFleetEffect, KeystoneGlacialEffect, KeystoneGraspEffect, KeystoneGuardianEffect, KeystoneHailOfBladesEffect,
    KeystoneLethalTempoEffect, KeystoneStormraiderEffect, RuneAbilityProcEffect, RuneEffect, RuneProcAmpEffect, RuneProcEffect,
    RuneValues, RuneWindowAmpEffect, adaptive_formula, breakdown_key, display_name, leveled_damage, no_damage_compiler,
    pure_adaptive_type, ratio_adaptive_type, required_cooldown_by_level, required_level_table, required_leveling,
    required_leveling_pair, required_pair, zero_receipts,
)

_UNPRICED_KEYSTONES: Mapping[str, tuple[Disposition, str, tuple[str, ...]]] = (
    MappingProxyType(
        {
            "Glacial Augment": (
                Disposition.STRUCTURAL_ZERO,
                "its zones slow, and the damage reduction they apply protects "
                "the holder's allies while explicitly excluding the holder",
                (),
            ),
            "Stormraider's Surge": (
                Disposition.STRUCTURAL_ZERO,
                "it grants movement speed and slow resist, neither of which "
                "the engine's damage model reads",
                (
                    "Stormraider's Surge's zero is exact only while the "
                    "holder owns no Swiftmarch, whose passive converts "
                    "movement speed into adaptive force "
                    "(item_effects.swiftmarch_adaptive_force); that coupling "
                    "is disclosed, not modeled.",
                ),
            ),
            "Guardian": (
                Disposition.WITHHELD,
                "it shields the holder or a guarded ally against incoming "
                "damage, and this fight priced no shield for it",
                (),
            ),
            "Aftershock": (
                Disposition.WITHHELD,
                "its shockwave fires only after the holder immobilizes a "
                "champion, and no reviewed crowd-control event landed in "
                "this fight",
                (
                    "Aftershock's bonus resistances are withheld with it and "
                    "are defensive besides: the pair engine prices outgoing "
                    "damage.",
                ),
            ),
            "Dark Harvest": (
                Disposition.WITHHELD,
                "its reap fires only against a champion below a share of "
                "maximum health, and the target never fell below it in this "
                "fight",
                ("Dark Harvest's soul count is unknowable in one fight and " "is priced at the souls the request declares.",),
            ),
        }
    )
)

def _unpriced_receipts(name: str) -> tuple[str, ...]:
    declaration = _UNPRICED_KEYSTONES.get(name)
    if declaration is None:
        return ()
    disposition, reason, disclosures = declaration
    return zero_receipts(name, ZeroPolicy(disposition, reason), disclosures)

def _compile_electrocute(entry: Mapping[str, Any]) -> RuneProcEffect:
    name = "Electrocute"
    effects = RuneValues(name, entry.get("effects", {}))
    formula = adaptive_formula(name, effects)
    top = RuneValues(name, entry)

    return RuneProcEffect(
        rune_name=name,
        breakdown_key=breakdown_key(name),
        display_name=display_name(name),
        stacks_required=int(effects.number("stacks_required")),
        stack_window_seconds=effects.number("stack_window_seconds"),
        cooldown_seconds=top.number("cooldown"),
        proc_delay_seconds=effects.number("proc_delay_seconds"),
        raw_damage=formula.price,
        damage_type=ratio_adaptive_type(formula.bonus_ad_ratio, formula.ap_ratio),
    )

def _compile_first_strike(entry: Mapping[str, Any]) -> RuneWindowAmpEffect:
    name = "First Strike"
    effects = RuneValues(name, entry.get("effects", {}))
    melee_ratio, ranged_ratio = required_pair(name, effects, "gold_conversion_ratios")
    return RuneWindowAmpEffect(
        rune_name=name,
        breakdown_key=breakdown_key(name),
        display_name=display_name(name),
        activation_gold=effects.number("flat_gold"),
        gold_conversion_melee=melee_ratio,
        gold_conversion_ranged=ranged_ratio,
    )

def _compile_press_the_attack(entry: Mapping[str, Any]) -> RuneProcAmpEffect:
    name = "Press the Attack"
    effects = RuneValues(name, entry.get("effects", {}))
    raw = leveled_damage(name, effects)
    top = RuneValues(name, entry)

    return RuneProcAmpEffect(
        rune_name=name,
        breakdown_key=breakdown_key(name),
        display_name=display_name(name),
        stacks_required=int(effects.number("max_stacks")),
        stack_duration_seconds=effects.number("stack_duration_seconds"),
        cooldown_seconds=top.number("cooldown"),
        raw_damage=raw,
        damage_type=pure_adaptive_type,
    )

ARCANE_COMET_ASSUMED_TRAVEL_DISTANCE = 375.0

def _distance_amp_ratio(name: str, scaling: Mapping[str, Any], distance: float) -> float:
    values = [float(value) for value in scaling["values"]]
    span_start, span_end = (float(value) for value in scaling["distance_range"])
    if len(values) < 2 or span_end <= span_start:
        raise KeyError(
            f"RUNE_EFFECTS[{name!r}] distance_scaling is degenerate — "
            "wiki parse degraded; check rune_parser and data/runes.json"
        )
    fraction = min(1.0, max(0.0, (distance - span_start) / (span_end - span_start)))
    position = fraction * (len(values) - 1)
    lower = int(position)
    upper = min(lower + 1, len(values) - 1)
    percent = values[lower] + (values[upper] - values[lower]) * (position - lower)
    return percent / 100.0

def _certify_comet_leveling_order(name: str, effects: "RuneValues", scaling: Mapping[str, Any]) -> None:
    leveling = effects.value("leveling")
    base_by_level = [float(value) for value in leveling[0]]
    span_end = float(scaling["distance_range"][1])
    full_amp = _distance_amp_ratio(name, scaling, span_end)
    max_by_level = [float(value) for value in leveling[1]] if len(leveling) > 1 else []
    if len(max_by_level) != len(base_by_level) or any(
        abs(max_value - base_value * (1.0 + full_amp)) > 1e-6
        for base_value, max_value in zip(base_by_level, max_by_level, strict=False)
    ):
        raise KeyError(
            f"RUNE_EFFECTS[{name!r}] leveling tables are not minimum then "
            "maximum-range damage (max = min × (1 + full amp)) — wiki parse "
            "degraded or description reordered; check data/runes.json"
        )

def _compile_arcane_comet(entry: Mapping[str, Any]) -> RuneAbilityProcEffect:
    name = "Arcane Comet"
    effects = RuneValues(name, entry.get("effects", {}))
    formula = adaptive_formula(name, effects)
    scaling = effects.value("distance_scaling")
    amp_ratio = _distance_amp_ratio(name, scaling, ARCANE_COMET_ASSUMED_TRAVEL_DISTANCE)
    _certify_comet_leveling_order(name, effects, scaling)

    def raw(inputs: DamageInputs) -> float:
        return formula.price(inputs) * (1.0 + amp_ratio)

    return RuneAbilityProcEffect(
        rune_name=name,
        breakdown_key=breakdown_key(name),
        display_name=display_name(name),
        cooldown_by_level=required_cooldown_by_level(name, entry),
        proc_delay_seconds=effects.number("proc_delay_seconds"),
        assumed_travel_distance=ARCANE_COMET_ASSUMED_TRAVEL_DISTANCE,
        distance_amp_ratio=amp_ratio,
        raw_damage=raw,
        damage_type=ratio_adaptive_type(formula.bonus_ad_ratio, formula.ap_ratio),
    )

def _compile_summon_aery(entry: Mapping[str, Any]) -> KeystoneAeryEffect:
    name = "Summon Aery"
    effects = RuneValues(name, entry.get("effects", {}))
    damage_by_level, shield_by_level = required_leveling_pair(name, effects, "damage and shield")
    bonus_ad_ratio = effects.number("bonus_ad_ratio")
    ap_ratio = effects.number("ap_ratio")

    return KeystoneAeryEffect(
        rune_name=name,
        breakdown_key=breakdown_key(name),
        display_name=display_name(name),
        damage_by_level=damage_by_level,
        shield_by_level=shield_by_level,
        bonus_ad_ratio=bonus_ad_ratio,
        ap_ratio=ap_ratio,
        damage_flight_seconds=effects.number("damage_flight_seconds"),
        shield_flight_seconds=effects.number("shield_flight_seconds"),
        shield_duration_seconds=effects.number("shield_duration_seconds"),
        linger_seconds=effects.number("linger_seconds"),
        damage_type=ratio_adaptive_type(bonus_ad_ratio, ap_ratio),
    )

def _compile_guardian(entry: Mapping[str, Any]) -> KeystoneGuardianEffect:
    name = "Guardian"
    effects = RuneValues(name, entry.get("effects", {}))
    threshold_by_level, shield_by_level = required_leveling_pair(name, effects, "threshold and shield")
    return KeystoneGuardianEffect(
        rune_name=name,
        breakdown_key=breakdown_key(name),
        display_name=display_name(name),
        threshold_by_level=threshold_by_level,
        shield_by_level=shield_by_level,
        cooldown_by_level=required_cooldown_by_level(name, entry),
        ap_ratio=effects.number("ap_ratio"),
        bonus_health_ratio=effects.number("bonus_health_ratio"),
        trigger_window_seconds=effects.number("trigger_window_seconds"),
        unpriced_receipts=_unpriced_receipts(name),
        shield_duration_seconds=effects.number("shield_duration_seconds"),
    )

def _compile_aftershock(entry: Mapping[str, Any]) -> KeystoneAftershockEffect:
    name = "Aftershock"
    effects = RuneValues(name, entry.get("effects", {}))
    cap_by_level, shockwave_by_level = required_leveling_pair(name, effects, "resistance cap and shockwave")
    return KeystoneAftershockEffect(
        rune_name=name,
        breakdown_key=breakdown_key(name),
        display_name=display_name(name),
        resistance_cap_by_level=cap_by_level,
        shockwave_damage_by_level=shockwave_by_level,
        cooldown_seconds=RuneValues(name, entry).number("cooldown"),
        flat_armor=effects.number("flat_armor"),
        flat_magic_resistance=effects.number("flat_magic_resistance"),
        bonus_armor_ratio=effects.number("bonus_armor_ratio"),
        bonus_magic_resistance_ratio=effects.number("bonus_magic_resistance_ratio"),
        bonus_health_ratio=effects.number("bonus_health_ratio"),
        duration_seconds=effects.number("resistance_duration_seconds"),
        shockwave_radius=effects.number("shockwave_radius"),
        unpriced_receipts=_unpriced_receipts(name),
    )

def _compile_grasp(entry: Mapping[str, Any]) -> KeystoneGraspEffect:
    name = "Grasp of the Undying"
    effects = RuneValues(name, entry.get("effects", {}))
    return KeystoneGraspEffect(
        rune_name=name,
        breakdown_key=breakdown_key(name),
        display_name=display_name(name),
        damage_melee_ranged_ratios=required_pair(name, effects, "grasp_damage_melee_ranged_ratios"),
        heal_melee_ranged_ratios=required_pair(name, effects, "grasp_heal_melee_ranged_ratios"),
        bonus_health_melee_ranged=required_pair(name, effects, "grasp_bonus_health_melee_ranged"),
        stack_cadence_seconds=effects.number("combat_stack_cadence_seconds"),
        stack_generation_seconds=effects.number("combat_stack_generation_seconds"),
        max_stacks=int(effects.number("max_stacks")),
        ready_window_seconds=effects.number("ready_window_seconds"),
    )

def _compile_hail_of_blades(entry: Mapping[str, Any]) -> KeystoneHailOfBladesEffect:
    name = "Hail of Blades"
    effects = RuneValues(name, entry.get("effects", {}))
    return KeystoneHailOfBladesEffect(
        rune_name=name,
        breakdown_key=breakdown_key(name),
        display_name=display_name(name),
        damage_by_level=tuple(required_leveling(name, effects)),
        bonus_ad_ratio=effects.number("bonus_ad_ratio"),
        ap_ratio=effects.number("ap_ratio"),
        bonus_attack_speed_melee_ranged=required_pair(name, effects, "hail_bonus_attack_speed_melee_ranged"),
        initial_stacks=int(effects.number("hail_initial_stacks")),
        stack_duration_seconds=effects.number("hail_stack_duration_seconds"),
        reset_stack_limit=int(effects.number("hail_reset_stack_limit")),
        cooldown_seconds=RuneValues(name, entry).number("cooldown"),
    )

def _compile_lethal_tempo(entry: Mapping[str, Any]) -> KeystoneLethalTempoEffect:
    name = "Lethal Tempo"
    effects = RuneValues(name, entry.get("effects", {}))

    def level_table(key: str) -> tuple[float, ...]:
        return tuple(required_level_table(name, effects, key))

    return KeystoneLethalTempoEffect(
        rune_name=name,
        breakdown_key=breakdown_key(name),
        display_name=display_name(name),
        bolt_damage_melee_by_level=level_table("lethal_tempo_bolt_damage_melee_by_level"),
        bolt_damage_ranged_by_level=level_table("lethal_tempo_bolt_damage_ranged_by_level"),
        attack_speed_percent_melee_ranged=required_pair(name, effects, "lethal_tempo_attack_speed_percent_melee_ranged"),
        bolt_damage_increase_ratio_melee_ranged=required_pair(name, effects, "lethal_tempo_bolt_damage_increase_ratio_melee_ranged"),
        max_stacks=int(effects.number("max_stacks")),
        stack_duration_seconds=effects.number("lethal_tempo_stack_duration_seconds"),
        expiry_step_seconds=effects.number("lethal_tempo_expiry_step_seconds"),
        damage_type=pure_adaptive_type,
    )

def _compile_glacial(entry: Mapping[str, Any]) -> KeystoneGlacialEffect:
    name = "Glacial Augment"
    effects = RuneValues(name, entry.get("effects", {}))
    return KeystoneGlacialEffect(
        rune_name=name,
        breakdown_key=breakdown_key(name),
        display_name=display_name(name),
        cooldown_seconds=RuneValues(name, entry).number("cooldown"),
        ray_count=int(effects.number("glacial_ray_count")),
        zone_radius_units=effects.number("glacial_zone_radius_units"),
        zone_width_units=effects.number("glacial_zone_width_units"),
        zone_base_duration_seconds=effects.number("glacial_zone_base_duration_seconds"),
        zone_duration_cc_ratio=effects.number("glacial_zone_duration_cc_ratio"),
        slow_base_ratio=effects.number("glacial_slow_base_ratio"),
        slow_bonus_ad_ratio_per_100=effects.number("glacial_slow_bonus_ad_ratio_per_100"),
        slow_ap_ratio_per_100=effects.number("glacial_slow_ap_ratio_per_100"),
        slow_heal_shield_ratio_per_10=effects.number("glacial_slow_heal_shield_ratio_per_10"),
        damage_reduction_ratio=effects.number("glacial_damage_reduction_ratio"),
        unpriced_receipts=_unpriced_receipts(name),
    )

def _compile_stormraider(entry: Mapping[str, Any]) -> KeystoneStormraiderEffect:
    name = "Stormraider's Surge"
    effects = RuneValues(name, entry.get("effects", {}))
    return KeystoneStormraiderEffect(
        rune_name=name,
        breakdown_key=breakdown_key(name),
        display_name=display_name(name),
        cooldown_by_level=required_cooldown_by_level(name, entry),
        damage_threshold_ratio=effects.number("stormraider_damage_threshold_ratio"),
        damage_window_seconds=effects.number("stormraider_damage_window_seconds"),
        bonus_move_speed_melee_ranged=required_pair(name, effects, "stormraider_bonus_move_speed_melee_ranged"),
        slow_resist_ratio=effects.number("stormraider_slow_resist_ratio"),
        unpriced_receipts=_unpriced_receipts(name),
        duration_seconds=effects.number("stormraider_duration_seconds"),
    )

def _compile_fleet(entry: Mapping[str, Any]) -> KeystoneFleetEffect:
    name = "Fleet Footwork"
    effects = RuneValues(name, entry.get("effects", {}))

    def level_table(key: str) -> tuple[float, ...]:
        return tuple(required_level_table(name, effects, key))

    return KeystoneFleetEffect(
        rune_name=name,
        breakdown_key=breakdown_key(name),
        display_name=display_name(name),
        heal_melee_by_level=level_table("fleet_heal_melee_by_level"),
        heal_ranged_by_level=level_table("fleet_heal_ranged_by_level"),
        bonus_ad_ratio_melee_ranged=required_pair(name, effects, "fleet_bonus_ad_ratio_melee_ranged"),
        ap_ratio_melee_ranged=required_pair(name, effects, "fleet_ap_ratio_melee_ranged"),
        bonus_move_speed_melee_ranged=required_pair(name, effects, "fleet_bonus_move_speed_melee_ranged"),
        minion_heal_effectiveness=effects.number("fleet_minion_heal_effectiveness"),
        charge_cap=int(effects.number("fleet_charge_cap")),
        move_speed_duration_seconds=effects.number("fleet_move_speed_duration_seconds"),
    )

def _compile_conqueror(entry: Mapping[str, Any]) -> KeystoneConquerorEffect:
    name = "Conqueror"
    effects = RuneValues(name, entry.get("effects", {}))

    def level_table(key: str) -> tuple[float, ...]:
        return tuple(required_level_table(name, effects, key))

    return KeystoneConquerorEffect(
        rune_name=name,
        breakdown_key=breakdown_key(name),
        display_name=display_name(name),
        adaptive_force_by_level=level_table("conqueror_adaptive_force_by_level"),
        adaptive_force_max_by_level=level_table("conqueror_adaptive_force_max_by_level"),
        max_stacks=int(effects.number("max_stacks")),
        stacks_per_application=int(effects.number("conqueror_stacks_per_application")),
        stack_duration_seconds=effects.number("conqueror_stack_duration_seconds"),
        cast_instance_interval_seconds=effects.number("conqueror_cast_instance_interval_seconds"),
        heal_melee_ranged_ratios=required_pair(name, effects, "conqueror_heal_melee_ranged_ratios"),
    )

def _compile_deathfire(entry: Mapping[str, Any]) -> KeystoneDeathfireEffect:
    name = "Deathfire Touch"
    effects = RuneValues(name, entry.get("effects", {}))

    leveling = effects.value("leveling")
    if not isinstance(leveling, list) or len(leveling) < 2:
        raise KeyError(
            f"RUNE_EFFECTS[{name!r}] 'leveling' must contain base and amplified "
            "20-level burn tables — wiki parse degraded; check rune_parser and "
            "data/runes.json"
        )
    tables: list[tuple[float, ...]] = []
    for index, values in enumerate(leveling[:2]):
        if not isinstance(values, list) or len(values) < 20:
            raise KeyError(
                f"RUNE_EFFECTS[{name!r}] 'leveling[{index}]' must cover 20 levels "
                "— wiki parse degraded; check rune_parser and data/runes.json"
            )
        tables.append(tuple(float(value) for value in values))

    duration_values = effects.value("deathfire_duration_seconds")
    if not isinstance(duration_values, Mapping):
        raise KeyError(
            f"RUNE_EFFECTS[{name!r}] is missing typed burn duration categories "
            "— wiki parse degraded; check rune_parser and data/runes.json"
        )
    required_categories = ("spell_damage", "area_damage", "persistent_damage", "persistent_area_damage", "pet_damage",)
    durations: dict[str, float] = {}
    for category in required_categories:
        if category not in duration_values:
            raise KeyError(
                f"RUNE_EFFECTS[{name!r}] is missing burn duration {category!r} "
                "— wiki parse degraded; check rune_parser and data/runes.json"
            )
        durations[category] = float(duration_values[category])

    return KeystoneDeathfireEffect(
        rune_name=name,
        breakdown_key=breakdown_key(name),
        display_name=display_name(name),
        damage_by_level=tables[0],
        amplified_damage_by_level=tables[1],
        bonus_ad_ratios_by_state=required_pair(name, effects, "deathfire_bonus_ad_ratios_by_state"),
        ap_ratios_by_state=required_pair(name, effects, "deathfire_ap_ratios_by_state"),
        tick_interval_seconds=effects.number("deathfire_tick_interval_seconds"),
        amp_delay_seconds=effects.number("deathfire_amp_delay_seconds"),
        amp_ratio=effects.number("deathfire_amp_ratio"),
        duration_by_category=durations,
    )

def _compile_dark_harvest(entry: Mapping[str, Any]) -> KeystoneDarkHarvestEffect:
    name = "Dark Harvest"
    effects = RuneValues(name, entry.get("effects", {}))
    top = RuneValues(name, entry)
    bonus_ad_ratio, ap_ratio = effects.numbers("bonus_ad_ratio", "ap_ratio")
    return KeystoneDarkHarvestEffect(
        rune_name=name,
        breakdown_key=breakdown_key(name),
        display_name=display_name(name),
        cooldown_seconds=top.number("cooldown"),
        health_threshold_ratio=effects.number("health_threshold_ratio"),
        base_damage=effects.number("base_damage"),
        soul_damage=effects.number("soul_damage"),
        bonus_ad_ratio=bonus_ad_ratio,
        ap_ratio=ap_ratio,
        proc_delay_seconds=effects.number("proc_delay_seconds"),
        takedown_reset_seconds=effects.number("takedown_reset_seconds"),
        unpriced_receipts=_unpriced_receipts(name),
        damage_type=ratio_adaptive_type(bonus_ad_ratio, ap_ratio),
    )

NO_DAMAGE: Mapping[str, tuple[Disposition, str, tuple[str, ...]]] = {
    "Unsealed Spellbook": (
        Disposition.STRUCTURAL_ZERO,
        "it swaps summoner spells out of combat: the holder picks the "
        "equipped and swapped spells, each summoner spell has its own "
        "effect, and no source states a combat number for the rune itself",
        (),
    ),
}

COMPILERS: dict[str, Callable[[Mapping[str, Any]], RuneEffect]] = {
    "Electrocute": _compile_electrocute,
    "First Strike": _compile_first_strike,
    "Press the Attack": _compile_press_the_attack,
    "Arcane Comet": _compile_arcane_comet,
    "Summon Aery": _compile_summon_aery,
    "Guardian": _compile_guardian,
    "Aftershock": _compile_aftershock,
    "Grasp of the Undying": _compile_grasp,
    "Hail of Blades": _compile_hail_of_blades,
    "Lethal Tempo": _compile_lethal_tempo,
    "Glacial Augment": _compile_glacial,
    "Stormraider's Surge": _compile_stormraider,
    "Fleet Footwork": _compile_fleet,
    "Conqueror": _compile_conqueror,
    "Deathfire Touch": _compile_deathfire,
    "Dark Harvest": _compile_dark_harvest,
    **{name: no_damage_compiler(name, *declaration) for name, declaration in NO_DAMAGE.items()},
}
