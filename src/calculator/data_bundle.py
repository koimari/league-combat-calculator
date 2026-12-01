"""Immutable, deterministically ordered DataBundle loaded once per data generation."""

from __future__ import annotations

from dataclasses import dataclass
from types import MappingProxyType
from typing import Any

from .data_fetcher import fetch_champion_data, fetch_item_data, fetch_rune_data
from .data_registry import data_version


@dataclass(frozen=True, slots=True)
class DataBundle:
    """Read-only snapshot of all static game data with deterministic sorted keys."""

    version: int
    champions: MappingProxyType[str, Any]
    items: MappingProxyType[str, Any]
    runes: MappingProxyType[str, Any]

    @classmethod
    def load(cls) -> DataBundle:
        raw_champs = fetch_champion_data()
        raw_items = fetch_item_data()
        raw_runes = fetch_rune_data()
        return cls(
            version=data_version(),
            champions=MappingProxyType({k: raw_champs[k] for k in sorted(raw_champs)}),
            items=MappingProxyType({k: raw_items[k] for k in sorted(raw_items)}),
            runes=MappingProxyType({k: raw_runes[k] for k in sorted(raw_runes)}),
        )
