import math
from typing import Any

from ..ability_spec import DamagePart
from ..binary_roots import (data_value, missile_movement_field, spell_object, uniform_spell_field,)
from ..stat_formulas import effective_cooldown
from .contract_vocabulary import coverage
from .engine import SlotCtx, build_parser
from .module_helpers import clamp, no_damage_slot, ranked_slot
from .slot_cc import CC_PER_PART
from .slot_entries import damage_entry
from .slot_extract import (ability_name, extract_cast_time, extract_cooldown, extract_named, extract_resource_cost,)

_W_ERUPTION_DELAY = 0.792
_TALIYAH_E_SPELL = spell_object("Taliyah", "TaliyahE")
_E_ROW_INTERVAL = data_value(_TALIYAH_E_SPELL, "DelayBetweenRows")
_E_DETONATION_MULTIPLIERS = (1.0, 0.75, 0.5, 0.25)
_Q_NORMAL_LAUNCH_OFFSETS = (0.25, 0.75, 1.25, 1.5, 1.75)
_TALIYAH_Q_MISSILE = spell_object("Taliyah", "TaliyahQMis")
_Q_NORMAL_INITIAL_SPEED = uniform_spell_field(_TALIYAH_Q_MISSILE, "missileSpeed")
_Q_NORMAL_DECELERATION = -missile_movement_field(_TALIYAH_Q_MISSILE, "mAcceleration")
_Q_NORMAL_MIN_SPEED = missile_movement_field(_TALIYAH_Q_MISSILE, "mMinSpeed")
_Q_WORKED_SPEED = 2000.0
_Q_ORIGIN_OFFSET = 50.0
_TALIYAH_Q_SPELL = spell_object("Taliyah", "TaliyahQ")
_Q_MAX_RANGE = uniform_spell_field(_TALIYAH_Q_SPELL, "castRange")
_Q_WORKED_COST = data_value(_TALIYAH_Q_SPELL, "BigRockManaCost")
_Q_WORKED_COOLDOWN_MULTIPLIER = data_value(_TALIYAH_Q_SPELL, "WorkedGroundCDR")
_Q_WORKED_MINIMUM_COOLDOWN = data_value(_TALIYAH_Q_SPELL, "MinimumWorkedGroundCD")

def _cast_start(ctx: SlotCtx, *before: str) -> float:
    return sum((extract_cast_time(ctx.ability(slot)) for slot in before), 0.0)

def _normal_projectile_time(distance: float) -> float:
    travel = max(0.0, distance - _Q_ORIGIN_OFFSET)
    speed, floor, slowing = (_Q_NORMAL_INITIAL_SPEED, _Q_NORMAL_MIN_SPEED, _Q_NORMAL_DECELERATION,)
    slowing_distance = (speed**2 - floor**2) / (2.0 * slowing)
    if travel > slowing_distance:
        return (speed - floor) / slowing + (travel - slowing_distance) / floor
    return (speed - math.sqrt(speed**2 - 2.0 * slowing * travel)) / slowing

def _worked_travel_time(distance: float) -> float:
    return max(0.0, distance - _Q_ORIGIN_OFFSET) / _Q_WORKED_SPEED

def _boulder_damage(ctx: SlotCtx, ability: dict, rank: int) -> tuple[float, bool]:
    primary = int(ctx.target_stat("roster_target_index")) == 0
    attribute = "Empowered Damage" if primary else "Secondary Target Damage"
    return extract_named(ability, attribute, rank, ctx.stats, ctx.target), primary

def _volley_parts(ctx: SlotCtx, ability: dict, rank: int, distance: float, *, start: float) -> tuple[DamagePart, ...]:
    first = extract_named(ability, "Magic Damage", rank, ctx.stats, ctx.target)
    reduced = extract_named(ability, "Reduced Damage", rank, ctx.stats, ctx.target)
    travel = _normal_projectile_time(distance)
    return tuple(
        DamagePart("magic", first if index == 0 else reduced, time_offset=start + launch + travel, cc_kind="none",)
        for index, launch in enumerate(_Q_NORMAL_LAUNCH_OFFSETS)
    )

def _timed_cast_starts(duration: float, fresh_cd: float, worked_cd: float, *, cast_time: float) -> list[float]:
    starts = [0.0]
    start = cast_time + fresh_cd
    while start <= duration:
        starts.append(start)
        start += cast_time + worked_cd
    return starts

