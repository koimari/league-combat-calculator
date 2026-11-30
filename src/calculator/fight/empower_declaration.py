from dataclasses import dataclass
from typing import Any

from ..ability_atoms import ability_field


def _empower_hits(empower: Any) -> int:
    return int(ability_field(empower, "hits", form="empower")) if isinstance(empower, dict) else 1


def _empower_cooldown_delay(empower: Any) -> float:
    if not isinstance(empower, dict):
        return 0.0
    if not empower.get("cooldown_starts_after_hits"):
        return 0.0
    rate = _empower_burst_attack_speed(empower)
    return _empower_hits(empower) / rate if rate > 0 else 0.0


def _empower_burst_attack_speed(empower: Any) -> float:
    if not isinstance(empower, dict):
        return 0.0
    return float(ability_field(empower, "attack_speed", form="empower"))


def _empower_rides_scheduled_auto(empower: Any) -> bool:
    return bool(empower.get("rides_scheduled_auto")) if isinstance(empower, dict) else False


def _empower_authored_timing(empower: Any) -> tuple[float, float] | None:
    if not isinstance(empower, dict):
        return None
    timing = empower.get("authored_timing")
    if not isinstance(timing, dict):
        return None
    first = float(ability_field(timing, "first_attack_delay", form="empower_timing"))
    interval = float(ability_field(timing, "attack_interval", form="empower_timing"))
    if first < 0 or interval < 0:
        raise ValueError("Empowered attack timing cannot be negative")
    return first, interval


@dataclass(frozen=True)
class BurstSwingSchedule:
    by_ability: dict[str, tuple[float, ...]]
    blocks: tuple[tuple[float, float], ...]

    @property
    def times(self) -> tuple[float, ...]:
        return tuple(sorted(t for hits in self.by_ability.values() for t in hits))

    @property
    def seconds(self) -> float:
        return sum(end - start for start, end in self.blocks)

    def landed(self, ability_key: str) -> int:
        return len(self.by_ability.get(ability_key, ()))
