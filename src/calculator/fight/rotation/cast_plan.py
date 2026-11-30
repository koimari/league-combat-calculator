import math
from collections.abc import Iterable, Mapping
from typing import Any

from ...ability_atoms import ability_field
from ..empower_declaration import _empower_burst_attack_speed, _empower_hits
from ..results import CastPlan
from ..state import FightState
from .cast_schedule import _CAST_SCHEDULE_EPS, _ridden_parent_slot

def _resolve_cast_plan(state: FightState, schedule: Mapping[str, list[float]],) -> CastPlan:
    counts: dict[str, int] = {}
    times: dict[str, tuple[float, ...]] = {}
    last_cast_time = 0.0

    for ability_key in state.cast_order:
        ability_info = state.ability_damages.get(ability_key)
        if ability_info is None:
            continue

        scheduled: list[float] = []
        if state.combat_events is not None:
            scheduled = list(schedule.get(ability_key, ()))
            num_casts = len(scheduled)
            if scheduled:
                last_cast_time = max(last_cast_time, scheduled[-1])
        elif state.auto_attacks_only:
            num_casts = 0
        elif state.one_rotation:
            num_casts = 1
        else:
            parent_key = _ridden_parent_slot(ability_info)
            if parent_key and parent_key in counts:
                num_casts = counts[parent_key]
                scheduled = list(times[parent_key])
            else:
                scheduled = schedule[ability_key]
                empower = ability_info.get("empowers_next_auto")
                if (empower and state.num_auto_attacks > 0 and not _empower_burst_attack_speed(empower)):
                    scheduled = scheduled[: state.num_auto_attacks // _empower_hits(empower)]
                scheduled = _landable_cast_times(state, ability_info, scheduled)
                num_casts = len(scheduled)
                if scheduled:
                    last_cast_time = max(last_cast_time, scheduled[-1])

        counts[ability_key] = num_casts
        times[ability_key] = tuple(scheduled) if scheduled else (0.0,) * num_casts

    return CastPlan(counts=counts, times=times, last_cast_time=last_cast_time)

def _landable_cast_times(state: FightState, ability_info: Mapping[str, Any], scheduled: list[float],) -> list[float]:
    parts = ability_info.get("parts")
    if not state.clip_to_window or not parts or ability_info.get("empowers_next_auto"):
        return scheduled
    if any(part.time_offset is None or part.hit_interval is not None for part in parts):
        return scheduled
    earliest = min(part.time_offset for part in parts)
    limit = state.fight_duration_seconds + _CAST_SCHEDULE_EPS
    return [cast_time for cast_time in scheduled if cast_time + earliest <= limit]

def _cast_admission_events(state: FightState, plan: CastPlan) -> list[tuple[float, int, int, str]]:
    events: list[tuple[float, int, int, str]] = []
    order = {key: index for index, key in enumerate(state.cast_order)}
    for key, times in plan.times.items():
        events.extend((cast_time, order.get(key, len(order)), ordinal, key) for ordinal, cast_time in enumerate(times))
    events.sort()
    return events

def _resource_timeline(
    state: FightState,
    events: Iterable[tuple[float, int, int, str]],
    *,
    restore_producer: str,
) -> list[tuple[float, int, int, int, str, str, float]]:
    timeline: list[tuple[float, int, int, int, str, str, float]] = [
        (cast_time, 1, order_index, ordinal, "cast", key, 0.0)
        for cast_time, order_index, ordinal, key in events
    ]
    for restore_index, (raw_time, raw_amount) in enumerate(state.resource_restore_events):
        try:
            restore_time = float(raw_time)
            restore_amount = float(raw_amount)
        except (TypeError, ValueError):
            continue
        if (
            not math.isfinite(restore_time)
            or not math.isfinite(restore_amount)
            or restore_amount <= 0.0
            or restore_time < 0.0
            or restore_time > state.fight_duration_seconds + _CAST_SCHEDULE_EPS
        ):
            continue
        timeline.append((restore_time, 0, -1, restore_index, "restore", restore_producer, restore_amount,),)
    return timeline

class _CastAdmission:
    def __init__(self, state: FightState, plan: CastPlan) -> None:
        self.score_only = state.score_only
        self.accepted: dict[str, list[float]] = {key: [] for key in plan.times}
        self.accepted_ordinals: dict[str, set[int]] = {key: set() for key in plan.times}
        self.omitted: list[str] = []
        self.spent = 0.0
        self.resource_by_cast: dict[tuple[str, int], dict[str, float]] = {}
        proc_restore = next(
            (
                info
                for info in state.ability_damages.values()
                if float(ability_field(info, "resource_restore_per_proc")) > 0
                and int(ability_field(info, "proc_count")) > 0
            ),
            None,
        )
        self._proc_restores: list[float] = (
            [float(proc_restore["resource_restore_per_proc"])]
            * int(ability_field(proc_restore, "proc_count", form="proc_restore"))
            if proc_restore
            else []
        )

    def omit(self, key: str) -> None:
        self.omitted.append(key)

    def recast_parent_denied(self, info: Mapping[str, Any], ordinal: int) -> bool:
        parent = info.get("recast_of")
        return bool(parent) and ordinal not in self.accepted_ordinals.get(parent, set())

    def restore_for(self, info: Mapping[str, Any]) -> float:
        restored = float(ability_field(info, "resource_restore"))
        if self._proc_restores:
            restored += self._proc_restores.pop()
        return restored

    def accept(
        self,
        key: str,
        ordinal: int,
        cast_time: float,
        *,
        resource_before: float,
        resource_restored: float,
        resource_after: float,
    ) -> int:
        accepted_ordinal = len(self.accepted[key])
        self.accepted[key].append(cast_time)
        self.accepted_ordinals[key].add(ordinal)
        if not self.score_only:
            self.resource_by_cast[(key, accepted_ordinal)] = {
                "resource_before": resource_before,
                "resource_restored": resource_restored,
                "resource_after": resource_after,
            }
        return accepted_ordinal

    def cast_plan(self, *, resource_remaining: float, **extra: Any) -> CastPlan:
        counts = {key: len(times) for key, times in self.accepted.items()}
        last_cast_time = max((time for times in self.accepted.values() for time in times), default=0.0)
        return CastPlan(
            counts=counts,
            times={key: tuple(times) for key, times in self.accepted.items()},
            last_cast_time=last_cast_time,
            resource_spent=self.spent,
            resource_remaining=resource_remaining,
            omitted_for_resource=tuple(self.omitted),
            resource_by_cast=self.resource_by_cast,
            **extra,
        )
