from collections.abc import Iterable
from typing import Any

from ..ability_spec import DamagePart
from ..binary_roots import data_value, spell_object, uniform_spell_field
from ..stat_formulas import effective_cooldown
from .contract_vocabulary import coverage
from .engine import BUFF, SlotCtx, build_parser
from .module_helpers import clamp, ranked_slot
from .slot_entries import damage_entry
from .slot_extract import (
    ability_name, extract_cast_time, extract_cooldown, extract_named, extract_value, find_named_leveling, sum_modifiers,
)

_Q_VOLLEY_DURATION = 1.0

_Q_FIRST_HIT_DELAY = 0.4
_Q_NORMAL_MISSILES = 6
_Q_EVOLVED_MISSILES = 12
_W_NORMAL_STACKS = 2
_W_EVOLVED_STACKS = 3
_PLASMA_STACKS_TO_RUPTURE = 5
_EVOLUTION_THRESHOLD = 100.0

_KAISA_W_SPELL = spell_object("Kai'Sa", "KaisaW")
_W_MISSILE_SPEED = uniform_spell_field(_KAISA_W_SPELL, "missileSpeed")
_W_MAX_RANGE = uniform_spell_field(_KAISA_W_SPELL, "castRange")
_KAISA_P_SPELL = spell_object("Kai'Sa", "KaisaPassive")
_RUPTURE_BASE_MISSING_HEALTH_RATIO = data_value(_KAISA_P_SPELL, "PExecuteRatio")
_RUPTURE_RATIO_PER_AP = data_value(_KAISA_P_SPELL, "PExecuteAPRatio")
_PLASMA_STACK_DURATION = data_value(_KAISA_P_SPELL, "PDuration")
_W_EVOLVED_COOLDOWN_REFUND = 0.75
_E_WINDOW_SECONDS = 4.0
_E_ATTACK_CD_REFUND_SECONDS = 0.5
_E_CHARGE_TIME_MAX = 1.2
_E_CHARGE_TIME_MIN = 0.6

_W_HIT = 0
_AUTO_HIT = 1

def _timed_window(ctx: SlotCtx) -> tuple[float, float] | None:
    duration = ctx.options.get("fight_duration_seconds")
    if duration is None or float(duration) <= 0:
        return None
    return float(duration), float(ctx.option("auto_attack_uptime"))

def _basic_ability_haste(ctx: SlotCtx) -> float:
    return ctx.stat("ability_haste") + ctx.stat("basic_ability_haste")

def _plasma_values(ctx: SlotCtx) -> tuple[float, float]:
    passive = ctx.ability("P")
    if passive is None:
        raise ValueError("Kai'Sa passive data is unavailable")
    base = find_named_leveling(passive, "Bonus Magic Damage", occurrence=0)
    per_prior_stack = find_named_leveling(passive, "Bonus Magic Damage", occurrence=1)
    if base is None or per_prior_stack is None:
        raise ValueError("Kai'Sa Plasma damage arrays are unavailable")
    return (sum_modifiers(base, ctx.level, ctx.stats, ctx.target), sum_modifiers(per_prior_stack, ctx.level, ctx.stats, ctx.target),)

def _w_hit_time(ctx: SlotCtx) -> tuple[float, float]:
    distance = clamp(float(ctx.option("w_target_distance")), 0.0, _W_MAX_RANGE,)
    return distance, extract_cast_time(ctx.ability("W")) + distance / _W_MISSILE_SPEED

def _evolution_state(ctx: SlotCtx, option_key: str, stat_key: str, stat_label: str,) -> tuple[bool, str]:
    selected = ctx.option(option_key)
    if isinstance(selected, bool):
        return selected, "shared-link override"
    if selected == "evolved":
        return True, "forced evolved"
    if selected == "base":
        return False, "forced not evolved"
    if selected != "auto":
        raise ValueError(f"Kai'Sa {option_key} must be auto, base, or evolved")
    owned = float(ctx.stat(stat_key))
    return (owned >= _EVOLUTION_THRESHOLD, f"automatic: {owned:.1f}/{_EVOLUTION_THRESHOLD:g} {stat_label}",)

