from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from ..delivery_facts import CombatantFacts

@dataclass(frozen=True, slots=True)
class ParamPatch:
    overrides: Mapping[str, Any]
    reason: str

@dataclass(frozen=True, slots=True)
class Program:
    participants: tuple[str, ...]
    pass_index: int = 0
    patch: ParamPatch | None = None
    actors: tuple[CombatantFacts, ...] = ()
    focus: str = ""

    def __post_init__(self) -> None:
        if self.actors and len(self.actors) != len(self.participants):
            raise ValueError(
                "program actors and participants must be index-aligned: "
                f"{len(self.actors)} actors against {len(self.participants)} ids"
            )
        for index, actor in enumerate(self.actors):
            if actor.participant_id != self.participants[index]:
                raise ValueError(
                    "program actor "
                    f"{actor.participant_id!r} sits at slot {index}, which the "
                    f"participant list calls {self.participants[index]!r}"
                )

    def roster_size(self) -> int:
        return len(self.participants)

def roster_program(actors: Sequence[CombatantFacts], *, pass_index: int = 0, patch: ParamPatch | None = None, focus: str = "",) -> Program:
    return Program(
        participants=tuple(str(actor.participant_id) for actor in actors),
        pass_index=pass_index,
        patch=patch,
        actors=tuple(actors),
        focus=focus,
    )

__all__ = ["ParamPatch", "Program", "roster_program"]
