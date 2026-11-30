from collections.abc import Mapping
from dataclasses import replace
from typing import Any

from ..ability_spec import DamagePart
from ..binary_roots import data_value, spell_object
from ..stat_formulas import calculate_attack_speed
from .contract_vocabulary import coverage
from .engine import SlotCtx, build_parser
from .module_helpers import no_damage_slot, ranked_slot
from .scaling import is_flat_unit, resolve_scaling
from .slot_entries import attach_self_shield, damage_entry, support_cast
from .slot_extract import (ability_name, extract_cooldown, extract_named, find_named_leveling,)

_SHEN_Q_SPELL = spell_object("Shen", "ShenQ")
_SHEN_E_SPELL = spell_object("Shen", "ShenE")
_Q_ATTACKS = int(data_value(_SHEN_Q_SPELL, "NumEnhancedAttacks"))
_Q_ENHANCED_BONUS_ATTACK_SPEED = data_value(_SHEN_Q_SPELL, "SteroidAS")
_E_BASE_SPEED = data_value(_SHEN_E_SPELL, "DashBonusSpeed")
_P_SHIELD_DURATION_SECONDS = data_value(spell_object("Shen", "ShenPassive"), "ShieldDuration")

def _named_level_rank_damage(ctx: SlotCtx, ability: Mapping[str, Any], attribute: str, rank: int,) -> float:
    for effect in ability.get("effects", []):
        for leveling in effect.get("leveling", []):
            if leveling.get("attribute") != attribute:
                continue
            total = 0.0
            for modifier in leveling.get("modifiers", []):
                values = modifier.get("values", [])
                units = modifier.get("units", [])
                if not values:
                    continue
                index = ctx.level - 1 if len(values) >= 18 else rank - 1
                index = min(max(index, 0), len(values) - 1)
                value = float(values[index])
                unit = units[index] if index < len(units) else ""
                total += (value if is_flat_unit(unit) else resolve_scaling(unit, value, ctx.stats, ctx.target))
            return total
    raise ValueError(f"Shen Q attribute {attribute!r} is unavailable")

def _ki_barrier_shield_amount(ctx: SlotCtx) -> float:
    ability = ctx.ability("P")
    if ability is None:
        raise ValueError("Shen P (Ki Barrier) ability data is unavailable")
    leveling = find_named_leveling(ability, "Shield")
    if leveling is None:
        raise ValueError("Shen P (Ki Barrier): the cached P entry has no 'Shield' " "leveling row for its self-shield amount")
    total = 0.0
    for modifier in leveling.get("modifiers", []):
        values = modifier.get("values", [])
        units = modifier.get("units", [])
        if not values:
            continue
        index = min(max(ctx.level - 1, 0), len(values) - 1)
        value = float(values[index])
        unit = units[index] if index < len(units) else ""
        total += (value if is_flat_unit(unit) else resolve_scaling(unit, value, ctx.stats, ctx.target))
    return total

def _energy_restore(level: int) -> float:
    if level >= 12:
        return 50.0
    if level >= 4:
        return 40.0
    return 30.0

