from __future__ import annotations

import math
from collections.abc import Hashable, Mapping
from dataclasses import dataclass
from typing import Any

from .state_timeline import _EPS, TIER_COOLDOWN_START, EventStamp, SourceReceipt, StateTimeline, Transition


@dataclass(frozen=True, slots=True)
class CooldownRule:
    name: str
    cooldown_seconds: float
    per_target: bool = False
    source: SourceReceipt | None = None

    def validate(self) -> None:
        source = f" (source: {self.source.label})" if self.source is not None else ""
        if not math.isfinite(self.cooldown_seconds) or self.cooldown_seconds <= 0.0:
            raise ValueError(f"{self.name}: cooldown_seconds must be finite and > 0, got " f"{self.cooldown_seconds!r}{source}")

    def public_receipt(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "cooldown_seconds": self.cooldown_seconds,
            "per_target": self.per_target,
            "source": self.source.public() if self.source is not None else None,
        }


class CooldownState:
    def __init__(self, rule: CooldownRule) -> None:
        rule.validate()
        self.rule = rule
        self._ready_at: dict[str, float] = {}
        self._timeline = StateTimeline()

    @property
    def timeline(self) -> StateTimeline:
        return self._timeline

    def ready_at(self, target: str = "default") -> float:
        key = target if self.rule.per_target else "default"
        return self._ready_at.get(key, float("-inf"))

    def is_ready(self, time: float, *, target: str = "default") -> bool:
        return time + _EPS >= self.ready_at(target)

    def start(self, stamp: EventStamp, *, target: str = "default", meta: Mapping[str, Any] | None = None) -> Transition:
        key = target if self.rule.per_target else "default"
        cooldown_until = stamp.time + self.rule.cooldown_seconds
        self._ready_at[key] = cooldown_until
        return self._timeline.record(
            stamp,
            "cooldown_start",
            tier=TIER_COOLDOWN_START,
            detail={
                "state": self.rule.name,
                "target": key,
                "cooldown_until": cooldown_until,
                "per_target": self.rule.per_target,
                "trigger_source": str((meta or {}).get("source") or "trigger"),
            },
        )

    def public_receipt(self) -> dict[str, Any]:
        return {
            "state": self.rule.name,
            "rule": self.rule.public_receipt(),
            "ready_at": dict(self._ready_at),
            "transitions": self._timeline.public_receipt(),
        }


class TriggerGate:
    __slots__ = ("_ready_at", "_seen", "cooldown_seconds", "inclusive")

    def __init__(self, cooldown_seconds: float = 0.0, *, inclusive: bool) -> None:
        self.cooldown_seconds = cooldown_seconds
        self.inclusive = inclusive
        self._ready_at = float("-inf")
        self._seen: set[Hashable] = set()

    @property
    def ready_at(self) -> float:
        return self._ready_at

    def accepts(self, time: float, key: Hashable | None = None) -> bool:
        if key is not None and key in self._seen:
            return False
        if time + (_EPS if self.inclusive else 0.0) < self._ready_at:
            return False
        if key is not None:
            self._seen.add(key)
        return True

    def arm(self, time: float, *, cooldown: float | None = None) -> None:
        self._ready_at = time + (self.cooldown_seconds if cooldown is None else cooldown)


class InstanceCadence:
    def public_receipt(self) -> dict[str, Any]:
        return {"interval_seconds": self._interval, "once_only": self._once_only, "instances_seen": len(self._seen)}

    def __init__(self, *, interval_seconds: float = 0.0, once_only: bool = False) -> None:
        if not math.isfinite(interval_seconds) or interval_seconds < 0.0:
            raise ValueError(f"InstanceCadence interval_seconds must be finite and >= 0, " f"got {interval_seconds!r}")
        if interval_seconds > 0.0 and once_only:
            raise ValueError("InstanceCadence cannot combine interval_seconds with once_only")
        self._interval = interval_seconds
        self._once_only = once_only
        self._seen: dict[str, float] = {}

    def allow(self, time: float, instance: str | None) -> bool:
        if instance is None:
            return True
        last = self._seen.get(instance)
        if last is not None:
            if self._once_only:
                return False
            if time - last < self._interval - _EPS:
                return False
        self._seen[instance] = time
        return True
