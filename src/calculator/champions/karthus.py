import math
import re
from collections.abc import Mapping
from typing import Any

from ..ability_spec import DamagePart
from ..binary_roots import data_value, spell_object
from .engine import DEBUFF, SlotCtx, build_parser
from .module_helpers import ability_slot, clamp, ranked_slot
from .slot_entries import damage_entry
from .slot_extract import (ability_name, extract_cast_time, extract_cooldown, extract_named,)

_KARTHUS_W_SPELL = spell_object("Karthus", "KarthusWallOfPain")
_W_MR_REDUCTION_PERCENT = data_value(_KARTHUS_W_SPELL, "MagicResistShred")
_W_DEBUFF_DURATION = data_value(_KARTHUS_W_SPELL, "DebuffDuration")
_E_MAX_SELECTED_TICKS = 40

_Q_DETONATION_RANGE = re.compile(r"detonates after ([0-9.]+) seconds\s*[-\u2212\u2013]\s*([0-9.]+) seconds")
_E_TICK_INTERVAL = 0.25
_E_PULSE_SECONDS = 1.0
_R_CHANNEL_DURATION = 3.0

def _q_detonation_delay(ability: dict[str, Any]) -> float:
    for effect in ability["effects"]:
        found = _Q_DETONATION_RANGE.search(effect["description"])
        if found is not None:
            return float(found.group(2))
    raise KeyError("Karthus Q: no cached effect states its detonation range " "('detonates after X seconds - Y seconds')")

def _sequence_start(ctx: SlotCtx) -> float:
    return extract_cast_time(ctx.ability("W")) + extract_cast_time(ctx.ability("Q"))

@ranked_slot
def _wall_of_pain(ctx: SlotCtx, ability: dict[str, Any], rank: int) -> dict[str, Any] | None:
    entry = damage_entry(
        ability_name(ability),
        rank,
        extract_cooldown(ability, rank),
        0.0,
        "magic",
        parts=(),
        detail="Target crosses the wall before the damaging sequence",
    )
    if bool(ctx.option("wall_contact")):
        entry["target_debuff"] = {"mr_reduction_percent": _W_MR_REDUCTION_PERCENT, "duration": _W_DEBUFF_DURATION}
    else:
        entry["detail"] = "Wall cast, but the selected target does not cross it"
    return entry

_wall_of_pain.phase = DEBUFF

@ranked_slot
def _lay_waste(ctx: SlotCtx, ability: dict[str, Any], rank: int) -> dict[str, Any] | None:

    requested_isolated = bool(ctx.option("q_isolated"))
    roster_count = int(ctx.target_stat("roster_target_count"))
    isolated = requested_isolated and roster_count <= 1
    attribute = "Isolated Enhanced Damage" if isolated else "Magic Damage"
    raw = extract_named(ability, attribute, rank, ctx.stats, ctx.target)
    hit_time = _sequence_start(ctx) + _q_detonation_delay(ability)
    entry = damage_entry(ability_name(ability), rank, extract_cooldown(ability, rank), raw, "magic",)
    entry["parts"] = (DamagePart("magic", raw, time_offset=hit_time),)
    entry["detail"] = ("isolated double damage" if isolated else "shared-target damage; isolation disabled for a multi-target hit")
    return entry

def _defile_mana_per_second(ability: Mapping[str, Any], rank: int) -> float:
    return float((ability.get("cost") or {}) .get("modifiers", [{}])[0] .get("values", [0])[rank - 1])

