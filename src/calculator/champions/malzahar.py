from __future__ import annotations

from functools import partial
from typing import Any

from ..binary_roots import data_value, spell_object
from ..stat_formulas import growth_multiplier
from .contract_vocabulary import coverage
from .engine import SlotCtx
from .inputs import champion_stat
from .module_helpers import named_damage, ranked_slot
from .packet_module import build_packet_module
from .slot_control import with_control
from .slot_entries import damage_entry, fixed_count_pet_row
from .slot_extract import (ability_name, extract_cooldown, extract_value, find_named_leveling,)

_MALZAHAR_E_SPELL = spell_object("Malzahar", "MalzaharE")
_MALZAHAR_R_SPELL = spell_object("Malzahar", "MalzaharR")
_E_DURATION = data_value(_MALZAHAR_E_SPELL, "Duration")
_E_TICK_INTERVAL = data_value(_MALZAHAR_E_SPELL, "SecondsPerTick")
_E_TICKS = int(_E_DURATION / _E_TICK_INTERVAL)
_R_DURATION = data_value(_MALZAHAR_R_SPELL, "SuppressDuration")
_R_TICKS = int(data_value(_MALZAHAR_R_SPELL, "BeamDamageTicks"))
_R_TICK_INTERVAL = _R_DURATION / _R_TICKS

_VOIDLING_AS_BASE = 0.665
_VOIDLING_AS_GROWTH = 0.02
_VOIDLING_SUMMON_DELAY = data_value(spell_object("Malzahar", "MalzaharW"), "SummonDelay")
_VOIDLING_SUMMON_STAGGER = 0.5
_VOIDLING_DEFAULT_WINDOW = 5.0
_VOIDLING_MAX_ATTACKS_PER_UNIT = 40
_VOIDLING_ATTACK_ATTR = "Magic Damage"

def _voidling_attack_speed(level: int) -> float:
    return _VOIDLING_AS_BASE * (1.0 + _VOIDLING_AS_GROWTH * (level - 1) * growth_multiplier(level))

def _voidling_attack_damage(ability: dict[str, Any], level: int, w_rank: int, stats: dict[str, float],) -> float:
    leveling = find_named_leveling(ability, _VOIDLING_ATTACK_ATTR)
    if leveling is None:
        raise ValueError(
            "Malzahar W: 'Magic Damage' leveling entry is missing from "
            "the ability JSON — cannot compute voidling attack damage"
        )
    flat_level = extract_value(ability, _VOIDLING_ATTACK_ATTR, level, 0)
    flat_rank = extract_value(ability, _VOIDLING_ATTACK_ATTR, w_rank, 1)
    bad_ratio = extract_value(ability, _VOIDLING_ATTACK_ATTR, w_rank, 2)
    ap_ratio = extract_value(ability, _VOIDLING_ATTACK_ATTR, w_rank, 3)
    return (
        flat_level
        + flat_rank
        + bad_ratio / 100.0 * champion_stat(stats, "bonus_attack_damage")
        + ap_ratio / 100.0 * champion_stat(stats, "ability_power")
    )

@ranked_slot
def _void_swarm(ctx: SlotCtx, ability: dict[str, Any], w_rank: int) -> dict[str, Any] | None:
    if ctx.option("auto_attacks_only"):
        return None

    count = min(max(int(ctx.option("voidling_count")), 2), 4)
    per_attack = _voidling_attack_damage(ability, ctx.level, w_rank, ctx.stats)
    interval = 1.0 / _voidling_attack_speed(ctx.level)
    window = float(ctx.options.get("fight_duration_seconds", _VOIDLING_DEFAULT_WINDOW))
    requested = ctx.options.get("voidling_attacks")
    attack_times: list[float] = []
    for index in range(count):
        summon_time = _VOIDLING_SUMMON_DELAY + _VOIDLING_SUMMON_STAGGER * index
        if requested is None:
            per_unit = int((window - summon_time) // interval)
            per_unit = max(0, per_unit)
        else:
            per_unit = min(max(int(requested), 0), _VOIDLING_MAX_ATTACKS_PER_UNIT)
        attack_times.extend(summon_time + (n + 1) * interval for n in range(per_unit))
    total_attacks = len(attack_times)
    if total_attacks > 0:
        ctx.results["voidling_attacks"] = fixed_count_pet_row(
            "Voidling Attacks",
            "magic",
            per_attack,
            attack_times,
            detail=(f"{count} Voidling(s), {total_attacks} attack(s) total at " f"{per_attack:.2f} magic each ({interval:.2f}s cadence)"),
        )

    return damage_entry(
        ability_name(ability),
        w_rank,
        extract_cooldown(ability, w_rank),
        0.0,
        "magic",
        parts=(),
        detail=(f"Summons {count} Voidling(s); their attacks are priced on the " "voidling_attacks row."),
    )

_malefic_visions = named_damage(
    "Total Magic Damage",
    "magic",
    ticks=_E_TICKS,
    time_offset=_E_TICK_INTERVAL,
    hit_interval=_E_TICK_INTERVAL,
    dot_duration=_E_DURATION,
)

_nether_grasp = named_damage(
    "Total Magic Damage",
    "magic",
    ticks=_R_TICKS,
    time_offset=_R_TICK_INTERVAL,
    hit_interval=_R_TICK_INTERVAL,
    dot_duration=_R_DURATION,
)

PACKET_SHA256 = "e1c6fe3b8c168990c3791edc8d20ed60157d8670ebf0d4ad1be01494bab33e8b"

_Q_PORTAL_SECONDS = data_value(spell_object("Malzahar", "MalzaharQ"), "DelayPostCast")

MODULE_CC = {"Q": "silence", "E": "none", "R": "suppression", "P": "none", "W": "none"}

parse_abilities, SLOTS, ASSUMPTIONS, SOURCES, OPTIONS = build_packet_module(
    "Malzahar",
    PACKET_SHA256,
    packet_part_timings={"Q": {"time_offset": _Q_PORTAL_SECONDS}},
    slot_parsers={"W": _void_swarm, "E": _malefic_visions, "R": _nether_grasp},
    slot_wrappers={"Q": partial(with_control, duration_attr="Silence Duration")},
    cc_kinds=MODULE_CC,
)

MODULE_COVERAGE = coverage(no_damage="P")
