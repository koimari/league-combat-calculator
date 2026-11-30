from __future__ import annotations

from collections.abc import Mapping
from functools import partial
from typing import Any

from .event_row_field import optional_field, required_field

__all__ = [
    "COMPOSED_REQUIRED_FIELDS",
    "row_attacker",
    "row_damage",
    "row_damage_type",
    "row_raw_damage",
    "row_sequence",
    "row_source_key",
    "row_target",
    "row_time",
]

COMPOSED_REQUIRED_FIELDS = ("attacker", "damage", "damage_type", "sequence", "source_key", "target", "time")

_required = partial(required_field, kind="composed roster row", stamper="every producer that appends to a composed book")


def row_time(event: Mapping[str, Any]) -> float:
    return float(_required(event, "time"))


def row_damage(event: Mapping[str, Any]) -> float:
    return float(_required(event, "damage"))


def row_damage_type(event: Mapping[str, Any]) -> str:
    return str(_required(event, "damage_type"))


def row_raw_damage(event: Mapping[str, Any]) -> float | None:
    return optional_field(event, "raw_damage", float)


def row_source_key(event: Mapping[str, Any]) -> str:
    return str(_required(event, "source_key"))


def row_sequence(event: Mapping[str, Any]) -> int:
    return int(_required(event, "sequence"))


def row_attacker(event: Mapping[str, Any]) -> str:
    return str(_required(event, "attacker"))


def row_target(event: Mapping[str, Any]) -> str:
    return str(_required(event, "target"))
