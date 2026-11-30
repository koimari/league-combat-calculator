from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from functools import partial

from ..item_behavior import (
    BehaviorRule, BuildContext, CompiledSlot, EngineLane, FightFacts, KernelField, RuleFamily, SecondaryTargetRule,
)
from ..item_behavior_catalog import behavior_rules, build_context
from ..value_ref import resolve
from .interpretation_error import InterpretationError

MAX_TARGETS_FIELD = "secondary_max_targets"
DAMAGE_SHARE_FIELD = "secondary_damage_share"

def routing_fields(rule: BehaviorRule, ctx: BuildContext, lane: EngineLane) -> tuple[KernelField, ...]:
    payload = rule.payload
    if not isinstance(payload, SecondaryTargetRule):
        raise InterpretationError(f"{rule.mechanic_id} is not a secondary-target rule")

    field = partial(KernelField, lane=lane, rule_id=rule.mechanic_id)

    return (
        field(MAX_TARGETS_FIELD, resolve(payload.max_targets, ctx.level)),
        field(DAMAGE_SHARE_FIELD, resolve(payload.damage_share, ctx.level)),
    )

@dataclass(frozen=True, slots=True)
class SecondaryTargetSlot(CompiledSlot):
    rule: BehaviorRule
    fields: tuple[KernelField, ...]
    stop = InterpretationError
    missing = ("{mechanic_id} compiles no {name!r} field; the engine asked its " "declaration a question it does not answer")

    def bolt_count(self, roster_target_count: int) -> int:
        if roster_target_count <= 1:
            return 0
        return min(int(self.value(MAX_TARGETS_FIELD)), roster_target_count - 1)

    def bolt_damage(self, total_attack_damage: float) -> float:
        return float(total_attack_damage) * self.value(DAMAGE_SHARE_FIELD)

    @property
    def applies_on_hit(self) -> bool:
        return self.declaration.applies_on_hit

    @property
    def owner(self) -> str:
        return self.rule.owner

    @property
    def declaration(self) -> SecondaryTargetRule:
        return self.rule.payload

    @property
    def row_key(self) -> str:
        return f"secondary_{self.rule.owner}"

    @property
    def row_name(self) -> str:
        return f"{self.rule.owner} ({self.declaration.delivery.row_words})"

    @property
    def targeting_kind(self) -> str:
        return self.declaration.delivery.targeting_kind

    @property
    def mechanic_id(self) -> str:
        return self.rule.mechanic_id

def resolve_slot(owners: Sequence[str], *, facts: FightFacts,) -> SecondaryTargetSlot | None:
    rules = tuple(rule for owner in owners for rule in behavior_rules(owner) if rule.family is RuleFamily.SECONDARY_TARGET)
    if not rules:
        return None
    if len(rules) > 1:
        raise InterpretationError(
            f"{[rule.owner for rule in rules]} all declare secondary targets and "
            "no rule declares how two bolt sets combine; the slice that "
            "declares a second one owns the fold"
        )
    rule = rules[0]
    return SecondaryTargetSlot(rule=rule, fields=routing_fields(rule, build_context(rule.owner, facts), EngineLane.PAIR_ENGINE,),)

__all__ = ["DAMAGE_SHARE_FIELD", "MAX_TARGETS_FIELD", "SecondaryTargetSlot", "resolve_slot", "routing_fields"]
