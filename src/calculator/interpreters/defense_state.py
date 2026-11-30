from __future__ import annotations

from .. import item_effects
from ..item_behavior import (
    DEFENSE_PAYLOAD_TYPES,
    BehaviorRule,
    BuildContext,
    DefenseExclusivity,
    DefenseField,
    DefenseMechanic,
    DefensePayload,
    EngineLane,
    KernelField,
)
from ..item_behavior_catalog import behavior_rules
from ..value_ref import DeclaredNumbers, LateLevelValueRef, LevelValueRef
from .interpretation_error import InterpretationError

DEFENSE_VALUE_COUNT_FIELD = "defense_values"


def payload(rule: BehaviorRule) -> DefensePayload:
    candidate = rule.payload
    if isinstance(candidate, DEFENSE_PAYLOAD_TYPES):
        return candidate
    raise InterpretationError(f"{rule.mechanic_id} is not a defence rule")


class DefenseSlot:
    __slots__ = ("_numbers", "rule")

    def __init__(self, rule: BehaviorRule) -> None:
        self._numbers = DeclaredNumbers(payload(rule).values, rule.mechanic_id, InterpretationError, "a defence")
        self.rule = rule

    @property
    def owner(self) -> str:
        return self.rule.owner

    @property
    def mechanic(self) -> DefenseMechanic:
        return payload(self.rule).mechanic

    def value(self, key: str) -> float:
        return self._numbers.value(key)

    def ramp(self, key: str, level: int) -> float:
        return self._numbers.ramp(key, level)

    def late_ramp(self, key: str, level: int) -> float:
        return self._numbers.late_ramp(key, level)

    def threshold(self) -> float:
        return self._policy_reference("threshold")

    def duration(self) -> float:
        return self._policy_reference("duration")

    def _policy_reference(self, name: str) -> float:
        reference = getattr(payload(self.rule), name, None)
        if reference is None:
            raise InterpretationError(
                f"{self.rule.mechanic_id} declares no {name}; it is a defence " "of a different shape than the one asking"
            )
        return reference.get()

    def grant(self, field: DefenseField, value: float | bool | str) -> KernelField:
        if field not in payload(self.rule).writes:
            raise InterpretationError(
                f"{self.rule.mechanic_id} does not declare that it writes "
                f"{field.value}; a defence writes the state its declaration "
                "names and no other"
            )
        return KernelField(name=field.value, value=value, lane=EngineLane.DEFENSE_RESOLVER, rule_id=self.rule.mechanic_id)


def declared_defenses(names: frozenset[str]) -> dict[DefenseMechanic, BehaviorRule]:
    selected: dict[DefenseMechanic, BehaviorRule] = {}
    claimed: set[DefenseExclusivity] = set()
    for owner in item_effects.ITEM_EFFECTS:
        if owner not in names:
            continue
        for rule in behavior_rules(owner):
            if not isinstance(rule.payload, DEFENSE_PAYLOAD_TYPES):
                continue
            exclusivity = rule.payload.exclusivity
            if exclusivity is not DefenseExclusivity.NONE:
                if exclusivity in claimed:
                    continue
                claimed.add(exclusivity)
            selected.setdefault(rule.payload.mechanic, rule)
    return selected


def compiled_shape(rule: BehaviorRule, ctx: BuildContext, lane: EngineLane) -> tuple[KernelField, ...]:
    references = payload(rule).values
    for reference in references:
        if isinstance(reference, (LevelValueRef, LateLevelValueRef)):
            reference.get(ctx.level)
        else:
            reference.get()
    return (KernelField(name=DEFENSE_VALUE_COUNT_FIELD, value=len(references), lane=lane, rule_id=rule.mechanic_id),)


__all__ = ["DEFENSE_VALUE_COUNT_FIELD", "DefenseSlot", "compiled_shape", "declared_defenses", "payload"]
