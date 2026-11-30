from __future__ import annotations

from collections.abc import Callable, Sequence
from functools import partial

from ..item_behavior import (
    AbsoluteWindow,
    BehaviorRule,
    BuildContext,
    DeltaAmpRule,
    EngineLane,
    Fixed,
    KernelField,
    LivePredicate,
    Magnitude,
    MeleeRangedSplit,
    PartAmpRule,
    RampModel,
    RampPerSecond,
    RampPerStack,
    StatScaled,
    TargetBonusHealthScaled,
    TriggerWindow,
    compiled_value,
)
from ..value_ref import resolve
from .interpretation_error import InterpretationError

AMP_FRACTION_FIELD = "amp_fraction"

AMP_BASE_FRACTION_FIELD = "amp_base_fraction"

AMP_PER_HUNDRED_STAT_FIELD = "amp_fraction_per_hundred_stat"

WINDOW_START_FIELD = "window_start"

WINDOW_END_FIELD = "window_end"

WINDOW_DURATION_FIELD = "window_duration"

LIVE_THRESHOLD_FIELD = "live_threshold"


def magnitude_fraction(magnitude: Magnitude, ctx: BuildContext) -> float:
    match magnitude:
        case Fixed():
            return resolve(magnitude.value, ctx.level)
        case RampPerSecond():
            return _ramp_per_second(magnitude, ctx)
        case TargetBonusHealthScaled():
            return _target_bonus_health_scaled(magnitude, ctx)
        case RampPerStack():
            return _ramp_per_stack(magnitude, ctx)
        case MeleeRangedSplit():
            return _melee_ranged_split(magnitude, ctx)
        case StatScaled():
            raise InterpretationError(
                f"{ctx.owner} scales with the holder's {magnitude.stat.value}, "
                "which is not a build fact this context carries; its base and "
                f"rate compile to the {AMP_BASE_FRACTION_FIELD!r} and "
                f"{AMP_PER_HUNDRED_STAT_FIELD!r} fields and PartAmp.fraction "
                "takes the reading"
            )
        case _:
            raise InterpretationError(
                f"{type(magnitude).__name__} has no delta-amp arithmetic yet; the " "slice that declares a rule with it owns the branch"
            )


def _melee_ranged_split(magnitude: MeleeRangedSplit, ctx: BuildContext) -> float:
    reference = magnitude.melee if ctx.holder_is_melee else magnitude.ranged
    return resolve(reference, ctx.level)


def _ramp_per_second(magnitude: RampPerSecond, ctx: BuildContext) -> float:
    per_second = resolve(magnitude.per_second, ctx.level)
    maximum = resolve(magnitude.maximum, ctx.level)
    stacks = min(ctx.fight_duration_seconds, maximum / per_second)
    return per_second * stacks / 2.0


def _target_bonus_health_scaled(magnitude: TargetBonusHealthScaled, ctx: BuildContext) -> float:
    maximum = resolve(magnitude.maximum, ctx.level)
    cap = resolve(magnitude.bonus_health_cap, ctx.level)
    if cap <= 0.0:
        raise InterpretationError(
            f"{ctx.owner}: a target-bonus-health cap must be positive; a " "non-positive one is a registry defect, not a full-strength amp"
        )
    return max(0.0, maximum) * min(max(0.0, ctx.target_bonus_health) / cap, 1.0)


def _ramp_per_stack(magnitude: RampPerStack, ctx: BuildContext) -> float:
    if magnitude.model is not RampModel.EXACT:
        raise InterpretationError(
            f"{ctx.owner}: no delta-amp rule declares the "
            f"{magnitude.model.value} ramp model, so this interpreter has no "
            "arithmetic for it; the slice that declares one owns the branch"
        )
    per_stack = resolve(magnitude.per_stack, ctx.level)
    max_stacks = int(resolve(magnitude.max_stacks, ctx.level))
    seconds_per_stack = resolve(magnitude.seconds_per_stack, ctx.level)
    stacks = min(max_stacks, max(1, int(ctx.fight_duration_seconds / seconds_per_stack)))
    return per_stack * stacks


def _magnitude_fields(magnitude: Magnitude, ctx: BuildContext, field: Callable[[str, float], KernelField]) -> tuple[KernelField, ...]:
    if isinstance(magnitude, StatScaled):
        return (
            field(AMP_BASE_FRACTION_FIELD, resolve(magnitude.base, ctx.level)),
            field(AMP_PER_HUNDRED_STAT_FIELD, resolve(magnitude.per_hundred, ctx.level)),
        )
    return (field(AMP_FRACTION_FIELD, magnitude_fraction(magnitude, ctx)),)


def amp_fields(rule: BehaviorRule, ctx: BuildContext, lane: EngineLane) -> tuple[KernelField, ...]:
    payload = rule.payload
    if not isinstance(payload, (DeltaAmpRule, PartAmpRule)):
        raise InterpretationError(f"{rule.mechanic_id} is not a delta-amp rule")

    field = partial(KernelField, lane=lane, rule_id=rule.mechanic_id)

    fields = list(_magnitude_fields(payload.magnitude, ctx, field))
    if isinstance(payload.activation, AbsoluteWindow):
        fields.append(field(WINDOW_START_FIELD, resolve(payload.activation.start, ctx.level)))
        fields.append(field(WINDOW_END_FIELD, resolve(payload.activation.end, ctx.level)))
    if isinstance(payload.activation, LivePredicate):
        fields.append(field(LIVE_THRESHOLD_FIELD, resolve(payload.activation.threshold, ctx.level)))
    if isinstance(payload.activation, TriggerWindow):
        fields.append(field(WINDOW_DURATION_FIELD, resolve(payload.activation.duration, ctx.level)))
    return tuple(fields)


def _declared_field(rule: BehaviorRule, fields: Sequence[KernelField], name: str) -> float:
    missing = f"{rule.mechanic_id} compiles no {name!r} field; the " "engine asked its declaration a question it does not answer"
    return compiled_value(fields, name, InterpretationError, missing)
