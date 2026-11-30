from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from functools import partial

from ..ability_spec import DamageClass
from ..item_behavior import (
    BehaviorRule,
    BuildContext,
    CompiledSlot,
    EngineLane,
    FightFacts,
    KernelField,
    RampModel,
    Resistance,
    ResistanceShredRule,
    RuleFamily,
)
from ..item_behavior_catalog import build_context
from ..value_ref import resolve
from .interpretation_error import InterpretationError
from .rule_selection import rules_of

SHRED_PER_STACK_FIELD = "shred_per_stack"
SHRED_MAX_STACKS_FIELD = "shred_max_stacks"
SHRED_LEADING_STACKS_FIELD = "shred_leading_stacks"

MIXED_DAMAGE_TYPE = "mixed"

_CESARO_SATURATED_STACK_FRACTION = 0.8


def event_damage_classes(damage_type: str) -> frozenset[DamageClass]:
    if damage_type == MIXED_DAMAGE_TYPE:
        return frozenset({DamageClass.MAGIC, DamageClass.PHYSICAL})
    return frozenset(damage_class for damage_class in DamageClass if damage_class.value == damage_type)


def ramp_fields(rule: BehaviorRule, ctx: BuildContext, lane: EngineLane) -> tuple[KernelField, ...]:
    payload = rule.payload
    if not isinstance(payload, ResistanceShredRule):
        raise InterpretationError(f"{rule.mechanic_id} is not a resistance-shred rule")

    field = partial(KernelField, lane=lane, rule_id=rule.mechanic_id)

    ramp = payload.ramp
    return (
        field(SHRED_PER_STACK_FIELD, resolve(ramp.per_stack, ctx.level)),
        field(SHRED_MAX_STACKS_FIELD, resolve(ramp.max_stacks, ctx.level)),
        field(SHRED_LEADING_STACKS_FIELD, resolve(ramp.leading_stacks, ctx.level)),
    )


@dataclass(frozen=True, slots=True)
class ShredSlot(CompiledSlot):
    resistance: Resistance
    rule: BehaviorRule
    fields: tuple[KernelField, ...]
    stop = InterpretationError
    missing = "{mechanic_id} compiles no {name!r} field; the engine asked its " "declaration a question it does not answer"

    @property
    def _payload(self) -> ResistanceShredRule:
        payload = self.rule.payload
        if not isinstance(payload, ResistanceShredRule):
            raise InterpretationError(f"{self.rule.mechanic_id} is not a resistance-shred rule")
        return payload

    @property
    def per_stack(self) -> float:
        return self.value(SHRED_PER_STACK_FIELD)

    @property
    def max_stacks(self) -> int:
        return int(self.value(SHRED_MAX_STACKS_FIELD))

    def accrues_on(self, damage_type: str) -> bool:
        declared = self._payload.typing.damage_classes
        return bool(declared & event_damage_classes(damage_type))

    def average_reduction(self, applying_events: int) -> float:
        ramp = self._payload.ramp
        if ramp.model is not RampModel.CESARO_APPROX:
            raise InterpretationError(
                f"{self.rule.mechanic_id} declares the {ramp.model.value} "
                "summation, which counts its stacks exactly and has no averaged "
                "form; ask it for the cut at a stack count instead"
            )
        cap = self.max_stacks
        hits = applying_events + int(self.value(SHRED_LEADING_STACKS_FIELD))
        average_stacks = cap * _CESARO_SATURATED_STACK_FRACTION if hits >= cap else hits / 2.0
        return self.per_stack * average_stacks

    def reduction_percent(self, stacks: int) -> float:
        ramp = self._payload.ramp
        if ramp.model is not RampModel.EXACT:
            raise InterpretationError(
                f"{self.rule.mechanic_id} declares the {ramp.model.value} "
                "summation, which averages over a stream and has no per-stack "
                "reading; ask it for the average over a hit count instead"
            )
        return self.per_stack * stacks * 100.0

    @property
    def owner(self) -> str:
        return self.rule.owner


def shred_rules(owners: Sequence[str], resistance: Resistance) -> tuple[BehaviorRule, ...]:
    return tuple(
        rule for rule in rules_of(owners, RuleFamily.RESISTANCE_SHRED, ResistanceShredRule) if rule.payload.resistance is resistance
    )


def _resolve_slot(owners: Sequence[str], resistance: Resistance, lane: EngineLane, *, facts: FightFacts) -> ShredSlot | None:
    rules = shred_rules(owners, resistance)
    if not rules:
        return None
    if len(rules) > 1:
        raise InterpretationError(
            f"{[rule.owner for rule in rules]} all declare a {resistance.value} "
            "shred and no rule declares how two stacking reductions of one "
            "resistance combine; the slice that declares a second one owns the "
            "fold"
        )
    rule = rules[0]
    return ShredSlot(resistance=resistance, rule=rule, fields=ramp_fields(rule, build_context(rule.owner, facts), lane))


def resolve_slot(owners: Sequence[str], resistance: Resistance, *, facts: FightFacts) -> ShredSlot | None:
    return _resolve_slot(owners, resistance, EngineLane.PAIR_ENGINE, facts=facts)


def walk_slot(owners: Sequence[str], resistance: Resistance, *, facts: FightFacts) -> ShredSlot | None:
    return _resolve_slot(owners, resistance, EngineLane.RECEIPT_WALK, facts=facts)


__all__ = [
    "MIXED_DAMAGE_TYPE",
    "SHRED_LEADING_STACKS_FIELD",
    "SHRED_MAX_STACKS_FIELD",
    "SHRED_PER_STACK_FIELD",
    "ShredSlot",
    "event_damage_classes",
    "ramp_fields",
    "resolve_slot",
    "shred_rules",
    "walk_slot",
]
