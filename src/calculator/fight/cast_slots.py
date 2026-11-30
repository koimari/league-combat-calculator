from collections.abc import Mapping
from typing import Any

from ..ability_atoms import ability_field, ability_payload
from ..champions.cast_arming import declared_rules, ready_at
from .results import RotationResult
from .state import FightState

DEFAULT_CAST_ORDER = ("Q", "Q2", "W", "E", "R")


def _base_slot(key: str) -> str:
    return key.split("_", 1)[0].rstrip("0123456789")


def _slot_is_cast(key: str, info: Mapping[str, Any], cast_order: "list[str] | None", casts_nothing: bool = False) -> bool:
    base = _base_slot(key)
    if base not in ("Q", "W", "E", "R") or info.get("innate_grant"):
        return True
    if casts_nothing:
        return False
    if info.get("off_rotation_grant") or cast_order is None:
        return True
    return key in cast_order or base in cast_order


def slot_cast_start(state: FightState, key: str) -> float:
    base = _base_slot(key)
    cast_start = 0.0
    for slot in state.cast_order:
        if slot in (key, base):
            return max(cast_start, _armed_at(state, key, base))
        cast_start += float(ability_field(ability_payload(state.ability_damages, slot), "cast_time"))
    return 0.0


def _armed_at(state: FightState, key: str, base: str) -> float:
    rules = declared_rules(state.ability_damages)
    rule = rules.get(key) or rules.get(base)
    if rule is None:
        return 0.0
    armed = ready_at(rule, state.ambient_impacts())
    return min(armed, state.fight_duration_seconds)


def _damaging_cast_times(state: FightState, rotation: RotationResult) -> list[float]:
    damaging_slots = {slot for slot, entry in state.ability_damages.items() if float(ability_field(entry, "total_raw")) > 0}
    return sorted(float(event["time"]) for event in rotation.cast_events if event.get("slot") in damaging_slots)
