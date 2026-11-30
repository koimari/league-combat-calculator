from collections.abc import Mapping
from dataclasses import replace
from typing import Any

from ..ability_atoms import (AbilityAtomQuery, ranked_ability_atom_value, required_ability_atom, required_ranked_attribute_atom,)
from ..ability_spec import DamagePart
from ..control_spec import ControlEvent, ControlScope
from .slot_context import DAMAGE, PENDING_CONTROL_EVENTS, SlotCtx, SlotParser
from .slot_extract import _axis_index, ability_name, extract_cooldown, extract_named

def resolve_source(ctx: SlotCtx, source: tuple[str, int] | None,) -> tuple[dict[str, Any] | None, str]:
    src_slot, src_index = source or (ctx.slot, 0)
    return ctx.ability(src_slot, src_index), src_slot

def _control_duration_atom(
    ctx: SlotCtx,
    source: tuple[str, int] | None,
    attribute: str,
    rank: int,
    *,
    effect_index: int = 0,
) -> tuple[float, dict[str, Any]]:
    src_slot, src_index = source or (ctx.slot, 0)
    champion_data = {"name": ctx.champion_name, "abilities": ctx.abilities}
    try:
        value, atom = required_ranked_attribute_atom(ctx.champion_name, champion_data, src_slot, attribute, rank, entry_index=src_index,)
    except KeyError:
        source_path = (f"{ctx.champion_name}.{src_slot}[{src_index}].effects[{effect_index}]" ".description")
        query = AbilityAtomQuery(source=source_path, behavior="timing", evidence_prefix="control duration@",)
        atom = required_ability_atom(ctx.champion_name, champion_data, src_slot, query=query,)
        value = ranked_ability_atom_value(atom, 1, source=source_path)
    _require_seconds(ctx, src_slot, atom)
    return value, atom_receipt(atom)

ATOM_RECEIPT_KEYS = ("atom_id", "behavior", "source", "values", "units", "evidence", "hash",)

def atom_receipt(atom: Mapping[str, Any]) -> dict[str, Any]:
    return {key: atom[key] for key in ATOM_RECEIPT_KEYS}

_PROSE_CONTROL_PREFIXES = {"prose": "control duration@", "active": "active duration@"}

def _prose_control_atom(
    ctx: SlotCtx,
    source: tuple[str, int] | None,
    effect_index: int,
    duration_source: str,
) -> tuple[float, dict[str, Any]]:
    src_slot, src_index = source or (ctx.slot, 0)
    champion_data = {"name": ctx.champion_name, "abilities": ctx.abilities}
    source_path = (f"{ctx.champion_name}.{src_slot}[{src_index}].effects[{effect_index}]" ".description")
    atom = required_ability_atom(
        ctx.champion_name,
        champion_data,
        src_slot,
        query=AbilityAtomQuery(source=source_path, behavior="timing", evidence_prefix=_PROSE_CONTROL_PREFIXES[duration_source],),
    )
    value = ranked_ability_atom_value(atom, 1, source=source_path)
    _require_seconds(ctx, src_slot, atom)
    return value, atom_receipt(atom)

def _control_magnitude_atom(ctx: SlotCtx, source: tuple[str, int] | None, attribute: str, rank: int,) -> tuple[float, dict[str, Any]]:
    src_slot, src_index = source or (ctx.slot, 0)
    value, atom = required_ranked_attribute_atom(
        ctx.champion_name,
        {"name": ctx.champion_name, "abilities": ctx.abilities},
        src_slot,
        attribute,
        rank,
        entry_index=src_index,
    )
    return value, atom_receipt(atom)

def _require_seconds(ctx: SlotCtx, src_slot: str, atom: Mapping[str, Any]) -> None:
    units = atom.get("units", [])
    allowed_units = {"seconds", "s"}
    if not isinstance(units, list) or any(str(unit).strip().lower() not in allowed_units for unit in units):
        raise ValueError(f"{ctx.champion_name} {src_slot} control duration atom must use seconds")

def resolve_casts(casts: int | str, ability: dict[str, Any], rank: int, level: int | None = None,) -> float:
    if isinstance(casts, str):
        count = extract_named(ability, casts, rank, level=level)
        return count if count > 0 else 1.0
    return float(casts)

def extract_recharge(ability: dict[str, Any], rank: int, *, level: int | None = None) -> float:
    rates = ability.get("rechargeRate") or []
    if not rates:
        return extract_cooldown(ability, rank, level=level)
    return float(rates[_axis_index(rates, rank, level)])

