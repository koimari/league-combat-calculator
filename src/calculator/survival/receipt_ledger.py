from __future__ import annotations

from collections.abc import Callable, Mapping, MutableMapping
from typing import Any

from .actions import action_key, scheduled_heal_time
from .outcome_state import OutcomeLedger
from .phases import TransitionRank
from .typed_action import SurvivalAction, TriggerLinkage

class ReceiptLedger(TriggerLinkage):
    __slots__ = (
        "actions",
        "annotating",
        "annotations_written",
        "compile_event",
        "current_index",
        "expanded_healing",
        "healing",
        "index_of",
        "next_aidx",
        "outcomes",
        "records_annotations",
        "trigger_status",
    )

    records_event_fields = True

    def __init__(
        self,
        *,
        actions: list[SurvivalAction],
        index_of: Mapping[str, int],
        compile_event: Callable[..., SurvivalAction],
        annotating: bool = True,
        expanded_healing: MutableMapping[str, list[dict[str, Any]]] | None = None,
        healing: MutableMapping[str, list[dict[str, Any]]] | None = None,
    ) -> None:
        self.compile_event = compile_event
        self.annotating = annotating
        self.records_annotations = annotating
        self.trigger_status: dict[int, str] = {}
        self.actions = actions
        self.current_index = -1
        self.index_of = index_of
        self.expanded_healing = expanded_healing
        self.healing = healing
        self.outcomes = OutcomeLedger(annotating=annotating)
        self.next_aidx = len(actions)

    def write(self, action: SurvivalAction, **fields: Any) -> None:
        self.outcomes.write(action, **fields)
        if action.event is not None:
            action.event.update(fields)

    def restore(self, action: SurvivalAction, **fields: Any) -> None:
        if action.event is not None:
            action.event.update(fields)

    def annotate(self, action: SurvivalAction, **fields: Any) -> None:
        self.outcomes.annotate(action, **fields)
        if action.event is not None and self.annotating:
            action.event.update(fields)

    def skip(self, action: SurvivalAction, reason: str, *, damage_phase: bool = False, preserve_reason: bool = False,) -> None:
        self.outcomes.skip(action, reason, damage_phase=damage_phase, preserve_reason=preserve_reason,)
        if action.event is None:
            return
        if damage_phase:
            if self.annotating:
                action.event.setdefault("pair_damage", float(action.event.get("damage", 0.0) or 0.0))
                action.event["live_damage"] = 0.0
                action.event["overkill"] = 0.0
            action.event["damage"] = 0.0
        action.event["applied_amount"] = 0.0
        if preserve_reason:
            action.event.setdefault("skipped_reason", reason)
        else:
            action.event["skipped_reason"] = reason

    def schedule_heal(self, heal_event: dict[str, Any], recipient_id: str) -> None:
        heal_event["_sk"] = action_key(scheduled_heal_time(heal_event), TransitionRank.RECOVERY, recipient_id, heal_event,)
        if self.expanded_healing is not None:
            self.expanded_healing.setdefault(recipient_id, []).append(heal_event)
            if self.healing is not None:
                self.healing[recipient_id] = self.expanded_healing[recipient_id]
        action = self.compile_event(
            heal_event,
            TransitionRank.RECOVERY,
            self.index_of[recipient_id],
            self.index_of,
            subject_id=recipient_id,
            aidx=self.next_aidx,
        )
        self.next_aidx += 1
        insertion = max(self.current_index + 1, 0)
        while (insertion < len(self.actions) and self.actions[insertion].sort_key <= action.sort_key):
            insertion += 1
        self.actions.insert(insertion, action)
