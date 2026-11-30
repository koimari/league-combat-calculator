from __future__ import annotations

import math
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass

from . import item_effects, rune_effects
from .reference_vocabulary import (
    _LINEAR_RAMP_CAP,
    DERIVED_OPS,
    LEVEL_SCALES,
    STRUCTURAL_REASONS,
    VALUE_REGISTRIES,
    DerivedOp,
    LevelScale,
    StructuralReason,
    ValueRefError,
    ValueRegistry,
)
from .value_source_receipt import SourceReceipt, live_registry


def _entry_receipt(source: ValueSource) -> SourceReceipt | None:
    entry = live_registry(source.registry).get(source.owner)
    if not isinstance(entry, Mapping):
        return None
    url = entry.get("source_url")
    revision = entry.get("source_revision_id")
    stamp = entry.get("source_revision_timestamp")
    if not isinstance(url, str) or not isinstance(revision, int):
        return None
    if not isinstance(stamp, str) or not stamp.strip():
        return None
    return SourceReceipt(url=url, revision_id=revision, revision_timestamp=stamp)


def receipt_for(registry: ValueRegistry, owner: str, *, declared: SourceReceipt | None = None) -> SourceReceipt:
    source = ValueSource(registry, owner)
    entry = _entry_receipt(source)
    if entry is not None:
        return entry
    if declared is not None:
        return declared
    raise ValueError(
        f"{source.label} carries no complete citation "
        "(source_url + source_revision_id + source_revision_timestamp) and the "
        "family declared no constant receipt — a rule may not be declared "
        "against an unsourced number"
    )


@dataclass(frozen=True, slots=True)
class Const:
    value: float
    reason: StructuralReason

    def __post_init__(self) -> None:
        if self.reason not in STRUCTURAL_REASONS:
            raise ValueRefError(f"Const reason {self.reason!r} is not one of " f"{sorted(STRUCTURAL_REASONS)}")
        if isinstance(self.value, bool):
            raise ValueRefError("Const value must be a number")
        if not math.isfinite(self.value):
            raise ValueRefError("Const value must be finite")
        if self.reason == "flag" and self.value not in (0.0, 1.0):
            raise ValueRefError("a Const flag is 0.0 or 1.0")
        if not float(self.value).is_integer() and self.reason != "unit_scale":
            raise ValueRefError(
                f"Const({self.value!r}, {self.reason!r}) is non-integral; only "
                "unit_scale may be — every other non-integral number belongs "
                "in a registry behind a ValueRef"
            )

    def get(self, level: int | None = None) -> float:
        del level
        return float(self.value)


@dataclass(frozen=True, slots=True)
class ValueRef:
    registry: ValueRegistry
    owner: str
    key: str

    def __post_init__(self) -> None:
        if self.registry not in VALUE_REGISTRIES:
            raise ValueRefError(f"{self.registry!r} is not one of {sorted(VALUE_REGISTRIES)}")
        if not self.owner or not self.key:
            raise ValueRefError("a ValueRef names an owner and a key")

    def get(self, level: int | None = None) -> float:
        del level
        if self.registry == "ITEM_EFFECTS":
            value = item_effects.required_effect_value(self.owner, self.key)
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                raise ValueRefError(f"ITEM_EFFECTS[{self.owner!r}][{self.key!r}] is not numeric")
            return float(value)
        if self.registry == "ALLY_ITEM_EFFECTS":
            return item_effects.ally_item_effect_value(self.owner, self.key)
        return rune_effects.rune_effect_value(self.owner, self.key)


@dataclass(frozen=True, slots=True)
class ValueSource:
    registry: ValueRegistry
    owner: str

    @property
    def label(self) -> str:
        return f"{self.registry}[{self.owner!r}]"

    def ref(self, key: str) -> ValueRef:
        return ValueRef(self.registry, self.owner, key)

    def receipt(self, *, declared: SourceReceipt | None = None) -> SourceReceipt:
        return receipt_for(self.registry, self.owner, declared=declared)


@dataclass(frozen=True, slots=True)
class LevelValueRef:
    registry: ValueRegistry
    owner: str
    min_key: str
    max_key: str
    scale: LevelScale

    @property
    def key(self) -> str:
        return self.min_key

    def __post_init__(self) -> None:
        if self.registry not in VALUE_REGISTRIES:
            raise ValueRefError(f"{self.registry!r} is not one of {sorted(VALUE_REGISTRIES)}")
        if self.scale not in LEVEL_SCALES:
            raise ValueRefError(f"level scale {self.scale!r} is not one of {sorted(LEVEL_SCALES)}")
        if self.scale == "registry_start" and self.registry != "ALLY_ITEM_EFFECTS":
            raise ValueRefError(
                "the registry_start scale reads ALLY_ITEM_EFFECTS' own "
                "level_scaling_start breakpoint and is defined for no other "
                "registry"
            )
        if not self.owner or not self.min_key or not self.max_key:
            raise ValueRefError("a LevelValueRef names an owner and two keys")

    def get(self, level: int) -> float:
        if self.scale == "registry_start":
            return item_effects.ally_item_level_value(self.owner, self.min_key, self.max_key, level)
        low = ValueRef(self.registry, self.owner, self.min_key).get()
        high = ValueRef(self.registry, self.owner, self.max_key).get()
        cap = _LINEAR_RAMP_CAP[self.scale]
        clamped = max(1, min(cap, int(level)))
        return low + (high - low) * (clamped - 1) / float(cap - 1)


