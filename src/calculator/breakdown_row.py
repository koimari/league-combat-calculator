from __future__ import annotations

from collections.abc import Mapping
from functools import partial
from typing import Any

from .event_row_field import required_field

__all__ = [
    "breakdown_champion",
    "breakdown_participant_id",
    "breakdown_sources",
    "breakdown_team",
    "breakdown_total_damage",
    "survival_effective_health",
    "survival_healing_received",
    "survival_healing_reduced",
    "survival_health_damage",
    "survival_shield_absorbed",
    "survival_support_shield_received",
]

_ledger = partial(required_field, kind="breakdown row", stamper="Ledgers.empty and program.views.breakdown")

_survival = partial(required_field, kind="survival row", stamper="program.views.survival.survival_leaves")


def breakdown_participant_id(row: Mapping[str, Any]) -> str:
    return str(_ledger(row, "participant_id"))


def breakdown_team(row: Mapping[str, Any]) -> str:
    return str(_ledger(row, "team"))


def breakdown_champion(row: Mapping[str, Any]) -> str:
    return str(_ledger(row, "champion"))


def breakdown_total_damage(row: Mapping[str, Any]) -> float:
    return _ledger(row, "total_damage")


def breakdown_sources(row: Mapping[str, Any]) -> Mapping[str, Any]:
    return _ledger(row, "sources")


def survival_health_damage(row: Mapping[str, Any]) -> float:
    return _survival(row, "health_damage")


def survival_shield_absorbed(row: Mapping[str, Any]) -> float:
    return _survival(row, "shield_absorbed")


def survival_effective_health(row: Mapping[str, Any]) -> float:
    return _survival(row, "effective_health")


def survival_healing_received(row: Mapping[str, Any]) -> float:
    return _survival(row, "healing_received")


def survival_healing_reduced(row: Mapping[str, Any]) -> float:
    return _survival(row, "healing_reduced")


def survival_support_shield_received(row: Mapping[str, Any]) -> float:
    return _survival(row, "support_shield_received")