@ranked_slot
def _twilight_assault(ctx: SlotCtx, ability: dict[str, Any], rank: int) -> dict[str, Any] | None:

    hits = min(_Q_ATTACKS, max(0, int(ctx.options.get("q_attacks_landed", _Q_ATTACKS))),)
    enhanced = bool(ctx.option("q_spirit_blade_hit"))
    attribute = "Increased Bonus Damage" if enhanced else "Bonus Magic Damage"
    per_hit = _named_level_rank_damage(ctx, ability, attribute, rank)
    baseline_target_health = float(ctx.target_stat("target_max_health"))
    if baseline_target_health > 0.0:
        flat_ctx = replace(ctx, target={**ctx.target, "target_max_health": 0.0},)
        flat_component = _named_level_rank_damage(flat_ctx, ability, attribute, rank)
        target_health_ratio = max(0.0, (per_hit - flat_component) / baseline_target_health)
    else:
        flat_component = per_hit
        target_health_ratio = 0.0

    def target_health_damage(_missing_ratio: float, live_target_max_health: float | None = None,) -> float:
        live_max = (baseline_target_health if live_target_max_health is None else live_target_max_health)
        return flat_component + live_max * target_health_ratio

    cooldown = extract_cooldown(ability, rank)
    entry = damage_entry(ability_name(ability), rank, cooldown, per_hit * hits, "magic",)
    entry["parts"] = ()
    entry["target_max_health_sensitive"] = True
    entry["resource_restore"] = _energy_restore(ctx.level) * hits
    entry["detail"] = (f"{hits} {'enhanced' if enhanced else 'normal'} empowered attack" f"{'' if hits == 1 else 's'}")
    if hits:
        attack_speed = ctx.stat("attack_speed")
        if enhanced:
            attack_speed = calculate_attack_speed(attack_speed, ctx.stat("attack_speed_ratio"), _Q_ENHANCED_BONUS_ATTACK_SPEED,)
        first_delay = float(ctx.option("q_first_attack_delay"))
        interval = 1.0 / attack_speed if attack_speed > 0 else 0.0
        entry["parts"] = (
            DamagePart(
                "magic",
                per_hit,
                count=hits,
                hp_scaled_damage=target_health_damage,
                time_offset=first_delay,
                hit_interval=interval if hits > 1 else None,
            ),
        )
        entry["empowers_next_auto"] = {"hits": hits, "authored_timing": {"first_attack_delay": first_delay, "attack_interval": interval}}
    return entry

@ranked_slot
def _shadow_dash(ctx: SlotCtx, ability: dict[str, Any], rank: int) -> dict[str, Any] | None:

    distance = min(600.0, max(300.0, float(ctx.option("e_dash_distance"))))
    speed = _E_BASE_SPEED + ctx.stat("move_speed")
    travel = distance / speed if speed > 0 else 0.0
    total = extract_named(ability, "Physical Damage", rank, ctx.stats, ctx.target)
    entry = damage_entry(ability_name(ability), rank, extract_cooldown(ability, rank) + travel, total, "physical",)
    entry["parts"] = (DamagePart("physical", total, time_offset=travel),)
    entry["resource_restore"] = _energy_restore(ctx.level)
    entry["detail"] = f"champion hit after {travel:.2f}s dash"
    shield = _ki_barrier_shield_amount(ctx)
    return attach_self_shield(
        entry,
        amount=shield,
        duration=_P_SHIELD_DURATION_SECONDS,
        source="Ki Barrier",
        detail=(
            f"{entry['detail']}; Ki Barrier (P) also shields Shen for "
            f"{shield:g} for {_P_SHIELD_DURATION_SECONDS:g}s once the dash "
            "ends (sourced per-level base + 13% bonus health; the 11s flat "
            "cooldown caps this at one grant per one-rotation fight)"
        ),
    )

_spirits_refuge = no_damage_slot(
    "Spirit's Refuge primes a protective zone that blocks all "
    "non-turret basic attacks (and basic-damage abilities) hitting "
    "Shen or allied champions inside it for 1.75s; the cached W "
    "entry carries no damage/heal/shield leveling row at all "
    "(data/champions.json Shen W). This engine's attack-block "
    "defense convention (interaction_effects.py's "
    "ProjectileDefense.blocks_basic_attacks, used by Jax's Counter "
    "Strike and Fiora's Riposte) lives on the defender side of a "
    "champion-vs-champion interaction, not in a champion's own "
    "outgoing SLOTS map, so the zone is priced as an explicit "
    "zero-HP-number state rather than left silently absent."
)

CAST_ORDER = ["E", "Q", "R"]
SLOTS = {
    "E": _shadow_dash,
    "Q": _twilight_assault,
    "W": _spirits_refuge,
    "R": support_cast(
        default_name="Stand United",
        detail="Ally shield (sourced by the support scanner) at its "
        "sourced floor; the 0-60% missing-health increase and the "
        "3-second channel's teleport are not modeled.",
    ),
}

MODULE_CC = {"E": "taunt", "Q": "slow", "W": "none", "R": "none"}

parse_abilities = build_parser(SLOTS, "Shen", cc_kinds=MODULE_CC)

MODULE_COVERAGE = coverage(no_damage="W")
COVERAGE_CHANNELS = {"P": ("self_shield_events",)}
