from collections.abc import Mapping
from types import MappingProxyType

from ... import rune_effects
from ...state_lifecycle import TriggerGate
from ..cast_slots import _damaging_cast_times
from ..results import RotationResult
from ..state import FightState
from .streams import _page_effects, _record_rune_proc_row, _rune_trigger_times

def _add_rune_proc_damage(state: FightState, rotation: RotationResult) -> None:
    for effect in _page_effects(state, rune_effects.RuneProcEffect):
        armed = effect.armed(state.rune_options)
        proc_times: list[float] = []
        live_stacks: list[float] = []
        gate = TriggerGate(effect.cooldown_seconds, inclusive=False)
        for instance_time in (_rune_trigger_times(state, rotation, effect.trigger) if armed else ()):
            if not gate.accepts(instance_time):
                continue
            if effect.stack_window_seconds is not None:
                live_stacks = [applied for applied in live_stacks if instance_time - applied < effect.stack_window_seconds]
            live_stacks.append(instance_time)
            if len(live_stacks) >= effect.stacks_required:
                proc_times.append(instance_time + effect.proc_delay_seconds)
                gate.arm(instance_time)
                if effect.consumes_stacks:
                    live_stacks = []
        state.notes.extend(effect.disclosures)
        if not proc_times:
            _note_rune_never_procced(state, effect, armed=armed)
            continue
        _record_rune_proc_row(state, effect, proc_times)

_RUNE_TRIGGER_SHORTFALLS: Mapping["rune_effects.RuneTrigger", str] = MappingProxyType(
    {
        rune_effects.RuneTrigger.BASIC_ATTACKS: "basic attacks",
        rune_effects.RuneTrigger.DAMAGING_CASTS: "damaging ability casts",
        rune_effects.RuneTrigger.DAMAGE_INSTANCES: ("damage instances (damaging ability casts and basic attacks)"),
        rune_effects.RuneTrigger.IMPAIRED_INSTANCES: ("damaging ability casts whose own parts apply crowd control"),
        rune_effects.RuneTrigger.SELF_SHIELD_EVENTS: ("basic attacks following a self-shield"),
    }
)

def _note_rune_never_procced(state: FightState, effect: "rune_effects.RuneProcEffect", *, armed: bool = True) -> None:
    if not armed:
        state.notes.append(
            f"{effect.rune_name} never procced: the rune page's options do "
            "not arm it, and their defaults are the un-triggered state."
        )
        return
    stream = _RUNE_TRIGGER_SHORTFALLS[effect.trigger]
    shortfall = (
        f"produced no {stream}"
        if effect.stacks_required <= 1
        else f"never landed {effect.stacks_required} {stream} inside its stack rule"
    )
    state.notes.append(f"{effect.rune_name} never procced: the simulated fight {shortfall}.")

def _add_rune_no_damage_receipts(state: FightState) -> None:
    for effect in _page_effects(state, rune_effects.RuneNoDamageEffect):
        state.notes.extend(effect.receipts)

def _add_rune_receipts_applied_elsewhere(state: FightState) -> None:
    for effect in _page_effects(state, rune_effects.RUNE_RECEIPT_ONLY_KINDS):
        state.notes.extend(effect.disclosures)

def _add_dedicated_keystone_receipts(state: FightState) -> None:
    effect = state.keystone_effect
    if effect is None:
        return
    receipts = effect.unpriced_receipts
    if not receipts:
        return
    if effect.breakdown_key in state.breakdown:
        return
    state.notes.extend(receipts)

def _add_rune_ability_proc_damage(state: FightState, rotation: RotationResult) -> None:
    for effect in _page_effects(state, rune_effects.RuneAbilityProcEffect):
        proc_times: list[float] = []
        gate = TriggerGate(effect.cooldown_at(state.level), inclusive=False)
        for cast_time in _damaging_cast_times(state, rotation):
            if not gate.accepts(cast_time):
                continue
            proc_times.append(cast_time + effect.proc_delay_seconds)
            gate.arm(cast_time)
        if not proc_times:
            state.notes.append(f"{effect.rune_name} never procced: the simulated fight " "cast no damaging abilities.")
            continue
        _record_rune_proc_row(state, effect, proc_times)
        state.notes.append(
            f"{effect.rune_name} assumes every comet lands after a "
            f"{effect.assumed_travel_distance:g}-unit flight "
            f"(+{effect.distance_amp_ratio * 100:.0f}% distance damage), never dodged."
        )
