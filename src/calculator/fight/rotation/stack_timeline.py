from typing import Any

from ...ability_atoms import ability_field
from ..autos.swing_schedule import _auto_attack_timestamps
from ..results import CastPlan, StackApplication, StackTimeline
from ..state import FightState

def _find_stacking_dot(state: FightState) -> tuple[str, dict[str, Any]] | None:
    return next(((key, info["stacking_dot"]) for key, info in state.ability_damages.items() if "stacking_dot" in info), None,)

def _stack_application_times(
    state: FightState,
    plan: CastPlan,
    spec: dict[str, Any],
) -> list[tuple[float, tuple[str, int] | None, int | None]]:
    applications: list[tuple[float, tuple[str, int] | None, int | None]] = []
    for ability_key in state.cast_order:
        info = state.ability_damages.get(ability_key)
        if info is None or not info.get("applies_dot_stack"):
            continue
        if info.get("empowers_next_auto") and state.num_auto_attacks > 0:
            continue
        for ordinal, cast_time in enumerate(plan.times[ability_key]):
            applications.append((cast_time, (ability_key, ordinal), None))

    if (ability_field(spec, "applied_by_autos", form="stacking_dot") and state.num_auto_attacks > 0):
        applications.extend((time, None, index) for index, time in enumerate(_auto_attack_timestamps(state)))

    applications.sort(key=lambda application: application[0])
    return applications

def _build_stack_timeline(state: FightState, plan: CastPlan) -> StackTimeline | None:
    found = _find_stacking_dot(state)
    buff = next((info["stack_triggered_buff"] for info in state.ability_damages.values() if "stack_triggered_buff" in info), None,)
    if found is None:
        if buff is not None:
            buff_name = ability_field(buff, "name", form="stack_triggered_buff")
            raise ValueError(
                f"stack_triggered_buff {buff_name!r} declared "
                "without a stacking_dot to trigger it — the buff has no "
                "stack source"
            )
        return None
    dot_key, spec = found

    duration = float(spec["duration"])
    max_stacks = int(spec["max_stacks"])
    trigger_stacks = int(buff["trigger_stacks"]) if buff else 0
    buff_duration = float(buff["duration"]) if buff else 0.0
    buff_bonus_ad = float(buff["bonus_attack_damage"]) if buff else 0.0

    starting_stacks = min(int(ability_field(spec, "starting_stacks", form="stacking_dot")), max_stacks)

    applications: list[StackApplication] = []
    by_cast: dict[tuple[str, int], int] = {}
    by_auto: dict[int, int] = {}
    windows: list[list[float]] = []
    stacks = starting_stacks
    previous_time = 0.0
    buff_until = 0.0
    if buff is not None and starting_stacks > 0 and starting_stacks >= trigger_stacks:
        buff_until = buff_duration
        windows.append([0.0, buff_until])

    for time, cast_slot, auto_index in _stack_application_times(state, plan, spec):
        if stacks > 0 and time - previous_time >= duration:
            stacks = 0
        stacks_before = stacks
        active_ad = buff_bonus_ad if time < buff_until else 0.0
        stacks = min(stacks + 1, max_stacks)
        if cast_slot is not None:
            by_cast[cast_slot] = len(applications)
        if auto_index is not None:
            by_auto[auto_index] = len(applications)
        applications.append(StackApplication(time, stacks_before, stacks, active_ad))
        if buff is not None and stacks >= trigger_stacks:
            buff_until = time + buff_duration
            if windows and time <= windows[-1][1]:
                windows[-1][1] = buff_until
            else:
                windows.append([time, buff_until])
        previous_time = time

    return StackTimeline(
        dot_key=dot_key,
        spec=spec,
        applications=tuple(applications),
        buff_windows=tuple((start, end) for start, end in windows),
        buff_bonus_ad=buff_bonus_ad,
        buff_name=str(buff["name"]) if buff else "",
        starting_stacks=starting_stacks,
        _by_cast=by_cast,
        _by_auto=by_auto,
    )
