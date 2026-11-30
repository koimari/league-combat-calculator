from __future__ import annotations

from collections.abc import Mapping

from ..item_behavior import (BehaviorRule, DefenseField, DefenseMechanic, DefenseOption, DefenseOutcome, DefenseSubject,)
from .defense_state import DefenseSlot
from .interpretation_error import InterpretationError

NOTES: Mapping[DefenseMechanic, str] = {
    DefenseMechanic.ANNUL: (
        "{owner}'s Annul spell shield is ready at the opening and "
        "consumes the first authored hostile ability; its sourced cooldown "
        "rearms the shield only once fully elapsed, and the timer restarts "
        "on champion damage."
    ),
    DefenseMechanic.STEADFAST: (
        "{owner} Steadfast starts at zero stacks; the ordered ledger "
        "arms one stack per eligible magic-damage cast instance per second "
        "and grants the sourced maximum-stack resistance bonus."
    ),
    DefenseMechanic.TIME_STOP: (
        "{owner} Time Stop is explicitly active for "
        "{seconds:g} seconds from the scenario input; "
        "it is never assumed active by item presence alone."
    ),
}

VOIDBORN_NOTE = (
    "Jak'Sho Voidborn Resilience starts at zero combat seconds and "
    "multiplies bonus armor and magic resistance by 30% after five "
    "seconds in champion combat."
)

ANNUL_SOURCE = "{owner} — Annul"
TIME_STOP_SOURCE = "{owner} — Time Stop"

_STACK_SCHEDULE: Mapping[DefenseMechanic, tuple[tuple[str, DefenseField], ...]] = {
    DefenseMechanic.STEADFAST: (
        ("steadfast_stack_duration", DefenseField.FORCE_STACK_DURATION),
        ("steadfast_max_stacks", DefenseField.FORCE_MAX_STACKS),
        ("steadfast_stack_interval", DefenseField.FORCE_STACK_INTERVAL),
        ("steadfast_immobilize_stacks", DefenseField.FORCE_IMMOBILIZE_STACKS),
        ("steadfast_bonus_magic_resistance", DefenseField.FORCE_BONUS_MAGIC_RESISTANCE,),
        ("steadfast_bonus_move_speed_percent", DefenseField.FORCE_BONUS_MOVE_SPEED_PERCENT,),
    ),
    DefenseMechanic.VOIDBORN_RESILIENCE: (
        ("voidborn_stack_interval", DefenseField.JAKSHO_STACK_INTERVAL),
        ("voidborn_max_stacks", DefenseField.JAKSHO_MAX_STACKS),
        ("voidborn_bonus_resistance_multiplier", DefenseField.JAKSHO_BONUS_RESISTANCE_MULTIPLIER,),
    ),
}

_INTEGER_FIELDS = frozenset({DefenseField.FORCE_MAX_STACKS, DefenseField.FORCE_IMMOBILIZE_STACKS, DefenseField.JAKSHO_MAX_STACKS})

def resolve_combat_state(rule: BehaviorRule, subject: DefenseSubject) -> DefenseOutcome:
    slot = DefenseSlot(rule)
    mechanic = slot.mechanic
    if mechanic is DefenseMechanic.ANNUL:
        return _annul(slot)
    if mechanic is DefenseMechanic.TIME_STOP:
        return _time_stop(slot, subject)
    if mechanic in _STACK_SCHEDULE:
        return _stack_schedule(slot)
    raise InterpretationError(
        f"{rule.mechanic_id} declares combat_state and this family has no "
        "branch for it; a state with no arithmetic is a mechanic that would "
        "silently do nothing"
    )

def _annul(slot: DefenseSlot) -> DefenseOutcome:
    return DefenseOutcome(
        fields=(
            slot.grant(DefenseField.SPELL_SHIELD_READY, True),
            slot.grant(DefenseField.SPELL_SHIELD_SOURCE, ANNUL_SOURCE.format(owner=slot.owner)),
        ),
        notes=(NOTES[slot.mechanic].format(owner=slot.owner),),
    )

def _time_stop(slot: DefenseSlot, subject: DefenseSubject) -> DefenseOutcome:
    supplied = subject.option(slot.owner, DefenseOption.STASIS_ACTIVE_SECONDS)
    if supplied <= 0.0:
        return DefenseOutcome(fields=(), notes=())
    seconds = min(slot.value("stasis_duration"), supplied)
    return DefenseOutcome(
        fields=(
            slot.grant(DefenseField.STARTING_STASIS_DURATION, seconds),
            slot.grant(DefenseField.STARTING_STASIS_SOURCE, TIME_STOP_SOURCE.format(owner=slot.owner),),
        ),
        notes=(NOTES[slot.mechanic].format(owner=slot.owner, seconds=seconds),),
    )

def _stack_schedule(slot: DefenseSlot) -> DefenseOutcome:
    fields = tuple(
        slot.grant(field, int(slot.value(key)) if field in _INTEGER_FIELDS else slot.value(key),)
        for key, field in _STACK_SCHEDULE[slot.mechanic]
    )
    note = NOTES.get(slot.mechanic)
    return DefenseOutcome(fields=fields, notes=(note.format(owner=slot.owner) if note else VOIDBORN_NOTE,),)

__all__ = ["ANNUL_SOURCE", "NOTES", "TIME_STOP_SOURCE", "VOIDBORN_NOTE", "resolve_combat_state"]
