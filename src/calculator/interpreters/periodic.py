from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from ..item_behavior import BehaviorRule, BuildContext, FightFacts, PeriodicCadence, PeriodicRule, RuleFamily
from ..item_behavior_catalog import build_context
from ..item_effects import BurnEffect, DamageSource, PeriodicEffect, damage_source
from ..value_ref import resolve
from . import damage_formula
from .interpretation_error import InterpretationError
from .rule_selection import rules_of

PERIODIC_INTERVAL_FIELD = "periodic_interval"

CADENCE_PRESENTATION: dict[PeriodicCadence, tuple[str, str]] = {
    PeriodicCadence.REFRESHED_BURN: ("burn_", "burn"),
    PeriodicCadence.CONTINUOUS_AURA: ("immolate_", "Immolate"),
    PeriodicCadence.FIXED_INTERVAL: ("periodic_", "Anguish"),
}

NO_SELF_HEAL_SHARE = 0.0

cadence_fields = damage_formula.field_reading(PeriodicRule, "interval", PERIODIC_INTERVAL_FIELD)


def _row(rule: BehaviorRule, ctx: BuildContext, *, event_interval: float | None = None) -> DamageSource:
    payload: PeriodicRule = rule.payload
    prefix, suffix = CADENCE_PRESENTATION[payload.cadence]
    return damage_source(
        rule.owner,
        payload.formula.damage_type,
        damage_formula.compile_formula(payload.formula, ctx),
        mechanic_id=rule.mechanic_id,
        suffix=suffix,
        breakdown_key=f"{prefix}{rule.owner}",
        event_interval=event_interval,
    )


@dataclass(frozen=True, slots=True)
class PeriodicSlots:
    burns: tuple[BurnEffect, ...]
    auras: tuple[DamageSource, ...]
    intervals: tuple[PeriodicEffect, ...]
    range_units: Mapping[str, float]


def declares_self_heal(owners: Sequence[str]) -> bool:
    return any(rule.payload.self_heal_share is not None for rule in rules_of(owners, RuleFamily.PERIODIC))


def resolve_slots(owners: Sequence[str], *, facts: FightFacts) -> PeriodicSlots:
    burns: list[BurnEffect] = []
    auras: list[DamageSource] = []
    intervals: list[PeriodicEffect] = []
    range_units: dict[str, float] = {}
    for rule in rules_of(owners, RuleFamily.PERIODIC):
        payload: PeriodicRule = rule.payload
        ctx = build_context(rule.owner, facts)
        interval = resolve(payload.interval, ctx.level)
        if payload.cadence is PeriodicCadence.REFRESHED_BURN:
            if payload.duration is None:
                raise InterpretationError(
                    f"{rule.mechanic_id} is a burn with no declared window; "
                    "validate_rule refuses one, so reaching here means a rule "
                    "was built past its own validation"
                )
            burns.append(BurnEffect(_row(rule, ctx), resolve(payload.duration, ctx.level), interval))
            continue
        if payload.cadence is PeriodicCadence.CONTINUOUS_AURA:
            auras.append(_row(rule, ctx, event_interval=interval))
            continue
        share = payload.self_heal_share
        row = _row(rule, ctx)
        intervals.append(PeriodicEffect(row, interval, (NO_SELF_HEAL_SHARE if share is None else resolve(share, ctx.level))))
        if payload.aoe_range_units is not None:
            range_units[row.breakdown_key] = resolve(payload.aoe_range_units, ctx.level)
    return PeriodicSlots(burns=tuple(burns), auras=tuple(auras), intervals=tuple(intervals), range_units=range_units)


__all__ = [
    "CADENCE_PRESENTATION",
    "NO_SELF_HEAL_SHARE",
    "PERIODIC_INTERVAL_FIELD",
    "PeriodicSlots",
    "cadence_fields",
    "declares_self_heal",
    "resolve_slots",
]
