import math
from collections.abc import Mapping
from typing import Any, NamedTuple

from ... import rune_effects
from ...cast_event_row import cast_slot
from ...cast_event_row import cast_time as cast_event_time
from ...damage_event_row import event_phase
from ...item_behavior import AmpChainSlot
from ...state_lifecycle import TriggerGate
from ...state_timeline import EventStamp
from ..after.amp_chain import _required_amp_slot
from ..autos.swing_schedule import _auto_attack_timestamps
from ..config import declared_option_default
from ..ledger.breakdown import _is_auto_stream_key
from ..ledger.coverage import _event_timeline_coverage
from ..ledger.event_ledger import _ordered_damage_events
from ..results import RotationResult
from ..state import FightState
from .streams import _page_effects, _record_rune_proc_row

class CertifiedPool(NamedTuple):
    events: list[dict[str, Any]]
    certified: set[str]
    coarse_sources: list[str]

def _certified_only_pool(state: FightState, rotation: RotationResult) -> CertifiedPool:
    events = _ordered_damage_events(
        state.breakdown,
        state.ability_damages,
        state.cast_order,
        cast_events=rotation.cast_events,
        roster_target_index=state.ledger_target_index,
    )
    coverage = _event_timeline_coverage(state.breakdown, state.ability_damages, state.cast_order, num_auto_attacks=state.num_auto_attacks,)
    return CertifiedPool(events, set(coverage["exact_sources"]), coverage["coarse_sources"])

def _add_rune_window_amp_damage(state: FightState, rotation: RotationResult) -> None:
    for effect in _page_effects(state, rune_effects.RuneWindowAmpEffect):
        _price_rune_window_amp(state, rotation, effect)

def _price_rune_window_amp(state: FightState, rotation: RotationResult, effect: "rune_effects.RuneWindowAmpEffect",) -> None:
    window = _required_amp_slot(state, AmpChainSlot.OPENING_WINDOW, effect)
    pool = _certified_only_pool(state, rotation)
    _, window_end = window.window()
    contributing = [event for event in pool.events if event["source_key"] in pool.certified and event["time"] < window_end]
    window_damage = sum(event["damage"] for event in contributing)

    bonus_ratio = window.fractions[0]
    bonus = bonus_ratio * window_damage
    gold = effect.activation_gold + effect.gold_conversion(state.is_melee) * bonus
    if window_damage > 0:
        auto_stream_damage = sum(event["damage"] for event in contributing if _is_auto_stream_key(event["source_key"]))
        state.breakdown[effect.breakdown_key] = {
            "name": effect.display_name,
            "total_damage": bonus,
            "damage_type": window.uniform_bonus_damage_type(),
            "count": 1,
            "event_phase": "effect",
            "gold_generated": gold,
            "auto_attack_fraction": auto_stream_damage / window_damage,
            "damage_events": [
                {
                    "time": event["time"],
                    "damage": bonus_ratio * event["damage"],
                    "damage_type": window.bonus_damage_type(event["damage_type"]),
                }
                for event in contributing
            ],
        }
        state.total_damage += bonus
    state.notes.append(
        f"{effect.rune_name} assumes you initiate combat; it generated "
        f"{gold:.0f} gold ({effect.activation_gold:.0f} on activation plus "
        f"{effect.gold_conversion(state.is_melee) * 100:.0f}% of "
        f"{bonus:.0f} bonus true damage)."
    )
    if pool.coarse_sources:
        state.notes.append(
            f"{effect.rune_name} window excludes sources without "
            f"certified event times ({', '.join(sorted(pool.coarse_sources))}); "
            "its bonus is a floor, not an estimate."
        )

def _refreshing_stack_proc_times(state: FightState, effect: "rune_effects.RuneProcAmpEffect") -> tuple[list[float], bool]:
    proc_times: list[float] = []
    stacks = 0
    last_stack_time = float("-inf")
    gate = TriggerGate(effect.cooldown_seconds, inclusive=False)
    cooldown_gated = False
    for swing_time in _auto_attack_timestamps(state):
        if not gate.accepts(swing_time):
            cooldown_gated = True
            continue
        if swing_time - last_stack_time >= effect.stack_duration_seconds:
            stacks = 0
        stacks += 1
        last_stack_time = swing_time
        if stacks >= effect.stacks_required:
            proc_times.append(swing_time)
            gate.arm(swing_time)
            stacks = 0
    return proc_times, cooldown_gated

