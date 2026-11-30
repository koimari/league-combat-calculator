from __future__ import annotations

from collections.abc import Sequence
from enum import Enum


class ViewTag(Enum):
    THEORETICAL = "theoretical"
    APPLIED = "applied"


class UnrankableNumber(TypeError):
    def __init__(self, surface: str, reason: str, paths: Sequence[str]) -> None:
        self.surface = surface
        self.reason = reason
        self.paths = tuple(paths)
        self.args = (f"{surface} may not rank {reason}: {sorted(paths)}",)
