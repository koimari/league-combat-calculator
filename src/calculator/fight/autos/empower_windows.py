from collections.abc import Callable, Iterable, Mapping, Sequence
from operator import itemgetter
from typing import Any

from ... import attack_cadence
from ...ability_atoms import ability_field
from ...ability_spec import AttackClass
from ...survival.pricing import AuthoredDeclaration
from ..resists import _mitigate
from ..results import RotationResult
from ..state import FightState

def _on_hit_declaration(mechanic_id: str, raw_amount: float) -> tuple[Any, ...]:
    return tuple(AuthoredDeclaration(mechanic_id, raw_amount, AttackClass.OTHER.value,))

_EMPOWER_WINDOW_EPS = 1e-9

def _empower_window_procs(
    window: Mapping[str, Any],
    arm_times: Sequence[float],
    consumer_times: Sequence[tuple[float, str]],
) -> list[float]:
    duration = float(window["duration"])
    if duration <= 0.0:
        raise ValueError("An empower window must declare a positive duration")
    charges_per_arm = int(window["charges_per_arm"])
    max_charges = int(window.get("max_charges", charges_per_arm))
    if charges_per_arm < 1 or max_charges < 1:
        raise ValueError("An empower window must grant at least one charge")
    consumed_by = frozenset(window["consumed_by"])
    refresh_on_consume = bool(window.get("refresh_on_consume"))

    events: list[tuple[float, int, str]] = [(float(time), 0, kind) for time, kind in consumer_times if kind in consumed_by]
    events.extend((float(time), 1, "") for time in arm_times)
    events.sort(key=itemgetter(0, 1))

    procs: list[float] = []
    charges = 0
    expires_at = float("-inf")
    for time, phase, _kind in events:
        if charges > 0 and time > expires_at + _EMPOWER_WINDOW_EPS:
            charges = 0
        if phase == 1:
            charges = min(charges + charges_per_arm, max_charges)
            expires_at = time + duration
        elif charges > 0:
            procs.append(time)
            charges -= 1
            if refresh_on_consume:
                expires_at = time + duration
    return procs

def _uniform_swing_schedule(state: "FightState", num_auto_attacks: int) -> list[float]:
    if num_auto_attacks <= 0:
        return []
    autos_per_second = state.attack_speed * state.auto_attack_uptime
    if autos_per_second <= 0:
        return []
    return attack_cadence.counted_impacts(num_auto_attacks, autos_per_second, state.impact_phase(state.attack_speed))

def _add_empower_window_on_hit(
    state: "FightState",
    rotation: "RotationResult",
    ability_key: str,
    on_hit_data: Mapping[str, Any],
    *,
    auto_times: Sequence[float],
    ability_hit_times: Sequence[float],
    effectiveness: float,
    swing_event_row: Callable[[list[float], list[float], str], dict[str, Any]],
) -> float:
    window = on_hit_data["empower_window"]
    if "damage_per_hit" not in on_hit_data:
        raise KeyError(f"{ability_key} declares an empower_window without " "'damage_per_hit'; a cast-armed proc must price its packet")
    raw_base = float(on_hit_data["damage_per_hit"])
    if raw_base <= 0.0:
        return 0.0

    armed_by = frozenset(window["armed_by"])
    arm_times = [float(event["time"]) for event in rotation.cast_events if event.get("slot") in armed_by]
    consumers: list[tuple[float, str]] = [(time, "auto") for time in auto_times]
    consumers.extend((time, "ability_hit") for time in ability_hit_times)
    proc_times = _empower_window_procs(window, arm_times, consumers)
    if not proc_times:
        return 0.0

    damage_type = str(ability_field(on_hit_data, "damage_type", form="on_hit"))
    per_proc = _mitigate(raw_base * effectiveness, damage_type, state.resists, state.magic_amp)
    total = per_proc * len(proc_times)
    row = {
        "name": on_hit_data.get("name", f"{ability_key} (on-hit)"),
        "count": len(proc_times),
        "damage_per_hit": per_proc,
        "total_damage": total,
        "damage_type": damage_type,
        "unit": "procs",
    }
    row.update(swing_event_row(list(proc_times), [per_proc] * len(proc_times), damage_type))
    state.breakdown[f"on_hit_ability_{ability_key}"] = row
    return total

def _declared_slot_stacks(on_hit_data: Mapping[str, Any], ability_hit_ledger: Iterable[tuple[str, float]],) -> tuple[int, list[float]]:
    declared = ability_field(on_hit_data, "ability_stack_slots", form="on_hit")
    if not declared:
        return 0, []
    stacks = 0
    times: list[float] = []
    for slot, per_hit_stacks in sorted(declared.items()):
        count = int(per_hit_stacks)
        if count <= 0:
            continue
        slot_times = [time for key, time in ability_hit_ledger if key == slot]
        stacks += count * len(slot_times)
        times.extend(time for time in slot_times for _ in range(count))
    return stacks, times
