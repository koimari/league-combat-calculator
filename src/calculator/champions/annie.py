import re
from typing import Any

from ..ability_prose import CachedSentence, effect_description
from ..ability_spec import DamagePart
from ..binary_roots import data_value, spell_object
from .engine import BUFF, SlotCtx, build_parser
from .module_helpers import ability_cast_times, ranked_slot
from .slot_cc import CC_PER_PART
from .slot_entries import damage_entry, fixed_count_pet_row
from .slot_extract import ability_name, extract_cooldown, extract_named, extract_value, find_named_leveling

_TIBBERS_AURA_BASE_PER_TICK = [2.0, 3.0, 4.0]
_TIBBERS_AURA_AP_RATIO_PER_TICK = 0.01
_TIBBERS_AURA_TICK_INTERVAL = 0.25
_TIBBERS_AUTO_BASE = [30.0, 45.0, 60.0]
_TIBBERS_AUTO_AP_RATIO = data_value(spell_object("Annie", "AnnieR"), "TibbersAttackAPRatio")
_TIBBERS_BASE_ATTACK_SPEED = 0.625
_TIBBERS_ENRAGE_SECONDS = data_value(spell_object("Annie", "AnnieR"), "EnrageDuration")
_TIBBERS_ENRAGE_ATTACK_COUNT = 5
_TIBBERS_ENRAGE_BASE_AS = 1.736
_TIBBERS_DEFAULT_WINDOW = 5.0
_TIBBERS_MAX_ATTACKS = 30


def _tibbers_enrage_attack_speeds() -> tuple[float, ...]:
    speeds = []
    for consumed in range(1, _TIBBERS_ENRAGE_ATTACK_COUNT + 1):
        decay = 11.505 * (consumed - 1) + 0.3 * ((consumed - 2) ** 3 - (consumed - 2)) / 6 + 1.7 * (consumed - 2) * (consumed - 1) / 2
        speeds.append(_TIBBERS_ENRAGE_BASE_AS * (1.0 - decay / 100.0))
    return tuple(speeds)


def _tibbers_attack_times(count: int) -> list[float]:
    times: list[float] = []
    elapsed = 0.0
    for speed in _tibbers_enrage_attack_speeds():
        elapsed += 1.0 / speed
        times.append(elapsed)
        if len(times) >= count:
            return times
    while len(times) < count:
        elapsed += 1.0 / _TIBBERS_BASE_ATTACK_SPEED
        times.append(elapsed)
    return times


def _tibbers_attacks_row(ctx: SlotCtx, rank: int) -> dict[str, Any] | None:
    if ctx.option("auto_attacks_only"):
        return None
    window = float(ctx.options.get("fight_duration_seconds", _TIBBERS_DEFAULT_WINDOW))
    requested = ctx.options.get("tibbers_attacks")
    if requested is None:
        attack_count = sum(1 for time in _tibbers_attack_times(_TIBBERS_MAX_ATTACKS) if time <= window)
    else:
        attack_count = min(max(int(requested), 0), _TIBBERS_MAX_ATTACKS)
    if attack_count <= 0:
        return None
    per_attack = _TIBBERS_AUTO_BASE[min(rank - 1, len(_TIBBERS_AUTO_BASE) - 1)] + _TIBBERS_AUTO_AP_RATIO * ctx.stats["ability_power"]
    return fixed_count_pet_row(
        "Tibbers Attacks",
        "magic",
        per_attack,
        _tibbers_attack_times(attack_count),
        detail=(
            f"{attack_count} Tibbers auto attack(s) at {per_attack:.2f} "
            f"magic each (5 enrage attacks, then "
            f"{1.0 / _TIBBERS_BASE_ATTACK_SPEED:.1f}s cadence)"
        ),
    )


def _pyromania_opening_cc(ctx: SlotCtx, slot: str) -> str:
    if int(ctx.option("pyromania_stacks")) < 4:
        return "none"
    for candidate in ("Q", "W", "R"):
        if ctx.rank_for(candidate) > 0:
            return "stun" if candidate == slot else "none"
    return "none"


@ranked_slot
def _summon_tibbers(ctx: SlotCtx, ability: dict[str, Any], rank: int) -> dict[str, Any] | None:

    magic_pen = extract_value(ability, "Magic Penetration", rank)
    ctx.stats["magic_penetration_percent"] = ctx.stat("magic_penetration_percent") + magic_pen

    burst = extract_named(ability, "Initial Magic Damage", rank, ctx.stats)
    cooldown = extract_cooldown(ability, rank)

    aura_seconds = float(ctx.option("tibbers_aura_seconds"))
    aura_base = _TIBBERS_AURA_BASE_PER_TICK[min(rank - 1, len(_TIBBERS_AURA_BASE_PER_TICK) - 1)]
    aura_per_tick = aura_base + _TIBBERS_AURA_AP_RATIO_PER_TICK * ctx.stats["ability_power"]
    total_ticks = aura_seconds / _TIBBERS_AURA_TICK_INTERVAL
    aura_total = aura_per_tick * total_ticks

    total = burst + aura_total

    attacks = _tibbers_attacks_row(ctx, rank)
    if attacks is not None:
        ctx.results["tibbers_attacks"] = attacks

    return {
        "name": ability_name(ability),
        "rank": rank,
        "cooldown": cooldown,
        "damage_type": "magic",
        "parts": (DamagePart("magic", total, time_offset=0.0, cc_kind=_pyromania_opening_cc(ctx, "R")),),
        "total_raw": total,
        "initial_burst": burst,
        "tibbers_aura": {"damage_per_tick": aura_per_tick, "total_ticks": total_ticks, "aura_total": aura_total},
        "stat_buff": {"magic_penetration_percent": magic_pen},
    }