def _conqueror_trigger_events(state: FightState, rotation: RotationResult) -> list[dict[str, Any]]:
    ordered = _ordered_damage_events(
        state.breakdown,
        state.ability_damages,
        state.cast_order,
        cast_events=rotation.cast_events,
        roster_target_index=state.ledger_target_index,
    )
    detailed = [event for event in ordered if isinstance(event, Mapping)]
    ability_events = [event for event in detailed if event.get("is_ability") and float(event["damage"]) > 0.0]
    cast_times: dict[str, list[float]] = {}
    for cast in rotation.cast_events:
        slot = cast_slot(cast)
        if slot in state.cast_order:
            cast_times.setdefault(slot, []).append(cast_event_time(cast))

    triggers: list[dict[str, Any]] = []
    for slot, times in cast_times.items():
        slot_events = [event for event in ability_events if event.get("source_key") == slot]
        for index, cast_time in enumerate(times):
            next_cast = times[index + 1] if index + 1 < len(times) else math.inf
            cast_events = [event for event in slot_events if cast_time - 1e-9 <= float(event["time"]) < next_cast - 1e-9]
            if not cast_events:
                continue
            trigger_time = min(float(event["time"]) for event in cast_events)
            triggers.append(
                {
                    "time": trigger_time,
                    "sequence": min(int(event["sequence"]) for event in cast_events),
                    "source_key": slot,
                    "source": slot,
                    "damage": sum(float(event["damage"]) for event in cast_events),
                    "packet": "ability_cast",
                }
            )

    auto_events = [event for event in detailed if event_phase(event) == "auto" and float(event["damage"]) > 0.0]
    auto_groups: dict[float, list[Mapping[str, Any]]] = {}
    for event in auto_events:
        time = round(float(event["time"]), 9)
        auto_groups.setdefault(time, []).append(event)
    for time, events in auto_groups.items():
        triggers.append(
            {
                "time": time,
                "sequence": min(int(event["sequence"]) for event in events),
                "source_key": "auto_attacks",
                "source": "auto_attacks",
                "damage": sum(float(event["damage"]) for event in events),
                "packet": "basic_attack",
            }
        )
    return sorted(triggers, key=lambda event: (float(event["time"]), int(event["sequence"])),)

def _add_keystone_conqueror(state: FightState, rotation: RotationResult) -> None:
    effect = state.keystone_effect
    if not isinstance(effect, rune_effects.KeystoneConquerorEffect):
        return

    options = state.keystone_options
    unset = declared_option_default("keystone", "Conqueror", "starting_stacks")
    starting_stacks = int(options.get("starting_stacks", unset) or unset)
    triggers = _conqueror_trigger_events(state, rotation)
    stack_state = rune_effects.conqueror_stack_state(effect, starting_stacks=starting_stacks)
    stack_events: list[dict[str, Any]] = []
    heal_events: list[dict[str, Any]] = []
    for trigger in triggers:
        trigger_time = float(trigger["time"])
        transitions = stack_state.apply_gain(
            EventStamp(trigger_time, int(trigger["sequence"])),
            kind=trigger["packet"],
            packet=trigger["packet"],
            meta=trigger,
        )
        gain_transition = None
        for transition in reversed(transitions):
            if transition.kind in ("gain", "refresh", "extend", "replace", "gain_denied",):
                gain_transition = transition
                break
        detail = gain_transition.detail if gain_transition is not None else {}
        stacks_before = int(detail.get("stacks_before", stack_state.stacks))
        stacks = stack_state.stacks
        stacks_gained = max(0, stacks - stacks_before)
        damage = float(trigger["damage"])
        stack_event = {
            "time": trigger_time,
            "kind": "status",
            "source": "Conqueror · stack",
            "source_key": effect.breakdown_key,
            "target_scope": "self",
            "target_policy": "self",
            "stacks_before": stacks_before,
            "stacks_after": stacks,
            "stacks_gained": stacks_gained,
            "max_stacks": effect.max_stacks,
            "adaptive_force": effect.adaptive_force_at(state.level, stacks),
            "packet": trigger["packet"],
            "trigger_source": trigger["source"],
            "event_precision": "exact",
            "_event_id": f"main:conqueror:stack:{len(stack_events)}",
        }
        if gain_transition is not None and gain_transition.kind == "gain_denied":
            stack_event["denied"] = str(detail["reason"])
        stack_events.append(stack_event)
        if stacks >= effect.max_stacks and damage > 0.0:
            heal_events.append(
                {
                    "time": trigger_time,
                    "amount": effect.heal_amount(damage, state.is_melee),
                    "trigger_source": trigger["source"],
                    "actor_wide": True,
                    "kind": "keystone",
                    "healing_category": "direct",
                    "stacks": stacks,
                    "_event_id": f"main:conqueror:heal:{len(heal_events)}",
                }
            )

    state.breakdown[effect.breakdown_key] = {
        "name": effect.display_name,
        "informational": True,
        "event_phase": "effect",
        "count": len(stack_events),
        "starting_stacks": starting_stacks,
        "max_stacks": effect.max_stacks,
        "stack_duration_seconds": effect.stack_duration_seconds,
        "stacks_per_application": effect.stacks_per_application,
        "cast_instance_interval_seconds": effect.cast_instance_interval_seconds,
        "adaptive_force_per_stack_at_level": effect.adaptive_force_at(state.level, 1),
        "adaptive_force_at_max": effect.adaptive_force_at(state.level, effect.max_stacks),
        "adaptive_force_max_source": effect.max_adaptive_force_at(state.level),
        "adaptive_force_state_applied": False,
        "stack_events": stack_events,
        "state_transitions": stack_state.public_receipt()["transitions"],
    }
    if heal_events:
        total_healing = sum(float(event["amount"]) for event in heal_events)
        state.breakdown[f"heal_{effect.rune_name}"] = {
            "name": f"{effect.display_name} (max-stack heal)",
            "owner": "keystone",
            "count": len(heal_events),
            "amount_per_proc": total_healing / len(heal_events),
            "total_amount": total_healing,
            "unit": "health",
            "heal_events": heal_events,
            "event_phase": "heal",
        }
    if not triggers:
        state.notes.append(f"{effect.rune_name} recorded no certified ability-cast or " "basic-attack damage packets.")
    elif not heal_events:
        state.notes.append(
            f"{effect.rune_name} reached {stack_state.stacks} stack(s), "
            f"below its {effect.max_stacks}-stack healing threshold."
        )
    else:
        state.notes.append(
            f"{effect.rune_name} recorded {len(stack_events)} certified "
            f"stack packet(s) and {len(heal_events)} max-stack heal(s)."
        )
    state.notes.append(
        f"{effect.rune_name} adaptive force is withheld from damage pricing: "
        "champion AD/AP formulas need per-cast re-pricing before this state can "
        "change damage."
    )