def _timed_threaded_volley(ctx: SlotCtx, ability: dict, rank: int, distance: float, *, duration: float) -> dict[str, Any]:
    haste = ctx.stat("ability_haste") + ctx.stat("basic_ability_haste")
    base_cd = extract_cooldown(ability, rank)
    cast_time = extract_cast_time(ability)
    starts = _timed_cast_starts(
        duration,
        effective_cooldown(base_cd, haste),
        effective_cooldown(max(_Q_WORKED_MINIMUM_COOLDOWN, base_cd * _Q_WORKED_COOLDOWN_MULTIPLIER,), haste,),
        cast_time=cast_time,
    )
    boulder, primary = _boulder_damage(ctx, ability, rank)
    boulder_travel = _worked_travel_time(distance)
    parts = _volley_parts(ctx, ability, rank, distance, start=starts[0]) + tuple(
        DamagePart("magic", boulder, time_offset=start + cast_time + boulder_travel, cc_kind="slow",)
        for start in starts[1:]
    )
    boulders = len(starts) - 1
    entry = damage_entry(ability_name(ability), rank, 0.0, sum(part.amount for part in parts), "magic",)
    entry["parts"] = parts
    entry["cast_instances"] = len(starts)
    entry["resource_type"] = "MANA"
    entry["resource_cost"] = (extract_resource_cost(ability, rank, ctx.level) + _Q_WORKED_COST * boulders)
    entry["detail"] = (
        f"Fresh volley then {boulders} Worked Ground boulder"
        f"{'' if boulders == 1 else 's'} on the "
        f"{'primary' if primary else 'secondary'} target over {duration:g}s"
    )
    return entry

@ranked_slot
def _threaded_volley(ctx: SlotCtx, ability: dict[str, Any], rank: int) -> dict[str, Any] | None:

    ground = str(ctx.option("q_ground"))
    if ground not in {"normal", "worked"}:
        raise ValueError("Taliyah q_ground must be normal or worked")
    distance = clamp(float(ctx.option("q_target_distance")), 0.0, _Q_MAX_RANGE)

    duration = ctx.options.get("fight_duration_seconds")
    if duration is not None:
        return _timed_threaded_volley(ctx, ability, rank, distance, duration=float(duration))

    q_start = _cast_start(ctx, "E", "W")
    if ground == "worked":
        raw, primary = _boulder_damage(ctx, ability, rank)
        hit_time = q_start + extract_cast_time(ability) + _worked_travel_time(distance)
        entry = damage_entry(
            ability_name(ability),
            rank,
            max(_Q_WORKED_MINIMUM_COOLDOWN, extract_cooldown(ability, rank) * _Q_WORKED_COOLDOWN_MULTIPLIER,),
            raw,
            "magic",
        )
        entry["parts"] = (DamagePart("magic", raw, time_offset=hit_time, cc_kind="slow"),)
        entry["resource_type"] = "MANA"
        entry["resource_cost"] = _Q_WORKED_COST
        target_label = "primary" if primary else "secondary"
        entry["detail"] = (f"Worked Ground boulder on the {target_label} target at {distance:g} range")
        return entry

    parts = _volley_parts(ctx, ability, rank, distance, start=q_start)
    total = parts[0].amount + 4.0 * parts[1].amount
    entry = damage_entry(ability_name(ability), rank, extract_cooldown(ability, rank), total, "magic",)
    entry["parts"] = parts
    entry["detail"] = (f"5 shards on one target at {distance:g} range; later shards deal 40%")
    return entry

_seismic_shove = no_damage_slot("Knockback used to trigger the selected E stones")

@ranked_slot
def _unraveled_earth(ctx: SlotCtx, ability: dict[str, Any], rank: int) -> dict[str, Any] | None:

    requested = int(ctx.option("e_detonations"))
    detonations = int(clamp(float(requested), 0.0, 4.0))
    initial = extract_named(ability, "Magic Damage", rank, ctx.stats, ctx.target)
    detonation = extract_named(ability, "Detonation Magic Damage", rank, ctx.stats, ctx.target)
    first_detonation = _cast_start(ctx, "E") + _W_ERUPTION_DELAY
    parts = [DamagePart("magic", initial, time_offset=_cast_start(ctx), cc_kind="slow")]
    parts.extend(
        DamagePart("magic", detonation * multiplier, time_offset=first_detonation + index * _E_ROW_INTERVAL, cc_kind="stun",)
        for index, multiplier in enumerate(_E_DETONATION_MULTIPLIERS[:detonations])
    )
    total = sum(part.amount for part in parts)
    entry = damage_entry(ability_name(ability), rank, extract_cooldown(ability, rank), total, "magic",)
    entry["parts"] = tuple(parts)
    entry["detail"] = (f"initial eruption + {detonations} stone detonation" f"{'' if detonations == 1 else 's'}")
    return entry

CAST_ORDER = ("E", "W", "Q")
CUSTOM_CAST_ORDER_REFUSAL = (
    "Taliyah uses the certified E -> W -> Q sequence so Seismic Shove can "
    "detonate the selected number of stones."
)

_rock_surfing = no_damage_slot(
    "Innate: 10% / 15% / 25% / 40% (based on level) bonus movement "
    "speed near terrain — self movement state with no damage "
    "instance, and it is suppressed while casting or in champion "
    "combat."
)

_weavers_wall = no_damage_slot(
    "Terrain wall plus a knockback on champions hit: no damage row "
    "exists in the slot, and the knockback has no sourced duration "
    "attribute to author a control event from."
)

SLOTS = {"E": _unraveled_earth, "W": _seismic_shove, "Q": _threaded_volley, "P": _rock_surfing, "R": _weavers_wall}

MODULE_CC = {"Q": CC_PER_PART, "W": "knockback", "E": CC_PER_PART, "P": "none", "R": "knockback"}

parse_abilities = build_parser(SLOTS, "Taliyah", cc_kinds=MODULE_CC)

MODULE_COVERAGE = coverage(no_damage="PR")
