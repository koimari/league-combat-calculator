from __future__ import annotations

from collections.abc import Callable, Sequence
from typing import Any

from ..ability_atoms import (AbilityAtomQuery, ranked_ability_atom_value, required_ability_atom, required_ranked_attribute_atom,)
from ..ability_spec import AttackClass, DamageClass, DamagePart
from ..survival.phases import TransitionRank
from .module_helpers import no_damage, ranked_slot
from .slot_context import DAMAGE, SlotCtx, SlotParser
from .slot_control import atom_receipt
from .slot_entries import (attach_self_shield, damage_entry, on_hit_entry,)
from .slot_extract import (ability_name, extract_cooldown, extract_named, find_named_leveling, sum_modifiers,)

SECONDARY_TARGET_CAP = 5

_DAMAGE_REDUCTION_ROW = "Damage Reduction"
_PER_LEVEL_ROW = "Per-Level Scaling"

def capped_option(ctx: SlotCtx, key: str, cap: int) -> int:
    return min(max(int(ctx.option(key)), 0), cap)

def per_level_row(ctx: SlotCtx, attribute: str, *, champion: str, stop: str | None = None) -> float:

    ability = ctx.ability()
    if ability is None:
        return 0.0
    leveling = find_named_leveling(ability, attribute)
    if leveling is None:
        raise ValueError(stop or f"{champion} {ctx.slot} {attribute} leveling row is unavailable")
    return sum_modifiers(leveling, ctx.rank_for(), ctx.stats, ctx.target, level=ctx.level)

def reduced_secondary_hits(
    ctx: SlotCtx,
    ability: dict[str, Any],
    rank_value: int,
    *,
    dmg_type: str,
    primary_row: str,
    reduced_row: str,
    option: str,
    lead: str,
    noun: str,
    certify_single_hit: bool = True,
) -> dict[str, Any]:

    primary = extract_named(ability, primary_row, rank_value, ctx.stats, ctx.target)
    reduced = extract_named(ability, reduced_row, rank_value, ctx.stats, ctx.target)
    secondary = capped_option(ctx, option, SECONDARY_TARGET_CAP)
    entry = damage_entry(ability_name(ability), rank_value, extract_cooldown(ability, rank_value), primary + reduced * secondary, dmg_type,)
    together = bool(secondary) or not certify_single_hit
    parts = [DamagePart(dmg_type, primary, time_offset=0.0 if together else None)]
    if secondary:
        parts.append(DamagePart(dmg_type, reduced, count=secondary, time_offset=0.0, hit_interval=0.0))
        entry["detail"] = (f"{lead} + {secondary} {noun} at the sourced " f"{reduced / primary * 100:g}% {reduced_row} row each")
    elif certify_single_hit:
        entry["event_order_certified"] = "single_hit"
    entry["parts"] = tuple(parts)
    return entry

def ticked_channel(
    ctx: SlotCtx,
    ability: dict[str, Any],
    rank_value: int,
    *,
    attr: str,
    dmg_type: str,
    ticks: int,
    interval: float,
    dot_duration: float,
    detail: str | Callable[[float, float], str],
) -> dict[str, Any]:

    per_tick = extract_named(ability, attr, rank_value, ctx.stats, ctx.target)
    total = per_tick * ticks
    entry = damage_entry(ability_name(ability), rank_value, extract_cooldown(ability, rank_value), total, dmg_type,)
    entry["parts"] = (DamagePart(dmg_type, per_tick, count=ticks, time_offset=interval, hit_interval=interval),)
    entry["dot_duration"] = dot_duration
    entry["detail"] = detail(per_tick, total) if callable(detail) else detail
    return entry

def multi_pass_damage(dmg_type: str, *, passes: Sequence[tuple[str, float]], detail: str) -> SlotParser:

    def body(ctx: SlotCtx, ability: dict[str, Any], rank_value: int) -> dict[str, Any]:
        rows = [(extract_named(ability, attr, rank_value, ctx.stats, ctx.target), offset) for attr, offset in passes]
        entry = damage_entry(
            ability_name(ability),
            rank_value,
            extract_cooldown(ability, rank_value),
            sum(value for value, _ in rows),
            dmg_type,
        )
        entry["parts"] = tuple(DamagePart(dmg_type, value, time_offset=offset) for value, offset in rows)
        entry["detail"] = detail
        return entry

    return ranked_slot(body)

def empowered_auto_entry(
    ability: dict[str, Any],
    rank_value: int,
    dmg_type: str,
    rider: float,
    *,
    cooldown: float,
    detail: str,
    on_hit: dict[str, Any] | None = None,
    **entry_keys: Any,
) -> dict[str, Any]:

    entry = damage_entry(
        ability_name(ability),
        rank_value,
        cooldown,
        rider,
        dmg_type,
        parts=(DamagePart(dmg_type, rider, basic_damage=True),),
    )
    if on_hit is not None:
        entry["on_hit"] = on_hit
    entry["empowers_next_auto"] = True
    entry.update(entry_keys)
    entry["detail"] = detail
    return entry

