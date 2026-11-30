import math
from collections.abc import Mapping
from typing import Any

from ...interpreters.interpretation_error import InterpretationError
from ...item_behavior import AmpChainSlot, Isolation
from ...trigger_stream import is_immobilizing_event
from ..cast_slots import _damaging_cast_times
from ..ledger.breakdown import (source_damage_events, source_damage_type, source_total_damage,)
from ..ledger.event_ledger import _ordered_damage_events
from ..ledger.event_rows import _CAST_TIME_RESOLUTION
from ..results import RotationResult, SpellbladeResult
from ..runes.amplifiers import (_add_rune_conditional_amp_damage, _add_rune_flat_amp_damage,)
from ..state import FightState
from .amp_chain import (_amp_slot, _amp_slot_for, _amplifier_delta_events, _record_amp_row,)

def _expose_weakness_pool(state: FightState, rotation: RotationResult) -> list[Any]:
    assert state.item_spellblade is not None
    proc_key = state.item_spellblade.source.breakdown_key
    proc_keys = {proc_key, f"{proc_key}_true"}
    ledger = _ordered_damage_events(
        state.breakdown,
        state.ability_damages,
        state.cast_order,
        cast_events=rotation.cast_events,
        roster_target_index=state.ledger_target_index,
        light=True,
    )
    boundary = min((row[0] for row in ledger if row[3] in proc_keys), default=None)
    if boundary is None:
        return []
    return [row for row in ledger if row[0] > boundary]

def _add_expose_weakness(state: FightState, rotation: RotationResult, spellblade: SpellbladeResult,) -> None:
    if not (spellblade.item and spellblade.procs > 0):
        return
    slot = _amp_slot_for(state, AmpChainSlot.EXPOSE_WEAKNESS, [spellblade.item])
    if slot is None:
        return
    if slot.exclusion() is not Isolation.TRIGGER_SEQUENCE:
        raise InterpretationError(
            f"{slot.owner} declares the {slot.exclusion().value} exclusion and "
            "this engine only knows how to subtract a whole arming sequence"
        )
    expose_rate = slot.bonus_fraction
    if expose_rate <= 0:
        return

    amped = _expose_weakness_pool(state, rotation)
    expose_bonus = sum(row[1] for row in amped) * expose_rate
    if expose_bonus <= 0:
        return

    state.breakdown[f"expose_weakness_{slot.owner}"] = {
        "name": f"{slot.owner} (Expose Weakness)",
        "amplifier": slot.multiplier,
        "total_damage": expose_bonus,
        "damage_type": "mixed",
        "pair_preview_of": slot.rules[0].mechanic_id,
        "damage_events": _amplifier_delta_events(amped, expose_bonus),
        "event_phase": "amplifier",
    }
    state.total_damage += expose_bonus

def _hypershot_delta_events(state: FightState, rotation: RotationResult, bonus: float,) -> list[dict[str, Any]]:
    events = _ordered_damage_events(
        state.breakdown,
        state.ability_damages,
        state.cast_order,
        cast_events=rotation.cast_events,
        roster_target_index=state.ledger_target_index,
        light=True,
    )
    trigger_key = next(
        (
            k
            for k in state.cast_order
            if k in state.breakdown
            and (priced := source_total_damage(state.breakdown[k])) is not None
            and priced > 0.0
        ),
        None,
    )
    trigger_times = [row[0][0] for row in events if row[3] == trigger_key]
    if trigger_key is None or not trigger_times:
        return []
    trigger_time = min(trigger_times)

    trigger_rows = [(index, row) for index, row in enumerate(events) if row[3] == trigger_key and row[0][0] == trigger_time]
    trigger_event_index = next(
        (index for index, row in trigger_rows if math.isclose(row[1], rotation.first_ability_damage, rel_tol=1e-6, abs_tol=1e-3)),
        None,
    )
    if trigger_event_index is not None:
        excluded = {trigger_event_index}
    elif source_damage_type(state.breakdown[trigger_key]) != "mixed":
        slot_cast_times = sorted(
            float(event["time"])
            for event in rotation.cast_events
            if isinstance(event, Mapping) and event.get("slot") == trigger_key
        )
        next_cast_boundary = (slot_cast_times[1] - _CAST_TIME_RESOLUTION - 1e-9 if len(slot_cast_times) > 1 else float("inf"))
        excluded = {index for index, row in enumerate(events) if row[3] == trigger_key and row[0][0] < next_cast_boundary}
    else:
        return []
    return _amplifier_delta_events([row for index, row in enumerate(events) if index not in excluded], bonus,)

