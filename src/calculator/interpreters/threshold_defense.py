from __future__ import annotations

from collections.abc import Mapping

from ..data_registry import data_version, store_for_generation
from ..item_behavior import BehaviorRule, DefenseField, DefenseMechanic, DefenseOutcome, DefenseSubject, RuleFamily
from ..item_behavior_catalog import behavior_rules, declared_owners
from . import defense_state
from .defense_state import DefenseSlot
from .interpretation_error import InterpretationError

LIFELINE_NOTE = "{owner}'s Lifeline is ready and triggers before{qualifier} damage " "that would leave the target below 30% maximum health."

MAGIC_QUALIFIER = " magic"

MAW_OMNIVAMP_NOTE = (
    "{owner} grants its sourced temporary omnivamp only " "after Lifeline triggers; the ordered ledger schedules that state."
)

NOTES: Mapping[DefenseMechanic, str] = {
    DefenseMechanic.LIFELINE_PROTOPLASM: (
        "{owner}'s Lifeline is ready. Before damage would leave "
        "the target below 30% maximum health, it grants temporary bonus "
        "health and begins its five-second heal."
    ),
    DefenseMechanic.REBIRTH: (
        "{owner}'s Rebirth is ready and restores 50% base health " "after four seconds of sourced resurrection stasis."
    ),
}

REBIRTH_SOURCE = "{owner} (Rebirth)"

THRESHOLD_HEALTH_MECHANIC = DefenseMechanic.LIFELINE_PROTOPLASM

COVERAGE_SOURCE = "target_{owner}"

TICK_INTERVAL_KEY = "heal_tick_interval"

_THRESHOLD_HEALTH_OWNER_MEMO: dict[tuple[int, str], str] = {}
_THRESHOLD_HEALTH_TICK_MEMO: dict[tuple[int, str], float] = {}


def _threshold_health_rule() -> BehaviorRule:
    rules = sorted(
        (
            rule
            for owner in declared_owners()
            for rule in behavior_rules(owner)
            if rule.family is RuleFamily.THRESHOLD_DEFENSE and defense_state.payload(rule).mechanic is THRESHOLD_HEALTH_MECHANIC
        ),
        key=lambda rule: rule.owner,
    )
    if len(rules) != 1:
        raise InterpretationError(
            f"{[rule.owner for rule in rules]} declare "
            f"{THRESHOLD_HEALTH_MECHANIC.value} and the resolved pools the "
            "fight arms it from carry no owner, so nothing on that path can "
            "say which one a receipt should name"
        )
    return rules[0]


def threshold_health_owner() -> str:
    key = (data_version(), THRESHOLD_HEALTH_MECHANIC.value)
    memoized = _THRESHOLD_HEALTH_OWNER_MEMO.get(key)
    if memoized is not None:
        return memoized
    owner = _threshold_health_rule().owner
    store_for_generation(_THRESHOLD_HEALTH_OWNER_MEMO, key, owner)
    return owner


def threshold_health_tick_interval() -> float:
    key = (data_version(), THRESHOLD_HEALTH_MECHANIC.value)
    memoized = _THRESHOLD_HEALTH_TICK_MEMO.get(key)
    if memoized is not None:
        return memoized
    interval = DefenseSlot(_threshold_health_rule()).value(TICK_INTERVAL_KEY)
    store_for_generation(_THRESHOLD_HEALTH_TICK_MEMO, key, interval)
    return interval


def threshold_health_coverage_source() -> str:
    return COVERAGE_SOURCE.format(owner=threshold_health_owner())


def resolve_threshold_defense(rule: BehaviorRule, subject: DefenseSubject) -> DefenseOutcome:
    slot = DefenseSlot(rule)
    mechanic = slot.mechanic
    if mechanic is DefenseMechanic.LIFELINE_PROTOPLASM:
        return _protoplasm(slot, subject)
    if mechanic is DefenseMechanic.REBIRTH:
        return _rebirth(slot, subject)
    if mechanic in _LIFELINE_SHIELDS:
        return _lifeline_shield(slot, subject)
    raise InterpretationError(
        f"{rule.mechanic_id} declares threshold_defense and this family has "
        "no branch for it; a defence with no arithmetic is a mechanic that "
        "would silently grant nothing"
    )


_LIFELINE_SHIELDS = frozenset(
    {
        DefenseMechanic.LIFELINE_SHIELDBOW,
        DefenseMechanic.LIFELINE_HEXDRINKER,
        DefenseMechanic.LIFELINE_MAW,
        DefenseMechanic.LIFELINE_SERAPH,
        DefenseMechanic.LIFELINE_STERAK,
    }
)