@dataclass(frozen=True, slots=True)
class LateLevelValueRef:
    registry: ValueRegistry
    owner: str
    min_key: str
    max_key: str
    start_key: str
    end_key: str

    @property
    def key(self) -> str:
        return self.min_key

    def __post_init__(self) -> None:
        if self.registry not in VALUE_REGISTRIES:
            raise ValueRefError(f"{self.registry!r} is not one of {sorted(VALUE_REGISTRIES)}")
        if not self.owner or not all((self.min_key, self.max_key, self.start_key, self.end_key)):
            raise ValueRefError("a LateLevelValueRef names an owner, two ends and two levels")

    def get(self, level: int) -> float:
        low = ValueRef(self.registry, self.owner, self.min_key).get()
        high = ValueRef(self.registry, self.owner, self.max_key).get()
        start = int(ValueRef(self.registry, self.owner, self.start_key).get())
        end = int(ValueRef(self.registry, self.owner, self.end_key).get())
        if level < start:
            return low
        increments = max(1, end - start + 1)
        return min(high, low + (high - low) * (level - start + 1) / increments)


@dataclass(frozen=True, slots=True)
class DerivedValueRef:
    op: DerivedOp
    operands: tuple[AnyValueRef, ...]

    def __post_init__(self) -> None:
        if self.op not in DERIVED_OPS:
            raise ValueRefError(f"derived op {self.op!r} is not one of {DERIVED_OPS}")
        if not self.operands:
            raise ValueRefError("a DerivedValueRef needs at least one operand")
        if self.op in ("RATIO", "SUB") and len(self.operands) != 2:
            raise ValueRefError(f"{self.op} takes exactly two operands")

    def get(self, level: int | None = None) -> float:
        values = [_resolve(operand, level) for operand in self.operands]
        if self.op == "ADD":
            return math.fsum(values)
        if self.op == "SUB":
            minuend, subtrahend = values
            return minuend - subtrahend
        if self.op == "MIN":
            return min(values)
        if self.op == "MAX":
            return max(values)
        if self.op == "RATIO":
            numerator, denominator = values
            if denominator == 0.0:
                raise ValueRefError(
                    f"RATIO over {self.operands!r} divides by zero — a zero " "denominator is a registry defect, not a result"
                )
            return numerator / denominator
        product = 1.0
        for value in values:
            product *= value
        return product


AnyValueRef = Const | ValueRef | LevelValueRef | LateLevelValueRef | DerivedValueRef

VALUE_REF_TYPES: tuple[type, ...] = (Const, ValueRef, LevelValueRef, LateLevelValueRef, DerivedValueRef)


def _resolve(reference: AnyValueRef, level: int | None) -> float:
    if isinstance(reference, (LevelValueRef, LateLevelValueRef)):
        if level is None:
            raise ValueRefError(f"{reference!r} is level-scaled and no level was supplied")
        return reference.get(level)
    return reference.get(level)


def resolve(reference: AnyValueRef, level: int | None = None) -> float:
    if not isinstance(reference, VALUE_REF_TYPES):
        raise ValueRefError(f"{reference!r} is not a value reference; a declaration holds " "references, never numbers")
    return _resolve(reference, level)


def resolve_flat(references: Sequence[AnyValueRef]) -> tuple[float, ...]:
    for reference in references:
        if not isinstance(reference, ValueRef):
            raise ValueRefError(
                f"{reference!r} needs a level or a fight fact and this reader "
                "has neither; read it through an accessor that is handed a "
                "build context"
            )
    return tuple(reference.get() for reference in references)


def declared_reference[T](values: Iterable[object], kind: type[T], key: str, stop: type[Exception], *, missing: str) -> T:
    for reference in values:
        if isinstance(reference, kind) and reference.key == key:
            return reference
    raise stop(missing)


@dataclass(frozen=True, slots=True)
class DeclaredNumbers:
    values: Sequence[object]
    mechanic_id: str
    stop: type[Exception]
    noun: str

    def _declared[T](self, kind: type[T], key: str, missing: str) -> T:
        return declared_reference(self.values, kind, key, self.stop, missing=missing)

    def value(self, key: str) -> float:
        return self._declared(
            ValueRef,
            key,
            f"{self.mechanic_id} declares no {key!r} value; {self.noun} reads " "the numbers its declaration names and no others",
        ).get()

    def _ramp[T](self, kind: type[T], key: str, level: int, noun: str) -> float:
        missing = f"{self.mechanic_id} declares no {key!r} {noun}"
        return self._declared(kind, key, missing).get(level)

    def ramp(self, key: str, level: int) -> float:
        return self._ramp(LevelValueRef, key, level, "level ramp")

    def late_ramp(self, key: str, level: int) -> float:
        return self._ramp(LateLevelValueRef, key, level, "late level ramp")


__all__ = [
    "VALUE_REF_TYPES",
    "AnyValueRef",
    "Const",
    "DeclaredNumbers",
    "DerivedValueRef",
    "LateLevelValueRef",
    "LevelValueRef",
    "ValueRef",
    "ValueSource",
    "declared_reference",
    "receipt_for",
    "resolve",
    "resolve_flat",
]
