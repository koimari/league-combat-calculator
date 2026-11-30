from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from typing import Any

from .cleanse_declarations import CleanseActivation
from .control_intervals import (_interval_bounds, _interval_kind, interval_active, merged_interval_duration, truncate_intervals,)
from .control_spec import DISPLACEMENT_CC_KINDS
from .crowd_control_eligibility import KNOWN_CONTROL_KINDS
from .delivery_facts import stable_event_key
from .state_timeline import SourceReceipt

CAST_BLOCKING_CONTROL_KINDS: frozenset[str] = frozenset({"stasis", "suppression"})

NEVER_CLEANSABLE_CONTROL_KINDS: frozenset[str] = frozenset({"stasis"})

TOOLTIP_ONLY_CONTROL_KINDS: frozenset[str] = frozenset({"disarm", "nearsight"})

def resolve_excluded_kinds(declared: Iterable[str]) -> frozenset[str]:
    kinds = frozenset(str(kind) for kind in declared)
    if kinds & DISPLACEMENT_CC_KINDS:
        kinds |= DISPLACEMENT_CC_KINDS
    return kinds | NEVER_CLEANSABLE_CONTROL_KINDS

def _control_entries(interval: Mapping[str, Any]) -> dict[str, Any]:
    start, end = _interval_bounds(interval)
    return {
        "control_kind": _interval_kind(interval),
        "source": str(interval.get("source", "") or ""),
        "start": round(start, 9),
        "end": round(end, 9),
    }

@dataclass(frozen=True, slots=True)
class CleanseEligibility:
    declaration: dict[str, Any]
    source: SourceReceipt | None = None

    def _item(self) -> str:
        return str(self.declaration.get("item", ""))

    def _excluded(self) -> frozenset[str]:
        return resolve_excluded_kinds(self.declaration.get("excluded_control_kinds", ()))

    def _scope(self) -> str:
        return str(self.declaration.get("target_scope", ""))

    def public_receipt(self) -> dict[str, Any]:
        return {
            "item": self._item(),
            "active_name": self.declaration.get("active_name"),
            "target_scope": self._scope(),
            "excluded_control_kinds": sorted(self._excluded()),
            "cooldown_seconds": self.declaration.get("cooldown_seconds"),
            "cooldown_source_gap": bool(self.declaration.get("cooldown_source_gap")),
            "source": self.source.public() if self.source is not None else None,
        }

    def decide(self, action: CleanseActivation, *, holder: Mapping[str, Any] | None = None,) -> CleanseDecision:
        activation = float(getattr(action, "time", 0.0) or 0.0)
        event_key = stable_event_key(action)
        target = str(getattr(action, "target", "") or "")
        holder_id = str(getattr(action, "holder", "") or "") or target
        intervals = [dict(interval) for interval in (getattr(action, "active_controls", None) or ())]
        holder_state = dict(holder or {})
        raw_uses = holder_state.get("uses_remaining", 1)
        uses_remaining = int(raw_uses) if raw_uses is not None else 1
        item_held = holder_state.get("item_held", True)
        if not isinstance(item_held, bool):
            item_held = True
        excluded = self._excluded()
        scope = self._scope()

        if scope == "self":
            if target != holder_id:
                return self._decision(
                    eligible=False,
                    reason="target_not_selected",
                    action=action,
                    intervals=intervals,
                    activation=activation,
                    use_consumed=False,
                    event_key=event_key,
                )
        elif scope == "self_and_all_teammates":
            if not target:
                return self._decision(
                    eligible=False,
                    reason="target_not_selected",
                    action=action,
                    intervals=intervals,
                    activation=activation,
                    use_consumed=False,
                    event_key=event_key,
                )
        elif scope == "explicit_selected_ally" and (not target or target == holder_id):
            return self._decision(
                eligible=False,
                reason="target_not_selected",
                action=action,
                intervals=intervals,
                activation=activation,
                use_consumed=False,
                event_key=event_key,
            )
        if not item_held:
            return self._decision(
                eligible=False,
                reason="not_armed",
                action=action,
                intervals=intervals,
                activation=activation,
                use_consumed=False,
                event_key=event_key,
            )
        if uses_remaining <= 0:
            return self._decision(
                eligible=False,
                reason="use_spent",
                action=action,
                intervals=intervals,
                activation=activation,
                use_consumed=False,
                event_key=event_key,
            )

        unknown = [interval for interval in intervals if _interval_kind(interval) not in KNOWN_CONTROL_KINDS]
        if unknown:
            return self._decision(
                eligible=False,
                reason="unknown_control",
                action=action,
                intervals=intervals,
                activation=activation,
                use_consumed=False,
                event_key=event_key,
            )

        active = [i for i in intervals if interval_active(i, activation)]

        if scope == "self":
            blocked = [i for i in active if _interval_kind(i) in CAST_BLOCKING_CONTROL_KINDS]
            if blocked:
                return self._decision(
                    eligible=False,
                    reason="caster_control_blocks_cleanse",
                    action=action,
                    intervals=intervals,
                    activation=activation,
                    use_consumed=False,
                    event_key=event_key,
                )

        eligible_active = [i for i in active if _interval_kind(i) not in excluded]
        if not eligible_active:
            if not active:
                reason = "control_not_active"
                use_consumed = True
            else:
                reason = "excluded_control_kind"
                use_consumed = True
            return self._decision(
                eligible=False,
                reason=reason,
                action=action,
                intervals=intervals,
                activation=activation,
                use_consumed=use_consumed,
                event_key=event_key,
            )

        eligible_kinds = frozenset(KNOWN_CONTROL_KINDS) - excluded
        kept, removed = truncate_intervals(intervals, activation, eligible_kinds)
        return self._decision(
            eligible=True,
            reason="",
            action=action,
            intervals=intervals,
            activation=activation,
            use_consumed=True,
            event_key=event_key,
            _kept=kept,
            _removed=removed,
        )

    def _decision(
        self,
        *,
        eligible: bool,
        reason: str,
        action: CleanseActivation,
        intervals: list[dict[str, Any]],
        activation: float,
        use_consumed: bool,
        event_key: str,
        _kept: list[dict[str, Any]] | None = None,
        _removed: list[dict[str, Any]] | None = None,
    ) -> CleanseDecision:
        if _kept is None:
            if eligible:
                eligible_kinds = frozenset(KNOWN_CONTROL_KINDS) - self._excluded()
                _kept, _removed = truncate_intervals(intervals, activation, eligible_kinds)
            else:
                _kept, _removed = list(intervals), []
        active = [i for i in intervals if interval_active(i, activation)]
        excluded = self._excluded()
        if reason == "caster_control_blocks_cleanse":
            rejected = list(active)
            rejected_reason = "caster_control_blocks_cleanse"
        else:
            rejected = [i for i in active if _interval_kind(i) not in KNOWN_CONTROL_KINDS or _interval_kind(i) in excluded]
            rejected_reason = ("excluded_control_kind" if reason != "unknown_control" else "unknown_control")
        return CleanseDecision(
            eligible=eligible,
            reason=reason,
            item=self._item(),
            activation_time=float(activation),
            target=str(getattr(action, "target", "") or ""),
            event_key=event_key,
            active_controls_before=[_control_entries(i) for i in active],
            removed_controls=[{**_control_entries(i), "reason": ""} for i in _removed],
            rejected_controls=[{**_control_entries(i), "reason": rejected_reason} for i in rejected],
            intervals_after=[_control_entries(i) for i in _kept],
            downtime_before=merged_interval_duration(intervals),
            downtime_after=merged_interval_duration(_kept),
            use_consumed=use_consumed,
            declaration=self.declaration,
        )

