from __future__ import annotations

from collections import defaultdict
from collections.abc import Mapping, MutableMapping
from typing import Any, NamedTuple

from ..fight_params import FightParams
from ..program.build import Program
from ..program.walk import WalkResult
from ..roster_composition import Combatant

PairCacheKey = tuple[str, str, tuple[float | str, ...], tuple[tuple[float, float], ...], tuple[tuple[str, float], ...]]

SECONDARY_TARGETING_KINDS = frozenset(
    {
        "active_secondary",
        "chain_lightning",
        "chain_lightning_copied_on_hit",
        "cleave_secondary",
        "hydra_cleave",
        "runaan_bolt",
        "runaan_bolt_copied_on_hit",
    }
)


class TimelineScene(NamedTuple):
    all_actors: list[Combatant]
    incoming: MutableMapping[str, list[dict[str, Any]]]
    outgoing: MutableMapping[str, list[dict[str, Any]]]
    support_effects: MutableMapping[str, list[dict[str, Any]]]


class Roster(NamedTuple):
    main: Combatant
    ally_actors: list[Combatant]
    enemy_actors: list[Combatant]
    enemy_attackers: list[Combatant]
    all_actors: list[Combatant]


class Ledgers(NamedTuple):
    outgoing: defaultdict[str, list[dict[str, Any]]]
    incoming: defaultdict[str, list[dict[str, Any]]]
    healing: defaultdict[str, list[dict[str, Any]]]
    support_effects: defaultdict[str, list[dict[str, Any]]]
    item_denial_receipts: list[dict[str, Any]]
    breakdown: defaultdict[str, dict[str, Any]]
    coverage_reports: list[dict[str, Any]]
    main_cast_timeline: list[dict[str, Any]]

    @classmethod
    def empty(cls) -> Ledgers:
        return cls(
            defaultdict(list),
            defaultdict(list),
            defaultdict(list),
            defaultdict(list),
            [],
            defaultdict(lambda: {"participant_id": "", "team": "", "champion": "", "total_damage": 0.0, "sources": {}}),
            [],
            [],
        )

    def scene(self, all_actors: list[Combatant]) -> TimelineScene:
        return TimelineScene(all_actors, self.incoming, self.outgoing, self.support_effects)


class GreySubject(NamedTuple):
    name: str
    champion_data: Mapping[str, Any]
    level: int
    stats: Mapping[str, float]
    params: FightParams
    enemy_count: int


class GreyDamage(NamedTuple):
    time: float
    post_mitigation: float
    pre_mitigation: float


class GreyHeal(NamedTuple):
    time: float
    source: str
    amount: float


class GreyShield(NamedTuple):
    time: float
    source: str
    amount: float
    window: float


class GreyReceipts(NamedTuple):
    heals: list[GreyHeal]
    shields: list[GreyShield]
    summary: dict[str, float | str]


class Walked(NamedTuple):
    program: Program
    result: WalkResult
    survival: dict[str, Any]
    public_breakdown: list[dict[str, Any]]
    support_by_attacker: Mapping[str, float]
