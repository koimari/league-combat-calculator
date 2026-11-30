from __future__ import annotations

from collections import Counter
from enum import StrEnum
from typing import Protocol


class Rung(StrEnum):
    COMPILED = "compiled"
    """The compiled panel walk produced the score."""

    RECEIPT_WALK_GATE = "receipt_walk_gate"
    """The compiled path was never attempted — the request shape excludes it
    (no roster, receipt mode, Enemy Hits disabled) or it was switched off."""

    RECEIPT_WALK_CANDIDATE = "receipt_walk_candidate"
    """This candidate's own loadout holds a transition the compiler cannot
    represent; the next candidate may still compile."""

    SEARCH_POISONED = "search_poisoned"
    """A search-invariant compilation failure — the roster or a defensive
    signature panel — so no later evaluation in this search can compile."""


class WorkCounterSink(Protocol):
    measured_proposals: int
    score_memo_misses: int
    pair_run_fight_calls: int
    walk_invocations: int
    rungs: Counter[str]
    rung_receipts: Counter[str]


def record_rung(sink: WorkCounterSink | None, rung: Rung, receipt: str = "") -> None:
    if sink is not None:
        sink.rungs[str(rung)] += 1
        if receipt:
            sink.rung_receipts[receipt] += 1


def record_walk(sink: WorkCounterSink | None) -> None:
    if sink is not None:
        sink.walk_invocations += 1
