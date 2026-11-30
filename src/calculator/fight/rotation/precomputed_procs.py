import math
from typing import Any

from ...ability_atoms import ability_field
from ...champions.armed_procs import (armed_swing_times, counted_hit_times, declared_rule,)
from ..autos.swing_schedule import _auto_attack_timestamps
from ..ledger.event_ledger import _ordered_damage_events
from ..ledger.event_rows import _row_time
from ..mitigation import _apply_basic_amp
from ..resists import _mitigate, _resistance_met_fields
from ..results import RotationResult
from ..state import FightState

def _owning_cast_time(cast_events: Any, hit: dict[str, Any]) -> float:
    hit_time = float(hit["time"])
    slot = hit["source_key"]
    casts = [float(cast["time"]) for cast in cast_events if cast["slot"] == slot and float(cast["time"]) <= hit_time + 5e-4 + 1e-9]
    if not casts:
        raise KeyError(f"no cast of {slot} at or before its hit at {hit_time}")
    return min(max(casts), hit_time)

def _ability_hit_times(state: "FightState", rotation: Any) -> tuple[float, ...]:
    return tuple(
        float(event["time"])
        for event in _ordered_damage_events(
            state.breakdown,
            state.ability_damages,
            state.cast_order,
            cast_events=rotation.cast_events,
            roster_target_index=state.ledger_target_index,
        )
        if event.get("phase") == "ability"
        and event.get("source_key") in state.ability_damages
    )

