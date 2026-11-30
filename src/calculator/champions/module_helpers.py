from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import replace
from typing import Any

from ..ability_spec import DamagePart
from ..stat_formulas import effective_cooldown
from .engine import AMP, DAMAGE, ONHIT, SlotCtx, SlotParser
from .shared_option_keys import TARGET_MISSING_HP_OPTION
from .slot_entries import MODULE_FORMULA_ZERO, STEROID_ZERO, damage_entry, on_hit_entry
from .slot_extract import (ability_name, extract_cooldown, extract_named, find_named_leveling,)
from .slotlib import ProcDamageResolver, simple_damage

REVIEWED_MODULE_ASSUMPTIONS = (
    "Every passive/Q/W/E/R slot was reviewed against the complete parent Wiki entry.",
    "The review covers its five namespace-10 template receipts.",
    "Only the explicit one-rotation target/variant options are priced.",
    "Utility, control, movement, healing and defensive state stay named, not guessed.",
    "All numeric rank/level values are read from the cached source JSON through typed extractors.",
)

def typed_damage(ctx: SlotCtx, attribute: str, damage_type: str, *, time_offset: float | None = None,) -> dict[str, Any] | None:

    slot = ctx.slot
    ability = ctx.ability(slot)
    if ability is None:
        return None
    selected = ctx.level if slot == "P" else ctx.rank_for(slot)
    if selected < 1:
        return None
    value = extract_named(ability, attribute, selected, ctx.stats, ctx.target)
    entry = damage_entry(str(ability.get("name", slot)), selected, extract_cooldown(ability, selected), value, damage_type,)
    entry["parts"] = (DamagePart(damage_type, value, time_offset=time_offset),)
    return entry

def ability_slot(slot: str | None = None, index: int = 0) -> Callable[..., SlotParser]:
    def wrap(body: Callable[[SlotCtx, dict[str, Any]], Any]) -> SlotParser:
        def guarded(ctx: SlotCtx) -> dict[str, Any] | None:
            ability = ctx.ability(slot, index)
            return None if ability is None else body(ctx, ability)

        guarded.__name__, guarded.__qualname__ = body.__name__, body.__qualname__
        guarded.__doc__, guarded.__module__ = body.__doc__, body.__module__
        return guarded

    return wrap

def ranked_slot(body: Callable[[SlotCtx, dict[str, Any], int], dict[str, Any] | None],) -> SlotParser:

    def gated(ctx: SlotCtx, ability: dict[str, Any]) -> dict[str, Any] | None:
        selected = ctx.rank_for()
        return None if selected < 1 else body(ctx, ability, selected)

    gated.__name__, gated.__qualname__ = body.__name__, body.__qualname__
    gated.__doc__, gated.__module__ = body.__doc__, body.__module__
    return ability_slot()(gated)

def delayed(parser: SlotParser, *, delay: float) -> SlotParser:
    def parse(ctx: SlotCtx) -> dict[str, Any] | None:
        entry = parser(ctx)
        if entry is None:
            return None
        entry["parts"] = tuple(replace(part, time_offset=delay) for part in entry.get("parts", ()))
        return entry

    parse.phase = getattr(parser, "phase", DAMAGE)
    return parse

def delayed_damage(*, delay: float, **simple_damage_kwargs: Any) -> SlotParser:
    return delayed(simple_damage(**simple_damage_kwargs), delay=delay)

