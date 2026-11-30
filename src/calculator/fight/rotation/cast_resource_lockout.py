from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from functools import partial
from typing import Any

from ...ability_atoms import declared_payload, required_declaration
from ..cast_slots import _base_slot
from ..state import FightState


@dataclass(frozen=True)
class LockoutRule:
    slots: frozenset[str]
    per_cast: float
    ceiling: float
    seconds: float
    decay_per_second: float
    decay_delay_seconds: float
    ultimate_slot: str
    ultimate_delay_seconds: float
    name: str

    def generates(self, ability_key: str) -> bool:
        return _base_slot(ability_key) in self.slots


def declared_rule(ability_damages: Mapping[str, Any]) -> LockoutRule | None:
    declared = declared_payload(ability_damages, "cast_resource_lockout", one="one set of hands has one bar")
    if declared is None:
        return None
    owner, payload = declared
    required = partial(required_declaration, payload, owner=owner, mechanic="cast_resource_lockout")
    return LockoutRule(
        slots=frozenset(required("slots")),
        per_cast=float(required("per_cast")),
        ceiling=float(required("ceiling")),
        seconds=float(required("seconds")),
        decay_per_second=float(required("decay_per_second")),
        decay_delay_seconds=float(required("decay_delay_seconds")),
        ultimate_slot=str(required("ultimate_slot")),
        ultimate_delay_seconds=float(required("ultimate_delay_seconds")),
        name=owner,
    )


class LockoutWalk:
    def __init__(self, rule: LockoutRule) -> None:
        self.rule = rule
        self.level = 0.0
        self.last_generating = 0.0
        self.last_ultimate = 0.0
        self.windows: list[tuple[float, float]] = []

    def _decayed(self, now: float) -> float:
        if self.level <= 0.0 or self.rule.decay_per_second <= 0.0:
            return max(0.0, self.level)
        starts = max(self.last_generating + self.rule.decay_delay_seconds, self.last_ultimate + self.rule.ultimate_delay_seconds)
        if now <= starts:
            return self.level
        return max(0.0, self.level - (now - starts) * self.rule.decay_per_second)

    def blocked_until(self) -> float:
        return self.windows[-1][1] if self.windows else 0.0

    def cast(self, ability_key: str, now: float, cast_end: float) -> float:
        self.level = self._decayed(now)
        if _base_slot(ability_key) == self.rule.ultimate_slot:
            self.last_ultimate = now
        if not self.rule.generates(ability_key):
            return 0.0
        self.level += self.rule.per_cast
        self.last_generating = now
        if self.level < self.rule.ceiling:
            return 0.0
        self.level = 0.0
        self.last_generating = cast_end
        self.last_ultimate = cast_end
        window = (cast_end, cast_end + self.rule.seconds)
        self.windows.append(window)
        return window[1]


def lockout_seconds_within(windows: tuple[tuple[float, float], ...], duration: float) -> float:
    if duration <= 0.0:
        return 0.0
    covered = 0.0
    for start, end in windows:
        covered += max(0.0, min(end, duration) - min(start, duration))
    return covered


def declared_grant(ability_damages: Mapping[str, Any]) -> tuple[str, float] | None:
    for key, info in ability_damages.items():
        if not isinstance(info, Mapping) or not info.get("cast_resource_lockout"):
            continue
        buff = info.get("stat_buff")
        if not buff:
            return None
        granted = buff.get("bonus_attack_speed")
        if granted is None:
            raise ValueError(
                f"{info.get('name', key)} declares a cast_resource_lockout and a "
                "stat_buff with no bonus_attack_speed: the engine rates the "
                "grant by the derived window share and has nothing to rate"
            )
        return key, float(granted)
    return None


def _covered_share(state: FightState) -> float:
    duration = float(state.fight_duration_seconds)
    if duration <= 0.0:
        return 0.0
    covered = lockout_seconds_within(tuple(state.lockout_windows), duration)
    return min(1.0, covered / duration)


def apply_lockout_attack_speed(state: FightState, rate_grant: Callable[[FightState, str, float, float | None], None]) -> None:
    grant = declared_grant(state.ability_damages)
    if grant is None:
        return
    key, granted = grant
    share = _covered_share(state)
    if share <= 0.0 or granted <= 0.0:
        return
    bonus = granted * share
    state.champion_stats["bonus_attack_speed"] = float(state.champion_stats["bonus_attack_speed"]) + bonus
    rate_grant(state, key, bonus, None)
    state.champion_stats["attack_speed"] = state.attack_speed


def lockout_empowered_swings(state: FightState, swing_times: tuple[float, ...]) -> int:
    windows = tuple(state.lockout_windows)
    if not windows:
        return 0
    return sum(1 for time in swing_times if any(start <= time < end for start, end in windows))