def _defile_timed(ctx: SlotCtx, ability: dict[str, Any], rank: int) -> dict[str, Any]:
    per_tick = extract_named(ability, "Magic Damage Per Tick", rank, ctx.stats, ctx.target)
    per_second = extract_named(ability, "Damage Per Second", rank, ctx.stats, ctx.target)
    ticks_per_pulse = round(_E_PULSE_SECONDS / _E_TICK_INTERVAL)
    if not math.isclose(per_tick * ticks_per_pulse, per_second, rel_tol=1e-9, abs_tol=1e-6):
        raise ValueError(
            "Karthus E: the sourced 'Magic Damage Per Tick' x 4 no longer "
            "equals the sourced 'Damage Per Second' row - the 0.25s tick "
            "cadence pinned here has changed upstream"
        )
    haste = ctx.stat("ability_haste") + ctx.stat("basic_ability_haste")
    entry = damage_entry(ability_name(ability), rank, _E_PULSE_SECONDS * (100.0 + haste) / 100.0, per_second, "magic",)
    drain = _defile_mana_per_second(ability, rank)
    entry["parts"] = (DamagePart("magic", per_tick, count=ticks_per_pulse, time_offset=0.0, hit_interval=_E_TICK_INTERVAL,),)
    entry["resource_type"] = "MANA"
    entry["resource_cost"] = drain * _E_PULSE_SECONDS
    entry["dot_duration"] = _E_PULSE_SECONDS
    entry["dot_tick_interval"] = _E_TICK_INTERVAL
    entry["detail"] = (
        f"toggle as one-second pulses: 4 ticks at 0.25-second intervals, "
        f"{drain:g} mana per second until the shared pool runs dry"
    )
    return entry

@ranked_slot
def _defile(ctx: SlotCtx, ability: dict[str, Any], rank: int) -> dict[str, Any] | None:
    if ctx.options.get("fight_duration_seconds") is not None:
        return _defile_timed(ctx, ability, rank)

    requested = int(ctx.option("e_ticks"))
    ticks = int(clamp(float(requested), 0.0, float(_E_MAX_SELECTED_TICKS)))
    per_tick = extract_named(ability, "Magic Damage Per Tick", rank, ctx.stats, ctx.target)
    first_tick = _sequence_start(ctx)
    parts = tuple(DamagePart("magic", per_tick, time_offset=first_tick + index * _E_TICK_INTERVAL,) for index in range(ticks))
    active_seconds = max(0.0, (ticks - 1) * _E_TICK_INTERVAL)
    mana_per_second = _defile_mana_per_second(ability, rank)
    entry = damage_entry(ability_name(ability), rank, extract_cooldown(ability, rank), per_tick * ticks, "magic",)
    entry["parts"] = parts
    entry["resource_type"] = "MANA"
    entry["resource_cost"] = mana_per_second * active_seconds
    if active_seconds > 0:
        entry["dot_duration"] = active_seconds
    entry["detail"] = (f"{ticks} selected tick{'' if ticks == 1 else 's'} at 0.25-second intervals")
    return entry

@ranked_slot
def _requiem(ctx: SlotCtx, ability: dict[str, Any], rank: int) -> dict[str, Any] | None:
    raw = extract_named(ability, "Magic Damage", rank, ctx.stats, ctx.target)
    channelled = extract_cast_time(ability) + _R_CHANNEL_DURATION
    hit_time = _sequence_start(ctx) + channelled
    entry = damage_entry(ability_name(ability), rank, extract_cooldown(ability, rank), raw, "magic",)
    entry["parts"] = (DamagePart("magic", raw, time_offset=hit_time),)
    entry["cast_time"] = channelled
    entry["detail"] = "damage after the complete 3-second channel"
    return entry

CAST_ORDER = ("W", "Q", "E", "R")
CUSTOM_CAST_ORDER_REFUSAL = (
    "Karthus uses the certified alive-state W -> Q -> E -> R sequence so the "
    "wall reduction is established before damage."
)

@ability_slot("P")
def _death_defied(ctx: SlotCtx, ability: dict[str, Any]) -> dict[str, Any] | None:
    entry = damage_entry(ability_name(ability), ctx.level, 0.0, 0.0, "magic",)
    entry["parts"] = ()
    entry["detail"] = (
        "Post-death channel + Requiem: a death-only trigger the deterministic "
        "alive-state fight cannot enter (the main never dies in the model); "
        "priced at zero damage as a documented boundary. Requiem's damage is "
        "already the sourced R row when the alive-state sequence casts it."
    )
    return entry

SLOTS = {"W": _wall_of_pain, "Q": _lay_waste, "E": _defile, "R": _requiem, "P": _death_defied}

MODULE_CC = {"Q": "none", "E": "none", "R": "none", "P": "none", "W": "slow"}

parse_abilities = build_parser(SLOTS, "Karthus", cc_kinds=MODULE_CC)
