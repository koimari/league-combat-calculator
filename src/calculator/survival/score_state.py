from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Any

from .actions import action_key, scheduled_heal_time
from .phases import TransitionRank
from .typed_action import SurvivalAction

class ScoreLedger:
    __slots__ = ("actions", "applied", "compile_event", "current_index", "index_of", "n_actions", "status",)

    records_annotations = False
    records_event_fields = False

    def __init__(
        self,
        n_actions: int,
        *,
        actions: list | None = None,
        index_of: Mapping | None = None,
        compile_event: Callable[..., SurvivalAction] | None = None,
    ) -> None:
        self.n_actions = n_actions
        self.applied: list[float] = [0.0] * n_actions
        self.status = bytearray(n_actions)
        self.actions: list | None = actions
        self.index_of: Mapping | None = index_of
        self.current_index: int = -1
        self.compile_event: Callable[..., SurvivalAction] | None = compile_event

    def write(self, action: SurvivalAction, **fields: Any) -> None:
        if "damage" in fields:
            self._record(action, fields["damage"])
        elif "applied_amount" in fields:
            self._record(action, fields["applied_amount"])

    def restore(self, action: SurvivalAction, **fields: Any) -> None:
        self.write(action, **fields)

    def _record(self, action: SurvivalAction, amount: float) -> None:
        if 0 <= action.aidx < self.n_actions:
            self.applied[action.aidx] = amount

    def annotate(self, action: SurvivalAction, **fields: Any) -> None:
        return None

    def skip(self, action: SurvivalAction, reason: str, *, damage_phase: bool = False, preserve_reason: bool = False,) -> None:
        return

    def trigger_applied(self, action: SurvivalAction) -> bool:
        if action.trigger < 0:
            return True
        return self.status[action.trigger] == 1

    def mark_applied(self, action: SurvivalAction) -> None:
        if 0 <= action.aidx < self.n_actions:
            self.status[action.aidx] = 1

    def mark_blocked(self, action: SurvivalAction) -> None:
        return

    def schedule_heal(self, heal_event: dict[str, Any], recipient_id: str) -> None:
        if self.actions is None or self.index_of is None or self.compile_event is None:
            raise AssertionError(
                "score ledger cannot schedule walk-authored heals without "
                "the live actions list, index_of and compile_event "
                "(compiler wiring)"
            )
        heal_event["_sk"] = action_key(scheduled_heal_time(heal_event), TransitionRank.RECOVERY, recipient_id, heal_event,)
        aidx = self.n_actions
        self.n_actions += 1
        self.applied.append(0.0)
        self.status.append(0)
        action = self.compile_event(
            heal_event,
            TransitionRank.RECOVERY,
            self.index_of[recipient_id],
            self.index_of,
            subject_id=recipient_id,
            aidx=aidx,
        )
        insertion = max(self.current_index + 1, 0)
        while (insertion < len(self.actions) and self.actions[insertion].sort_key <= action.sort_key):
            insertion += 1
        self.actions.insert(insertion, action)

__all__ = ["ScoreLedger"]