def _rupture_part(rupture_ratio: float, baseline_target_health: float, hit_time: float) -> DamagePart:

    def rupture_damage(missing_ratio: float, live_target_max_health: float | None = None) -> float:
        health = (baseline_target_health if live_target_max_health is None else live_target_max_health)
        return health * missing_ratio * rupture_ratio

    return DamagePart("magic", hp_scaled_damage=rupture_damage, time_offset=hit_time)

def _rupture_ratio(ctx: SlotCtx) -> float:
    return _RUPTURE_BASE_MISSING_HEALTH_RATIO + _RUPTURE_RATIO_PER_AP * float(ctx.stat("ability_power"))

def _seeded_stacks(ctx: SlotCtx) -> int:
    return int(clamp(float(ctx.option("plasma_starting_stacks")), 0.0, float(_PLASMA_STACKS_TO_RUPTURE - 1),))

def _plasma_proc(ctx: SlotCtx, hit_time: float) -> dict[str, Any]:
    base, per_prior_stack = _plasma_values(ctx)
    stacks = _seeded_stacks(ctx)
    w_evolved, evolution_note = _evolution_state(ctx, "w_evolved", "evolution_ability_power", "item AP",)
    applications = _W_EVOLVED_STACKS if w_evolved else _W_NORMAL_STACKS
    target_health = float(ctx.target_stat("target_max_health"))
    rupture_ratio = _rupture_ratio(ctx)
    parts: list[DamagePart] = []
    ruptures = 0
    for _ in range(applications):
        parts.append(DamagePart("magic", base + per_prior_stack * stacks, time_offset=hit_time,))
        stacks += 1
        if stacks == _PLASMA_STACKS_TO_RUPTURE:
            parts.append(_rupture_part(rupture_ratio, target_health, hit_time))
            ruptures += 1
            stacks = 0

    return {
        "name": "Second Skin (Plasma)",
        "breakdown_key": "passive_plasma",
        "parts": tuple(parts),
        "detail": (f"{applications} successive stack applications" + (f"; {ruptures} rupture" if ruptures else "") + f"; {evolution_note}"),
    }

def _w_timed_base_cooldown(base_cooldown: float, w_evolved: bool) -> float:
    if w_evolved:
        return base_cooldown * (1.0 - _W_EVOLVED_COOLDOWN_REFUND)
    return base_cooldown

def _plasma_application_stream(ctx: SlotCtx, duration: float, w_evolved: bool) -> list[tuple[float, int]]:
    events = [(time, _AUTO_HIT) for time in ctx.ambient_swings(duration)]

    w_ability = ctx.ability("W")
    w_rank = ctx.rank_for("W")
    if w_ability is not None and w_rank >= 1:
        cooldown = effective_cooldown(_w_timed_base_cooldown(extract_cooldown(w_ability, w_rank), w_evolved), _basic_ability_haste(ctx),)
        _, hit_delay = _w_hit_time(ctx)
        period = cooldown + extract_cast_time(w_ability)
        casts = 1 + int(duration / period) if period > 0 else 1
        stacks_per_hit = _W_EVOLVED_STACKS if w_evolved else _W_NORMAL_STACKS
        events.extend((cast_index * period + hit_delay, _W_HIT) for cast_index in range(casts) for _ in range(stacks_per_hit))

    events.sort()
    return events

def _walk_plasma_stacks(ctx: SlotCtx, applications: Iterable[tuple[float, int]]) -> tuple[list[DamagePart], int]:
    base, per_prior_stack = _plasma_values(ctx)
    target_health = float(ctx.target_stat("target_max_health"))
    rupture_ratio = _rupture_ratio(ctx)

    stacks = _seeded_stacks(ctx)
    last_application: float | None = None
    parts: list[DamagePart] = []
    ruptures = 0
    for time, _kind in applications:
        if (last_application is not None and time - last_application > _PLASMA_STACK_DURATION):
            stacks = 0
        parts.append(DamagePart("magic", base + per_prior_stack * stacks, time_offset=time))
        stacks += 1
        last_application = time
        if stacks == _PLASMA_STACKS_TO_RUPTURE:
            parts.append(_rupture_part(rupture_ratio, target_health, time))
            ruptures += 1
            stacks = 0
    return parts, ruptures

