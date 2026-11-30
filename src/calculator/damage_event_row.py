from __future__ import annotations

from collections.abc import Mapping
from functools import partial
from typing import Any

from .event_row_field import optional_field, required_field

__all__ = [
    "REQUIRED_FIELDS",
    "event_cc_duration",
    "event_damage",
    "event_damage_type",
    "event_execute_threshold_ratio",
    "event_phase",
    "event_precision",
    "event_raw_damage",
    "event_source",
    "event_time",
]

REQUIRED_FIELDS = ("time", "damage", "damage_type", "source")

_required = partial(required_field, kind="damage event", stamper="every walk that authors one")


def event_time(event: Mapping[str, Any]) -> float:
    return float(_required(event, "time"))


def event_damage(event: Mapping[str, Any]) -> float:
    return float(_required(event, "damage"))


def event_damage_type(event: Mapping[str, Any]) -> str:
    return str(_required(event, "damage_type"))


def event_source(event: Mapping[str, Any]) -> str:
    return str(_required(event, "source"))


def event_raw_damage(event: Mapping[str, Any]) -> float | None:
    return optional_field(event, "raw_damage", float)


def event_precision(event: Mapping[str, Any]) -> str | None:
    return optional_field(event, "event_precision", str)


def event_execute_threshold_ratio(event: Mapping[str, Any]) -> float | None:
    return optional_field(event, "execute_threshold_ratio", float)


def event_phase(event: Mapping[str, Any]) -> str | None:
    return optional_field(event, "phase", str)


def event_cc_duration(event: Mapping[str, Any]) -> float | None:
    return optional_field(event, "cc_duration", float)
