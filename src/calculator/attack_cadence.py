import math
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any

from .binary_roots import basic_attack_value

ORIGINAL_WINDUP_BASE = 0.3

_SCRAPER_CAST_TOTAL_PLACEHOLDER = (0.3, 1.6)

_DEFAULT_WINDUP_MODIFIER = 1.0
_WINDUP_MODIFIER_FIELD = "mAttackDelayCastOffsetPercentAttackSpeedRatio"

_EPSILON = 1e-9

@dataclass(frozen=True, slots=True)
class Windup:
    percent: float
    modifier: float
    base_attack_speed: float

    def seconds(self, attack_speed: float) -> float:
        base = self.percent / self.base_attack_speed
        return base + self.modifier * (self.percent / attack_speed - base)

    def phase(self, attack_speed: float) -> float:
        if self.modifier == 1.0:
            return self.percent
        base_share = self.percent * attack_speed / self.base_attack_speed
        return self.modifier * self.percent + (1.0 - self.modifier) * base_share

def _flat(stats: Mapping[str, Any], name: str) -> float:
    try:
        return float(stats[name]["flat"])
    except (KeyError, TypeError, ValueError) as exc:
        raise ValueError(f"cached champion stats carry no usable {name}") from exc

def champion_windup(champion: Mapping[str, Any]) -> Windup:
    stats = champion["stats"]
    cast, total = _flat(stats, "attackCastTime"), _flat(stats, "attackTotalTime")
    if (cast, total) == _SCRAPER_CAST_TOTAL_PLACEHOLDER:
        percent = ORIGINAL_WINDUP_BASE + _flat(stats, "attackDelayOffset")
    else:
        percent = cast / total
    modifier = basic_attack_value(str(champion["key"]), _WINDUP_MODIFIER_FIELD)
    return Windup(
        percent=percent,
        modifier=_DEFAULT_WINDUP_MODIFIER if modifier is None else modifier,
        base_attack_speed=_flat(stats, "attackSpeed"),
    )

def impact_times(spans: Iterable[tuple[float, float, float]], phase: float) -> tuple[float, ...]:
    times: list[float] = []
    progress = 0.0
    for start, end, rate in spans:
        if end <= start or rate <= 0.0:
            continue
        reach = progress + (end - start) * rate
        while len(times) + phase < reach - _EPSILON:
            times.append(start + (len(times) + phase - progress) / rate)
        progress = reach
    return tuple(times)

def counted_impacts(count: int, rate: float, phase: float, start: float = 0.0) -> list[float]:
    if math.isinf(rate):
        return [start] * count
    return [start + (index + phase) / rate for index in range(count)]

def opener_spans(opening_rate: float, opening_impacts: int, rate: float, seconds: float) -> tuple[tuple[float, float, float], ...]:
    switch = opening_impacts / opening_rate if opening_impacts > 0 else 0.0
    return ((0.0, switch, opening_rate), (switch, seconds, rate))

def stream_impacts(rate: float, seconds: float, phase: float, start: float = 0.0) -> tuple[float, ...]:
    return impact_times(((start, start + seconds, rate),), phase)

def impact_count(rate: float, seconds: float, phase: float) -> int:
    if rate <= 0.0 or seconds <= 0.0:
        return 0
    return max(0, math.ceil(seconds * rate - phase - _EPSILON))