_summon_tibbers.phase = BUFF

_CHARGE_CAP = CachedSentence(
    re.compile(r"stacking up to (?P<value>\d+) times"),
    missing=("Annie P: the cached Pyromania innate no longer states " "'stacking up to N times', so the charge cap has no source"),
)
_ENERGIZED_STUN = CachedSentence(
    re.compile(r"stun enemies hit for (?P<values>[\d.]+ / [\d.]+ / [\d.]+) " r"\(based on level\)"),
    missing=("Annie P: the cached Energized effect no longer states " "'stun enemies hit for A / B / C (based on level)'"),
)
_STUN_BREAKPOINT_LEVELS = (11, 6, 1)
_ENERGIZED_EFFECT = 1
_MAX_RETALIATIONS = 5


def _charge_cap(ability: dict[str, Any]) -> int:
    return int(_CHARGE_CAP.value(ability))


def _stun_seconds(ability: dict[str, Any], level: int) -> float:
    steps = _ENERGIZED_STUN.level_values(ability)
    for seconds, breakpoint_level in zip(reversed(steps), _STUN_BREAKPOINT_LEVELS, strict=False):
        if level >= breakpoint_level:
            return seconds
    return steps[0]


def _energized_spenders(ctx: SlotCtx, ability: dict[str, Any]) -> frozenset[str]:
    sentence = effect_description(ability, _ENERGIZED_EFFECT)
    spenders = frozenset(
        slot for slot in ("Q", "W", "E", "R") if (named := ctx.ability(slot)) is not None and ability_name(named) in sentence
    )
    if not spenders:
        raise ValueError(
            "Annie P: the cached Energized effect names no ability this kit " "has, so no slot can be said to spend the charge"
        )
    return spenders


def _pyromania(ctx: SlotCtx) -> None:
    ability = ctx.ability()
    if ability is None:
        return
    cap = _charge_cap(ability)
    stun = _stun_seconds(ability, ctx.level)
    opening = min(max(int(ctx.option("pyromania_stacks")), 0), cap)
    spenders = _energized_spenders(ctx, ability)
    window = ctx.options.get("fight_duration_seconds")
    stacks = opening
    stun_times: list[float] = []
    if window is not None:
        for time, slot in ability_cast_times(ctx, float(window), ("Q", "W", "E", "R")):
            if stacks >= cap and slot in spenders:
                stun_times.append(time)
                stacks = 0
            else:
                stacks = min(stacks + 1, cap)
    entry = damage_entry(ability_name(ability), 0, 0.0, 0.0, "magic")
    entry["detail"] = (
        f"{len(stun_times)} Energized stun(s) of {stun:g}s "
        f"(charge {opening}/{cap} at the opening, {stacks}/{cap} at the end); "
        + (
            "stuns at " + ", ".join(f"{time:.2f}s" for time in stun_times)
            if stun_times
            else f"the charge is spent by the next {'/'.join(sorted(spenders))} cast"
        )
    )
    ctx.results["P"] = entry


@ranked_slot
def _molten_shield(ctx: SlotCtx, ability: dict[str, Any], rank: int) -> dict[str, Any] | None:
    if find_named_leveling(ability, "Magic Damage") is None:
        raise ValueError("Annie E: the cached Molten Shield entry no longer carries a " "'Magic Damage' leveling row for its retaliation")
    per_enemy = extract_named(ability, "Magic Damage", rank, ctx.stats)
    hits = min(max(int(ctx.option("e_shield_retaliations")), 0), _MAX_RETALIATIONS)
    entry = damage_entry(
        ability_name(ability),
        rank,
        extract_cooldown(ability, rank),
        per_enemy * hits,
        "magic",
        event_order_certified="single_hit" if hits == 1 else None,
    )
    if hits > 1:
        entry["parts"] = (DamagePart("magic", per_enemy, count=hits),)
    entry["detail"] = f"{hits} retaliation landing(s) at {per_enemy:.2f} magic each " "(once per enemy per cast, while the shield holds)"
    return entry


@ranked_slot
def _pyromania_spender(ctx: SlotCtx, ability: dict[str, Any], rank: int) -> dict[str, Any] | None:
    dmg = extract_named(ability, "Magic Damage", rank, ctx.stats, ctx.target)
    return damage_entry(
        ability_name(ability),
        rank,
        extract_cooldown(ability, rank),
        dmg,
        "magic",
        parts=(DamagePart("magic", dmg, time_offset=0.0, cc_kind=_pyromania_opening_cc(ctx, ctx.slot)),),
        event_order_certified="single_hit",
    )


SLOTS = {"R": _summon_tibbers, "P": _pyromania, "Q": _pyromania_spender, "W": _pyromania_spender, "E": _molten_shield}

MODULE_CC: dict[str, str] = {"P": "stun", "Q": CC_PER_PART, "W": CC_PER_PART, "E": "none", "R": CC_PER_PART}

parse_abilities = build_parser(SLOTS, "Annie", cc_kinds=MODULE_CC)