@dataclass(frozen=True, slots=True)
class CleanseDecision:
    eligible: bool
    reason: str = ""
    item: str = ""
    activation_time: float = 0.0
    target: str = ""
    event_key: str = ""
    active_controls_before: list[dict[str, Any]] = field(default_factory=list)
    removed_controls: list[dict[str, Any]] = field(default_factory=list)
    rejected_controls: list[dict[str, Any]] = field(default_factory=list)
    intervals_after: list[dict[str, Any]] = field(default_factory=list)
    downtime_before: float = 0.0
    downtime_after: float = 0.0
    use_consumed: bool = False
    declaration: dict[str, Any] = field(default_factory=dict)

    def public_receipt(self) -> dict[str, Any]:
        return {
            "eligible": self.eligible,
            "reason": self.reason,
            "item": self.item,
            "activation_time": round(self.activation_time, 6),
            "target": self.target,
            "active_controls_before": [dict(entry) for entry in self.active_controls_before],
            "removed_controls": [dict(entry) for entry in self.removed_controls],
            "rejected_controls": [dict(entry) for entry in self.rejected_controls],
            "intervals_after": [dict(entry) for entry in self.intervals_after],
            "downtime_before": round(self.downtime_before, 6),
            "downtime_after": round(self.downtime_after, 6),
            "use_consumed": self.use_consumed,
        }

__all__ = ["CAST_BLOCKING_CONTROL_KINDS", "CleanseDecision", "CleanseEligibility", "resolve_excluded_kinds"]
