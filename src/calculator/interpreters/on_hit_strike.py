from __future__ import annotations

from collections.abc import Mapping, Sequence

from ..item_behavior import (
    RESTRICTED_CHANNEL_PACKETS,
    BehaviorRule,
    BuildContext,
    EngineLane,
    FightFacts,
    KernelField,
    OnHitStrikeRule,
    RestrictedChannelRule,
    RestrictedPacket,
    RuleFamily,
)
from ..item_behavior_catalog import behavior_rules, built_per_rule
from ..item_effects import PerHitEffect, damage_source
from ..value_ref import resolve
from . import damage_formula
from .interpretation_error import InterpretationError
from .rule_selection import rules_of

STRIKE_TERM_COUNT_FIELD = "strike_terms"

ON_HIT_SUFFIX = "on-hit"
ON_HIT_BREAKDOWN_PREFIX = "on_hit_"

CLASS_RESTRICTED_BREAKDOWN_KEY = "{prefix}{target_class}_{owner}"
CLASS_RESTRICTED_SUFFIX = "{mechanic} vs {target_class}s"


def strike_fields(rule: BehaviorRule, ctx: BuildContext, lane: EngineLane) -> tuple[KernelField, ...]:
    payload = rule.payload
    if not isinstance(payload, OnHitStrikeRule):
        raise InterpretationError(f"{rule.mechanic_id} is not an on-hit strike rule")
    damage_formula.compile_formula(payload.formula, ctx)
    return (KernelField(name=STRIKE_TERM_COUNT_FIELD, value=len(payload.formula.terms), lane=lane, rule_id=rule.mechanic_id),)


CLASS_RESTRICTED_MECHANIC_PREFIX = "class_restricted_on_hit"


def class_restricted_packets(owners: Sequence[str]) -> tuple[tuple[BehaviorRule, RestrictedPacket], ...]:
    return tuple(
        (rule, packet)
        for owner in owners
        for rule in behavior_rules(owner)
        if isinstance(rule.payload, RestrictedChannelRule) and (packet := RESTRICTED_CHANNEL_PACKETS[rule.payload.channel]) is not None
    )


# champion one.  Keyed by mechanic id and not by payload type: each holder is
CLASS_READING_MECHANICS: Mapping[str, str] = {
    "archangels_staff.mana_charge": "Manaflow",
    "manamune.mana_charge": "Manaflow",
    "tear_of_the_goddess.mana_charge": "Manaflow",
    "whispering_circlet.mana_charge": "Manaflow",
    "winters_approach.mana_charge": "Manaflow",
}


def adjudicated_target_class_mechanics(owner: str) -> frozenset[str]:
    return frozenset(
        {packet.mechanic for _, packet in class_restricted_packets([owner])}
        | {mechanic for rule in behavior_rules(owner) if (mechanic := CLASS_READING_MECHANICS.get(rule.mechanic_id)) is not None}
    )


def class_restricted_per_hit_effects(owners: Sequence[str], *, target_class: str) -> tuple[PerHitEffect, ...]:
    effects: list[PerHitEffect] = []
    for rule, packet in class_restricted_packets(owners):
        if packet.target_class != target_class:
            continue
        amount = resolve(rule.payload.amount)
        if amount <= 0.0:
            raise InterpretationError(f"{rule.mechanic_id} resolved a non-positive class-restricted " f"on-hit value {amount!r}")
        effects.append(
            PerHitEffect(
                damage_source(
                    rule.owner,
                    packet.damage_class.value,
                    lambda _inputs, amount=amount: amount,
                    mechanic_id=(f"{CLASS_RESTRICTED_MECHANIC_PREFIX}.{packet.target_class}"),
                    suffix=CLASS_RESTRICTED_SUFFIX.format(mechanic=packet.mechanic, target_class=packet.target_class),
                    breakdown_key=CLASS_RESTRICTED_BREAKDOWN_KEY.format(
                        prefix=ON_HIT_BREAKDOWN_PREFIX, target_class=packet.target_class, owner=rule.owner
                    ),
                ),
                target_class=packet.target_class,
            )
        )
    return tuple(effects)


def per_hit_effect(rule: BehaviorRule, ctx: BuildContext) -> PerHitEffect:
    payload = rule.payload
    if not isinstance(payload, OnHitStrikeRule):
        raise InterpretationError(f"{rule.mechanic_id} is not an on-hit strike rule")
    return PerHitEffect(
        damage_source(
            rule.owner,
            payload.formula.damage_type,
            damage_formula.compile_formula(payload.formula, ctx),
            mechanic_id=rule.mechanic_id,
            suffix=ON_HIT_SUFFIX,
            breakdown_key=f"{ON_HIT_BREAKDOWN_PREFIX}{rule.owner}",
        ),
        tracks_current_health=damage_formula.reads_target_current_health(payload.formula),
        superseded_by_ability_proc=payload.superseded_by_ability_proc,
    )


def per_hit_effects(owners: Sequence[str], *, facts: FightFacts) -> tuple[PerHitEffect, ...]:
    return built_per_rule(rules_of(owners, RuleFamily.ON_HIT_STRIKE), per_hit_effect, facts=facts)


__all__ = [
    "CLASS_READING_MECHANICS",
    "CLASS_RESTRICTED_BREAKDOWN_KEY",
    "CLASS_RESTRICTED_MECHANIC_PREFIX",
    "CLASS_RESTRICTED_SUFFIX",
    "ON_HIT_BREAKDOWN_PREFIX",
    "ON_HIT_SUFFIX",
    "STRIKE_TERM_COUNT_FIELD",
    "adjudicated_target_class_mechanics",
    "class_restricted_packets",
    "class_restricted_per_hit_effects",
    "per_hit_effect",
    "per_hit_effects",
    "strike_fields",
]
