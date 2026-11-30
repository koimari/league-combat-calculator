from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any, Protocol

from .champion_cleanses import CHAMPION_CLEANSE_DECLARATIONS, CHAMPION_CLEANSE_SOURCES, _DATA
from .delivery_facts import PacketIdentity


class CleanseActivation(PacketIdentity, Protocol):
    event_id: str
    target: str
    holder: str
    active_controls: Sequence[Mapping[str, Any]]


CLEANSE_ACTIVE_SOURCES: dict[str, str] = _DATA["CLEANSE_ACTIVE_SOURCES"]
MIKAELS_HEAL_ATOM: dict[str, Any] = _DATA["MIKAELS_HEAL_ATOM"]
MERCURIAL_MOVEMENT: dict[str, Any] = _DATA["MERCURIAL_MOVEMENT"]
MERCURIAL_MOVEMENT_ATOM: dict[str, Any] = MERCURIAL_MOVEMENT["atom"]
ITEM_CLEANSE_DECLARATIONS: dict[str, dict[str, Any]] = _DATA["ITEM_CLEANSE_DECLARATIONS"]


def resolve_cleanse_item(source_or_item: str) -> str:
    key = str(source_or_item or "").strip()
    if key in CLEANSE_ACTIVE_SOURCES:
        return CLEANSE_ACTIVE_SOURCES[key]
    if key in CHAMPION_CLEANSE_SOURCES:
        return CHAMPION_CLEANSE_SOURCES[key]
    raise KeyError(f"cleanse active source {key!r} is not a declared item")


def item_declaration(item: str) -> dict[str, Any]:
    if item in ITEM_CLEANSE_DECLARATIONS:
        return ITEM_CLEANSE_DECLARATIONS[item]
    if item in CHAMPION_CLEANSE_DECLARATIONS:
        return CHAMPION_CLEANSE_DECLARATIONS[item]
    raise KeyError(f"no cleanse declaration for item {item!r}")
