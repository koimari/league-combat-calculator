from __future__ import annotations

from collections.abc import Mapping, Sequence

from ..item_behavior import (
    BehaviorRule,
    BuildContext,
    DefenseField,
    DefenseMechanic,
    DefenseOutcome,
    DefenseSubject,
    EngineLane,
    KernelField,
    RuleFamily,
)
from ..item_behavior_catalog import behavior_rules
from ..item_effects import ThornsEffect
from . import defense_state
from .defense_state import DefenseSlot
from .interpretation_error import InterpretationError

REACTIVE_SHIELD_NOTE = "{owner}'s typed reactive shield is ready and is granted " "after champion {damage_type} damage."

REACTIVE_SHIELD_SOURCE = "{owner} — Noxian"

_REACTIVE_SHIELDS = frozenset({DefenseMechanic.NOXIAN_ENDURANCE, DefenseMechanic.NOXIAN_PERSISTENCE})

THORNS_FIELDS: tuple[str, ...] = ("base", "bonus_armor_ratio", "grievous_duration")


def resolve_reactive(rule: BehaviorRule, subject: DefenseSubject) -> DefenseOutcome:
    slot = DefenseSlot(rule)
    if slot.mechanic in _REACTIVE_SHIELDS:
        return _reactive_shield(slot, subject)
    if slot.mechanic is DefenseMechanic.THORNS:
        return DefenseOutcome(fields=(), notes=())
    raise InterpretationError(
        f"{rule.mechanic_id} declares reactive and this family has no branch "
        "for it; a defence with no arithmetic is a mechanic that would "
        "silently do nothing"
    )


def thorns_fields(rule: BehaviorRule, ctx: BuildContext, lane: EngineLane) -> tuple[KernelField, ...]:
    del ctx
    return _thorns_fields(rule, lane)


def _thorns_fields(rule: BehaviorRule, lane: EngineLane) -> tuple[KernelField, ...]:
    slot = DefenseSlot(rule)
    if slot.mechanic is not DefenseMechanic.THORNS:
        raise InterpretationError(
            f"{rule.mechanic_id} declares reactive and is not a strike-back; "
            "the walk stages a reactive shield as the resolved state the "
            "defensive resolver granted, and compiling one here would price it "
            "twice"
        )
    return tuple(KernelField(name=name, value=slot.value(name), lane=lane, rule_id=rule.mechanic_id) for name in THORNS_FIELDS)


def _reactive_shield(slot: DefenseSlot, subject: DefenseSubject) -> DefenseOutcome:
    absorbs = defense_state.payload(slot.rule).absorbs
    amount = slot.late_ramp("reactive_shield_base", subject.level) + slot.value("reactive_shield_bonus_health_ratio") * subject.stat(
        "bonus_health"
    )
    fields = [
        slot.grant(DefenseField.REACTIVE_SHIELD_AMOUNT, amount),
        slot.grant(DefenseField.REACTIVE_SHIELD_DAMAGE_TYPE, absorbs.value),
        slot.grant(DefenseField.REACTIVE_SHIELD_DURATION, slot.value("reactive_shield_duration")),
        slot.grant(DefenseField.REACTIVE_SHIELD_COOLDOWN, slot.value("reactive_shield_cooldown")),
        slot.grant(DefenseField.REACTIVE_SHIELD_SOURCE, REACTIVE_SHIELD_SOURCE.format(owner=slot.owner)),
    ]
    if slot.mechanic is DefenseMechanic.NOXIAN_ENDURANCE:
        fields.insert(0, slot.grant(DefenseField.BASIC_DAMAGE_MULTIPLIER, slot.value("basic_damage_multiplier")))
    return DefenseOutcome(fields=tuple(fields), notes=(REACTIVE_SHIELD_NOTE.format(owner=slot.owner, damage_type=absorbs.value),))


def thorns_effects(items: Sequence[Mapping[str, object]]) -> tuple[ThornsEffect, ...]:
    compiled: list[ThornsEffect] = []
    for item in items:
        owner = str(item.get("name", ""))
        for rule in behavior_rules(owner):
            if rule.family is not RuleFamily.REACTIVE:
                continue
            if DefenseSlot(rule).mechanic is not DefenseMechanic.THORNS:
                continue
            values = {field.name: field.value for field in _thorns_fields(rule, EngineLane.RECEIPT_WALK)}
            compiled.append(
                ThornsEffect(
                    item_name=owner,
                    damage_type=defense_state.payload(rule).damage_class.value,
                    damage=float(values["base"]),
                    bonus_armor_ratio=float(values["bonus_armor_ratio"]),
                    grievous_duration=float(values["grievous_duration"]),
                )
            )
    return tuple(compiled)


__all__ = ["REACTIVE_SHIELD_NOTE", "REACTIVE_SHIELD_SOURCE", "THORNS_FIELDS", "resolve_reactive", "thorns_effects", "thorns_fields"]
