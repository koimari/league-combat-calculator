from __future__ import annotations

from collections.abc import Mapping
from typing import Literal, get_args

ValueRegistry = Literal["ITEM_EFFECTS", "ALLY_ITEM_EFFECTS", "RUNE_EFFECTS"]

VALUE_REGISTRIES: frozenset[str] = frozenset(get_args(ValueRegistry))

StructuralReason = Literal["count", "cap", "rank", "flag", "unit_scale", "origin"]

STRUCTURAL_REASONS: frozenset[str] = frozenset(get_args(StructuralReason))

LevelScale = Literal["registry_start", "linear_1_18", "linear_1_20"]

LEVEL_SCALES: frozenset[str] = frozenset(get_args(LevelScale))

_LINEAR_RAMP_CAP: Mapping[str, int] = {"linear_1_18": 18, "linear_1_20": 20}

DerivedOp = Literal["ADD", "SUB", "MUL", "MIN", "MAX", "RATIO"]

DERIVED_OPS: frozenset[str] = frozenset(get_args(DerivedOp))


class ValueRefError(ValueError):
    pass