def with_control(
    parser: SlotParser,
    *,
    duration_attr: str,
    kind: str | None = None,
    source: tuple[str, int] | None = None,
    ranks: str = "rank",
    part_index: int = 0,
    effect_index: int = 0,
) -> SlotParser:
    if kind is not None and not kind.strip():
        raise ValueError("with_control kind must be a non-empty string")
    if ranks not in {"rank", "level"}:
        raise ValueError("with_control ranks must be 'rank' or 'level'")

    def parse(ctx: SlotCtx) -> dict[str, Any] | None:
        entry = parser(ctx)
        if entry is None:
            return None
        ability, source_slot = resolve_source(ctx, source)
        if ability is None:
            raise ValueError(f"{ctx.champion_name} {ctx.slot}: control source ability is missing")
        rank = ctx.level if ranks == "level" else ctx.rank_for(source_slot)
        duration, duration_atom = _control_duration_atom(ctx, source, duration_attr, rank, effect_index=effect_index)
        if duration <= 0.0:
            raise ValueError(f"{ctx.champion_name} {ctx.slot}: sourced control duration " f"{duration_attr!r} is missing or zero")
        parts = list(entry.get("parts", ()))
        if not parts or part_index >= len(parts):
            raise ValueError(f"{ctx.champion_name} {ctx.slot}: control part index " f"{part_index} is absent")
        if not isinstance(parts[part_index], DamagePart):
            raise TypeError(f"{ctx.champion_name} {ctx.slot}: control part is not a DamagePart")
        part = parts[part_index]
        parts[part_index] = replace(
            part,
            cc_kind=kind if kind is not None else part.cc_kind,
            cc_duration=duration,
            control_source_atoms=(
                *part.control_source_atoms,
                {key: duration_atom[key] for key in ("atom_id", "behavior", "source", "values", "units", "evidence", "hash",)},
            ),
        )
        entry["parts"] = tuple(parts)
        return entry

    parse.phase = getattr(parser, "phase", DAMAGE)
    return parse

def park_control_interval(
    entry: dict[str, Any],
    duration: float,
    *,
    time_offset: float | None = 0.0,
    magnitude: float = 0.0,
    scope: ControlScope = ControlScope.EVERY_TARGET,
) -> None:
    entry[PENDING_CONTROL_EVENTS] = (
        *tuple(entry.get(PENDING_CONTROL_EVENTS, ())),
        {"duration": float(duration), "time_offset": time_offset, "magnitude": float(magnitude), "scope": scope},
    )

def with_control_event(
    parser: SlotParser,
    *,
    duration_attr: str | None = None,
    duration_source: str = "attribute",
    magnitude_attr: str | None = None,
    kind: str | None = None,
    time_offset: float | None = 0.0,
    effect_index: int = 0,
    scope: ControlScope = ControlScope.EVERY_TARGET,
) -> SlotParser:
    if kind is not None and not kind.strip():
        raise ValueError("with_control_event kind must be a non-empty string")
    if duration_source not in {"attribute", "prose", "active"}:
        raise ValueError("with_control_event duration_source must be 'attribute', 'prose' " "or 'active'")
    if (duration_source == "attribute") != (duration_attr is not None):
        raise ValueError("with_control_event names duration_attr for an attribute source " "and omits it for a prose or active one")

    def parse(ctx: SlotCtx) -> dict[str, Any] | None:
        entry = parser(ctx)
        ability, source_slot = resolve_source(ctx, None)
        if ability is None:
            raise ValueError(f"{ctx.champion_name} {ctx.slot}: control source ability is missing")
        rank = ctx.rank_for(source_slot)
        if rank < 1:
            return entry
        if duration_source != "attribute":
            duration, duration_atom = _prose_control_atom(ctx, None, effect_index, duration_source)
        else:
            duration, duration_atom = _control_duration_atom(ctx, None, duration_attr, rank, effect_index=effect_index)
        if duration <= 0.0:
            raise ValueError(
                f"{ctx.champion_name} {ctx.slot}: sourced control duration "
                f"{duration_attr or duration_source!r} is missing or zero"
            )
        magnitude = 0.0
        magnitude_atom = None
        if magnitude_attr is not None:
            magnitude, magnitude_atom = _control_magnitude_atom(ctx, None, magnitude_attr, rank)
            if magnitude <= 0.0:
                raise ValueError(f"{ctx.champion_name} {ctx.slot}: sourced control magnitude " f"{magnitude_attr!r} is missing or zero")
        if entry is None:
            entry = {
                "name": ability_name(ability),
                "rank": rank,
                "cooldown": extract_cooldown(ability, rank),
                "damage_type": "magic",
                "total_raw": 0.0,
                "parts": (),
            }
        if kind is None:
            park_control_interval(entry, duration, time_offset=time_offset, magnitude=magnitude, scope=scope,)
        else:
            controls = list(entry.get("control_events", ()))
            controls.append(ControlEvent(kind, duration, magnitude=magnitude, time_offset=time_offset, skillshot=False, scope=scope,))
            entry["control_events"] = tuple(controls)
        entry["control_source_atoms"] = [
            *entry.get("control_source_atoms", []),
            duration_atom,
            *([magnitude_atom] if magnitude_atom is not None else []),
        ]
        return entry

    parse.phase = getattr(parser, "phase", DAMAGE)
    return parse