def _apply_general_amplifiers(state: FightState, rotation: RotationResult) -> None:
    slot = _amp_slot(state, AmpChainSlot.WHOLE_TOTAL)
    if slot is None:
        return
    amp_sources = slot.sources()
    amp = slot.multiplier
    if amp <= 1.0:
        return
    amp_bonus = state.total_damage * (amp - 1.0)
    amped_events = _ordered_damage_events(
        state.breakdown,
        state.ability_damages,
        state.cast_order,
        cast_events=rotation.cast_events,
        roster_target_index=state.ledger_target_index,
        light=True,
    )
    for source_name, source_amp in amp_sources:
        if source_amp > 0:
            source_bonus = state.total_damage * source_amp
            row = {"name": f"Damage Amplification ({source_name})", "multiplier": 1.0 + source_amp, "total_damage": source_bonus}
            delta_events = _amplifier_delta_events(amped_events, source_bonus)
            if delta_events:
                row["damage_events"] = delta_events
                row["event_phase"] = "amplifier"
            state.breakdown[f"damage_amp_{source_name}"] = row
    state.total_damage += amp_bonus

def _apply_damage_amplifiers(state: FightState, rotation: RotationResult) -> None:
    breakdown = state.breakdown
    _add_rune_flat_amp_damage(state, rotation)
    _apply_general_amplifiers(state, rotation)

    if state.ability_amp > 1.0:
        amped_keys = set(state.cast_order)
        amped_keys.update(
            effect.source.breakdown_key
            for effect in state.declared.cast_procs.cooldown_procs
            if effect.source.is_ability_damage
        )
        amped_base = sum(
            priced
            for k, v in breakdown.items()
            if isinstance(v, dict)
            and k in amped_keys
            and (priced := source_total_damage(v)) is not None
        )
        actualizer_bonus = amped_base * (state.ability_amp - 1.0) / state.ability_amp
        amp_name = state.ability_amp_owner
        breakdown[f"ability_amp_{amp_name}"] = {
            "name": f"Damage Amplification ({amp_name})",
            "multiplier": state.ability_amp,
            "total_damage": actualizer_bonus,
            "detail": "included in ability/proc totals above",
            "informational": True,
        }

    _apply_command_amp(state, rotation)

    hypershot = _amp_slot(state, AmpChainSlot.HYPERSHOT)
    if (hypershot is not None and hypershot.multiplier > 1.0 and _damaging_cast_times(state, rotation)):
        amped_damage = state.total_damage - rotation.first_ability_damage
        hypershot_bonus = amped_damage * (hypershot.multiplier - 1.0)
        row: dict[str, Any] = {
            "name": f"Damage Amplification ({hypershot.owner})",
            "multiplier": hypershot.multiplier,
            "total_damage": hypershot_bonus,
        }
        delta_events = _hypershot_delta_events(state, rotation, hypershot_bonus)
        if delta_events:
            row["damage_events"] = delta_events
            row["event_phase"] = "amplifier"
        breakdown[f"damage_amp_{hypershot.owner}"] = row
        state.total_damage += hypershot_bonus

    _add_rune_conditional_amp_damage(state, rotation)

def _apply_command_amp(state: FightState, rotation: RotationResult) -> None:
    slot = _amp_slot(state, AmpChainSlot.POST_IMMOBILIZE)
    if slot is None:
        return
    cc_times = sorted(
        float(event["time"])
        for entry in state.breakdown.values()
        if isinstance(entry, dict)
        for event in source_damage_events(entry) or ()
        if isinstance(event, dict) and is_immobilizing_event(event)
    )
    if not cc_times:
        return
    windows = slot.trigger_windows(cc_times)
    events = _ordered_damage_events(
        state.breakdown,
        state.ability_damages,
        state.cast_order,
        cast_events=rotation.cast_events,
        roster_target_index=state.ledger_target_index,
        light=True,
    )
    amped = [row for row in events if slot.window_holds(windows, row[0][0])]
    bonus = sum(row[1] for row in amped) * slot.bonus_fraction
    if bonus <= 0.0:
        return
    _record_amp_row(state, f"damage_amp_{slot.owner}", f"{slot.owner} — Command", slot.multiplier, amped=amped, bonus=bonus,)
