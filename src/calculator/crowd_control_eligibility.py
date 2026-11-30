from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from .control_spec import (ACTION_BLOCKING_CC_KINDS, CC_KIND_VOCABULARY, HARD_CONTROL_CC_KINDS, NO_CONTROL_KIND, NON_BLOCKING_CC_KINDS,)
from .delivery_facts import CombatantFacts, DefenseWindow, PacketFacts, stable_event_key
from .shield_pools import ShieldPools, TimedShield
from .state_timeline import SourceReceipt

_EPS = 1e-9

KNOWN_CONTROL_KINDS: frozenset[str] = frozenset(CC_KIND_VOCABULARY) - {NO_CONTROL_KIND}

@dataclass(frozen=True, slots=True)
class ControlProfile:
    kind: str = ""
    blocking: bool = False
    hard: bool = False
    unknown: bool = False
    unknown_markers: tuple[str, ...] = ()

    def public_receipt(self) -> dict[str, Any]:
        return {"kind": self.kind, "blocking": self.blocking, "unknown": self.unknown, "unknown_markers": list(self.unknown_markers)}

def _action_cc_kind(action: PacketFacts) -> str:
    return str(action.cc_kind or "").strip().lower()

def classify_control(action: PacketFacts) -> ControlProfile:
    kind = _action_cc_kind(action)
    if not kind:
        return ControlProfile(kind="", blocking=False, unknown=False)
    if kind in HARD_CONTROL_CC_KINDS or kind in NON_BLOCKING_CC_KINDS:
        return ControlProfile(kind=kind, blocking=kind in ACTION_BLOCKING_CC_KINDS, hard=kind in HARD_CONTROL_CC_KINDS, unknown=False,)
    return ControlProfile(kind=kind, blocking=False, unknown=True, unknown_markers=("unknown_control_kind",),)

def immunity_holder(pools: ShieldPools, holder_source: str, event_time: float = 0.0) -> TimedShield | None:
    if not holder_source:
        return None
    for shield in pools.timed:
        if shield.source == holder_source:
            if shield.amount > _EPS and shield.expires_at > event_time + _EPS:
                return shield
    return None

def active_until(entry: TimedShield | None) -> float:
    if entry is None:
        return 0.0
    return float(entry.expires_at)

@dataclass(frozen=True, slots=True)
class CrowdControlEligibility:
    name: str
    window: DefenseWindow
    holder_source: str
    source: SourceReceipt | None = None

    def decide(
        self,
        action: PacketFacts,
        _attacker: CombatantFacts | None = None,
        *,
        holder: TimedShield | None = None,
    ) -> CrowdControlDecision:
        profile = classify_control(action)
        event_key = stable_event_key(action)
        event_time = float(action.time)
        if profile.unknown:
            return CrowdControlDecision(
                eligible=False,
                reason="unknown_control",
                control=profile,
                shield_source=self.holder_source,
                event_key=event_key,
            )
        if not profile.hard:
            return CrowdControlDecision(
                eligible=False,
                reason="control_not_blocking",
                control=profile,
                shield_source=self.holder_source,
                event_key=event_key,
            )
        if not self.window.active_at(event_time):
            return CrowdControlDecision(
                eligible=False,
                reason="outside_window",
                control=profile,
                shield_source=self.holder_source,
                event_key=event_key,
            )
        if holder is None:
            return CrowdControlDecision(
                eligible=False,
                reason="shield_not_held",
                control=profile,
                shield_source=self.holder_source,
                event_key=event_key,
            )
        return CrowdControlDecision(
            eligible=True,
            reason="",
            control=profile,
            shield_source=self.holder_source,
            shield_amount_before=max(0.0, float(holder.amount)),
            active_until=active_until(holder),
            event_key=event_key,
        )

    def public_receipt(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "window": self.window.public_receipt(),
            "holder_source": self.holder_source,
            "source": self.source.public() if self.source is not None else None,
        }

@dataclass(frozen=True, slots=True)
class CrowdControlDecision:
    eligible: bool
    reason: str = ""
    control: ControlProfile = ControlProfile()
    shield_source: str = ""
    shield_amount_before: float = 0.0
    active_until: float = 0.0
    event_key: str = ""

    def public_receipt(self) -> dict[str, Any]:
        return {
            "eligible": self.eligible,
            "reason": self.reason,
            "control": self.control.public_receipt(),
            "shield_source": self.shield_source,
            "shield_amount_before": round(self.shield_amount_before, 1),
            "active_until": round(self.active_until, 6),
            "event_key": self.event_key,
        }

__all__ = [
    'KNOWN_CONTROL_KINDS', 'ControlProfile', 'CrowdControlDecision', 'CrowdControlEligibility', 'active_until',
    'classify_control', 'immunity_holder',
]
