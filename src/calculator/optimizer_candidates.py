from collections.abc import Iterable, Mapping
from typing import Any

from . import item_coverage
from .data_fetcher import fetch_item_data
from .item_source import is_ordinary_sr_item
from .loadout_rules import (conflicts_with_groups, occupied_groups, role_scoped_shop_items,)

def _ordinary_sr_items() -> list[dict[str, Any]]:
    return [item_data for item_data in fetch_item_data().values() if item_data.get("name") and is_ordinary_sr_item(item_data)]

def get_eligible_legendaries() -> list[dict[str, Any]]:
    return [
        item_data
        for item_data in _ordinary_sr_items()
        if "LEGENDARY" in item_data.get("rank", [])
        and "BOOTS" not in item_data.get("rank", [])
    ]

def get_selectable_items() -> list[dict[str, Any]]:
    allowed_ranks = {"BASIC", "EPIC", "STARTER", "LEGENDARY"}
    return [
        item_data
        for item_data in _ordinary_sr_items()
        if allowed_ranks.intersection(item_data.get("rank", []))
        and "BOOTS" not in item_data.get("rank", [])
    ]

def get_eligible_boots(tier: int | None = 2) -> list[dict[str, Any]]:
    return [
        item_data
        for item_data in _ordinary_sr_items()
        if "BOOTS" in item_data.get("rank", [])
        and item_data.get("tier", 0) >= 2
        and (tier is None or item_data.get("tier") == tier)
    ]

def _get_occupied_groups(items: Iterable[dict[str, Any]]) -> set[str]:
    return occupied_groups(item.get("name", "") for item in items)

def _conflicts_with_build(candidate_name: str, occupied: set[str],) -> bool:
    return conflicts_with_groups(candidate_name, occupied)

def item_gold(item: Mapping[str, Any]) -> int:
    name = str(item.get("name") or "Unknown item")
    prices = item.get("shop", {}).get("prices", {})
    if "total" not in prices:
        raise KeyError(f"{name}: shop.prices.total")
    price = int(prices["total"])
    if price <= 0:
        raise ValueError(f"{name}: shop.prices.total must be positive")
    return price

def _build_gold(items: Iterable[dict[str, Any]]) -> int:
    return sum(item_gold(item) for item in items)

_LEGAL_LOCKED_RANKS = {"BASIC", "EPIC", "LEGENDARY", "STARTER"}

def _legal_locked_shop_item(item: dict[str, Any]) -> bool:
    if not is_ordinary_sr_item(item):
        return False
    ranks = {str(rank).upper() for rank in item.get("rank", []) or []}
    return bool(ranks & _LEGAL_LOCKED_RANKS)

def get_purchase_items(role: str = "") -> list[dict[str, Any]]:
    supported = item_coverage.optimizer_supported_items(_ordinary_sr_items())
    components = [
        item
        for item in supported
        if {"BASIC", "EPIC"}.intersection(item.get("rank", []))
        and "BOOTS" not in item.get("rank", [])
    ]
    legendaries = role_scoped_shop_items(
        [item for item in supported if "LEGENDARY" in item.get("rank", []) and "BOOTS" not in item.get("rank", [])],
        role,
    )
    return components + legendaries
