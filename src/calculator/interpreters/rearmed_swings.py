from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from ..attack_windows import AttackSpeedWindow, window_bonus_at
from ..item_behavior import SwingScheduleRule
from ..stat_formulas import calculate_attack_speed
from ..value_ref import resolve


@dataclass(frozen=True, slots=True)
class DecayingStackRamp:
    per_stack: float
    max_stacks: int
    stack_duration: float
    first_stack: float | None = None

    def bonus_percent(self, live_stacks: int) -> float:
        live = min(max(0, int(live_stacks)), self.max_stacks)
        if live <= 0:
            return 0.0
        first = self.per_stack if self.first_stack is None else self.first_stack
        return 100.0 * (first + (live - 1) * self.per_stack)


@dataclass(frozen=True, slots=True)
class RearmedWindow:
    bonus_percent: float
    duration: float
    cooldown: float
    refund_per_attack: float
    refund_per_crit: float

    def refund(self, critical_chance: float) -> float:
        return self.refund_per_attack + max(0.0, min(1.0, float(critical_chance))) * self.refund_per_crit


@dataclass(frozen=True, slots=True)
class ActiveWindow:
    start: float
    end: float
    bonus_percent: float

    def bonus_at(self, time: float) -> float:
        return self.bonus_percent if self.start <= time < self.end else 0.0


@dataclass(frozen=True, slots=True)
class SwingSchedule:
    ramp: DecayingStackRamp | None
    window: RearmedWindow | None
    schedules_single_rotation: bool

    @property
    def opening_rate_bonus_percent(self) -> float:
        return 0.0 if self.window is None else self.window.bonus_percent

    def schedules(self, *, one_rotation: bool) -> bool:
        return self.schedules_single_rotation or not one_rotation


def _merged_schedule(declared: Sequence[SwingScheduleRule], level: int) -> SwingSchedule | None:
    if not declared:
        return None
    ramp: DecayingStackRamp | None = None
    window: RearmedWindow | None = None
    for rule in declared:
        if rule.decaying_stacks is not None:
            stacks = rule.decaying_stacks
            ramp = DecayingStackRamp(
                per_stack=resolve(stacks.per_stack, level),
                max_stacks=int(resolve(stacks.max_stacks, level)),
                stack_duration=resolve(stacks.stack_duration, level),
            )
        if rule.refunded_window is not None:
            declared_window = rule.refunded_window
            window = RearmedWindow(
                bonus_percent=resolve(declared_window.bonus_attack_speed_percent, level),
                duration=resolve(declared_window.duration, level),
                cooldown=resolve(declared_window.cooldown, level),
                refund_per_attack=resolve(declared_window.refund_per_attack, level),
                refund_per_crit=resolve(declared_window.refund_per_crit, level),
            )
    return SwingSchedule(ramp=ramp, window=window, schedules_single_rotation=any(rule.schedules_single_rotation for rule in declared))


_SWING_EPSILON = 1e-12


def swing_times(
    schedule: SwingSchedule,
    *,
    attack_speed: float,
    attack_speed_ratio: float,
    duration_seconds: float,
    phase: float,
    uptime: float = 1.0,
    critical_chance: float = 0.0,
    active_window: ActiveWindow | None = None,
    extra_windows: Sequence[AttackSpeedWindow] = (),
    kit_ramp: DecayingStackRamp | None = None,
    kit_ramp_stacks_swings: bool = True,
    kit_ability_stack_times: Sequence[float] = (),
) -> tuple[float, ...]:
    if duration_seconds <= 0.0 or uptime <= 0.0 or attack_speed <= 0.0:
        return ()
    ramp, window = schedule.ramp, schedule.window
    opening_bonus = (0.0 if active_window is None else active_window.bonus_at(0.0)) + window_bonus_at(extra_windows, 0.0)
    opening_rate = calculate_attack_speed(attack_speed, attack_speed_ratio, opening_bonus) * uptime
    if opening_rate <= 0.0:
        return ()
    current = phase / opening_rate
    if current >= duration_seconds - _SWING_EPSILON:
        return ()
    times: list[float] = [current]
    stack_times: list[float] = []
    kit_stack_times: list[float] = []
    pending_ability_stacks = sorted(float(time) for time in kit_ability_stack_times)
    admitted = 0
    active_until = 0.0 if window is None else current + window.duration
    cooldown = 0.0 if window is None else window.cooldown
    refund = 0.0 if window is None else window.refund(critical_chance)
    first_attack = True
    while True:
        if ramp is None:
            stack_times.clear()
        else:
            stack_times[:] = [start for start in stack_times if current - start < ramp.stack_duration]
        bonus = 0.0 if ramp is None else ramp.bonus_percent(len(stack_times))
        if kit_ramp is None:
            kit_stack_times.clear()
        else:
            while admitted < len(pending_ability_stacks) and pending_ability_stacks[admitted] <= current + _SWING_EPSILON:
                kit_stack_times.append(pending_ability_stacks[admitted])
                admitted += 1
            kit_stack_times[:] = [start for start in kit_stack_times if current - start < kit_ramp.stack_duration]
            bonus += kit_ramp.bonus_percent(len(kit_stack_times))
        if active_window is not None:
            bonus += active_window.bonus_at(current)
        if extra_windows:
            bonus += window_bonus_at(extra_windows, current)
        rate = calculate_attack_speed(attack_speed, attack_speed_ratio, bonus) * uptime
        if window is not None and not first_attack and current < active_until:
            rate += calculate_attack_speed(0.0, attack_speed_ratio, window.bonus_percent) * uptime
        if rate <= 0.0:
            break
        next_time = current + 1.0 / rate
        if next_time >= duration_seconds - _SWING_EPSILON:
            break
        if window is not None:
            cooldown = max(0.0, cooldown - (next_time - current))
            if not first_attack:
                cooldown = max(0.0, cooldown - refund)
                if cooldown <= 0.0:
                    active_until = next_time + window.duration
                    cooldown = window.cooldown
        times.append(next_time)
        if ramp is not None:
            stack_times.append(current)
        if kit_ramp is not None and kit_ramp_stacks_swings:
            kit_stack_times.append(current)
        current = next_time
        first_attack = False
    return tuple(times)
