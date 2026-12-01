from collections.abc import Sequence
from dataclasses import dataclass

from .attack_cadence import impact_times
from .stat_formulas import ATTACK_SPEED_CAP, calculate_attack_speed


@dataclass(frozen=True, slots=True)
class AttackSpeedWindow:
    event_id: str
    recipient_id: str
    start: float
    end: float
    bonus_percent: float
    stack_group: str = "whimsy"


def window_bonus_at(windows: Sequence[AttackSpeedWindow], time: float) -> float:
    if not windows:
        return 0.0
    active_groups: dict[str, float] = {}
    for window in windows:
        if window.start <= time < window.end:
            active_groups[window.stack_group] = max(active_groups.get(window.stack_group, 0.0), window.bonus_percent)
    return sum(active_groups.values())


def attack_times_for_windows(
    windows: tuple[AttackSpeedWindow, ...], *, attack_speed: float, ratio: float, duration: float, uptime: float, phase: float
) -> tuple[float, ...]:
    if uptime <= 0 or duration <= 0 or attack_speed <= 0:
        return ()
    boundaries = sorted({0.0, duration, *(max(0.0, min(duration, point)) for window in windows for point in (window.start, window.end))})
    spans = []
    for start, end in zip(boundaries, boundaries[1:]):
        bonus = window_bonus_at(windows, start)
        rate = min(ATTACK_SPEED_CAP, calculate_attack_speed(attack_speed, ratio, bonus)) * uptime
        spans.append((start, end, rate))
    return impact_times(spans, phase)
