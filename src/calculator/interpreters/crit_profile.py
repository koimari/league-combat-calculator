from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass

from ..item_behavior import (
    AttackCooldownRefundRule,
    BehaviorRule,
    BuildContext,
    CritDamageBonusRule,
    CritOccurrence,
    EngineLane,
    ForcedCritRule,
    KernelField,
    RuleFamily,
    compiled_value,
    flat_fields,
)
from ..value_ref import AnyValueRef, resolve
from .interpretation_error import InterpretationError
from .rule_selection import rules_of

CRIT_DAMAGE_BONUS_FIELD = "crit_damage_bonus"
COOLDOWN_REFUND_FIELD = "attack_cooldown_refund_fraction"
FORCED_CRIT_RATIO_FIELD = "forced_crit_reduced_ratio"
FORCED_CRIT_COOLDOWN_FIELD = "forced_crit_cooldown"
FORCED_CRIT_HEAL_BASE_AD_FIELD = "forced_crit_heal_base_ad_ratio"
FORCED_CRIT_HEAL_BASE_AD_RANGED_FIELD = "forced_crit_heal_base_ad_ratio_ranged"
FORCED_CRIT_HEAL_MISSING_HEALTH_FIELD = "forced_crit_heal_missing_health_ratio"
FORCED_CRIT_TEMP_HEALTH_DURATION_FIELD = "forced_crit_temporary_health_duration"

CRIT_PAYLOAD_REFERENCES: Mapping[type, tuple[tuple[str, str], ...]] = {
    CritDamageBonusRule: ((CRIT_DAMAGE_BONUS_FIELD, "bonus"),),
    AttackCooldownRefundRule: ((COOLDOWN_REFUND_FIELD, "refund_fraction"),),
    ForcedCritRule: ((FORCED_CRIT_RATIO_FIELD, "reduced_ratio"), (FORCED_CRIT_COOLDOWN_FIELD, "cooldown")),
}

FORCED_CRIT_HEAL_REFERENCES: tuple[tuple[str, str], ...] = (
    (FORCED_CRIT_HEAL_BASE_AD_FIELD, "base_ad_ratio"),
    (FORCED_CRIT_HEAL_BASE_AD_RANGED_FIELD, "base_ad_ratio_ranged"),
    (FORCED_CRIT_HEAL_MISSING_HEALTH_FIELD, "missing_health_ratio"),
    (FORCED_CRIT_TEMP_HEALTH_DURATION_FIELD, "temporary_health_duration"),
)


def crit_references(rule: BehaviorRule) -> tuple[tuple[str, AnyValueRef], ...]:
    payload = rule.payload
    names = CRIT_PAYLOAD_REFERENCES.get(type(payload))
    if names is None:
        raise InterpretationError(f"{rule.mechanic_id} is not a crit-profile rule")
    references = [(name, getattr(payload, attribute)) for name, attribute in names]
    if isinstance(payload, ForcedCritRule) and payload.heal is not None:
        references.extend((name, getattr(payload.heal, attribute)) for name, attribute in FORCED_CRIT_HEAL_REFERENCES)
    return tuple(references)


def crit_fields(rule: BehaviorRule, ctx: BuildContext, lane: EngineLane) -> tuple[KernelField, ...]:
    return tuple(
        KernelField(name=name, value=resolve(reference, ctx.level), lane=lane, rule_id=rule.mechanic_id)
        for name, reference in crit_references(rule)
    )


def _flat_fields(rule: BehaviorRule, lane: EngineLane) -> tuple[KernelField, ...]:
    return flat_fields(rule, crit_references(rule), lane, InterpretationError, reader="declared_crit_profile")


@dataclass(frozen=True, slots=True)
class ForcedCrit:
    owner: str
    occurrence: CritOccurrence
    reduced_ratio: float
    cooldown: float
    heals: bool
    heal_base_ad_ratio: float
    heal_base_ad_ratio_ranged: float
    heal_missing_health_ratio: float
    temporary_health_duration: float


@dataclass(frozen=True, slots=True)
class CooldownRefund:
    owner: str
    fraction: float