def per_level_on_hit(ctx: SlotCtx, *, ap_ratio: float, count_option: str, detail: Callable[[float, int], str],) -> dict[str, Any] | None:

    ability = ctx.ability("P")
    if ability is None:
        return None
    per_hit = extract_named(
        ability, _PER_LEVEL_ROW, ctx.level, ctx.stats, ctx.target, level=ctx.level
    ) + ap_ratio * float(ctx.stat("ability_power") or 0.0)
    if per_hit <= 0:
        return None
    count = max(0, int(ctx.option(count_option)))
    entry = on_hit_entry(ability_name(ability), per_hit, "magic")
    entry["on_hit"]["max_procs"] = count
    entry["detail"] = detail(per_hit, count)
    return entry

def innate_zero_row(ctx: SlotCtx, *, detail: str, dmg_type: str = "magic") -> dict[str, Any] | None:

    ability = ctx.ability("P")
    if ability is None:
        return None
    return no_damage(ctx, name=ability_name(ability), reason=detail, slot="P", dmg_type=dmg_type, cooldown=0.0,)

def unreachable_innate(ctx: SlotCtx, *, row: str, dmg_type: str, detail: Callable[[SlotCtx, float], str],) -> dict[str, Any] | None:

    ability = ctx.ability("P")
    if ability is None:
        return None
    would_be = extract_named(ability, row, ctx.level, ctx.stats, ctx.target)
    return no_damage(ctx, name=ability_name(ability), reason=detail(ctx, would_be), slot="P", dmg_type=dmg_type, cooldown=0.0,)

def damage_reduction_window(
    ctx: SlotCtx,
    ability: dict[str, Any],
    rank_value: int,
    *,
    duration_source: str,
    damage_classes: frozenset[DamageClass],
    detail: Callable[[float, float], str],
) -> dict[str, Any]:

    champion_data = {"name": ctx.champion_name, "abilities": ctx.abilities}
    percent, reduction_atom = required_ranked_attribute_atom(ctx.champion_name, champion_data, ctx.slot, _DAMAGE_REDUCTION_ROW, rank_value)
    units = {str(unit).strip().lower() for unit in reduction_atom["units"]}
    if not units or units != {"%"}:
        raise ValueError(f"{ctx.champion_name} {ctx.slot} damage-reduction atom must use percent")
    duration_atom = required_ability_atom(
        ctx.champion_name,
        champion_data,
        ctx.slot,
        query=AbilityAtomQuery(source=duration_source, behavior="timing", evidence_prefix="active duration@",),
    )
    if [str(unit).strip().lower() for unit in duration_atom["units"]] != ["s"]:
        raise ValueError(f"{ctx.champion_name} {ctx.slot} active-duration atom must use seconds")
    duration = ranked_ability_atom_value(duration_atom, 1, source=duration_source)
    name = ability_name(ability)
    entry = damage_entry(name, rank_value, extract_cooldown(ability, rank_value), 0.0, "magic")
    entry["parts"] = ()
    entry["self_state_events"] = [
        {
            "kind": "damage_modifier",
            "multiplier": 1.0 - percent / 100.0,
            "duration": duration,
            "source": f"{name} · damage reduction",
            "source_atoms": [atom_receipt(reduction_atom), atom_receipt(duration_atom)],
            "all_sources": True,
            "damage_classes": damage_classes,
            "attack_classes": frozenset(AttackClass),
            "_rank": TransitionRank.AURA_ARM,
        }
    ]
    entry["detail"] = detail(percent, duration)
    return entry

def ranked_packet_slot(packet: SlotParser, body: Callable[[SlotCtx, dict[str, Any], dict[str, Any], int], dict[str, Any]],) -> SlotParser:

    def parse(ctx: SlotCtx) -> dict[str, Any] | None:
        entry = packet(ctx)
        if entry is None:
            return None
        ability = ctx.ability()
        slot_rank = ctx.rank_for()
        if ability is None or slot_rank < 1:
            return entry
        return body(ctx, entry, ability, slot_rank)

    return parse

def with_self_shield(
    parser: SlotParser,
    *,
    shield: Callable[[SlotCtx], float],
    window: float,
    source: str,
    detail: Callable[[SlotCtx, float], str],
) -> SlotParser:

    def parse(ctx: SlotCtx) -> dict[str, Any] | None:
        entry = parser(ctx)
        if entry is None:
            return None
        rank_value = entry.get("rank")
        if not rank_value or int(rank_value) < 1:
            return entry
        granted = shield(ctx)
        entry["event_order_certified"] = "single_hit"
        return attach_self_shield(entry, amount=granted, duration=window, source=source, detail=detail(ctx, granted),)

    parse.phase = getattr(parser, "phase", DAMAGE)
    return parse
