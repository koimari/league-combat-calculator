from __future__ import annotations

from collections.abc import Mapping, Sequence
from functools import partial
from typing import Any

from .event_row_field import required_field

__all__ = [
    "FIGHT_RESULT_REQUIRED_FIELDS",
    "result_breakdown",
    "result_cast_timeline",
    "result_control_events",
    "result_damage_events",
    "result_keystone",
    "result_keystone_state_events",
    "result_self_healing_events",
    "result_self_state_events",
    "result_timeline_coverage",
    "result_total_damage",
]

FIGHT_RESULT_REQUIRED_FIELDS = (
    "breakdown",
    "cast_timeline",
    "control_events",
    "damage_events",
    "keystone",
    "keystone_state_events",
    "self_healing_events",
    "self_state_events",
    "timeline_coverage",
    "total_damage",
)

_required = partial(required_field, kind="fight result", stamper="pipeline.run_fight")


def result_damage_events(result: Mapping[str, Any]) -> Sequence[Any]:
    return _required(result, "damage_events")


def result_cast_timeline(result: Mapping[str, Any]) -> Sequence[Mapping[str, Any]]:
    return _required(result, "cast_timeline")


def result_control_events(result: Mapping[str, Any]) -> Sequence[Mapping[str, Any]]:
    return _required(result, "control_events")


def result_self_healing_events(result: Mapping[str, Any]) -> Sequence[Mapping[str, Any]]:
    return _required(result, "self_healing_events")


def result_self_state_events(result: Mapping[str, Any]) -> Sequence[Mapping[str, Any]]:
    return _required(result, "self_state_events")


def result_keystone_state_events(result: Mapping[str, Any]) -> Sequence[Mapping[str, Any]]:
    return _required(result, "keystone_state_events")


def result_breakdown(result: Mapping[str, Any]) -> Mapping[str, Any]:
    return _required(result, "breakdown")


def result_total_damage(result: Mapping[str, Any]) -> float:
    return float(_required(result, "total_damage"))


def result_timeline_coverage(result: Mapping[str, Any]) -> Mapping[str, Any]:
    return _required(result, "timeline_coverage")


def result_keystone(result: Mapping[str, Any]) -> str:
    return str(_required(result, "keystone"))
