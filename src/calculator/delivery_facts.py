from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Protocol

_EPS = 1e-9


class PacketIdentity(Protocol):
    time: float
    source_key: str
    sequence: int | None


class PacketFacts(PacketIdentity, Protocol):
    source: str
    event_id: str
    ability_instance: str | None
    is_ability: bool
    basic_attack: bool
    skillshot: bool
    area_damage: bool
    damage_over_time: bool
    cc_kind: str


class RequestFacts(Protocol):
    current_health: float | None
    champion_options: Mapping[str, Any] | None
    ability_ranks: Mapping[str, int] | None


class ChampionFacts(Protocol):
    champion_data: Mapping[str, Any]
    request: RequestFacts
    stats: Mapping[str, float]


class CombatantFacts(ChampionFacts, Protocol):
    defenses: Any
    participant_id: str
    team: str
    level: int
    items: Sequence[Mapping[str, Any]]


@dataclass(frozen=True, slots=True)
class DefenseWindow:
    start: float
    until: float
    source_atoms: tuple[dict[str, Any], ...] = ()

    def active_at(self, event_time: float) -> bool:
        return self.start <= event_time < self.until

    def public_receipt(self) -> dict[str, Any]:
        return {"start": round(self.start, 3), "until": round(self.until, 3), "source_atoms": [dict(atom) for atom in self.source_atoms]}


def _attacker_name(attacker: CombatantFacts | None) -> str:
    if attacker is None:
        return ""
    champion_data = getattr(attacker, "champion_data", {})
    if isinstance(champion_data, Mapping):
        return str(champion_data.get("name", "") or "")
    return str(getattr(attacker, "name", "") or "")


def stable_event_key(action: PacketIdentity) -> str:
    source_key = str(getattr(action, "source_key", "") or "")
    event_time = float(getattr(action, "time", 0.0) or 0.0)
    sequence = getattr(action, "sequence", 0)
    try:
        sequence = int(sequence or 0)
    except (TypeError, ValueError):
        sequence = 0
    return f"{source_key}:{round(event_time, 9)}:{sequence}"
