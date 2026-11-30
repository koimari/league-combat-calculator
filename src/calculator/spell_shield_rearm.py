from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from .delivery_facts import _EPS

SPELL_SHIELD_REARM_RULE = (
    "A consumed shield rearms inside one modeled fight only once its "
    "sourced cooldown has fully elapsed ('40 second cooldown, timer "
    "restarts upon taking damage from champions' — Banshee's Veil / Edge "
    "of Night; 60 seconds — Verdant Barrier), and that restart clause "
    "anchors the clock to the later of the consumption instant and the "
    "last champion damage the holder took.  A shield whose cooldown is "
    "not sourced never rearms."
)

@dataclass(frozen=True, slots=True)
class SpellShieldRearmClock:
    cooldown: float = 0.0
    restarts_on_champion_damage: bool = True
    source_atom: Mapping[str, Any] | None = None
    rule: str = SPELL_SHIELD_REARM_RULE

    def __post_init__(self) -> None:
        if not self.cooldown >= 0.0:
            raise ValueError(
                "SpellShieldRearmClock: cooldown must be a number >= 0.0 "
                f"(0.0 = not sourced, never rearms), got {self.cooldown!r}"
            )
        if self.cooldown > 0.0 and self.source_atom is None:
            raise ValueError(
                "SpellShieldRearmClock: a positive cooldown needs the "
                f"catalog atom that sources it; {self.cooldown!r} arrived "
                "with none"
            )

    def sourced(self) -> bool:
        return self.cooldown > 0.0

    def anchor(self, consumed_at: float, last_champion_damage_at: float | None = None) -> float:
        started = float(consumed_at)
        if self.restarts_on_champion_damage and last_champion_damage_at is not None:
            damaged_at = float(last_champion_damage_at)
            started = max(started, damaged_at)
        return started

    def ready_at(self, consumed_at: float, last_champion_damage_at: float | None = None) -> float:
        if not self.sourced():
            return float("inf")
        return self.anchor(consumed_at, last_champion_damage_at) + self.cooldown

    def rearmed_at(self, event_time: float, consumed_at: float, last_champion_damage_at: float | None = None,) -> bool:
        ready = self.ready_at(consumed_at, last_champion_damage_at)
        if not math.isfinite(ready):
            return False
        return float(event_time) >= ready - _EPS

    def rearms_within(self, fight_until: float, consumed_at: float, last_champion_damage_at: float | None = None,) -> bool:
        ready = self.ready_at(consumed_at, last_champion_damage_at)
        if not math.isfinite(ready):
            return False
        return ready < float(fight_until) - _EPS

    def public_receipt(self) -> dict[str, Any]:
        return {
            "cooldown": round(self.cooldown, 3),
            "sourced": self.sourced(),
            "restarts_on_champion_damage": self.restarts_on_champion_damage,
            "rule": self.rule,
            "source_atom": (dict(self.source_atom) if self.source_atom is not None else None),
        }