def _timed_plasma_proc(ctx: SlotCtx, duration: float) -> dict[str, Any] | None:
    w_evolved, evolution_note = _evolution_state(ctx, "w_evolved", "evolution_ability_power", "item AP",)
    applications = _plasma_application_stream(ctx, duration, w_evolved)
    parts, ruptures = _walk_plasma_stacks(ctx, applications)
    if not parts:
        return None
    return {
        "name": "Second Skin (Plasma)",
        "breakdown_key": "passive_plasma",
        "parts": tuple(parts),
        "detail": (
            f"{len(applications)} stack applications, {ruptures} ruptures over "
            f"{duration:g}s on the merged auto + Void Seeker stream; "
            f"{evolution_note}"
        ),
    }

@ranked_slot
def _void_seeker(ctx: SlotCtx, ability: dict[str, Any], rank: int) -> dict[str, Any] | None:

    raw = extract_named(ability, "Magic Damage", rank, ctx.stats, ctx.target)
    distance, hit_time = _w_hit_time(ctx)
    entry = damage_entry(ability_name(ability), rank, extract_cooldown(ability, rank), raw, "magic",)
    entry["parts"] = (DamagePart("magic", raw, time_offset=hit_time),)
    window = _timed_window(ctx)
    if window is None:
        entry["cast_time"] = hit_time
        entry["post_hit_proc"] = _plasma_proc(ctx, hit_time)
        entry["target_max_health_sensitive"] = True
        entry["detail"] = f"hit at {distance:g} range; Plasma resolves afterwards"
        return entry

    w_evolved, evolution_note = _evolution_state(ctx, "w_evolved", "evolution_ability_power", "item AP",)
    entry["cooldown"] = _w_timed_base_cooldown(extract_cooldown(ability, rank), w_evolved)
    entry["detail"] = (
        f"hit at {distance:g} range"
        + ("; evolved refunds 75% cooldown on hit" if w_evolved else "")
        + f"; {evolution_note}"
    )
    return entry

@ranked_slot
def _icathian_rain(ctx: SlotCtx, ability: dict[str, Any], rank: int) -> dict[str, Any] | None:

    evolved, evolution_note = _evolution_state(ctx, "q_evolved", "evolution_attack_damage", "AD from items + growth",)
    missiles = _Q_EVOLVED_MISSILES if evolved else _Q_NORMAL_MISSILES
    first = extract_named(ability, "Physical Damage Per Missile", rank, ctx.stats, ctx.target)
    reduced = extract_named(ability, "Reduced Damage Per Missile", rank, ctx.stats, ctx.target)
    total_attr = ("Total Evolved Single-Target Damage" if evolved else "Total Single-Target Damage")
    total = extract_named(ability, total_attr, rank, ctx.stats, ctx.target)
    interval = _Q_VOLLEY_DURATION / (missiles - 1)
    if _timed_window(ctx) is None:
        _, q_start = _w_hit_time(ctx)
        first_hit = q_start + _Q_FIRST_HIT_DELAY
    else:
        first_hit = _Q_FIRST_HIT_DELAY
    entry = damage_entry(ability_name(ability), rank, extract_cooldown(ability, rank), total, "physical",)
    entry["parts"] = (
        DamagePart("physical", first, time_offset=first_hit),
        DamagePart("physical", reduced, count=missiles - 1, time_offset=first_hit + interval, hit_interval=interval,),
    )
    entry["detail"] = (f"{missiles} missiles on one isolated target" + (" (evolved)" if evolved else "") + f"; {evolution_note}")
    return entry

