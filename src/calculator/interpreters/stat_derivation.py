from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from ..item_behavior import (
    STAT_DERIVATION_OPTIONAL_REFERENCES,
    STAT_DERIVATION_PAYLOADS,
    STAT_DERIVATION_REQUIRED_REFERENCES,
    STAT_DERIVATION_UNGRANTED_PAYLOADS,
    BehaviorRule,
    BuildContext,
    CompiledSlot,
    DerivedStat,
    EngineLane,
    KernelField,
    MeleeRangedSplit,
    PenetrationChannelRule,
    RuleFamily,
    StatAvailability,
    sole_declared,
)
from ..reference_vocabulary import ValueRefError
from ..value_ref import resolve, resolve_flat
from .interpretation_error import InterpretationError
from .rule_selection import rules_of


def reference_fields(rule: BehaviorRule, ctx: BuildContext, lane: EngineLane) -> tuple[KernelField, ...]:
    payload = rule.payload
    if not isinstance(payload, STAT_DERIVATION_PAYLOADS):
        raise InterpretationError(f"{rule.mechanic_id} is not a stat-derivation rule")
    names = STAT_DERIVATION_REQUIRED_REFERENCES[type(payload)] + STAT_DERIVATION_OPTIONAL_REFERENCES[type(payload)]
    fields: list[KernelField] = []
    for name in names:
        reference = getattr(payload, name)
        if reference is None:
            continue
        if isinstance(reference, MeleeRangedSplit):
            reference = reference.melee if ctx.holder_is_melee else reference.ranged
        fields.append(KernelField(name=name, value=resolve(reference, ctx.level), lane=lane, rule_id=rule.mechanic_id))
    return tuple(fields)


def granted_stat(payload: object) -> DerivedStat | None:
    if isinstance(payload, STAT_DERIVATION_UNGRANTED_PAYLOADS):
        return None
    if not isinstance(payload, STAT_DERIVATION_PAYLOADS):
        raise InterpretationError(f"{type(payload).__name__} is not a stat-derivation payload")
    return payload.granted


@dataclass(frozen=True, slots=True)
class StatSlot(CompiledSlot):
    rule: BehaviorRule
    fields: tuple[KernelField, ...]
    stop = InterpretationError
    missing = "{mechanic_id} declares no {name!r} value; a stat derivation reads " "the numbers its declaration names and no others"

    @property
    def owner(self) -> str:
        return self.rule.owner

    @property
    def granted(self) -> DerivedStat | None:
        return granted_stat(self.rule.payload)

    @property
    def availability(self) -> StatAvailability:
        return self.rule.payload.availability


def sole_declared_derivation(owners: Sequence[str], payload_type: type) -> StatSlot | None:
    return sole_declared(declared_stat_derivations, owners, payload_type, InterpretationError)


def declared_stat_derivations(owners: Sequence[str], payload_type: type) -> tuple[StatSlot, ...]:
    slots: list[StatSlot] = []
    for rule in rules_of(owners, RuleFamily.STAT_DERIVATION, payload_type):
        payload = rule.payload
        names = tuple(
            name
            for name in (STAT_DERIVATION_REQUIRED_REFERENCES[type(payload)] + STAT_DERIVATION_OPTIONAL_REFERENCES[type(payload)])
            if getattr(payload, name) is not None
        )
        try:
            values = resolve_flat([getattr(payload, name) for name in names])
        except ValueRefError as exc:
            raise InterpretationError(
                f"{rule.mechanic_id} declares a reference that needs a level "
                "or a fight fact, and this accessor has neither; resolve it "
                "through the family's interpreter with a build context"
            ) from exc
        slots.append(
            StatSlot(
                rule=rule,
                fields=tuple(
                    KernelField(name=name, value=value, lane=EngineLane.STAT_RESOLVER, rule_id=rule.mechanic_id)
                    for name, value in zip(names, values, strict=False)
                ),
            )
        )
    return tuple(slots)


def armor_penetration_split(owner: str, percent: float) -> tuple[float, float]:
    if not percent:
        return 0.0, 0.0
    slots = declared_stat_derivations([owner], PenetrationChannelRule)
    if not slots:
        raise InterpretationError(
            f"{owner} carries {percent}% armour penetration and declares no "
            "channel for it; which armour a percentage penetration reaches is "
            "a sourced property of the item, so an undeclared one is withheld "
            "rather than routed to the ordinary channel by default"
        )
    if len(slots) > 1:
        raise InterpretationError(
            f"{owner} declares {len(slots)} armour-penetration channels and " "nothing declares which of them one percentage lands in"
        )
    granted = slots[0].granted
    if granted is DerivedStat.ARMOR_PENETRATION_BONUS_PERCENT:
        return 0.0, percent
    return percent, 0.0


__all__ = ["StatSlot", "armor_penetration_split", "declared_stat_derivations", "reference_fields", "sole_declared_derivation"]
