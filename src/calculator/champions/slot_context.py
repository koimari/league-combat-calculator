from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any

from .. import attack_cadence
from .inputs import champion_stat, target_stat
from .skill_orders import get_ability_rank

BUFF = "buff"
DEBUFF = "debuff"
DAMAGE = "damage"
ONHIT = "onhit"
AMP = "amp"

PHASE_ORDER = (BUFF, DEBUFF, DAMAGE, ONHIT, AMP)

SlotParser = Callable[["SlotCtx"], dict[str, Any] | None]

OptionValue = bool | int | float | str | list[str]

PENDING_CONTROL_EVENTS = "_pending_control_events"

@dataclass(slots=True)
class SlotCtx:
    slot: str
    champion_name: str
    abilities: dict[str, list] = field(default_factory=dict)
    level: int = 1
    stats: dict[str, float] = field(default_factory=dict)
    target: dict[str, float] = field(default_factory=dict)
    options: dict[str, Any] = field(default_factory=dict)
    results: dict[str, dict[str, Any]] = field(default_factory=dict)
    ability_ranks: dict[str, int] | None = None
    option_defaults: Mapping[str, Any] = field(default_factory=dict)
    champion_data: Mapping[str, Any] | None = None

    def impact_phase(self, attack_speed: float) -> float:
        if self.champion_data is None:
            raise ValueError(
                f"{self.champion_name or 'a synthetic slot context'} carries no "
                "cached champion row, so its windup cannot place a swing"
            )
        return attack_cadence.champion_windup(self.champion_data).phase(attack_speed)

    def ambient_swings(self, duration: float) -> tuple[float, ...]:
        attack_speed = self.stat("attack_speed")
        rate = attack_speed * float(self.option("auto_attack_uptime"))
        if rate <= 0.0:
            return ()
        return attack_cadence.stream_impacts(rate, duration, self.impact_phase(attack_speed))

    def stat(self, name: str) -> float:
        return champion_stat(self.stats, name, champion=self.champion_name)

    def target_stat(self, name: str) -> float:
        return target_stat(self.target, name, champion=self.champion_name)

    def option(self, key: str) -> OptionValue:
        if key not in self.option_defaults:
            raise KeyError(
                f"{self.champion_name or 'a champion module'} read option "
                f"{key!r}, which its OPTIONS declaration does not contain — "
                f"an undeclared option is unwired input, not a default (D-24)"
            )
        value = self.options.get(key)
        return self.option_defaults[key] if value is None else value

    def bump_stat(self, name: str, delta: float) -> float:
        updated = self.stat(name) + delta
        self.stats[name] = updated
        return updated

    def ability(self, slot: str | None = None, index: int = 0) -> dict | None:
        entries = self.abilities.get(slot or self.slot, [])
        if index >= len(entries):
            return None
        return entries[index]

    def rank_for(self, slot: str | None = None) -> int:
        key = slot or self.slot
        if self.ability_ranks and key in self.ability_ranks:
            return self.ability_ranks[key]
        return get_ability_rank(key, self.level, self.champion_name)

    def ranked(self, slot: str | None = None, index: int = 0) -> tuple[dict, int] | None:
        ability = self.ability(slot, index)
        if ability is None:
            return None
        rank = self.rank_for(slot)
        return None if rank < 1 else (ability, rank)

    def ranked_sub(self, slot: str | None = None, index: int = 1) -> tuple[dict, dict, int] | None:
        parent = self.ability(slot, 0)
        sub = self.ability(slot, index)
        if parent is None or sub is None:
            return None
        rank = self.rank_for(slot)
        return None if rank < 1 else (parent, sub, rank)
