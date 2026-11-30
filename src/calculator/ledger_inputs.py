from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from enum import Enum
from typing import Any, NamedTuple

from .rune_effects import RunePage
from .trigger_stream import ChampionSlotOwner


class ResultProjection(Enum):
    LIGHT_TUPLE_LEDGER = "light_tuple_ledger"
    DICT_ROW_LEDGER = "dict_row_ledger"
    SKIPPED_SHIELD_OUTCOME = "skipped_shield_outcome"
    RESOLVED_SHIELD_OUTCOME = "resolved_shield_outcome"


SHARED_ROW_FIELDS: tuple[str, ...] = ("damage", "damage_type", "source_key", "raw_damage")


class LightRow(NamedTuple):
    sort_key: tuple[Any, ...]
    damage: float
    damage_type: str
    source_key: str
    raw_formula: Any
    raw_damage: float
    declared: Any


@dataclass(frozen=True, slots=True)
class ShieldOutcomeInputs:
    item_names: tuple[str, ...]
    target_threshold_health_heal: float


@dataclass(frozen=True, slots=True)
class LedgerInputs:
    self_heal_rule: ChampionSlotOwner | None
    item_names: tuple[str, ...]
    stats: Mapping[str, Any]
    damage_effects: Any
    ability_damages: Mapping[str, Any]
    rune_page: RunePage
    fight_duration_seconds: float
    is_melee: bool
    target_threshold_health_heal: float
