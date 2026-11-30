import math
from collections.abc import Mapping, Sequence
from types import MappingProxyType
from typing import Any

from ...ability_atoms import ability_field
from ...survival.pricing import AuthoredDeclaration
from ...trigger_stream import TriggerKind
from ..state import FightState
from .breakdown import source_casts, source_damage_type, source_total_damage


def _row_time(row: Mapping[str, Any]) -> float:
    return float(row["time"])


_isfinite = math.isfinite


def _finite_numeric_receipt(value: Any) -> float | None:
    t = type(value)
    if t is float:
        return value if _isfinite(value) else None
    if t is int:
        return float(value)
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    parsed = float(value)
    return parsed if _isfinite(parsed) else None


def _damage_type_fields(by_type: dict[str, float]) -> dict[str, Any]:
    if len(by_type) == 1:
        return {"damage_type": next(iter(by_type))}
    return {"damage_type": "mixed", "damage_by_type": dict(by_type)}


def _ledger_total(events: Sequence[Mapping[str, Any]]) -> float:
    return sum(float(event["damage"]) for event in events)


def _row_damage_parts(entry: Mapping[str, Any]) -> list[tuple[str, float]]:
    by_type = entry.get("damage_by_type")
    if by_type is not None:
        return [(dtype, float(amount)) for dtype, amount in by_type.items() if dtype in {"physical", "magic", "true"} and amount > 0]
    dtype = source_damage_type(entry)
    damage = source_total_damage(entry)
    return [(dtype, damage)] if dtype in {"physical", "magic", "true"} and damage is not None and damage > 0 else []


def _row_declaration_share(declaration: tuple[Any, ...] | None, amount: float, total: float) -> tuple[Any, ...] | None:
    if declaration is None or total <= 0.0:
        return None
    return tuple(AuthoredDeclaration(*declaration).rescaled_by(amount / total))


_EVENT_PHASE_ORDER = {"ability": 0, "auto": 1, "effect": 2, "amplifier": 3}

_VAMP_SOURCE_PREFIXES = ("auto_attacks", "on_hit_")

_CONTROL_TRIGGER_ONLY = frozenset({TriggerKind.CC})

_NO_EVENT_FIELDS: Mapping[str, Any] = MappingProxyType({})

_AUTO_EVENT_FIELDS: Mapping[str, Any] = MappingProxyType({"basic_attack": True})


def _damage_event_row(
    light: bool,
    lean: bool,
    source_key: str,
    damage_type: str,
    *,
    damage: float,
    time: float,
    sequence: int,
    order_value: float,
    phase: str,
    ordinal: int,
    fields: Mapping[str, Any],
    is_ability: bool,
    vamp_source: bool,
    shield_events: list[Any] | None,
) -> Any:
    sort_key = (time, order_value, _EVENT_PHASE_ORDER[phase], sequence)
    raw_damage = fields.get("raw_damage")
    if light:
        return (
            sort_key,
            damage,
            damage_type,
            source_key,
            fields.get("raw_formula"),
            0.0 if raw_damage is None else float(raw_damage),
            fields.get("declared"),
        )
    row: dict[str, Any] = {
        "source_key": source_key,
        "damage_type": damage_type,
        "damage": damage,
        "time": time,
        "sequence": sequence,
        "_lk": sort_key,
    }
    if not lean:
        row["ordinal"] = ordinal
        row["phase"] = phase
        row["order"] = order_value
        missing_ratio = fields.get("source_missing_ratio")
        if missing_ratio is not None:
            row["source_missing_ratio"] = float(missing_ratio)
        precision = fields.get("event_precision")
        if precision is not None:
            row["event_precision"] = str(precision)
    cc_kind = fields.get("cc_kind")
    if cc_kind is not None:
        row["cc_kind"] = str(cc_kind)
    if cc_kind is not None or fields.get("cc_reviewed"):
        row["cc_reviewed"] = True
    cc_duration = fields.get("cc_duration")
    if cc_duration is not None and float(cc_duration) > 0.0:
        row["cc_duration"] = float(cc_duration)
    if fields.get("skillshot"):
        row["skillshot"] = True
    if fields.get("area_damage"):
        row["area_damage"] = True
    if fields.get("cast_while_disabled"):
        row["cast_while_disabled"] = True
    if fields.get("damage_over_time"):
        row["damage_over_time"] = True
    source_atoms = fields.get("control_source_atoms")
    if source_atoms:
        row["control_source_atoms"] = [dict(atom) for atom in source_atoms if isinstance(atom, Mapping)]
    for passthrough in ("amplified", "deathfire_category", "trigger_source"):
        if passthrough in fields:
            row[passthrough] = fields[passthrough]
    trigger_time = fields.get("trigger_time")
    if trigger_time is not None:
        row["trigger_time"] = float(trigger_time)
    stack_cast = fields.get("_stack_cast_time")
    if stack_cast is not None:
        row["_stack_cast_time"] = float(stack_cast)
    if is_ability:
        row["is_ability"] = True
    shield = fields.get("self_shield")
    if shield is None and shield_events is not None and ordinal <= len(shield_events):
        shield = shield_events[ordinal - 1]
    if isinstance(shield, (dict, Mapping)):
        row["self_shield"] = dict(shield)
    if raw_damage is not None:
        row["raw_damage"] = float(raw_damage)
    resistance_met = fields.get("resistance_met")
    if resistance_met is not None:
        row["resistance_met"] = float(resistance_met)
    raw_formula = fields.get("raw_formula")
    if raw_formula is not None:
        row["raw_formula"] = raw_formula
    declared = fields.get("declared")
    if declared is not None:
        row["declared"] = declared
    basic_attack = fields.get("basic_attack")
    if basic_attack:
        row["basic_attack"] = True
    if basic_attack or vamp_source:
        row["omnivamp_effectiveness"] = 1.0
    return row


_CAST_TIME_RESOLUTION = 5e-4

_CERTIFIED_CAST_PRECISIONS = frozenset({"single_hit", "auto_stack_proc"})


def _item_proc_precision(state: FightState, slot: str) -> str:
    info = state.ability_damages.get(slot)
    if isinstance(info, Mapping):
        certified = info.get("event_order_certified")
        if isinstance(certified, str) and certified in _CERTIFIED_CAST_PRECISIONS:
            return "exact"
        dot = float(ability_field(info, "dot_duration"))
    else:
        dot = 0.0
    row = state.breakdown
    if isinstance(row, Mapping):
        row = row.get(slot)
    cast_order = state.cast_order
    if cast_order is not None and slot in cast_order and isinstance(row, Mapping):
        casts = source_casts(row)
        if casts is not None and casts > 0 and dot <= 0.0:
            return "exact"
    return "cast_boundary"