def named_damage(
    attr: str | Callable[[SlotCtx], str],
    dmg_type: str,
    *,
    ticks: int | None = None,
    time_offset: float | None = None,
    hit_interval: float | None = None,
    crit_effectiveness: float = 0.0,
    basic_damage: bool = False,
    **entry_keys: Any,
) -> SlotParser:

    @ranked_slot
    def parse(ctx: SlotCtx, ability: dict[str, Any], selected: int) -> dict[str, Any] | None:
        row = attr(ctx) if callable(attr) else attr
        value = extract_named(ability, row, selected, ctx.stats, ctx.target)
        entry = damage_entry(ability_name(ability), selected, extract_cooldown(ability, selected), value, dmg_type,)
        entry["parts"] = (
            DamagePart(
                dmg_type,
                value / ticks if ticks else value,
                count=ticks or 1,
                time_offset=time_offset,
                hit_interval=hit_interval,
                crit_effectiveness=crit_effectiveness,
                basic_damage=basic_damage,
                zero_policy=MODULE_FORMULA_ZERO,
            ),
        )
        entry.update({key: value(ctx) if callable(value) else value for key, value in entry_keys.items()})
        return entry

    parse.phase = DAMAGE
    return parse

def with_detail(detail: str) -> Callable[[SlotParser], SlotParser]:
    def wrap(parser: SlotParser) -> SlotParser:
        def parse(ctx: SlotCtx) -> dict[str, Any] | None:
            entry = parser(ctx)
            if entry is None:
                return None
            entry["detail"] = detail
            return entry

        return parse

    return wrap

def amp_slot(option: str, apply: Callable[[dict[str, Any]], None]) -> SlotParser:
    def parse(ctx: SlotCtx) -> None:
        if not ctx.option(option):
            return
        for key in ("Q", "W", "E", "R"):
            entry = ctx.results.get(key)
            if entry is not None:
                apply(entry)

    parse.phase = AMP
    return parse

def with_item_on_hit_specs(
    parse_abilities: Callable[..., dict[str, Any]],
    specs: Mapping[str, Mapping[str, Any]],
) -> Callable[..., dict[str, Any]]:

    def parse(*args: Any, **kwargs: Any) -> dict[str, Any]:
        result = parse_abilities(*args, **kwargs)
        for slot, spec in specs.items():
            entry = result.get(slot) or (result.get("passive") if slot == "P" else None)
            if entry is not None:
                entry["applies_item_on_hits"] = dict(spec)
        return result

    parse.cc_kinds = parse_abilities.cc_kinds
    return parse

def mixed_damage(
    _ctx: SlotCtx,
    name: str,
    rank_value: int,
    cooldown: float,
    magic: float,
    true_damage: float,
    *,
    detail: str,
) -> dict[str, Any]:

    return damage_entry(
        name,
        rank_value,
        cooldown,
        magic + true_damage,
        "mixed",
        parts=(DamagePart("magic", magic), DamagePart("true", true_damage)),
        detail=detail,
    )

def rank(ctx: SlotCtx) -> int:
    return ctx.rank_for() if ctx.slot != "P" else ctx.level

def clamp(value: float, lower: float, upper: float) -> float:
    return min(upper, max(lower, value))

def missing_hp_fraction(ctx: SlotCtx) -> float:
    return clamp(float(ctx.option(TARGET_MISSING_HP_OPTION)), 0.0, 100.0) / 100.0

def buff_window_share(ctx: SlotCtx, duration: float) -> float:
    window = float(ctx.option("fight_duration_seconds"))
    if window <= duration:
        return 1.0
    return duration / window

def ability_cast_times(ctx: SlotCtx, duration: float, slots: Sequence[str]) -> list[tuple[float, str]]:
    if ctx.option("auto_attacks_only"):
        return []
    casts: list[tuple[float, int]] = []
    for index, slot in enumerate(slots):
        ability = ctx.ability(slot)
        slot_rank = ctx.rank_for(slot)
        if ability is None or slot_rank < 1:
            continue
        haste = ctx.stat("ability_haste")
        if slot != "R":
            haste += ctx.stat("basic_ability_haste")
        cooldown = effective_cooldown(extract_cooldown(ability, slot_rank), haste)
        count = 1 + int(duration / cooldown) if cooldown > 0 else 1
        casts.extend((step * cooldown, index) for step in range(count))
    casts.sort()
    return [(time, slots[index]) for time, index in casts]