def _add_precomputed_proc_damage(state: FightState, rotation: RotationResult | None = None) -> None:
    resists = state.resists
    for key, info in state.ability_damages.items():
        if key in state.cast_order or "on_hit" in info or "stat_buff" in info:
            continue
        proc_count = ability_field(info, "proc_count")
        authored_proc_times: list[float] | None = None
        armed = declared_rule({key: info})
        walkable = (armed is not None and "parts" in info and rotation is not None and state.num_auto_attacks > 0)
        if (
            armed is not None
            and "parts" in info
            and not armed[1].requested
            and state.num_auto_attacks <= 0
            and armed[1].hits_required > 0
            and armed[1].stacks_from_swings
            and not armed[1].stacks_from_ability_hits
        ):
            continue
        if walkable and armed is not None:
            rule = armed[1]
            if state.one_rotation:
                times = tuple(_auto_attack_timestamps(state)[: int(proc_count)])
            elif rule.hits_required > 0:
                times = counted_hit_times(
                    rule,
                    _auto_attack_timestamps(state),
                    _ability_hit_times(state, rotation),
                    state.ability_cast_times,
                )
            else:
                times = armed_swing_times(
                    rule,
                    state.ability_cast_times,
                    _auto_attack_timestamps(state),
                    _ability_hit_times(state, rotation),
                )
            if rule.requested or state.one_rotation:
                times = times[: int(proc_count)]
            else:
                proc_count = len(times)
            authored_proc_times = list(times)
        if proc_count <= 0:
            continue
        if (info.get("event_order_certified") == "auto_stack_proc" and not state.one_rotation):
            every = max(1, int(ability_field(info, "auto_stack_every")))
            proc_count = min(int(proc_count), int(state.num_auto_attacks) // every)
            if proc_count <= 0:
                continue
        coupled_to_autos = bool(info.get("requires_auto_timeline_coupling"))
        if coupled_to_autos:
            proc_count = min(int(proc_count), int(state.num_auto_attacks))
            if proc_count <= 0:
                continue

        parts = info["parts"]
        if any(part.hp_scaled_damage is not None for part in parts):
            raise ValueError(
                f"proc entry {info.get('name', key)!r}: hp-scaled parts are "
                "not supported outside the cast rotation (procs have no "
                "target-HP context)"
            )
        dtype = info["damage_type"]
        priced_part_instances: list[tuple[str, float]] = []
        per_proc = 0.0
        for part in parts:
            mitigated_part = _apply_basic_amp(
                state,
                part,
                _mitigate(part.amount, part.damage_type, resists, state.magic_amp),
                procs=part.count * proc_count,
            )
            per_proc += mitigated_part * part.count
            priced_part_instances.extend((part.damage_type, mitigated_part) for _ in range(part.count))
        if per_proc <= 0:
            continue

        proc_total = per_proc * proc_count
        state.breakdown[key] = {
            "name": info.get("name", key),
            "count": proc_count,
            "damage_per_hit": per_proc,
            "total_damage": proc_total,
            "damage_type": dtype,
        }
        if info.get("self_shield_events") is not None:
            state.breakdown[key]["self_shield_events"] = info["self_shield_events"]
        if (rotation is not None and info.get("timeline_event_model") == "brand_blaze" and int(proc_count) == 1):
            stack_count = int(ability_field(info, "dot_stack_count"))
            tick_interval = float(ability_field(info, "dot_tick_interval"))
            ability_events = _ordered_damage_events(
                state.breakdown,
                state.ability_damages,
                state.cast_order,
                cast_events=rotation.cast_events,
                roster_target_index=state.ledger_target_index,
            )
            stacking_hits = [
                event
                for event in ability_events
                if event.get("phase") == "ability"
                and event.get("source_key") in state.ability_damages
            ][:stack_count]
            stack_times = [float(event["time"]) for event in stacking_hits]
            stack_casts = [_owning_cast_time(rotation.cast_events, event) for event in stacking_hits]
            dot_damage = (priced_part_instances[0][1] if stack_count > 0 and priced_part_instances else 0.0)
            detonation_damage = (priced_part_instances[stack_count][1] if len(priced_part_instances) > stack_count else 0.0)
            if (stack_count > 0 and tick_interval > 0 and len(stack_times) == stack_count):
                authored: list[dict[str, Any]] = []
                ticks = round(float(ability_field(info, "dot_duration")) / tick_interval)
                for stack_time, stack_cast in zip(stack_times, stack_casts, strict=True):
                    authored.extend(
                        {
                            "time": stack_time + tick_index * tick_interval,
                            "damage_type": dtype,
                            "damage": dot_damage / ticks,
                            "event_precision": "exact",
                            "_stack_cast_time": stack_cast,
                        }
                        for tick_index in range(1, ticks + 1)
                    )
                if detonation_damage > 0:
                    authored.append(
                        {
                            "time": stack_times[-1] + 2.0,
                            "damage_type": dtype,
                            "damage": detonation_damage,
                            "event_precision": "exact",
                            "_stack_cast_time": stack_casts[-1],
                        }
                    )
                if authored and math.isclose(sum(event["damage"] for event in authored), proc_total, rel_tol=1e-9, abs_tol=1e-6,):
                    state.breakdown[key]["damage_events"] = authored
                    state.breakdown[key]["event_phase"] = "effect"
        declared_events = info.get("damage_events")
        if info.get("timeline_event_model") == "module_walk" and isinstance(declared_events, list):
            raw_event_total = sum(float(event["damage"]) for event in declared_events if isinstance(event, dict))
            if raw_event_total > 0:
                scale = proc_total / raw_event_total
                state.breakdown[key]["damage_events"] = [
                    {**event, "damage_type": dtype, "damage": float(event["damage"]) * scale, "event_precision": "exact"}
                    for event in declared_events
                    if isinstance(event, dict)
                ]
                state.breakdown[key]["event_phase"] = "effect"
        elif authored_proc_times is not None and len(authored_proc_times) == proc_count:
            state.breakdown[key]["damage_events"] = [
                {"time": time, "damage_type": dtype, "damage": per_proc, "event_precision": "exact"}
                for time in authored_proc_times
            ]
            state.breakdown[key]["event_phase"] = "auto"
        elif isinstance(declared_events, list) and len(declared_events) == proc_count:
            state.breakdown[key]["damage_events"] = [
                {**event, "damage_type": dtype, "damage": per_proc, "raw_damage": sum(part.amount * part.count for part in parts)}
                for event in declared_events
                if isinstance(event, dict)
            ]
            state.breakdown[key]["event_phase"] = str(ability_field(info, "event_phase"))
        elif (info.get("event_order_certified") == "auto_stack_proc" and state.num_auto_attacks > 0):
            every = max(1, int(ability_field(info, "auto_stack_every")))
            required_swings = proc_count * every
            auto_times = _auto_attack_timestamps(state)
            if required_swings <= len(auto_times):
                state.breakdown[key]["damage_events"] = [
                    {"time": auto_times[(index + 1) * every - 1], "damage_type": dtype, "damage": per_proc, "event_precision": "exact"}
                    for index in range(proc_count)
                ]
                state.breakdown[key]["event_phase"] = "auto"
        elif (key == "passive" and info.get("name") == "Headshot" and priced_part_instances):
            if state.num_auto_attacks > 0 and state.auto_attack_uptime > 0:
                auto_times = _auto_attack_timestamps(state)
                if len(priced_part_instances) > 1:
                    ordered_instances = [priced_part_instances[-1], *priced_part_instances[:-1]]
                else:
                    ordered_instances = priced_part_instances
                event_times = auto_times[: len(ordered_instances)]
                event_phase = "auto"
            else:
                ordered_instances = priced_part_instances
                event_times = [0.0] * len(ordered_instances)
                event_phase = "effect"
            state.breakdown[key]["damage_events"] = [
                {
                    "time": event_times[index] if index < len(event_times) else 0.0,
                    "damage_type": event_type,
                    "damage": event_damage,
                    "event_precision": "exact",
                }
                for index, (event_type, event_damage) in enumerate(ordered_instances)
            ]
            state.breakdown[key]["event_phase"] = event_phase
        elif coupled_to_autos and state.num_auto_attacks > 0:
            auto_times = _auto_attack_timestamps(state)
            authored_events = [
                {"time": auto_times[index] if index < len(auto_times) else 0.0, "damage_type": dtype, "damage": per_proc}
                for index in range(proc_count)
            ]
            authored_events.sort(key=_row_time)
            state.breakdown[key]["damage_events"] = authored_events
            state.breakdown[key]["event_phase"] = "auto"
        for display_key in ("detail", "unit"):
            if display_key in info:
                state.breakdown[key][display_key] = info[display_key]
        row_events = state.breakdown[key].get("damage_events")
        if isinstance(row_events, list) and all(part.damage_type == dtype for part in parts):
            met = _resistance_met_fields(dtype, resists)
            for event in row_events:
                for field_name, value in met.items():
                    event.setdefault(field_name, value)
        if isinstance(row_events, list) and state.clip_to_window:
            proc_total = _clip_row_to_window(state, state.breakdown[key], proc_count)
        state.total_damage += proc_total

def _clip_row_to_window(state: FightState, row: dict[str, Any], procs: int) -> float:
    events = row["damage_events"]
    kept = [event for event in events if state.lands_in_window(float(event["time"]))]
    if len(kept) < len(events):
        if len(events) == procs:
            row["count"] = len(kept)
        elif not kept:
            row["count"] = 0
        row["damage_events"] = kept
        row["total_damage"] = sum(float(event["damage"]) for event in kept)
    return float(row["total_damage"])