@dataclass(frozen=True, slots=True)
class CritProfile:
    damage_bonus: float
    forced_crit: ForcedCrit | None
    cooldown_refund: CooldownRefund | None


def _field(fields: tuple[KernelField, ...], name: str) -> float:
    return compiled_value(
        fields,
        name,
        InterpretationError,
        f"no crit-profile field named {name!r} was compiled; the engine asked " "a declaration a question it does not answer",
    )


def _forced_crit(rule: BehaviorRule, fields: tuple[KernelField, ...]) -> ForcedCrit:
    payload = rule.payload
    if not isinstance(payload, ForcedCritRule):
        raise InterpretationError(f"{rule.mechanic_id} is not a forced-crit rule")
    heals = payload.heal is not None
    return ForcedCrit(
        owner=rule.owner,
        occurrence=payload.occurrence,
        reduced_ratio=_field(fields, FORCED_CRIT_RATIO_FIELD),
        cooldown=_field(fields, FORCED_CRIT_COOLDOWN_FIELD),
        heals=heals,
        heal_base_ad_ratio=(_field(fields, FORCED_CRIT_HEAL_BASE_AD_FIELD) if heals else 0.0),
        heal_base_ad_ratio_ranged=(_field(fields, FORCED_CRIT_HEAL_BASE_AD_RANGED_FIELD) if heals else 0.0),
        heal_missing_health_ratio=(_field(fields, FORCED_CRIT_HEAL_MISSING_HEALTH_FIELD) if heals else 0.0),
        temporary_health_duration=(_field(fields, FORCED_CRIT_TEMP_HEALTH_DURATION_FIELD) if heals else 0.0),
    )


def declared_crit_profile(owners: Sequence[str]) -> CritProfile:
    return _fold(owners, lambda rule: _flat_fields(rule, EngineLane.PAIR_ENGINE))


def _fold(owners: Sequence[str], compile_fields: Callable[[BehaviorRule], tuple[KernelField, ...]]) -> CritProfile:
    damage_bonus = 0.0
    forced: ForcedCrit | None = None
    refund: CooldownRefund | None = None
    for rule in rules_of(owners, RuleFamily.CRIT_PROFILE):
        fields = compile_fields(rule)
        payload = rule.payload
        if isinstance(payload, CritDamageBonusRule):
            damage_bonus += _field(fields, CRIT_DAMAGE_BONUS_FIELD)
        elif isinstance(payload, AttackCooldownRefundRule):
            if refund is not None:
                raise InterpretationError(
                    f"{refund.owner!r} and {rule.owner!r} both declare an "
                    "attack cooldown refund and no rule declares how two "
                    "refunds compose; the slice that declares a second one "
                    "owns the fold"
                )
            refund = CooldownRefund(owner=rule.owner, fraction=_field(fields, COOLDOWN_REFUND_FIELD))
        else:
            if forced is not None:
                raise InterpretationError(
                    f"{forced.owner!r} and {rule.owner!r} both force a critical "
                    "strike and no rule declares which one the strike pays; the "
                    "slice that declares a second one owns the fold"
                )
            forced = _forced_crit(rule, fields)
    return CritProfile(damage_bonus=damage_bonus, forced_crit=forced, cooldown_refund=refund)


__all__ = [
    "COOLDOWN_REFUND_FIELD",
    "CRIT_DAMAGE_BONUS_FIELD",
    "CRIT_PAYLOAD_REFERENCES",
    "FORCED_CRIT_COOLDOWN_FIELD",
    "FORCED_CRIT_HEAL_BASE_AD_FIELD",
    "FORCED_CRIT_HEAL_BASE_AD_RANGED_FIELD",
    "FORCED_CRIT_HEAL_MISSING_HEALTH_FIELD",
    "FORCED_CRIT_HEAL_REFERENCES",
    "FORCED_CRIT_RATIO_FIELD",
    "FORCED_CRIT_TEMP_HEALTH_DURATION_FIELD",
    "CooldownRefund",
    "CritProfile",
    "ForcedCrit",
    "crit_fields",
    "crit_references",
    "declared_crit_profile",
]