def _add_rune_proc_amp_damage(state: FightState, rotation: RotationResult) -> None:
    for effect in _page_effects(state, rune_effects.RuneProcAmpEffect):
        _price_rune_proc_amp(state, rotation, effect)

def _price_rune_proc_amp(state: FightState, rotation: RotationResult, effect: "rune_effects.RuneProcAmpEffect",) -> None:
    lasting = _required_amp_slot(state, AmpChainSlot.LASTING_PROC_AMP, effect)
    proc_times, cooldown_gated = _refreshing_stack_proc_times(state, effect)
    if not proc_times:
        state.notes.append(
            f"{effect.rune_name} never procced: the simulated fight "
            f"never landed {effect.stacks_required} basic attacks within "
            f"its {effect.stack_duration_seconds:g}s stack duration."
        )
        return
    _record_rune_proc_row(state, effect, proc_times)
    if cooldown_gated:
        state.notes.append(
            f"{effect.rune_name} stacks are assumed not to build during "
            f"its {effect.cooldown_seconds:g}s per-target cooldown (the wiki "
            "does not document this); re-procs may land late, so the proc "
            "count is a floor."
        )

    pool = _certified_only_pool(state, rotation)
    amp_ratio = lasting.fractions[0]
    amplified = [
        event
        for event in pool.events
        if event["source_key"] in pool.certified
        and lasting.applies_after(event["time"], proc_times[0])
        and lasting.prices_damage_type(event["damage_type"])
    ]
    if amplified:
        amp_by_type: dict[str, float] = {}
        for event in amplified:
            bonus = amp_ratio * event["damage"]
            amp_by_type[event["damage_type"]] = (amp_by_type.get(event["damage_type"], 0.0) + bonus)
        amp_total = sum(amp_by_type.values())
        state.breakdown[effect.amp_breakdown_key] = {
            "name": effect.amp_display_name,
            "total_damage": amp_total,
            "damage_by_type": amp_by_type,
            "count": 1,
            "event_phase": "effect",
            "damage_events": [
                {
                    "time": event["time"],
                    "damage": amp_ratio * event["damage"],
                    "damage_type": lasting.bonus_damage_type(event["damage_type"]),
                }
                for event in amplified
            ],
        }
        state.total_damage += amp_total
    if pool.coarse_sources:
        state.notes.append(
            f"{effect.rune_name} amp excludes sources without "
            f"certified event times ({', '.join(sorted(pool.coarse_sources))}); "
            "its bonus is a floor, not an estimate."
        )
