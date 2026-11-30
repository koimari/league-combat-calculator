from __future__ import annotations

from collections.abc import Sequence

from ..item_behavior import ActiveCastRule, BehaviorRule, BuildContext, FightFacts, RuleFamily
from ..item_behavior_catalog import built_per_rule
from ..item_effects import DamageSource, damage_source
from ..value_ref import resolve
from . import damage_formula
from .rule_selection import rules_of

ACTIVE_COOLDOWN_FIELD = "active_cooldown"

ACTIVE_SUFFIX = "active"
ACTIVE_BREAKDOWN_PREFIX = "active_"

NO_INHERITED_LIFESTEAL = 0.0

active_fields = damage_formula.field_reading(ActiveCastRule, "cooldown", ACTIVE_COOLDOWN_FIELD)


def active_source(rule: BehaviorRule, ctx: BuildContext) -> DamageSource:
    payload: ActiveCastRule = rule.payload
    inherited = payload.lifesteal_effectiveness
    return damage_source(
        rule.owner,
        payload.formula.damage_type,
        damage_formula.compile_formula(payload.formula, ctx),
        mechanic_id=rule.mechanic_id,
        suffix=ACTIVE_SUFFIX,
        breakdown_key=f"{ACTIVE_BREAKDOWN_PREFIX}{rule.owner}",
        lifesteal_effectiveness=(NO_INHERITED_LIFESTEAL if inherited is None else resolve(inherited, ctx.level)),
    )


def active_sources(owners: Sequence[str], *, facts: FightFacts) -> tuple[DamageSource, ...]:
    return built_per_rule(rules_of(owners, RuleFamily.ACTIVE_CAST), active_source, facts=facts)


__all__ = [
    "ACTIVE_BREAKDOWN_PREFIX",
    "ACTIVE_COOLDOWN_FIELD",
    "ACTIVE_SUFFIX",
    "NO_INHERITED_LIFESTEAL",
    "active_fields",
    "active_source",
    "active_sources",
]
