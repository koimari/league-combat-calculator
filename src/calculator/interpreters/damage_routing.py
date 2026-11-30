from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from functools import partial

from ..item_behavior import (
    BehaviorRule,
    BuildContext,
    DamageDeferralRule,
    EngineLane,
    ExecuteRule,
    FightFacts,
    KernelField,
    RuleFamily,
    ShieldBypassRule,
    compiled_value,
    flat_fields,
)
from ..item_behavior_catalog import build_context
from ..value_ref import AnyValueRef, resolve
from .damage_deferral import DEFER_DURATION_FIELD, DEFER_FRACTION_FIELD, DEFER_TICKS_FIELD, Deferral
from .defense_state import DefenseSlot
from .interpretation_error import InterpretationError
from .rule_selection import rules_of

EXECUTE_THRESHOLD_FIELD = "execute_threshold"
SHIELD_BYPASS_FRACTION_FIELD = "shield_bypass_fraction"
SHIELD_BYPASS_DURATION_FIELD = "shield_bypass_duration"

VENOM_KEEP_FIELD = "venom_keep"
VENOM_DURATION_FIELD = "venom_duration"

FLAT_ROUTING_REFERENCES: Mapping[type, tuple[tuple[str, str], ...]] = {
    ExecuteRule: ((EXECUTE_THRESHOLD_FIELD, "threshold"),),
    ShieldBypassRule: (),
    DamageDeferralRule: (),
}


def pair_fields(rule: BehaviorRule, ctx: BuildContext, lane: EngineLane) -> tuple[KernelField, ...]:
    field = partial(KernelField, lane=lane, rule_id=rule.mechanic_id)

    payload = rule.payload
    if isinstance(payload, ExecuteRule):
        return (field(EXECUTE_THRESHOLD_FIELD, resolve(payload.threshold, ctx.level)),)
    if not isinstance(payload, ShieldBypassRule):
        raise InterpretationError(
            f"{rule.mechanic_id} is priced on the pair lane and is neither "
            "an execution nor a shield bypass; the deferral is built by the "
            "defensive resolver, not here"
        )
    share = payload.fraction.melee if ctx.holder_is_melee else payload.fraction.ranged
    return (
        field(SHIELD_BYPASS_FRACTION_FIELD, resolve(share, ctx.level)),
        field(SHIELD_BYPASS_DURATION_FIELD, resolve(payload.duration, ctx.level)),
    )


def walk_fields(rule: BehaviorRule, ctx: BuildContext, lane: EngineLane) -> tuple[KernelField, ...]:
    field = partial(KernelField, lane=lane, rule_id=rule.mechanic_id)

    payload = rule.payload
    if isinstance(payload, ExecuteRule):
        return (field(EXECUTE_THRESHOLD_FIELD, resolve(payload.threshold, ctx.level)),)
    if isinstance(payload, ShieldBypassRule):
        share = payload.fraction.melee if ctx.holder_is_melee else payload.fraction.ranged
        return (field(VENOM_KEEP_FIELD, 1.0 - resolve(share, ctx.level)), field(VENOM_DURATION_FIELD, resolve(payload.duration, ctx.level)))
    if not isinstance(payload, DamageDeferralRule):
        raise InterpretationError(
            f"{rule.mechanic_id} declares damage_routing and this family has "
            "no walk branch for it; a routing rule the walk cannot stage would "
            "silently do nothing"
        )
    slot = DefenseSlot(rule)
    deferred_key = "damage_deferral_melee" if ctx.holder_is_melee else "damage_deferral_ranged"
    return (
        field(DEFER_FRACTION_FIELD, slot.value(deferred_key)),
        field(DEFER_DURATION_FIELD, slot.value("damage_deferral_duration")),
        field(DEFER_TICKS_FIELD, slot.value("damage_deferral_ticks")),
    )


@dataclass(frozen=True, slots=True)
class Execution:
    owner: str
    threshold: float


@dataclass(frozen=True, slots=True)
class ShieldBypass:
    owner: str
    fraction: float
    duration: float


def _field(fields: tuple[KernelField, ...], name: str) -> float:
    return compiled_value(
        fields,
        name,
        InterpretationError,
        f"no routing field named {name!r} was compiled; the engine asked " "a declaration a question it does not answer",
    )


