from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from functools import partial
from typing import Any

from ..ability_spec import AttackClass, DamageClass
from ..item_behavior import (BehaviorRule, EngineLane, FightFacts, Fixed, KernelField, PartAmpRule, RuleFamily, StatScaled,)
from ..item_behavior_catalog import behavior_rules, build_context
from ..reference_vocabulary import ValueRefError
from ..value_ref import resolve_flat
from .amp_magnitude import (AMP_BASE_FRACTION_FIELD, AMP_FRACTION_FIELD, AMP_PER_HUNDRED_STAT_FIELD, _declared_field, amp_fields,)
from .interpretation_error import InterpretationError

@dataclass(frozen=True, slots=True)
class PartAmp:
    attack_class: AttackClass
    rules: tuple[BehaviorRule, ...]
    fields: tuple[tuple[KernelField, ...], ...]

    def _terms(self, index: int, holder_stats: Mapping[str, float]) -> tuple[float, ...]:
        magnitude = self.rules[index].payload.magnitude
        declared = partial(_declared_field, self.rules[index], self.fields[index])
        if not isinstance(magnitude, StatScaled):
            return (declared(AMP_FRACTION_FIELD),)
        if magnitude.stat.value not in holder_stats:
            raise InterpretationError(
                f"{self.rules[index].mechanic_id} scales with the holder's "
                f"{magnitude.stat.value}, which the caller did not supply; a "
                "missing stat is an unanswered question, not a zero"
            )
        reading = float(holder_stats[magnitude.stat.value])
        return (declared(AMP_BASE_FRACTION_FIELD), declared(AMP_PER_HUNDRED_STAT_FIELD) * (reading / 100.0),)

    def fractions(self, holder_stats: Mapping[str, float]) -> tuple[float, ...]:
        return tuple(sum(self._terms(index, holder_stats)) for index in range(len(self.rules)))

    def multiplier(self, holder_stats: Mapping[str, float]) -> float:
        total = 1.0
        for index in range(len(self.rules)):
            for term in self._terms(index, holder_stats):
                total += term
        return total

    @property
    def owner(self) -> str:
        return self.rules[0].owner

EVERY_DAMAGE_CLASS: frozenset[DamageClass] = frozenset(DamageClass)

EVERY_ATTACK_CLASS: frozenset[AttackClass] = frozenset(AttackClass)

def _part_amps(owners: Sequence[str]) -> tuple[BehaviorRule, ...]:
    return tuple(
        rule
        for owner in owners
        for rule in behavior_rules(owner)
        if rule.family is RuleFamily.DELTA_AMP and isinstance(rule.payload, PartAmpRule)
    )

def part_amp_rules(owners: Sequence[str], attack_class: AttackClass) -> tuple[BehaviorRule, ...]:
    return tuple(
        rule
        for rule in _part_amps(owners)
        if rule.payload.typing.damage_classes == EVERY_DAMAGE_CLASS
        and attack_class in rule.payload.typing.attack_classes
    )

def damage_class_amp_rules(owners: Sequence[str], damage_class: DamageClass) -> tuple[BehaviorRule, ...]:
    return tuple(
        rule
        for rule in _part_amps(owners)
        if rule.payload.typing.attack_classes == EVERY_ATTACK_CLASS
        and rule.payload.typing.damage_classes == frozenset({damage_class})
    )

def declared_magic_amp(owners: Sequence[str]) -> float:
    total = 1.0
    for rule in damage_class_amp_rules(owners, DamageClass.MAGIC):
        total += _flat_fraction(rule)
    return total

def _flat_fraction(rule: BehaviorRule) -> float:
    magnitude = rule.payload.magnitude
    if not isinstance(magnitude, Fixed):
        raise InterpretationError(
            f"{rule.mechanic_id} declares a {type(magnitude).__name__} magnitude "
            "and this accessor has no fight to resolve one against; read it "
            "through resolve_part_amp, which is handed a build context"
        )
    try:
        (fraction,) = resolve_flat((magnitude.value,))
    except ValueRefError as exc:
        raise InterpretationError(
            f"{rule.mechanic_id} declares a reference that needs a level or a "
            "fight fact, and this accessor has neither"
        ) from exc
    return fraction

def resolve_part_amp(
    owners: Sequence[str],
    attack_class: AttackClass,
    *,
    facts: FightFacts,
    lane: EngineLane = EngineLane.PAIR_ENGINE,
) -> PartAmp | None:
    rules = part_amp_rules(owners, attack_class)
    if not rules:
        return None
    compiled = tuple(amp_fields(rule, build_context(rule.owner, facts), lane,) for rule in rules)
    return PartAmp(attack_class=attack_class, rules=rules, fields=compiled)

def _armed_part_multiplier(
    owners: Sequence[str],
    attack_class: AttackClass,
    *,
    armed: bool,
    holder_stats: Mapping[str, float],
    facts: FightFacts,
) -> tuple[float, str]:
    if not armed:
        return 1.0, ""
    amp = resolve_part_amp(owners, attack_class, lane=EngineLane.RECEIPT_WALK, facts=facts)
    if amp is None:
        return 1.0, ""
    return amp.multiplier(holder_stats), amp.owner

@dataclass(frozen=True, slots=True)
class StaticHolderAmps:
    magic: float = 1.0
    ability: float = 1.0
    basic: float = 1.0
    ability_owner: str = ""
    basic_owner: str = ""

    def factor_for(self, damage_type: str, attack_class: AttackClass) -> float:
        factor = self.magic if damage_type == "magic" else 1.0
        if attack_class is AttackClass.ABILITY:
            factor *= self.ability
        elif attack_class is AttackClass.BASIC_ATTACK:
            factor *= self.basic
        return factor

def resolve_static_holder_amps(
    items: Sequence[Mapping[str, Any]],
    *,
    holder_stats: Mapping[str, float],
    ability_amp_armed: bool,
    facts: FightFacts,
) -> StaticHolderAmps:
    owners = [str(item.get("name", "")) for item in items]
    ability, ability_owner = _armed_part_multiplier(
        owners,
        AttackClass.ABILITY,
        armed=ability_amp_armed,
        holder_stats=holder_stats,
        facts=facts,
    )
    basic, basic_owner = _armed_part_multiplier(owners, AttackClass.BASIC_ATTACK, armed=True, holder_stats=holder_stats, facts=facts,)
    return StaticHolderAmps(
        magic=declared_magic_amp(owners),
        ability=ability,
        basic=basic,
        ability_owner=ability_owner,
        basic_owner=basic_owner,
    )