def _lifeline_amount(slot: DefenseSlot, subject: DefenseSubject) -> float:
    mechanic = slot.mechanic
    prefix = "melee" if subject.is_melee else "ranged"
    if mechanic is DefenseMechanic.LIFELINE_SHIELDBOW:
        return slot.late_ramp("shield_base", subject.level)
    if mechanic is DefenseMechanic.LIFELINE_HEXDRINKER:
        return slot.ramp(f"shield_{prefix}_min", subject.level)
    if mechanic is DefenseMechanic.LIFELINE_MAW:
        return slot.value(f"shield_{prefix}_base") + slot.value(f"shield_{prefix}_bonus_ad_ratio") * subject.stat("bonus_attack_damage")
    if mechanic is DefenseMechanic.LIFELINE_SERAPH:
        return slot.value("shield_max_mana_ratio") * subject.stat("max_mana")
    return slot.value("shield_bonus_health_ratio") * subject.stat("bonus_health")


def _lifeline_shield(slot: DefenseSlot, subject: DefenseSubject) -> DefenseOutcome:
    absorbs = defense_state.payload(slot.rule).absorbs
    qualifier = MAGIC_QUALIFIER if absorbs.value == "magic" else ""
    fields = [
        slot.grant(DefenseField.THRESHOLD_SHIELD_AMOUNT, _lifeline_amount(slot, subject)),
        slot.grant(DefenseField.THRESHOLD_SHIELD_HEALTH_RATIO, slot.threshold()),
        slot.grant(DefenseField.THRESHOLD_SHIELD_DURATION, slot.duration()),
        slot.grant(DefenseField.THRESHOLD_SHIELD_DAMAGE_TYPE, absorbs.value),
    ]
    notes = [LIFELINE_NOTE.format(owner=slot.owner, qualifier=qualifier)]
    if slot.mechanic is DefenseMechanic.LIFELINE_MAW:
        fields.append(slot.grant(DefenseField.MAW_LIFELINE_OMNIVAMP_PERCENT, slot.value("lifeline_omnivamp_percent")))
        notes.append(MAW_OMNIVAMP_NOTE.format(owner=slot.owner))
    return DefenseOutcome(fields=tuple(fields), notes=tuple(notes))


def _protoplasm(slot: DefenseSlot, subject: DefenseSubject) -> DefenseOutcome:
    heal = (
        slot.ramp("heal_min", subject.level)
        + slot.value("heal_bonus_armor_ratio") * subject.stat("bonus_armor")
        + slot.value("heal_bonus_mr_ratio") * subject.stat("bonus_magic_resistance")
    )
    return DefenseOutcome(
        fields=(
            slot.grant(DefenseField.THRESHOLD_HEALTH_BONUS, slot.ramp("bonus_health_min", subject.level)),
            slot.grant(DefenseField.THRESHOLD_HEALTH_HEAL, heal),
            slot.grant(DefenseField.THRESHOLD_HEALTH_RATIO, slot.threshold()),
            slot.grant(DefenseField.THRESHOLD_HEALTH_DURATION, slot.duration()),
        ),
        notes=(NOTES[slot.mechanic].format(owner=slot.owner),),
    )


def _rebirth(slot: DefenseSlot, subject: DefenseSubject) -> DefenseOutcome:
    return DefenseOutcome(
        fields=(
            slot.grant(DefenseField.REVIVE_HEALTH_AMOUNT, subject.stat("base_health") * slot.value("revive_health_ratio")),
            slot.grant(DefenseField.REVIVE_DELAY, slot.value("revive_delay")),
            slot.grant(DefenseField.REVIVE_COOLDOWN, slot.value("revive_cooldown")),
            slot.grant(DefenseField.REVIVE_SOURCE, REBIRTH_SOURCE.format(owner=slot.owner)),
        ),
        notes=(NOTES[slot.mechanic].format(owner=slot.owner),),
    )


__all__ = [
    "COVERAGE_SOURCE",
    "LIFELINE_NOTE",
    "MAGIC_QUALIFIER",
    "MAW_OMNIVAMP_NOTE",
    "NOTES",
    "REBIRTH_SOURCE",
    "THRESHOLD_HEALTH_MECHANIC",
    "TICK_INTERVAL_KEY",
    "resolve_threshold_defense",
    "threshold_health_coverage_source",
    "threshold_health_owner",
    "threshold_health_tick_interval",
]
