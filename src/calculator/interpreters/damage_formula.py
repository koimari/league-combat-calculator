from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Protocol

from ..champions.inputs import champion_stat
from ..item_behavior import (
    AtLeast,
    Basis,
    BehaviorRule,
    BuildContext,
    DamageFormula,
    EngineLane,
    KernelField,
    LevelSteppedRate,
    MeleeRangedSplit,
    NoFloor,
    NoScaling,
    Term,
    TimesMissingHealth,
    TimesValue,
)
from ..item_effects import DamageInputs
from ..value_ref import resolve
from .interpretation_error import InterpretationError

_STAT_BASES: Mapping[Basis, str] = {
    Basis.ABILITY_POWER: "ability_power",
    Basis.BASE_ATTACK_DAMAGE: "base_attack_damage",
    Basis.BONUS_ATTACK_DAMAGE: "bonus_attack_damage",
    Basis.TOTAL_ATTACK_DAMAGE: "attack_damage",
    Basis.LETHALITY: "lethality",
    Basis.HOLDER_MAX_HEALTH: "health",
    Basis.HOLDER_MAX_MANA: "max_mana",
    Basis.HOLDER_BONUS_HEALTH: "bonus_health",
}


def basis_value(basis: Basis, inputs: DamageInputs) -> float:
    stat = _STAT_BASES.get(basis)
    if stat is not None:
        return float(inputs.champion_stats.get(stat, 0.0))
    if basis is Basis.FLAT:
        return 1.0
    if basis is Basis.PER_LEVEL:
        return float(inputs.level)
    if basis is Basis.HOLDER_CRIT_FRACTION:
        return min(float(champion_stat(inputs.champion_stats, "critical_strike_chance")) / 100.0, 1.0)
    if basis is Basis.TARGET_MAX_HEALTH:
        return float(inputs.target_max_health)
    if basis is Basis.TARGET_CURRENT_HEALTH:
        return float(inputs.target_current_health)
    if basis is Basis.TARGET_MISSING_HEALTH:
        return max(0.0, float(inputs.target_max_health - inputs.target_current_health))
    raise InterpretationError(f"{basis.value} has no reading in DamageInputs; a new basis is a new " "branch here, never a silent zero")


def _split_rates(coefficient: object, ctx: BuildContext) -> tuple[float, float]:
    if isinstance(coefficient, MeleeRangedSplit):
        return (resolve(coefficient.melee, ctx.level), resolve(coefficient.ranged, ctx.level))
    rate = resolve(coefficient, ctx.level)
    return (rate, rate)


def _stepped_rates(stepped: LevelSteppedRate, ctx: BuildContext) -> tuple[float, float]:
    threshold = int(resolve(stepped.from_level, ctx.level))
    bases = _split_rates(stepped.base, ctx)
    if ctx.level < threshold:
        return bases
    steps = ctx.level - threshold + 1
    per_level = _split_rates(stepped.per_level, ctx)
    return (bases[0] + per_level[0] * steps, bases[1] + per_level[1] * steps)


def _resolved_coefficient(term: Term, ctx: BuildContext) -> tuple[float, float]:
    if isinstance(term.coefficient, LevelSteppedRate):
        return _stepped_rates(term.coefficient, ctx)
    return _split_rates(term.coefficient, ctx)


_PROBE_INPUTS = DamageInputs(champion_stats={}, level=1, is_melee=True, target_max_health=0.0, target_current_health=0.0)


def compile_formula(formula: DamageFormula, ctx: BuildContext) -> Callable[[DamageInputs], float]:
    resolved: tuple[tuple[float, float, Basis], ...] = tuple((*_resolved_coefficient(term, ctx), term.basis) for term in formula.terms)
    for _, _, basis in resolved:
        basis_value(basis, _PROBE_INPUTS)
    floor = formula.floor
    minimum = resolve(floor.value, ctx.level) if isinstance(floor, AtLeast) else None
    if minimum is None and not isinstance(floor, NoFloor):
        raise InterpretationError(f"{ctx.owner}: {type(floor).__name__} is not a declared floor shape")
    factor = _scaling_factor(formula, ctx)
    missing_health_bonus = (
        resolve(formula.scaling.bonus_at_full_missing, ctx.level) if isinstance(formula.scaling, TimesMissingHealth) else None
    )

    def raw(inputs: DamageInputs) -> float:
        total = 0.0
        for melee_rate, ranged_rate, basis in resolved:
            rate = melee_rate if inputs.is_melee else ranged_rate
            total += rate * basis_value(basis, inputs)
        if factor is not None:
            total *= factor
        if missing_health_bonus is not None:
            missing = max(0.0, 1.0 - inputs.target_current_health / inputs.target_max_health)
            total *= 1.0 + missing_health_bonus * missing
        if minimum is None:
            return total
        return max(minimum, total)

    return raw


def _scaling_factor(formula: DamageFormula, ctx: BuildContext) -> float | None:
    scaling = formula.scaling
    if isinstance(scaling, (NoScaling, TimesMissingHealth)):
        return None
    if isinstance(scaling, TimesValue):
        return resolve(scaling.factor, ctx.level)
    raise InterpretationError(
        f"{ctx.owner}: {type(scaling).__name__} is not a declared scaling shape; "
        "a new member is a new branch here, never a silently unscaled sum"
    )


def reads_target_current_health(formula: DamageFormula) -> bool:
    if isinstance(formula.scaling, TimesMissingHealth):
        return True
    return any(term.basis is Basis.TARGET_CURRENT_HEALTH for term in formula.terms)


class FormulaPayload(Protocol):
    formula: DamageFormula


def compiled_field(
    payload: FormulaPayload, attribute: str, name: str, rule: BehaviorRule, *, ctx: BuildContext, lane: EngineLane
) -> tuple[KernelField, ...]:
    compile_formula(payload.formula, ctx)
    return (KernelField(name=name, value=resolve(getattr(payload, attribute), ctx.level), lane=lane, rule_id=rule.mechanic_id),)


def field_reading(
    payload_type: type, attribute: str, name: str
) -> Callable[[BehaviorRule, BuildContext, EngineLane], tuple[KernelField, ...]]:

    def read(rule: BehaviorRule, ctx: BuildContext, lane: EngineLane) -> tuple[KernelField, ...]:
        payload = rule.payload
        if not isinstance(payload, payload_type):
            raise InterpretationError(f"{rule.mechanic_id} is not a {payload_type.__name__}")
        return compiled_field(payload, attribute, name, rule, ctx=ctx, lane=lane)

    return read


__all__ = ["basis_value", "compile_formula", "compiled_field", "field_reading", "reads_target_current_health"]
