from typing import Any

from ..ability_spec import DamagePart
from .engine import BUFF, ONHIT, SlotCtx
from .module_helpers import ability_slot, ranked_slot
from .packet_module import build_packet_module
from .slot_entries import damage_entry, on_hit_entry
from .slot_extract import (PER_LEVEL_SCALING, ability_name, extract_cooldown, extract_named, extract_value, find_named_leveling,)
from .stat_grants import attack_speed_steroid

_LOVE_TAP_LEVEL1_AD_RATIO = 0.5
_LOVE_TAP_BREAKPOINT_LEVELS = (4, 7, 9, 11, 13, 20, 25, 30)
_LOVE_TAP_BREAKPOINT_STEP = 0.1

def _love_tap_tier(level: int) -> int:
    return sum(1 for threshold in _LOVE_TAP_BREAKPOINT_LEVELS if level >= threshold)

def _love_tap_ad_ratio(ctx: SlotCtx, ability: dict[str, Any]) -> float:
    tier = _love_tap_tier(ctx.level)
    ratio = _LOVE_TAP_LEVEL1_AD_RATIO + _LOVE_TAP_BREAKPOINT_STEP * tier

    leveling = find_named_leveling(ability, PER_LEVEL_SCALING, occurrence=0)
    modifiers = (leveling or {}).get("modifiers") or []
    values = list(modifiers[0].get("values") or []) if modifiers else []
    if not values:
        raise ValueError(
            "Miss Fortune P (Love Tap) is missing its cached "
            f"{PER_LEVEL_SCALING!r} row; the bonus-damage "
            "coefficient cannot be sourced"
        )
    if tier < len(values):
        cached = float(values[tier]) / 100.0
        if abs(cached - ratio) > 1e-9:
            raise ValueError(
                "Miss Fortune P (Love Tap) coefficient drifted: game file "
                f"gives {ratio:.6g} x AD at level {ctx.level}, cached wiki "
                f"{PER_LEVEL_SCALING!r} tier {tier} gives {cached:.6g}"
            )
    return ratio

_STRUT_ACTIVE_SECONDS = 4.0

@ranked_slot
def _bullet_time(ctx: SlotCtx, ability: dict[str, Any], rank: int) -> dict[str, Any] | None:

    per_wave = extract_named(ability, "Physical Damage per Wave", rank, ctx.stats, ctx.target)
    waves = max(1, int(extract_value(ability, "Total Waves", rank)))
    interval = extract_value(ability, "Wave Interval Time", rank)
    total = per_wave * waves
    entry = damage_entry(ability_name(ability), rank, extract_cooldown(ability, rank), total, "physical",)
    entry["parts"] = (DamagePart("physical", per_wave, count=waves, time_offset=0.0, hit_interval=interval,),)
    entry["dot_duration"] = waves * interval
    entry["detail"] = (
        f"{waves} sourced waves of {per_wave:.6g} physical damage "
        f"(per-wave x{waves} == the wiki Maximum Total Physical Damage "
        "row at ranks 1 and 3; the rank-2 display 500 vs 480 is a wiki "
        "rounding artifact)"
    )
    return entry

@ability_slot()
def _love_tap(ctx: SlotCtx, ability: dict[str, Any]) -> dict[str, Any] | None:
    ratio = _love_tap_ad_ratio(ctx, ability)
    per_tap = ratio * ctx.stat("attack_damage")
    if per_tap <= 0:
        return None

    taps = max(0, int(ctx.option("p_procs")))
    entry = on_hit_entry(ability_name(ability), per_tap, "physical")
    entry["on_hit"]["max_procs"] = taps
    entry["detail"] = (
        f"{taps} Love Tap(s) of {per_tap:.2f} physical damage "
        f"({ratio:.0%} of total AD at level {ctx.level}); the mark expires "
        "only on attacking a NEW enemy, so a duel eats one tap unless the "
        "player tags another target"
    )
    return entry

_love_tap.phase = ONHIT

@ranked_slot
def _strut(ctx: SlotCtx, ability: dict[str, Any], rank: int) -> dict[str, Any] | None:
    return attack_speed_steroid(
        ctx,
        ability,
        rank,
        duration=_STRUT_ACTIVE_SECONDS,
        aside="the passive's 30-50 / 60-100 bonus movement speed has no stat_buff key",
    )

_strut.phase = BUFF

PACKET_SHA256 = "3c5d28681b774a275e1c2b8bfd6150c08bad192051ac56c0a49c6a96462ad2f7"

MODULE_CC = {"Q": "none", "E": "slow", "R": "none", "P": "none", "W": "none"}

parse_abilities, SLOTS, ASSUMPTIONS, SOURCES, OPTIONS = build_packet_module(
    "Miss Fortune",
    PACKET_SHA256,
    packet_tick_fixes={"Make It Rain": {"count": 8, "first_tick": 0.25, "tick_interval": 0.25, "dot_duration": 2.0}},
    single_hit_slots=frozenset({"Q"}),
    slot_parsers={"P": _love_tap, "W": _strut, "R": _bullet_time},
    cc_kinds=MODULE_CC,
)

OPTIONS.append(
    {
        "key": "p_procs",
        "type": "int",
        "default": 1,
        "min": 0,
        "max": 20,
        "label": "Love Taps (attacks that tag a new enemy)",
        "rotation": {"role": "self_state", "slot": "P"},
    }
)
