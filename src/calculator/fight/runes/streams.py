from collections.abc import Mapping
from typing import TypeVar

from ... import rune_effects
from ...ability_atoms import ability_field
from ...trigger_stream import applies_control
from ..autos.swing_schedule import _auto_attack_timestamps
from ..cast_control_marker import _declared_cc_marker
from ..cast_slots import _damaging_cast_times
from ..resists import _mitigate
from ..results import RotationResult
from ..state import FightState, _damage_inputs


def _rune_instance_times(state: FightState, rotation: RotationResult) -> list[float]:
    times = _damaging_cast_times(state, rotation)
    times.extend(_auto_attack_timestamps(state))
    return sorted(times)


def _record_rune_proc_row(
    state: FightState,
    effect: (
        "rune_effects.RuneProcEffect"
        " | rune_effects.RuneProcAmpEffect"
        " | rune_effects.RuneAbilityProcEffect"
        " | rune_effects.KeystoneAeryEffect"
    ),
    proc_times: list[float],
) -> None:
    raw_per_proc = effect.raw_damage(_damage_inputs(state))
    damage_type = effect.damage_type(state.champion_stats)
    mitigated_per_proc = _mitigate(raw_per_proc, damage_type, state.resists, state.magic_amp)
    total = mitigated_per_proc * len(proc_times)
    state.breakdown[effect.breakdown_key] = {
        "name": effect.display_name,
        "total_damage": total,
        "damage_type": damage_type,
        "count": len(proc_times),
        "event_phase": "effect",
        "damage_events": [{"time": proc_time, "damage": mitigated_per_proc, "damage_type": damage_type} for proc_time in proc_times],
    }
    state.total_damage += total


def _impaired_instance_times(state: FightState, rotation: RotationResult) -> list[float]:
    impairing = {
        slot
        for slot, entry in state.ability_damages.items()
        if float(ability_field(entry, "total_raw")) > 0
        and applies_control(_declared_cc_marker(entry, roster_target_index=state.roster_target_index))
    }
    return sorted(float(event["time"]) for event in rotation.cast_events if event.get("slot") in impairing)


def _self_shield_times(state: FightState) -> list[float]:
    times: list[float] = []
    for entry in state.breakdown.values():
        shields = entry.get("self_shield_events")
        events = entry.get("damage_events")
        if not isinstance(shields, list) or not isinstance(events, list):
            continue
        for index, shield in enumerate(shields):
            if index < len(events) and isinstance(shield, Mapping):
                times.append(float(events[index]["time"]))
    return sorted(times)


def _shield_armed_attack_times(state: FightState) -> list[float]:
    swings = sorted(_auto_attack_timestamps(state))
    armed = {next((swing for swing in swings if swing >= shield_time), None) for shield_time in _self_shield_times(state)}
    return sorted(time for time in armed if time is not None)


def _rune_trigger_times(state: FightState, rotation: RotationResult, trigger: "rune_effects.RuneTrigger") -> list[float]:
    if trigger is rune_effects.RuneTrigger.BASIC_ATTACKS:
        return sorted(_auto_attack_timestamps(state))
    if trigger is rune_effects.RuneTrigger.DAMAGING_CASTS:
        return _damaging_cast_times(state, rotation)
    if trigger is rune_effects.RuneTrigger.IMPAIRED_INSTANCES:
        return _impaired_instance_times(state, rotation)
    if trigger is rune_effects.RuneTrigger.SELF_SHIELD_EVENTS:
        return _shield_armed_attack_times(state)
    return _rune_instance_times(state, rotation)


_RuneEffectT = TypeVar("_RuneEffectT")


def _page_effects(state: FightState, kind: "type[_RuneEffectT] | tuple[type[_RuneEffectT], ...]") -> "list[_RuneEffectT]":
    return [effect for effect in state.runes if isinstance(effect, kind)]
