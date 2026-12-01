import re
from typing import Any

from ..ability_prose import CachedSentence, extract_description_control_durations, extract_description_duration
from ..ability_spec import DamagePart
from ..binary_roots import data_value, spell_object
from .contract_vocabulary import coverage
from .engine import SlotCtx, build_parser
from .module_helpers import REVIEWED_MODULE_ASSUMPTIONS, ability_cast_times, ability_slot, no_damage, ranked_slot
from .slot_cc import CC_PER_PART
from .slot_entries import ability_on_hit_entry, damage_entry
from .slot_extract import ability_name, extract_cooldown, extract_named
from .stat_grants import with_attack_speed_window

_E_ATTACK_SPEED_SECONDS = data_value(spell_object("Kennen", "KennenLightningRush"), "DurationAfterBall")

_STACK_CAP_RE = re.compile(r"stacking up to (?P<value>\d+) times")
_MARK_STACK_CAP = CachedSentence(
    _STACK_CAP_RE, missing=("Kennen P: the cached kit no longer states Mark of the Storm's " "'stacking up to N times'")
)
_SURGE_STACK_CAP = CachedSentence(
    _STACK_CAP_RE, missing=("Kennen P: the cached kit no longer states Electrical Surge's " "'stacking up to N times'")
)
_REPEAT_STUN = CachedSentence(
    re.compile(
        r"stun duration is reduced to (?P<seconds>[\d.]+) seconds? if this "
        r"occurs on the same target again within (?P<window>[\d.]+) seconds"
    ),
    missing=("Kennen P: the cached kit no longer states the repeat stun's reduced " "duration and its window"),
)
_STORM_STACK_CAP = CachedSentence(
    re.compile(r"Slicing Maelstrom can apply only up to (?P<value>\d+) stacks on a target"),
    missing=("Kennen P: the cached kit no longer states Slicing Maelstrom's own " "per-target stack limit"),
)
_MARK_EFFECT = 0
_STUN_EFFECT = 1
_BOLT_INTERVAL = data_value(spell_object("Kennen", "KennenShurikenStorm"), "KennenRTickRate")
_BOLT_OFFSET = _BOLT_INTERVAL


def _single_mark_cc(ctx: SlotCtx) -> str:
    return "stun" if min(max(int(ctx.option("mark_stacks")), 0), 2) >= 2 else "none"


@ranked_slot
def _thundering_shuriken(ctx: SlotCtx, ability: dict[str, Any], rank: int) -> dict[str, Any] | None:
    dmg = extract_named(ability, "Magic Damage", rank, ctx.stats, ctx.target)
    return damage_entry(
        ability_name(ability),
        rank,
        extract_cooldown(ability, rank),
        dmg,
        "magic",
        parts=(DamagePart("magic", dmg, time_offset=0.0, cc_kind=_single_mark_cc(ctx)),),
        event_order_certified="single_hit",
    )


@ranked_slot
def _electrical_surge(ctx: SlotCtx, ability: dict[str, Any], rank: int) -> dict[str, Any] | None:
    active = extract_named(ability, "Magic Damage", rank, ctx.stats, ctx.target)
    passive = extract_named(ability, "Bonus Magic Damage", rank, ctx.stats, ctx.target)
    result = ability_on_hit_entry(
        ability_name(ability),
        rank,
        "magic",
        {
            "name": "Electrical Surge passive",
            "damage_per_hit": (passive if bool(ctx.option("w_empowered")) else 0.0),
            "damage_type": "magic",
        },
        cooldown=extract_cooldown(ability, rank),
    )
    result["parts"] = (DamagePart("magic", active, time_offset=0.0, cc_kind=_single_mark_cc(ctx)),)
    result["total_raw"] = active
    result["event_order_certified"] = "single_hit"
    result["detail"] = "Active surge plus an explicit four-stack empowered on-hit branch."
    return result