def _sole_rule(owners: Sequence[str], payload_type: type) -> BehaviorRule | None:
    found = list(rules_of(owners, RuleFamily.DAMAGE_ROUTING, payload_type))
    if not found:
        return None
    if len(found) > 1:
        raise InterpretationError(
            f"{[rule.owner for rule in found]} all declare "
            f"{payload_type.__name__} and no rule declares how two of them "
            "compose; the slice that declares a second one owns the fold"
        )
    return found[0]


def _flat_references(rule: BehaviorRule) -> tuple[tuple[str, AnyValueRef], ...]:
    payload = rule.payload
    names = FLAT_ROUTING_REFERENCES.get(type(payload))
    if names is None:
        raise InterpretationError(f"{rule.mechanic_id} is not a damage-routing rule")
    if not names:
        raise InterpretationError(
            f"{rule.mechanic_id} carries a melee/ranged share its subject's "
            "range class picks, and this accessor has no fight to pick one "
            "from; read it through the lane accessor handed a build context"
        )
    return tuple((name, getattr(payload, attribute)) for name, attribute in names)


def _flat_fields(rule: BehaviorRule, lane: EngineLane) -> tuple[KernelField, ...]:
    return flat_fields(rule, _flat_references(rule), lane, InterpretationError, reader="declared_execution")


def declared_execution(owners: Sequence[str]) -> Execution | None:
    rule = _sole_rule(owners, ExecuteRule)
    if rule is None:
        return None
    fields = _flat_fields(rule, EngineLane.PAIR_ENGINE)
    return Execution(owner=rule.owner, threshold=_field(fields, EXECUTE_THRESHOLD_FIELD))


def resolve_shield_bypass(owners: Sequence[str], *, facts: FightFacts) -> ShieldBypass | None:
    rule = _sole_rule(owners, ShieldBypassRule)
    if rule is None:
        return None
    fields = pair_fields(rule, build_context(rule.owner, facts), EngineLane.PAIR_ENGINE)
    return ShieldBypass(
        owner=rule.owner, fraction=_field(fields, SHIELD_BYPASS_FRACTION_FIELD), duration=_field(fields, SHIELD_BYPASS_DURATION_FIELD)
    )


@dataclass(frozen=True, slots=True)
class Venom:
    owner: str
    keep: float
    duration: float


def _walk_fields(owners: Sequence[str], payload_type: type, *, facts: FightFacts) -> tuple[BehaviorRule, tuple[KernelField, ...]] | None:
    rule = _sole_rule(owners, payload_type)
    if rule is None:
        return None
    return rule, walk_fields(rule, build_context(rule.owner, facts), EngineLane.RECEIPT_WALK)


def walk_execution(owners: Sequence[str], *, facts: FightFacts) -> Execution | None:
    compiled = _walk_fields(owners, ExecuteRule, facts=facts)
    if compiled is None:
        return None
    rule, fields = compiled
    return Execution(owner=rule.owner, threshold=_field(fields, EXECUTE_THRESHOLD_FIELD))


def walk_venom(owners: Sequence[str], *, facts: FightFacts) -> Venom | None:
    compiled = _walk_fields(owners, ShieldBypassRule, facts=facts)
    if compiled is None:
        return None
    rule, fields = compiled
    keep = _field(fields, VENOM_KEEP_FIELD)
    if keep >= 1.0:
        return None
    return Venom(owner=rule.owner, keep=max(0.0, keep), duration=max(0.0, _field(fields, VENOM_DURATION_FIELD)))


def walk_deferral(owners: Sequence[str], *, facts: FightFacts) -> Deferral | None:
    compiled = _walk_fields(owners, DamageDeferralRule, facts=facts)
    if compiled is None:
        return None
    rule, fields = compiled
    return Deferral(
        owner=rule.owner,
        fraction=_field(fields, DEFER_FRACTION_FIELD),
        duration=_field(fields, DEFER_DURATION_FIELD),
        ticks=int(_field(fields, DEFER_TICKS_FIELD)),
    )


__all__ = [
    "EXECUTE_THRESHOLD_FIELD",
    "FLAT_ROUTING_REFERENCES",
    "SHIELD_BYPASS_DURATION_FIELD",
    "SHIELD_BYPASS_FRACTION_FIELD",
    "VENOM_DURATION_FIELD",
    "VENOM_KEEP_FIELD",
    "Execution",
    "ShieldBypass",
    "Venom",
    "declared_execution",
    "pair_fields",
    "resolve_shield_bypass",
    "walk_deferral",
    "walk_execution",
    "walk_fields",
    "walk_venom",
]
