from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from ..item_behavior import BehaviorRule, BuildContext, CooldownProcRule, EngineLane, FightFacts, KernelField, RuleFamily, UltimateProcRule
from ..item_behavior_catalog import build_context
from ..item_effects import CooldownProcEffect, DamageSource, UltimateProcEffect, row_presentation
from ..value_ref import AnyValueRef, resolve
from . import damage_formula
from .interpretation_error import InterpretationError
from .rule_selection import rules_of

PROC_COOLDOWN_FIELD = "proc_cooldown"

PROC_SUFFIX = "proc"
PROC_BREAKDOWN_PREFIX = "proc_"
ULTIMATE_PROC_SUFFIX = "Hatefog"
ULTIMATE_PROC_BREAKDOWN_PREFIX = "ult_proc_"

NO_SIBLING = 0.0

NO_CHARGES = 0
UNSPLIT_MULTIPLIER = 1.0


def _sibling(reference: AnyValueRef | None, level: int) -> float:
    return NO_SIBLING if reference is None else resolve(reference, level)


def proc_fields(rule: BehaviorRule, ctx: BuildContext, lane: EngineLane) -> tuple[KernelField, ...]:
    payload = rule.payload
    if isinstance(payload, UltimateProcRule):
        clock = payload.duration
    elif isinstance(payload, CooldownProcRule):
        clock = payload.cooldown
    else:
        raise InterpretationError(f"{rule.mechanic_id} is not a cast-triggered proc rule")
    damage_formula.compile_formula(payload.formula, ctx)
    return (KernelField(name=PROC_COOLDOWN_FIELD, value=resolve(clock, ctx.level), lane=lane, rule_id=rule.mechanic_id),)


def repeated_target_multiplier(charges: int, single_target: float) -> float:
    return (single_target - UNSPLIT_MULTIPLIER) / max(1, charges - 1)


def _row(rule: BehaviorRule, ctx: BuildContext, *, prefix: str, suffix: str, **fields: object) -> DamageSource:
    payload = rule.payload
    declared = row_presentation(rule.owner)
    key, name = declared or (f"{prefix}{rule.owner}", f"{rule.owner} ({suffix})")
    return DamageSource(
        item_name=rule.owner,
        breakdown_key=key,
        display_name=name,
        damage_type=payload.formula.damage_type,
        raw_damage=damage_formula.compile_formula(payload.formula, ctx),
        mechanic_id=rule.mechanic_id,
        **fields,
    )


def cooldown_proc_effect(rule: BehaviorRule, ctx: BuildContext) -> CooldownProcEffect:
    payload = rule.payload
    if not isinstance(payload, CooldownProcRule):
        raise InterpretationError(f"{rule.mechanic_id} is not a cooldown proc rule")
    charged = payload.charged
    charges = NO_CHARGES
    single_target = UNSPLIT_MULTIPLIER
    repeated = UNSPLIT_MULTIPLIER
    if charged is not None:
        charges = int(resolve(charged.charges, ctx.level))
        single_target = resolve(charged.single_target_multiplier, ctx.level)
        repeated = repeated_target_multiplier(charges, single_target)
    threshold = payload.threshold
    stacks = payload.stacks
    shield = payload.self_shield
    return CooldownProcEffect(
        source=_row(
            rule,
            ctx,
            prefix=PROC_BREAKDOWN_PREFIX,
            suffix=PROC_SUFFIX,
            is_ability_damage=payload.is_ability_damage,
            basic_damage=payload.basic_damage,
            multi_target_charges=charges,
            repeated_target_multiplier=repeated,
            single_target_multiplier=single_target,
        ),
        cooldown=resolve(payload.cooldown, ctx.level),
        repeat_on_cooldown=payload.repeat_on_cooldown,
        late_phase=payload.late_phase,
        trigger=payload.trigger.value,
        damage_threshold_ratio=(NO_SIBLING if threshold is None else resolve(threshold.share_of_max_health, ctx.level)),
        damage_threshold_window=(NO_SIBLING if threshold is None else resolve(threshold.window_seconds, ctx.level)),
        on_attack_cooldown_refund=_sibling(payload.attack_cooldown_refund, ctx.level),
        stack_required=(int(NO_SIBLING) if stacks is None else int(resolve(stacks.required, ctx.level))),
        stack_window=(NO_SIBLING if stacks is None else resolve(stacks.window_seconds, ctx.level)),
        self_shield_melee_base=_sibling(None if shield is None else shield.melee_base, ctx.level),
        self_shield_ranged_base=_sibling(None if shield is None else shield.ranged_base, ctx.level),
        self_shield_melee_bonus_ad_ratio=_sibling(None if shield is None else shield.melee_bonus_ad_ratio, ctx.level),
        self_shield_ranged_bonus_ad_ratio=_sibling(None if shield is None else shield.ranged_bonus_ad_ratio, ctx.level),
        self_shield_duration=_sibling(None if shield is None else shield.duration, ctx.level),
    )


def ultimate_proc_effect(rule: BehaviorRule, ctx: BuildContext) -> UltimateProcEffect:
    payload = rule.payload
    if not isinstance(payload, UltimateProcRule):
        raise InterpretationError(f"{rule.mechanic_id} is not an ultimate proc rule")
    return UltimateProcEffect(
        _row(rule, ctx, prefix=ULTIMATE_PROC_BREAKDOWN_PREFIX, suffix=ULTIMATE_PROC_SUFFIX),
        resolve(payload.duration, ctx.level),
        _sibling(payload.mr_reduction, ctx.level),
    )


@dataclass(frozen=True, slots=True)
class CastProcSlots:
    cooldown_procs: tuple[CooldownProcEffect, ...]
    ultimate_procs: tuple[UltimateProcEffect, ...]


def self_shield_owners(owners: Sequence[str]) -> tuple[str, ...]:
    return tuple(rule.owner for rule in rules_of(owners, RuleFamily.CAST_PROC) if getattr(rule.payload, "self_shield", None) is not None)


def resolve_slots(owners: Sequence[str], *, facts: FightFacts) -> CastProcSlots:
    cooldown_procs: list[CooldownProcEffect] = []
    ultimate_procs: list[UltimateProcEffect] = []
    for rule in rules_of(owners, RuleFamily.CAST_PROC):
        ctx = build_context(rule.owner, facts)
        if isinstance(rule.payload, UltimateProcRule):
            ultimate_procs.append(ultimate_proc_effect(rule, ctx))
        else:
            cooldown_procs.append(cooldown_proc_effect(rule, ctx))
    return CastProcSlots(cooldown_procs=tuple(cooldown_procs), ultimate_procs=tuple(ultimate_procs))


__all__ = [
    "NO_CHARGES",
    "NO_SIBLING",
    "PROC_BREAKDOWN_PREFIX",
    "PROC_COOLDOWN_FIELD",
    "PROC_SUFFIX",
    "ULTIMATE_PROC_BREAKDOWN_PREFIX",
    "ULTIMATE_PROC_SUFFIX",
    "UNSPLIT_MULTIPLIER",
    "CastProcSlots",
    "cooldown_proc_effect",
    "proc_fields",
    "repeated_target_multiplier",
    "resolve_slots",
    "self_shield_owners",
    "ultimate_proc_effect",
]
