from __future__ import annotations

import math
from collections.abc import Mapping
from typing import Any

from .phases import TransitionRank, ordering_slot


def event_sequence(event: Mapping[str, Any]) -> int:
    value = event.get("sequence", event.get("_trigger_sequence", 0))
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return 0


def event_timestamp(event: Mapping[str, Any]) -> float:
    value = event.get("time", 0.0)
    try:
        parsed = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError("event time must be numeric") from exc
    if not math.isfinite(parsed):
        raise ValueError("event time must be finite")
    return parsed


def participant_order(participant_id: object) -> tuple[int, str]:
    text = str(participant_id or "")
    if text == "main":
        return (0, text)
    if text.startswith("ally:"):
        return (1, text)
    if text.startswith("enemy:"):
        return (2, text)
    return (3, text)


ActionSortKey = tuple[float, TransitionRank, int, int, str, str, str, str]


def scheduled_heal_time(heal_event: Mapping[str, Any]) -> float:
    time = heal_event.get("time")
    if time is None:
        raise ValueError(
            "a walk-authored heal carries no 'time'; the producer "
            f"({heal_event.get('source_key', '<unnamed>')!r}) must stamp when "
            "it lands, because the ledger cannot place it otherwise"
        )
    return float(time)


def action_key(event_time: float, phase: TransitionRank, participant_id: str, event: Mapping[str, Any]) -> ActionSortKey:
    time_value = float(event_time)
    if not math.isfinite(time_value):
        raise ValueError(
            f"action_key: event time must be finite, got {event_time!r} "
            f"(event_id={event.get('_event_id')!r}); a non-finite timestamp "
            "cannot establish a stable total order"
        )
    source_id = event.get("attacker", participant_id)
    return (
        time_value,
        ordering_slot(phase),
        event_sequence(event),
        *participant_order(source_id),
        str(participant_id),
        str(event.get("_event_id", "")),
        str(event.get("source", event.get("source_key", ""))),
    )


__all__ = ["action_key", "event_sequence", "event_timestamp", "participant_order"]
