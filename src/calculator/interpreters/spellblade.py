from __future__ import annotations

from collections.abc import Sequence

from ..item_behavior import BehaviorRule, BuildContext, FightFacts, RuleFamily, SpellbladeRule
from ..item_behavior_catalog import build_context
from ..item_effects import SpellbladeEffect, damage_source
from ..value_ref import AnyValueRef, resolve
from . import damage_formula
from .rule_selection import rules_of

SPELLBLADE_COOLDOWN_FIELD = "spellblade_cooldown"

SPELLBLADE_SUFFIX = "Spellblade"
SPELLBLADE_BREAKDOWN_PREFIX = "spellblade_"

NO_SIBLING = 0.0


def _sibling(reference: AnyValueRef | None, level: int) -> float:
    return NO_SIBLING if reference is None else resolve(reference, level)


spellblade_fields = damage_formula.field_reading(SpellbladeRule, "cooldown", SPELLBLADE_COOLDOWN_FIELD)


def declares_self_heal(owners: Sequence[str]) -> bool:
    armed = rules_of(owners, RuleFamily.SPELLBLADE)[:1]
    return any(rule.payload.self_heal_ap_ratio is not None or rule.payload.self_heal_bonus_health_ratio is not None for rule in armed)


def spellblade_effect(rule: BehaviorRule, ctx: BuildContext) -> SpellbladeEffect:
    payload: SpellbladeRule = rule.payload
    return SpellbladeEffect(
        source=damage_source(
            rule.owner,
            payload.formula.damage_type,
            damage_formula.compile_formula(payload.formula, ctx),
            mechanic_id=rule.mechanic_id,
            suffix=SPELLBLADE_SUFFIX,
            breakdown_key=f"{SPELLBLADE_BREAKDOWN_PREFIX}{rule.owner}",
        ),
        cooldown=resolve(payload.cooldown, ctx.level),
        weave_delay=resolve(payload.weave_delay, ctx.level),
        double_on_hit=payload.double_on_hit,
        bonus_attack_speed_percent=_sibling(payload.bonus_attack_speed_percent, ctx.level),
        mana_restore_base_ad_ratio=_sibling(payload.mana_restore_base_ad_ratio, ctx.level),
        mana_restore_crit_ratio=_sibling(payload.mana_restore_crit_ratio, ctx.level),
        self_heal_ap_ratio=_sibling(payload.self_heal_ap_ratio, ctx.level),
        self_heal_bonus_health_ratio=_sibling(payload.self_heal_bonus_health_ratio, ctx.level),
    )


def resolve_slot(owners: Sequence[str], *, facts: FightFacts) -> SpellbladeEffect | None:
    for rule in rules_of(owners, RuleFamily.SPELLBLADE)[:1]:
        return spellblade_effect(rule, build_context(rule.owner, facts))
    return None


__all__ = [
    "NO_SIBLING",
    "SPELLBLADE_BREAKDOWN_PREFIX",
    "SPELLBLADE_COOLDOWN_FIELD",
    "SPELLBLADE_SUFFIX",
    "declares_self_heal",
    "resolve_slot",
    "spellblade_effect",
    "spellblade_fields",
]
