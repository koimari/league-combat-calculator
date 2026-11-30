from collections.abc import Callable, Mapping, Sequence
from typing import Any

from ...ability_atoms import ability_field
from ..resists import _mitigate, _resistance_met_fields
from ..state import FightState
from .swing_schedule import _auto_attack_timestamps


def _find_auto_attack_override(ability_damages: Mapping[str, dict[str, Any]]) -> dict[str, Any] | None:
    for info in ability_damages.values():
        if "auto_attack_override" in info:
            return info["auto_attack_override"]
    return None


def _basic_attack_rider(ability_damages: Mapping[str, dict[str, Any]], key: str) -> tuple[float, str]:
    for info in ability_damages.values():
        ratio = ability_field(info, key)
        if ratio > 0:
            return ratio, ability_field(info, "name")
    return 0.0, ""


def _critical_share(outcomes: Sequence[tuple[float, float, bool]] | None, raw_phys: float, *, rolled_crit: bool) -> float:
    if outcomes is not None:
        return sum(weight * raw for weight, raw, critical in outcomes if critical)
    return raw_phys if rolled_crit else 0.0


class _CriticalStrikeRider:
    def __init__(self, ability_damages: Mapping[str, dict[str, Any]]) -> None:
        self.ratio, self.name = _basic_attack_rider(ability_damages, "critical_strike_magic_ratio")
        self.total = 0.0
        self.events: list[dict[str, Any]] = []

    def pay(self, crit_raw: float, time: float, state: FightState) -> None:
        if crit_raw <= 0.0 or self.ratio <= 0.0:
            return
        raw = crit_raw * self.ratio
        damage = _mitigate(raw, "magic", state.resists, state.magic_amp)
        self.total += damage
        self.events.append(
            {"time": time, "damage_type": "magic", "damage": damage, "raw_damage": raw, **_resistance_met_fields("magic", state.resists)}
        )

    def row(self) -> dict[str, Any]:
        return {
            "name": f"{self.name} (critical strike magic)",
            "count": len(self.events),
            "damage_per_hit": self.total / len(self.events),
            "total_damage": self.total,
            "damage_type": "magic",
            "damage_events": self.events,
            "event_phase": "auto",
        }


def _on_hit_effectiveness(state: FightState) -> float:
    override = _find_auto_attack_override(state.ability_damages)
    return ability_field(override, "on_hit_effectiveness", form="auto_attack_override") if override else 1.0


def _auto_swing_bonus_ad(state: FightState, damage_ratio: float) -> Callable[[int], float]:
    timeline = state.stack_timeline
    if timeline is None or not timeline.buff_windows:
        return lambda auto_index: 0.0
    swing_times = _auto_attack_timestamps(state)

    def bonus_ad(auto_index: int) -> float:
        time = swing_times[auto_index] if auto_index < len(swing_times) else 0.0
        return timeline.auto_bonus_ad(auto_index, time) * damage_ratio

    return bonus_ad
