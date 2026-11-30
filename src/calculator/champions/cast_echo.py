from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass

@dataclass(frozen=True, slots=True)
class CastEcho:
    slots: tuple[str, ...]
    stacks_to_echo: int
    starts_full: bool
    delay_seconds: float
    regrades: tuple[tuple[str, str, str], ...] = ()
    immobilized_regrades: tuple[tuple[str, str, str], ...] = ()

    def __post_init__(self) -> None:
        if not self.slots or self.stacks_to_echo < 1 or self.delay_seconds < 0.0:
            raise ValueError(f"CastEcho needs slots, a positive cap and a delay: {self}")
        for slot, _kind, _becomes in self.regrades + self.immobilized_regrades:
            if slot not in self.slots:
                raise ValueError(f"CastEcho regrades {slot}, which never echoes")

    def grades_landing(self, slot: str) -> bool:
        return any(each == slot for each, _kind, _to in self.immobilized_regrades)

    def landing_regraded(self, slot: str, *, immobilized: bool) -> dict[str, str]:
        if not immobilized:
            return {}
        return {kind: to for each, kind, to in self.immobilized_regrades if each == slot}

    def regraded(self, slot: str, *, immobilized: bool = False) -> dict[str, str]:
        grades = {kind: to for each, kind, to in self.regrades if each == slot}
        if immobilized:
            grades |= {kind: to for each, kind, to in self.immobilized_regrades if each == slot}
        return grades

def echoed_casts(echo: CastEcho, cast_times: Mapping[str, Sequence[float]], cast_order: Sequence[str],) -> dict[str, tuple[bool, ...]]:
    rank = {slot: index for index, slot in enumerate(cast_order)}
    timeline = sorted(
        (time, rank.get(slot, len(rank)), slot, ordinal)
        for slot in echo.slots
        for ordinal, time in enumerate(cast_times.get(slot, ()))
    )
    flags = {slot: [False] * len(cast_times.get(slot, ())) for slot in echo.slots}
    stacks = echo.stacks_to_echo if echo.starts_full else 0
    for _time, _rank, slot, ordinal in timeline:
        if stacks >= echo.stacks_to_echo:
            flags[slot][ordinal] = True
            stacks = 0
        else:
            stacks += 1
    return {slot: tuple(marks) for slot, marks in flags.items()}
