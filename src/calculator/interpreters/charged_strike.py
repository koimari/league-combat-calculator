from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from ..item_behavior import (
    BehaviorRule,
    BuildContext,
    EmpoweredAutoBuffRule,
    EmpoweredHitRule,
    EngineLane,
    FightFacts,
    KernelField,
    RepeatingStrikeRule,
    RuleFamily,
    ShapedChargeRule,
    SwingScheduleRule,
)
from ..item_behavior_catalog import build_context
from ..item_effects import (
    CooldownProcEffect,
    DamageSource,
    FirstAutoEffect,
    StackingOnHitEffect,
    UltimateAutoBuffEffect,
    counter_trigger,
    row_presentation,
)
from ..value_ref import AnyValueRef, resolve
from . import damage_formula
from .interpretation_error import InterpretationError
from .rearmed_swings import SwingSchedule, _merged_schedule
from .rule_selection import rules_of

CHARGE_COUNT_FIELD = "charge_count"

SHAPED_CHARGE_SUFFIX = "Shaped Charge"
SHAPED_CHARGE_BREAKDOWN_PREFIX = "shaped_charge_"

NO_SIBLING = 0.0
NO_SIBLING_COUNT = 0


def _sibling(reference: AnyValueRef | None, level: int) -> float:
    return NO_SIBLING if reference is None else resolve(reference, level)


def _sibling_count(reference: AnyValueRef | None, level: int) -> int:
    return NO_SIBLING_COUNT if reference is None else int(resolve(reference, level))


def strike_fields(rule: BehaviorRule, ctx: BuildContext, lane: EngineLane) -> tuple[KernelField, ...]:
    payload = rule.payload
    if isinstance(payload, EmpoweredHitRule):
        count = payload.max_procs
    elif isinstance(payload, RepeatingStrikeRule):
        count = payload.hits_required
    elif isinstance(payload, ShapedChargeRule):
        count = payload.cooldown
    elif isinstance(payload, EmpoweredAutoBuffRule):
        count = payload.empowered_auto_count
    elif isinstance(payload, SwingScheduleRule):
        stacks = payload.decaying_stacks
        count = None if stacks is None else stacks.max_stacks
    else:
        raise InterpretationError(f"{rule.mechanic_id} is not a charged strike rule")
    if isinstance(payload, (EmpoweredHitRule, RepeatingStrikeRule, ShapedChargeRule)):
        damage_formula.compile_formula(payload.formula, ctx)
    return (KernelField(name=CHARGE_COUNT_FIELD, value=_sibling(count, ctx.level), lane=lane, rule_id=rule.mechanic_id),)


def strike_mechanic_id(owner: str) -> str:
    rules = [rule for rule in rules_of([owner], RuleFamily.CHARGED_STRIKE) if not isinstance(rule.payload, SwingScheduleRule)]
    if not rules:
        raise InterpretationError(
            f"{owner} authors a charged strike and declares no damaging "
            "charged_strike rule, so its pair row has no mechanic to be a "
            "preview of"
        )
    return rules[0].mechanic_id


def _payload_of(rule: BehaviorRule, shape: type) -> object:
    if not isinstance(rule.payload, shape):
        raise InterpretationError(f"{rule.mechanic_id} is not a {shape.__name__}")
    return rule.payload


def _row(rule: BehaviorRule, ctx: BuildContext, *, derived: tuple[str, str] | None = None, basic_damage: bool = False) -> DamageSource:
    payload = rule.payload
    declared = row_presentation(rule.owner)
    if declared is None and derived is None:
        raise InterpretationError(
            f"{rule.mechanic_id} names no breakdown row and its shape derives "
            "none; a row the engine publishes has to be somebody's statement"
        )
    key, name = declared or (f"{derived[0]}{rule.owner}", f"{rule.owner} ({derived[1]})")
    return DamageSource(
        item_name=rule.owner,
        breakdown_key=key,
        display_name=name,
        damage_type=payload.formula.damage_type,
        raw_damage=damage_formula.compile_formula(payload.formula, ctx),
        mechanic_id=rule.mechanic_id,
        basic_damage=basic_damage,
    )