@ranked_slot
def _slicing_maelstrom(ctx: SlotCtx, ability: dict[str, Any], rank: int) -> dict[str, Any] | None:
    bolts = max(1, min(6, int(ctx.option("r_bolts"))))
    per = extract_named(ability, "Magic Damage Per Bolt", rank, ctx.stats, ctx.target)
    marks = min(max(int(ctx.option("mark_stacks")), 0), 2)
    stun_index = 2 - marks
    parts: list[DamagePart] = []
    if stun_index < bolts:
        if stun_index > 0:
            parts.append(DamagePart("magic", per, count=stun_index, time_offset=0.5, hit_interval=0.5, cc_kind="none"))
        parts.append(DamagePart("magic", per, count=1, time_offset=0.5 + 0.5 * stun_index, cc_kind="stun"))
        after = bolts - stun_index - 1
        if after > 0:
            parts.append(DamagePart("magic", per, count=after, time_offset=0.5 + 0.5 * (stun_index + 1), hit_interval=0.5, cc_kind="none"))
    else:
        parts.append(DamagePart("magic", per, count=bolts, time_offset=0.5, hit_interval=0.5, cc_kind="none"))
    return damage_entry(
        ability_name(ability),
        rank,
        extract_cooldown(ability, rank),
        per * bolts,
        "magic",
        parts=tuple(parts),
        detail=(f"{bolts} ordered bolts; later strikes use the sourced escalating " "storm packet."),
    )


def _mark_stream(ctx: SlotCtx, duration: float, storm_cap: int) -> list[float]:
    times: list[float] = []
    for time, slot in ability_cast_times(ctx, duration, ("Q", "W", "E", "R")):
        if slot != "R":
            times.append(time)
            continue
        bolts = min(max(1, min(6, int(ctx.option("r_bolts")))), storm_cap)
        times.extend(time + _BOLT_OFFSET + _BOLT_INTERVAL * index for index in range(bolts))
    if bool(ctx.option("w_empowered")):
        times.extend(ctx.ambient_swings(duration)[:: _surge_stack_cap(ctx) + 1])
    return sorted(time for time in times if time <= duration)


def _surge_stack_cap(ctx: SlotCtx) -> int:
    ability = ctx.ability("W")
    if ability is None:
        raise ValueError("Kennen P: the cached kit has no Electrical Surge entry")
    return int(_SURGE_STACK_CAP.value(ability))


@ability_slot()
def _mark_of_the_storm(ctx: SlotCtx, ability: dict[str, Any]) -> dict[str, Any] | None:
    cap = int(_MARK_STACK_CAP.value(ability))
    window = extract_description_duration(ability, _MARK_EFFECT)
    durations = extract_description_control_durations(ability, _STUN_EFFECT)
    if window is None or not durations:
        raise ValueError("Kennen P: the cached innate no longer states the mark window or " "the stun it ends in")
    repeat = _REPEAT_STUN.match(ability)
    storm_cap = int(_STORM_STACK_CAP.value(ability))

    stacks = min(max(int(ctx.option("mark_stacks")), 0), cap - 1)
    fight = ctx.options.get("fight_duration_seconds")
    stuns: list[tuple[float, float]] = []
    last_application: float | None = 0.0 if stacks else None
    if fight is not None:
        for time in _mark_stream(ctx, float(fight), storm_cap):
            if last_application is not None and time - last_application > window:
                stacks = 0
            stacks += 1
            last_application = time
            if stacks >= cap:
                previous = stuns[-1][0] if stuns else None
                shortened = previous is not None and time - previous < float(repeat.group("window"))
                stuns.append((time, float(repeat.group("seconds")) if shortened else durations[0]))
                stacks = 0
                last_application = None
    return no_damage(
        ctx,
        name=ability_name(ability),
        reason=(
            f"{len(stuns)} third-mark stun(s) "
            + (
                "at " + ", ".join(f"{time:.2f}s/{length:g}s" for time, length in stuns)
                if stuns
                else f"(the walk ends at {stacks}/{cap} marks)"
            )
            + f"; marks last {window:g}s, refreshing on each application, and "
            "the stun's energy refund stays ordered control state"
        ),
    )


SLOTS = {
    "P": _mark_of_the_storm,
    "Q": _thundering_shuriken,
    "W": _electrical_surge,
    "E": with_attack_speed_window(
        _thundering_shuriken,
        duration=_E_ATTACK_SPEED_SECONDS,
        aside=(
            "the recast's grant, placed at the cast itself (the lightning "
            "form's 0.5s minimum before the recast and its no-attack time "
            "are not modeled)."
        ),
    ),
    "R": _slicing_maelstrom,
}

MODULE_CC: dict[str, str] = {"P": "stun", "Q": CC_PER_PART, "W": CC_PER_PART, "E": CC_PER_PART, "R": CC_PER_PART}

parse_abilities = build_parser(SLOTS, "Kennen", cc_kinds=MODULE_CC)

MODULE_COVERAGE = coverage(no_damage="P")
