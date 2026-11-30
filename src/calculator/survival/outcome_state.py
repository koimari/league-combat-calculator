from __future__ import annotations

from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from typing import Any

from ..quantity import Measured, Quantity, Starved, StarvedSignal, StructuralZero
from .event_slots import NO_SLOT
from .typed_action import SurvivalAction, TriggerLinkage

__all__ = ["OUTCOME_FIELDS", "Outcome", "OutcomeLedger", "duplicate_applied", "outcome_quantity", "outcome_rewritten"]


def outcome_quantity(value: float | None, skipped_reason: str | None) -> Quantity:
    if skipped_reason is not None and not value:
        return StructuralZero(reason=str(skipped_reason))
    return Measured(amount=float(value or 0.0))


OUTCOME_FIELDS: tuple[str, ...] = ("applied", "absorbed", "to_health", "overkill", "skipped_reason")


def outcome_rewritten(slot: int, field: str, old: object, new: object) -> StarvedSignal:
    return StarvedSignal(
        f"action slot {slot} already recorded {field}={old!r}; a second "
        f"write of {new!r} would replace an answer rather than revise it.",
        field,
        f"action slot {slot}",
        (f"two rules answered this field for one transition — {old!r} " f"and {new!r} — so the ledger holds no single answer to publish"),
    )


def duplicate_applied(key: tuple[str, int, int], first: int, second: int) -> StarvedSignal:
    mechanic, subject, event = key
    return StarvedSignal(
        f"two applied contributions for mechanic {mechanic!r} on subject "
        f"{subject} at event {event}: action slots {first} and {second}. "
        "At most one applied contribution exists per "
        "(mechanic, subject, event_id) across all producers (D-62)",
        "applied",
        f"{mechanic!r} on subject {subject} at event {event}",
        (
            f"action slots {first} and {second} both claimed this "
            "contribution, so the applied number for the key is a double "
            "count rather than an answer"
        ),
    )


@dataclass(frozen=True, slots=True)
class Outcome:
    applied: float = 0.0
    absorbed: float = 0.0
    to_health: float = 0.0
    overkill: float = 0.0
    skipped_reason: str | None = None


class OutcomeLedger(TriggerLinkage):
    __slots__ = ("_applied_by", "_fields", "annotating", "records_annotations", "trigger_status")

    records_event_fields = True

    _WRITE_ALIASES: Mapping[str, str] = {
        "damage": "applied",
        "applied_amount": "applied",
        "_applied_to_health": "to_health",
        "overkill": "overkill",
        "shield_absorbed": "absorbed",
        "skipped_reason": "skipped_reason",
    }

    def __init__(self, *, annotating: bool = False) -> None:
        self.annotating = annotating
        self.records_annotations = annotating
        self._fields: dict[int, dict[str, Any]] = {}
        self.trigger_status: dict[int, str] = {}
        self._applied_by: dict[tuple[Any, ...], int] = {}

    def write(self, action: SurvivalAction, **fields: Any) -> None:
        slot = action.aidx
        if slot == NO_SLOT:
            return
        recorded = self._fields.setdefault(slot, {})
        for name, value in fields.items():
            field = self._WRITE_ALIASES.get(name)
            if field is None:
                continue
            if field in recorded:
                raise outcome_rewritten(slot, field, recorded[field], value)
            if field == "applied":
                self._claim_applied(action, slot)
            recorded[field] = value

    def _claim_applied(self, action: SurvivalAction, slot: int) -> None:
        if action.event_slot == NO_SLOT:
            return
        key = (action.source_key, action.subject, action.event_slot)
        first = self._applied_by.setdefault(key, slot)
        if first != slot:
            raise duplicate_applied(key, first, slot)

    def restore(self, action: SurvivalAction, **fields: Any) -> None:
        pass

    def annotate(self, action: SurvivalAction, **fields: Any) -> None:
        if self.annotating:
            self.write(action, **fields)

    def skip(self, action: SurvivalAction, reason: str, *, damage_phase: bool = False, preserve_reason: bool = False) -> None:
        slot = action.aidx
        if slot == NO_SLOT:
            return
        recorded = self._fields.setdefault(slot, {})
        if "skipped_reason" in recorded:
            if preserve_reason:
                return
            raise outcome_rewritten(slot, "skipped_reason", recorded["skipped_reason"], reason)
        recorded["skipped_reason"] = reason

    def schedule_heal(self, heal_event: dict[str, Any], recipient_id: str) -> None:
        raise AssertionError(
            f"the outcome ledger cannot schedule a walk-authored heal for "
            f"{recipient_id!r}; the packet ({heal_event.get('source_key', '')!r}) "
            f"belongs to the compiler, not to the projection"
        )

    def get(self, action_slot: int) -> Outcome:
        recorded = self._fields.get(action_slot, {})
        return Outcome(
            applied=float(recorded.get("applied", 0.0) or 0.0),
            absorbed=float(recorded.get("absorbed", 0.0) or 0.0),
            to_health=float(recorded.get("to_health", 0.0) or 0.0),
            overkill=float(recorded.get("overkill", 0.0) or 0.0),
            skipped_reason=recorded.get("skipped_reason"),
        )

    def quantity(self, action_slot: int, field: str) -> Quantity:
        if field not in OUTCOME_FIELDS or field == "skipped_reason":
            raise ValueError(
                f"{field!r} is not a numeric outcome field; one of "
                f"{[name for name in OUTCOME_FIELDS if name != 'skipped_reason']} "
                f"was expected"
            )
        recorded = self._fields.get(action_slot, {})
        if field in recorded:
            return outcome_quantity(recorded[field], None)
        skipped_reason = recorded.get("skipped_reason")
        if skipped_reason is not None:
            return outcome_quantity(0.0, skipped_reason)
        return Starved(
            field=field,
            producer=f"action slot {action_slot}",
            reason=("the outcome ledger holds no write and no refusal for this " "slot, so it cannot say whether the rule ran"),
        )

    def slots(self) -> Iterator[int]:
        return iter(self._fields)
