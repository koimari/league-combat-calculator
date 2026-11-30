from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from .. import item_effects
from ..item_behavior import (
    SUSTAIN_PAYLOAD_REFERENCES,
    SUSTAIN_VALUE_PAYLOADS,
    BehaviorRule,
    BuildContext,
    CompiledSlot,
    DefenseField,
    DefenseMechanic,
    DefenseOutcome,
    DefenseSubject,
    EngineLane,
    KernelField,
    MeleeRangedSplit,
    ReceivedHealingRule,
    RuleFamily,
    SustainStat,
    SustainStatRule,
    sole_declared,
)
from ..reference_vocabulary import ValueRefError
from ..value_ref import resolve, resolve_flat
from .defense_state import DefenseSlot
from .interpretation_error import InterpretationError
from .rule_selection import rules_of


def sustain_fields(rule: BehaviorRule, ctx: BuildContext, lane: EngineLane) -> tuple[KernelField, ...]:
    payload = rule.payload
    if not isinstance(payload, SUSTAIN_VALUE_PAYLOADS):
        raise InterpretationError(
            f"{rule.mechanic_id} is not a holder-side sustain rule; the "
            "received-healing multiplier is built by the defensive "
            "resolver, not here"
        )
    return tuple(
        KernelField(name=name, value=resolve(getattr(payload, name), ctx.level), lane=lane, rule_id=rule.mechanic_id)
        for name in SUSTAIN_PAYLOAD_REFERENCES[type(payload)]
    )


def walk_fields(rule: BehaviorRule, ctx: BuildContext, lane: EngineLane) -> tuple[KernelField, ...]:
    del ctx
    return _flat_fields(rule, lane)


def resolve_received_healing(rule: BehaviorRule, subject: DefenseSubject) -> DefenseOutcome:
    del subject
    slot = DefenseSlot(rule)
    if slot.mechanic is not DefenseMechanic.BOUNDLESS_VITALITY:
        raise InterpretationError(
            f"{rule.mechanic_id} declares sustain at the resolver and this "
            "family has no branch for it; a multiplier with no arithmetic is "
            "a mechanic that would silently do nothing"
        )
    return DefenseOutcome(
        fields=(slot.grant(DefenseField.HEALING_RECEIVED_MULTIPLIER, slot.value("shield_received_multiplier")),), notes=()
    )


def received_healing_multiplier(rule: BehaviorRule) -> float:
    payload = rule.payload
    if not isinstance(payload, ReceivedHealingRule):
        raise InterpretationError(f"{rule.mechanic_id} is not a received-healing rule")
    return DefenseSlot(rule).value("shield_received_multiplier")


@dataclass(frozen=True, slots=True)
class SustainSlot(CompiledSlot):
    rule: BehaviorRule
    fields: tuple[KernelField, ...]
    stop = InterpretationError
    missing = "{mechanic_id} declares no {name!r} value; a sustain rule reads the " "numbers its declaration names and no others"

    @property
    def owner(self) -> str:
        return self.rule.owner


def declared_sustain(owners: Sequence[str], payload_type: type) -> SustainSlot | None:
    rule = _sole_rule(owners, payload_type)
    if rule is None:
        return None
    return SustainSlot(rule=rule, fields=_flat_fields(rule, EngineLane.PAIR_ENGINE))


def walk_slot(owners: Sequence[str], payload_type: type) -> SustainSlot | None:
    rule = _sole_rule(owners, payload_type)
    if rule is None:
        return None
    return SustainSlot(rule=rule, fields=_flat_fields(rule, EngineLane.RECEIPT_WALK))


def _sole_rule(owners: Sequence[str], payload_type: type) -> BehaviorRule | None:
    return sole_declared(lambda held, kind: rules_of(held, RuleFamily.SUSTAIN, kind), owners, payload_type, InterpretationError)


def _flat_fields(rule: BehaviorRule, lane: EngineLane) -> tuple[KernelField, ...]:
    payload = rule.payload
    names = SUSTAIN_PAYLOAD_REFERENCES.get(type(payload))
    if names is None:
        raise InterpretationError(
            f"{rule.mechanic_id} is a {rule.family.value} rule and this " "accessor reads holder-side sustain declarations only"
        )
    try:
        values = resolve_flat([getattr(payload, name) for name in names])
    except ValueRefError as exc:
        raise InterpretationError(
            f"{rule.mechanic_id} declares a reference that needs a level or a "
            "fight fact, and this accessor has neither; the interpreter "
            "registry is handed the context it resolves against"
        ) from exc
    return tuple(
        KernelField(name=name, value=value, lane=lane, rule_id=rule.mechanic_id) for name, value in zip(names, values, strict=False)
    )


def stat_grants(owners: Sequence[str], stat: SustainStat) -> tuple[BehaviorRule, ...]:
    return tuple(
        rule
        for rule in rules_of(owners, RuleFamily.SUSTAIN, SustainStatRule)
        if isinstance(rule.payload, SustainStatRule) and rule.payload.stat is stat
    )


def saturating_stat_percent(owners: Sequence[str], stat: SustainStat, *, fight_duration_seconds: float, holder_is_melee: bool) -> float:
    total = 0.0
    for rule in stat_grants(owners, stat):
        payload = rule.payload
        if not isinstance(payload, SustainStatRule) or payload.arms_at is None:
            continue
        per_second, maximum = resolve_flat((payload.arms_at.per_second, payload.arms_at.maximum))
        total += item_effects.saturated_grant(
            _split_share(payload.percent, holder_is_melee), per_second=per_second, maximum=maximum, elapsed_seconds=fight_duration_seconds
        )
    return total


def _split_share(percent: object, holder_is_melee: bool) -> float:
    chosen = (percent.melee if holder_is_melee else percent.ranged) if isinstance(percent, MeleeRangedSplit) else percent
    (share,) = resolve_flat((chosen,))
    return share


__all__ = [
    "SustainSlot",
    "declared_sustain",
    "received_healing_multiplier",
    "resolve_received_healing",
    "saturating_stat_percent",
    "stat_grants",
    "sustain_fields",
    "walk_fields",
    "walk_slot",
]
