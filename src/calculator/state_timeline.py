from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any, Literal, NamedTuple

from .control_spec import IMMOBILIZING_CC_KINDS

_EPS = 1e-9

@dataclass(frozen=True, slots=True)
class SourceReceipt:
    label: str
    url: str
    revision_id: int = 0
    revision_timestamp: str = "cached data (patch cache)"
    key: str | None = None

    @classmethod
    def from_mapping(cls, mapping: Mapping[str, Any]) -> SourceReceipt:
        url = str(mapping.get("source_url") or mapping.get("url") or "https://wiki.leagueoflegends.com")
        return cls(
            label=str(mapping.get("label") or mapping.get("item") or url),
            url=url,
            revision_id=int(mapping.get("source_revision_id", 0) or 0),
            revision_timestamp=str(mapping.get("revision_timestamp") or "cached data (patch cache)"),
        )

    def public(self) -> dict[str, Any]:
        row: dict[str, Any] = {
            "label": self.label,
            "url": self.url,
            "revision_id": self.revision_id,
            "revision_timestamp": self.revision_timestamp,
        }
        if self.key is not None:
            row["key"] = self.key
        return row

TIER_EXPIRE = -2.0

TIER_GAIN = 0.0

TIER_CONSUME = 0.5

TIER_COOLDOWN_START = 1.0

TransitionKind = Literal[
    "gain",
    "refresh",
    "extend",
    "replace",
    "expire",
    "consume",
    "consume_denied",
    "reset",
    "gain_denied",
    "proc",
    "cooldown_start",
    "trigger_skipped",
    "charge_gain",
    "charge_spend",
    "charge_denied",
    "lockout_start",
    "lockout_end",
    "combat_freeze",
]

class EventStamp(NamedTuple):
    time: float
    sequence: int = 0

@dataclass(frozen=True, slots=True)
class Transition:
    time: float
    kind: TransitionKind
    sequence: int
    tier: float
    detail: Mapping[str, Any] = field(default_factory=dict)

    def public(self) -> dict[str, Any]:
        return {"time": self.time, "kind": self.kind, "sequence": self.sequence, "tier": self.tier, "detail": dict(self.detail)}

class StateTimeline:
    def __init__(self) -> None:
        self._transitions: list[Transition] = []

    def record(
        self,
        stamp: EventStamp,
        kind: TransitionKind,
        *,
        tier: float = TIER_GAIN,
        detail: Mapping[str, Any] | None = None,
    ) -> Transition:
        transition = Transition(time=stamp.time, kind=kind, sequence=stamp.sequence, tier=tier, detail=dict(detail or {}),)
        self._transitions.append(transition)
        return transition

    def transitions(self) -> list[Transition]:
        return sorted(self._transitions, key=lambda t: (t.time, t.tier, t.sequence))

    def public_receipt(self) -> list[dict[str, Any]]:
        return [transition.public() for transition in self.transitions()]

    def __len__(self) -> int:
        return len(self._transitions)

@dataclass(frozen=True, slots=True)
class CcTriggerRule:
    name: str
    immobilize_kinds: frozenset[str] = field(default_factory=lambda: frozenset(IMMOBILIZING_CC_KINDS))
    slow_kind: str = "slow"
    slow_melee_only: bool = True
    source: SourceReceipt | None = None

    def is_candidate(self, event: Mapping[str, Any]) -> bool:
        kind = str(event.get("cc_kind", "")).lower().strip()
        if kind in self.immobilize_kinds or kind == self.slow_kind:
            return True
        return bool(
            event.get("immobilized")
            or event.get("hard_cc")
            or event.get("crowd_control")
            or event.get("slowed")
            or event.get("slow")
        )

    def match(self, event: Mapping[str, Any], *, is_melee: bool) -> str:
        kind = str(event.get("cc_kind", "")).lower().strip()
        if kind in self.immobilize_kinds:
            return "immobilize"
        if bool(event.get("immobilized")) or bool(event.get("hard_cc")):
            return "immobilize"
        if kind == self.slow_kind or bool(event.get("slowed") or event.get("slow")):
            if self.slow_melee_only and not is_melee:
                return ""
            return "slow"
        return ""

    def denial_reason(self, event: Mapping[str, Any], *, is_melee: bool) -> str | None:
        if self.match(event, is_melee=is_melee):
            return None
        kind = str(event.get("cc_kind", "")).lower().strip()
        has_kind = bool(kind)
        has_flag = bool(
            event.get("immobilized")
            or event.get("hard_cc")
            or event.get("crowd_control")
            or event.get("slowed")
            or event.get("slow")
        )
        if not has_kind and not has_flag:
            return None
        if has_kind and kind not in self.immobilize_kinds and kind != self.slow_kind:
            return "unknown_cc_kind"
        if kind == self.slow_kind or bool(event.get("slowed") or event.get("slow")):
            return "ranged_slow"
        return "untyped_cc"

    def public_receipt(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "immobilize_kinds": sorted(self.immobilize_kinds),
            "slow_kind": self.slow_kind,
            "slow_melee_only": self.slow_melee_only,
            "source": self.source.public() if self.source is not None else None,
        }
