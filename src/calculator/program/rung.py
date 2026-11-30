from __future__ import annotations

from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass
from enum import Enum

from ..work_counters import Rung as CounterRung


@dataclass(frozen=True, slots=True)
class CompiledFast:
    pass


@dataclass(frozen=True, slots=True)
class CompiledFull:
    pass


class FallbackScope(Enum):
    REQUEST_GATE = "request_gate"
    CANDIDATE = "candidate"


@dataclass(frozen=True, slots=True)
class ReceiptWalk:
    reason: str
    scope: FallbackScope = FallbackScope.CANDIDATE


@dataclass(frozen=True, slots=True)
class SearchPoisoned:
    reason: str


Rung = CompiledFast | CompiledFull | ReceiptWalk | SearchPoisoned

RUNGS: tuple[type, ...] = (CompiledFast, CompiledFull, ReceiptWalk, SearchPoisoned)

_LABELS = {CompiledFast: CounterRung.COMPILED, CompiledFull: CounterRung.COMPILED, SearchPoisoned: CounterRung.SEARCH_POISONED}

_FALLBACK_LABELS = {FallbackScope.REQUEST_GATE: CounterRung.RECEIPT_WALK_GATE, FallbackScope.CANDIDATE: CounterRung.RECEIPT_WALK_CANDIDATE}


def counter_label(rung: Rung) -> CounterRung:
    if isinstance(rung, ReceiptWalk):
        return _FALLBACK_LABELS[rung.scope]
    try:
        return _LABELS[type(rung)]
    except KeyError:
        raise TypeError(
            f"{type(rung).__name__} is not a Rung; the union is closed " f"({', '.join(member.__name__ for member in RUNGS)})"
        ) from None


def reason_of(rung: Rung) -> str:
    return getattr(rung, "reason", "")


def counter_entry(rung: Rung) -> tuple[CounterRung, str]:
    return counter_label(rung), reason_of(rung)


def histogram(rungs: Iterable[Rung]) -> Counter:
    tally: Counter = Counter()
    for rung in rungs:
        tally[str(counter_label(rung))] += 1
    return tally


def gate_rung(reason: str) -> Rung:
    return ReceiptWalk(reason, FallbackScope.REQUEST_GATE)


__all__ = [
    "RUNGS",
    "CompiledFast",
    "CompiledFull",
    "FallbackScope",
    "ReceiptWalk",
    "Rung",
    "SearchPoisoned",
    "counter_entry",
    "counter_label",
    "gate_rung",
    "histogram",
    "reason_of",
]