def no_damage(
    ctx: SlotCtx,
    *,
    name: str,
    reason: str,
    slot: str | None = None,
    dmg_type: str = "magic",
    cooldown: float | None = None,
) -> dict[str, Any] | None:

    key = slot or ctx.slot
    ability = ctx.ability(key)
    if ability is None:
        return None
    selected_rank = ctx.level if key == "P" else ctx.rank_for(key)
    if selected_rank < 1:
        return None
    return damage_entry(
        name,
        selected_rank,
        extract_cooldown(ability, selected_rank) if cooldown is None else cooldown,
        0.0,
        dmg_type,
        parts=(),
        detail=reason,
    )

def no_damage_parser(slot: str, reason: str = "No enemy damage is listed for this ability.") -> SlotParser:

    def parse(ctx: SlotCtx) -> dict[str, Any] | None:
        ability = ctx.ability()
        if ability is None:
            return None
        return damage_entry(ability.get("name", f"Ability {slot}"), ctx.rank_for(), 0.0, 0.0, "magic", parts=(), detail=reason,)

    parse.phase = "damage"
    return parse

def rank_gated_no_damage_parser(slot: str, reason: str = "No enemy damage is listed for this ability.") -> SlotParser:
    inner = no_damage_parser(slot, reason=reason)

    def parse(ctx: SlotCtx) -> dict[str, Any] | None:
        if ctx.rank_for() < 1:
            return None
        return inner(ctx)

    parse.phase = "damage"
    return parse

def no_damage_slot(reason: str, **no_damage_kwargs: Any) -> SlotParser:
    @ability_slot()
    def parse(ctx: SlotCtx, ability: dict[str, Any]) -> dict[str, Any] | None:
        pinned = {"name": ability_name(ability), **no_damage_kwargs}
        return no_damage(ctx, reason=reason, **pinned)

    parse.phase = DAMAGE
    return parse

def steroid_entry(
    ability: dict[str, Any],
    rank_value: int,
    stat_buff: dict[str, float],
    detail: str,
    *,
    dmg_type: str = "physical",
    **flags: Any,
) -> dict[str, Any]:
    entry = damage_entry(ability_name(ability), rank_value, extract_cooldown(ability, rank_value), 0.0, dmg_type, zero_policy=STEROID_ZERO,)
    entry["stat_buff"] = stat_buff
    entry.update(flags)
    entry["detail"] = detail
    return entry

def between_rows(ctx: SlotCtx, ability: dict[str, Any], rank_value: int, low: str, *, high: str, fraction: float,) -> float:
    floor = extract_named(ability, low, rank_value, ctx.stats, ctx.target)
    ceiling = extract_named(ability, high, rank_value, ctx.stats, ctx.target)
    return floor + (ceiling - floor) * fraction

def innate_on_hit(attr: str, dmg_type: str, *, name: str | None = None, detail: str | None = None) -> SlotParser:

    def parse(ctx: SlotCtx) -> dict[str, Any] | None:
        ability = ctx.ability("P", 0)
        if ability is None:
            return None
        per_hit = extract_named(ability, attr, ctx.level, ctx.stats, ctx.target)
        entry = on_hit_entry(name or ability_name(ability), per_hit, dmg_type)
        if detail is not None:
            entry["detail"] = detail
        return entry

    parse.phase = ONHIT
    return parse

def level_row(attr: str) -> ProcDamageResolver:
    def resolve(ctx: SlotCtx, ability: dict[str, Any]) -> float:
        return extract_named(ability, attr, ctx.level, ctx.stats, ctx.target)

    return resolve

def require_named_leveling(champion: str, ability: dict[str, Any], attribute: str) -> None:
    if find_named_leveling(ability, attribute) is None:
        raise KeyError(f"{champion} {ability_name(ability)} has no {attribute!r} leveling row")

def at_level[T](brackets: Sequence[tuple[int, T]], level: int) -> T:
    for min_level, value in brackets:
        if level >= min_level:
            return value
    return brackets[-1][1]