def _first_auto_effect(rule: BehaviorRule, ctx: BuildContext) -> FirstAutoEffect:
    payload = _payload_of(rule, EmpoweredHitRule)
    energized = payload.energized
    lethality = payload.temporary_lethality
    chain = payload.chain_targets
    return FirstAutoEffect(
        _row(rule, ctx, basic_damage=payload.basic_damage),
        max_procs=int(resolve(payload.max_procs, ctx.level)),
        temporary_lethality_melee=_sibling(None if lethality is None else lethality.melee, ctx.level),
        temporary_lethality_ranged=_sibling(None if lethality is None else lethality.ranged, ctx.level),
        temporary_lethality_duration=_sibling(None if lethality is None else lethality.duration, ctx.level),
        energized_max_stacks=_sibling_count(None if energized is None else energized.max_stacks, ctx.level),
        energized_attack_stacks=_sibling_count(None if energized is None else energized.stacks_per_attack, ctx.level),
        energized_ability_trigger=(energized is not None and energized.abilities_also_charge),
        chain_targets_min=_sibling_count(None if chain is None else chain.minimum, ctx.level),
        chain_targets_max=_sibling_count(None if chain is None else chain.maximum, ctx.level),
    )


def _stacking_effect(rule: BehaviorRule, ctx: BuildContext) -> StackingOnHitEffect:
    payload = _payload_of(rule, RepeatingStrikeRule)
    return StackingOnHitEffect(
        source=_row(rule, ctx, basic_damage=payload.basic_damage),
        hits_required=int(resolve(payload.hits_required, ctx.level)),
        counter_trigger=counter_trigger(rule.owner),
        tracks_target_health=damage_formula.reads_target_current_health(payload.formula),
    )


def _shaped_charge_effect(rule: BehaviorRule, ctx: BuildContext) -> CooldownProcEffect:
    payload = _payload_of(rule, ShapedChargeRule)
    return CooldownProcEffect(
        _row(rule, ctx, derived=(SHAPED_CHARGE_BREAKDOWN_PREFIX, SHAPED_CHARGE_SUFFIX)), resolve(payload.cooldown, ctx.level)
    )


def _empowered_auto_buff(rule: BehaviorRule, ctx: BuildContext) -> UltimateAutoBuffEffect:
    payload = _payload_of(rule, EmpoweredAutoBuffRule)
    return UltimateAutoBuffEffect(
        item_name=rule.owner,
        bonus_attack_speed_percent=resolve(payload.bonus_attack_speed_percent, ctx.level),
        empowered_auto_count=int(resolve(payload.empowered_auto_count, ctx.level)),
        duration=resolve(payload.duration, ctx.level),
        reduced_crit_ratio=resolve(payload.reduced_crit_ratio, ctx.level),
        natural_crit_true_damage_ratio=resolve(payload.natural_crit_true_damage_ratio, ctx.level),
    )


@dataclass(frozen=True, slots=True)
class ChargedStrikeSlots:
    first_autos: tuple[FirstAutoEffect, ...]
    stacking_on_hits: tuple[StackingOnHitEffect, ...]
    shaped_charges: tuple[CooldownProcEffect, ...]
    empowered_auto_buff: UltimateAutoBuffEffect | None
    swing_schedule: SwingSchedule | None


def resolve_slots(owners: Sequence[str], *, facts: FightFacts) -> ChargedStrikeSlots:
    first_autos: list[FirstAutoEffect] = []
    stacking: list[StackingOnHitEffect] = []
    shaped: list[CooldownProcEffect] = []
    buff: UltimateAutoBuffEffect | None = None
    schedules: list[SwingScheduleRule] = []
    for rule in rules_of(owners, RuleFamily.CHARGED_STRIKE):
        ctx = build_context(rule.owner, facts)
        payload = rule.payload
        if isinstance(payload, EmpoweredHitRule):
            first_autos.append(_first_auto_effect(rule, ctx))
        elif isinstance(payload, RepeatingStrikeRule):
            stacking.append(_stacking_effect(rule, ctx))
        elif isinstance(payload, ShapedChargeRule):
            shaped.append(_shaped_charge_effect(rule, ctx))
        elif isinstance(payload, EmpoweredAutoBuffRule):
            buff = _empowered_auto_buff(rule, ctx)
        elif isinstance(payload, SwingScheduleRule):
            schedules.append(payload)
        else:
            raise InterpretationError(
                f"{rule.mechanic_id} declares charged_strike and no shape this "
                "interpreter can read; a charged strike with no shape is a "
                "declaration nothing prices"
            )
    return ChargedStrikeSlots(
        first_autos=tuple(first_autos),
        stacking_on_hits=tuple(stacking),
        shaped_charges=tuple(shaped),
        empowered_auto_buff=buff,
        swing_schedule=_merged_schedule(schedules, facts.level),
    )


__all__ = [
    "CHARGE_COUNT_FIELD",
    "NO_SIBLING",
    "NO_SIBLING_COUNT",
    "SHAPED_CHARGE_BREAKDOWN_PREFIX",
    "SHAPED_CHARGE_SUFFIX",
    "ChargedStrikeSlots",
    "resolve_slots",
    "strike_fields",
    "strike_mechanic_id",
]