def _supercharge_uptime(ctx: SlotCtx, ability: dict[str, Any], rank: int, duration: float, *, uptime: float) -> tuple[int, float]:
    charge = max(
        _E_CHARGE_TIME_MIN,
        _E_CHARGE_TIME_MAX
        - (_E_CHARGE_TIME_MAX - _E_CHARGE_TIME_MIN)
        * min(1.0, ctx.stat("bonus_attack_speed") / 100.0),
    )
    cooldown = effective_cooldown(extract_cooldown(ability, rank), _basic_ability_haste(ctx))
    attack_rate = ctx.stat("attack_speed") * uptime
    period = charge + cooldown / (1.0 + _E_ATTACK_CD_REFUND_SECONDS * attack_rate)

    active = 0.0
    casts = 0
    cast_start = 0.0
    while cast_start <= duration:
        window_start = min(cast_start + charge, duration)
        active += min(window_start + _E_WINDOW_SECONDS, duration) - window_start
        casts += 1
        cast_start += period
    return casts, min(1.0, active / duration)

def _timed_ranked(ctx: SlotCtx) -> tuple[tuple[float, float], tuple[dict, int]] | None:
    window, ranked = _timed_window(ctx), ctx.ranked()
    return None if window is None or ranked is None else (window, ranked)

def _supercharge(ctx: SlotCtx) -> dict[str, Any] | None:
    timed = _timed_ranked(ctx)
    if timed is None:
        return None
    (duration, uptime), (ability, rank) = timed

    bonus_percent = extract_value(ability, "Bonus Attack Speed", rank)
    if bonus_percent <= 0:
        raise ValueError(
            "Kai'Sa E: 'Bonus Attack Speed' leveling entry missing from the "
            "ability JSON — cannot price Supercharge's window"
        )
    casts, duty_cycle = _supercharge_uptime(ctx, ability, rank, duration, uptime=uptime)
    granted = bonus_percent * duty_cycle
    ctx.bump_stat("attack_speed", ctx.stat("attack_speed_ratio") * granted / 100.0)
    return {
        "name": ability_name(ability),
        "rank": rank,
        "stat_buff": {"bonus_attack_speed": granted},
        "off_rotation_grant": True,
        "detail": (
            f"{casts} charge(s): {bonus_percent:g}% attack speed for "
            f"{_E_WINDOW_SECONDS:g}s each, priced as a {granted:.1f}% "
            f"average grant over {duration:g}s ({duty_cycle:.0%} uptime)"
        ),
    }

_supercharge.phase = BUFF

def _killer_instinct(ctx: SlotCtx) -> dict[str, Any] | None:
    timed = _timed_ranked(ctx)
    if timed is None:
        return None
    (duration, _), (ability, rank) = timed

    entry = damage_entry(ability_name(ability), rank, extract_cooldown(ability, rank), 0.0, "magic",)
    proc = _timed_plasma_proc(ctx, duration)
    if proc is not None:
        entry["post_hit_proc"] = proc
        entry["target_max_health_sensitive"] = True
    entry["detail"] = (
        "no direct damage; the single timed cast anchors the fight-wide "
        "Plasma ledger (attack reset and shield are documented, not priced)"
    )
    return entry

CAST_ORDER = ("W", "Q", "R")
CUSTOM_CAST_ORDER_REFUSAL = (
    "Kai'Sa uses the certified W -> Q sequence so Plasma resolves before the "
    "volley; custom cast orders are not available yet."
)

SLOTS = {"W": _void_seeker, "Q": _icathian_rain, "E": _supercharge, "R": _killer_instinct}

MODULE_CC = {"Q": "none", "W": "none", "E": "none", "R": "none"}

parse_abilities = build_parser(SLOTS, "Kai'Sa", cc_kinds=MODULE_CC)

MODULE_COVERAGE = coverage(no_damage="ER")

COVERAGE_CHANNELS = {"P": ("post_hit_proc",)}
