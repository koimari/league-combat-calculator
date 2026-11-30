from __future__ import annotations

import math
from collections.abc import Iterable

from .resource_events import (
    _EPS,
    OP_GAIN,
    OP_MAX_INCREASE,
    OP_REFUND,
    OP_REGEN,
    OP_SPEND,
    RESOURCE_KIND_MANA,
    ResourceEvent,
    ResourceReceipt,
    _validate_event_shape,
)


class ResourceAccount:
    def __init__(self, owner: str, *, kind: str = RESOURCE_KIND_MANA, maximum: float, current: float | None = None) -> None:
        if kind != RESOURCE_KIND_MANA:
            raise ValueError(f"unsupported resource kind {kind!r}; only " f"{RESOURCE_KIND_MANA!r} is certified in this slice")
        if isinstance(maximum, bool) or not math.isfinite(float(maximum)):
            raise ValueError(f"resource account maximum must be finite, got {maximum!r}")
        if float(maximum) < 0.0:
            raise ValueError(f"resource account maximum must be non-negative, got {maximum!r}")
        if current is not None and (isinstance(current, bool) or not math.isfinite(float(current))):
            raise ValueError(f"resource account current must be finite, got {current!r}")
        opening_current = float(maximum) if current is None else float(current)
        if not (0.0 <= opening_current <= float(maximum) + _EPS):
            raise ValueError(f"resource account current {opening_current!r} is outside " f"[0, maximum={float(maximum)!r}]")
        self._owner = owner
        self._kind = kind
        self._base_maximum = float(maximum)
        self._maximum = float(maximum)
        self._current = min(opening_current, self._maximum)

    @property
    def owner(self) -> str:
        return self._owner

    @property
    def kind(self) -> str:
        return self._kind

    @property
    def current(self) -> float:
        return self._current

    @property
    def maximum(self) -> float:
        return self._maximum

    @property
    def base_maximum(self) -> float:
        return self._base_maximum

    @property
    def bonus_maximum(self) -> float:
        return self._maximum - self._base_maximum

    def apply(self, event: ResourceEvent) -> ResourceReceipt:
        _validate_event_shape(event, owner=self._owner, kind=self._kind)
        amount = float(event.amount)
        before_current = self._current
        before_maximum = self._maximum
        accepted = True
        reason = "accepted"
        after_current = before_current
        after_maximum = before_maximum
        operation = event.operation

        if operation == OP_MAX_INCREASE:
            after_maximum = before_maximum + amount
        elif operation in {OP_GAIN, OP_REGEN, OP_REFUND}:
            raised = before_current + amount
            if raised > before_maximum + _EPS:
                after_current = before_maximum
                reason = "CAPPED"
            else:
                after_current = min(before_maximum, raised)
        elif operation == OP_SPEND:
            if amount > before_current + _EPS:
                accepted = False
                reason = "insufficient_resource"
            else:
                after_current = max(0.0, before_current - amount)
        else:
            clamped = min(before_maximum, max(0.0, before_current))
            reason = "noop" if abs(clamped - before_current) <= _EPS else "clamped"
            after_current = clamped

        if accepted:
            self._current = after_current
            self._maximum = after_maximum
        return ResourceReceipt(
            owner=self._owner,
            kind=self._kind,
            operation=operation,
            amount=amount,
            time=float(event.time),
            source=event.source,
            sequence=int(event.sequence),
            tier=float(event.tier),
            atoms=tuple(event.atoms),
            current_before=before_current,
            maximum_before=before_maximum,
            current_after=after_current,
            maximum_after=after_maximum,
            accepted=accepted,
            reason=reason,
            detail=dict(event.detail),
        )


class ResourceLedger:
    def __init__(self, owner: str, *, kind: str = RESOURCE_KIND_MANA, maximum: float, current: float | None = None) -> None:
        self._account = ResourceAccount(owner, kind=kind, maximum=maximum, current=current)
        self._receipts: list[ResourceReceipt] = []

    @property
    def account(self) -> ResourceAccount:
        return self._account

    def apply(self, event: ResourceEvent) -> ResourceReceipt:
        receipt = self._account.apply(event)
        self._receipts.append(receipt)
        return receipt

    def run(self, events: Iterable[ResourceEvent]) -> tuple[ResourceReceipt, ...]:
        ordered = sorted(events, key=lambda event: (float(event.time), float(event.tier), int(event.sequence)))
        return tuple(self.apply(event) for event in ordered)

    def receipts(self) -> tuple[ResourceReceipt, ...]:
        return tuple(self._receipts)
