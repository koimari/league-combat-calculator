import math
from collections.abc import Collection, Mapping, Sequence
from typing import Any

from ... import item_effects
from ..ledger.event_rows import _finite_numeric_receipt
from ..resists import _mitigate
from ..state import FightState, _damage_inputs

def _active_lifesteal_amount(state: FightState, damage_event: Mapping[str, Any], effectiveness: float,) -> float | None:
    event_time = _finite_numeric_receipt(damage_event.get("time"))
    damage = _finite_numeric_receipt(damage_event.get("damage"))
    if event_time is None or damage is None or damage <= 0.0:
        return None

    lifesteal_percent = _finite_numeric_receipt(state.champion_stats.get("lifesteal_percent"))
    if lifesteal_percent is None or lifesteal_percent < 0.0:
        return None

    effectiveness = _finite_numeric_receipt(effectiveness)
    if effectiveness is None or effectiveness <= 0.0:
        return None

    amount = damage * (lifesteal_percent / 100.0) * effectiveness
    return amount if math.isfinite(amount) and amount > 0.0 else None

def _add_lifesteal_events(state: FightState, ordered_events: Sequence[Mapping[str, Any]] | None = None,) -> None:
    raw_percent = _finite_numeric_receipt(state.champion_stats.get("lifesteal_percent"))
    if raw_percent is None or raw_percent <= 0.0:
        return

    eligible_prefixes = ("on_hit_", "on_hit_once_")
    heals: list[dict[str, float | str]] = []
    if ordered_events is None:
        event_rows: list[tuple[str, Mapping[str, Any]]] = []
        for source_key, row in state.breakdown.items():
            if not isinstance(row, Mapping):
                continue
            events = row.get("damage_events")
            if not isinstance(events, list):
                continue
            event_rows.extend((str(source_key), event) for event in events if isinstance(event, Mapping))
    else:
        event_rows = [(str(event["source_key"]), event) for event in ordered_events if isinstance(event, Mapping)]
    for source_key, event in event_rows:
        source_is_attack = source_key == "auto_attacks" or source_key.startswith(eligible_prefixes)
        if not source_is_attack and not event.get("basic_attack"):
            continue
        if event.get("damage_type") != "physical":
            continue
        event_time = _finite_numeric_receipt(event.get("time"))
        damage = _finite_numeric_receipt(event.get("damage"))
        if event_time is None or damage is None or damage <= 0.0:
            continue
        if not source_is_attack and not event.get("basic_attack"):
            continue
        amount = damage * raw_percent / 100.0
        if math.isfinite(amount) and amount > 0.0:
            heals.append({"time": event_time, "amount": amount, "trigger_source": source_key, "healing_category": "vamp"})

    if not heals:
        return
    heals.sort(key=lambda event: (float(event["time"]), str(event["trigger_source"])))
    state.breakdown["heal_lifesteal"] = {
        "name": "Life steal (basic attacks and on-hit)",
        "count": len(heals),
        "total_amount": sum(float(event["amount"]) for event in heals),
        "unit": "health",
        "heal_events": heals,
        "event_phase": "heal",
    }

def _add_omnivamp_events(state: FightState, ordered_events: Sequence[Mapping[str, Any]] | None = None,) -> None:
    raw_percent = _finite_numeric_receipt(state.champion_stats.get("omnivamp_percent"))
    if raw_percent is None or raw_percent <= 0.0:
        return
    if ordered_events is None:
        return
    heals: list[dict[str, float | str]] = []
    for event in ordered_events:
        if not isinstance(event, Mapping):
            continue
        effectiveness = _finite_numeric_receipt(event.get("omnivamp_effectiveness"))
        damage_type = event.get("damage_type")
        damage = _finite_numeric_receipt(event.get("damage"))
        event_time = _finite_numeric_receipt(event.get("time"))
        if (effectiveness is None or effectiveness <= 0.0 or damage is None or damage <= 0.0 or event_time is None):
            continue
        amount = damage * (raw_percent / 100.0) * effectiveness
        if math.isfinite(amount) and amount > 0.0:
            heals.append({"time": event_time, "amount": amount, "trigger_source": str(event["source_key"]), "healing_category": "vamp"})
    if not heals:
        return
    heals.sort(key=lambda event: (float(event["time"]), str(event["trigger_source"])))
    state.breakdown["heal_omnivamp"] = {
        "name": "Omnivamp (explicit single-target attacks and on-hit)",
        "count": len(heals),
        "total_amount": sum(float(event["amount"]) for event in heals),
        "unit": "health",
        "heal_events": heals,
        "event_phase": "heal",
    }

def _ability_applied_on_hit_damage(state: FightState, effectiveness: float, target_current_health: float,) -> dict[str, float]:
    inputs = _damage_inputs(state, target_current_health)
    by_type: dict[str, float] = {}
    for effect in state.per_hit_strikes:
        if effect.superseded_by_ability_proc:
            continue
        raw = effect.source.raw_damage(inputs) * effectiveness
        if raw <= 0:
            continue
        dtype = effect.source.damage_type
        by_type[dtype] = by_type.get(dtype, 0.0) + _mitigate(raw, dtype, state.resists, state.magic_amp)
    return by_type

def _calculate_phantom_hits(
    num_auto_attacks: int,
    effect: item_effects.PhantomHitEffect | None,
    leading_attacks: int = 0,
) -> tuple[list[int], set[int]]:
    total_attacks = leading_attacks + num_auto_attacks
    if effect is None or total_attacks <= effect.stacking_autos:
        return [], set()

    ability_phantoms: list[int] = []
    phantom_autos: set[int] = set()
    attack_index = effect.stacking_autos
    while attack_index < total_attacks:
        if attack_index < leading_attacks:
            ability_phantoms.append(attack_index)
        else:
            phantom_autos.add(attack_index - leading_attacks)
        attack_index += effect.interval

    return ability_phantoms, phantom_autos

def _calculate_stacking_procs(
    num_auto_attacks: int,
    phantom_hit_autos: Collection[int],
    double_on_hit_procs: int,
    hits_required: int,
    *,
    leading_ability_hits: int = 0,
    ability_extra_stacks: set[int] | None = None,
) -> tuple[list[int], list[int]]:
    stacks = 0
    ability_procs: list[int] = []
    extra_stacks = ability_extra_stacks or set()
    for i in range(leading_ability_hits):
        stacks += 1
        if stacks >= hits_required:
            ability_procs.append(i)
            stacks = 0
        if i in extra_stacks:
            stacks += 1
            if stacks >= hits_required:
                ability_procs.append(i)
                stacks = 0

    proc_autos: list[int] = []

    double_on_hit_auto_set: set[int] = set()
    if double_on_hit_procs > 0:
        for i in range(min(double_on_hit_procs, num_auto_attacks)):
            double_on_hit_auto_set.add(i)

    for i in range(num_auto_attacks):
        stacks += 1
        if stacks >= hits_required:
            proc_autos.append(i)
            stacks = 0

        if i in phantom_hit_autos:
            stacks += 1
            if stacks >= hits_required:
                proc_autos.append(i)
                stacks = 0

        if i in double_on_hit_auto_set:
            stacks += 1
            if stacks >= hits_required:
                proc_autos.append(i)
                stacks = 0

    return ability_procs, proc_autos

def _schedule_cooldown_procs(swing_times: Sequence[float], proc_cooldown: float,) -> list[int]:
    proc_autos: list[int] = []
    next_ready = 0.0
    for i, timestamp in enumerate(swing_times):
        if timestamp >= next_ready:
            proc_autos.append(i)
            next_ready = timestamp + proc_cooldown
    return proc_autos
