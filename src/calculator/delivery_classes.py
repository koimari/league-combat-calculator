from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Literal

from .delivery_facts import PacketFacts
from .state_timeline import SourceReceipt

DELIVERY_PROJECTILE = "projectile"

DELIVERY_HITSCAN = "hitscan"

DELIVERY_AREA = "area"

DELIVERY_TARGETED = "targeted"

DELIVERY_BASIC_ATTACK = "basic_attack"

DELIVERY_DAMAGE_OVER_TIME = "damage_over_time"

DeliveryClass = Literal["projectile", "hitscan", "area", "targeted", "basic_attack", "damage_over_time"]

DELIVERY_CLASSES: tuple[str, ...] = (
    DELIVERY_PROJECTILE,
    DELIVERY_HITSCAN,
    DELIVERY_AREA,
    DELIVERY_TARGETED,
    DELIVERY_BASIC_ATTACK,
    DELIVERY_DAMAGE_OVER_TIME,
)

@dataclass(frozen=True, slots=True)
class DeliveryDeclaration:
    delivery: DeliveryClass
    description: str
    marker: str = ""
    source: SourceReceipt | None = None

    def public_receipt(self) -> dict[str, Any]:
        return {
            "delivery": self.delivery,
            "description": self.description,
            "marker": self.marker,
            "source": self.source.public() if self.source is not None else None,
        }

DELIVERY_DECLARATIONS: tuple[DeliveryDeclaration, ...] = (
    DeliveryDeclaration(
        DELIVERY_PROJECTILE,
        "Blockable projectile / skillshot: the cached ability row carries a projectile.",
        marker="skillshot",
        source=SourceReceipt(label="Local League Wiki cache — ability projectile field", url="https://wiki.leagueoflegends.com",),
    ),
    DeliveryDeclaration(
        DELIVERY_HITSCAN,
        "Instant line delivery with no travel time (declared; no runtime marker yet).",
        marker="",
        source=SourceReceipt(label="LoL wiki terminology — hitscan ability delivery", url="https://wiki.leagueoflegends.com",),
    ),
    DeliveryDeclaration(
        DELIVERY_AREA,
        "Area-of-effect delivery: the cached ability row's spellEffects mark aoe.",
        marker="area_damage",
        source=SourceReceipt(label="Local League Wiki cache — spellEffects aoe marker", url="https://wiki.leagueoflegends.com",),
    ),
    DeliveryDeclaration(
        DELIVERY_TARGETED,
        "Direct champion-targeted ability: an ability packet with no projectile, "
        "area, dot, or basic-attack marker.",
        marker="",
        source=SourceReceipt(label="Local League Wiki cache — absence of delivery markers", url="https://wiki.leagueoflegends.com",),
    ),
    DeliveryDeclaration(
        DELIVERY_BASIC_ATTACK,
        "Basic attack packet from the damage ledger's attack rows.",
        marker="basic_attack",
        source=SourceReceipt(label="Damage ledger basic-attack marker", url="https://wiki.leagueoflegends.com",),
    ),
    DeliveryDeclaration(
        DELIVERY_DAMAGE_OVER_TIME,
        "Damage-over-time tick packet from the damage ledger's DoT rows.",
        marker="damage_over_time",
        source=SourceReceipt(
            label="Damage ledger damage_over_time marker (declared; unstamped today)",
            url="https://wiki.leagueoflegends.com",
        ),
    ),
)

def delivery_declarations_receipt() -> list[dict[str, Any]]:
    return [declaration.public_receipt() for declaration in DELIVERY_DECLARATIONS]

@dataclass(frozen=True, slots=True)
class DeliveryProfile:
    classes: frozenset[DeliveryClass] = frozenset()
    unknown: bool = False
    unknown_markers: tuple[str, ...] = ()

    def public_receipt(self) -> dict[str, Any]:
        return {"classes": sorted(self.classes), "unknown": self.unknown, "unknown_markers": list(self.unknown_markers)}

def action_flag(action: PacketFacts, name: str) -> bool:
    return bool(getattr(action, name, False))

def classify_delivery(action: PacketFacts) -> DeliveryProfile:
    classes: set[str] = set()
    if action_flag(action, "basic_attack"):
        classes.add(DELIVERY_BASIC_ATTACK)
    if action_flag(action, "damage_over_time"):
        classes.add(DELIVERY_DAMAGE_OVER_TIME)
    if action_flag(action, "skillshot"):
        classes.add(DELIVERY_PROJECTILE)
    if action_flag(action, "area_damage"):
        classes.add(DELIVERY_AREA)
    unknown_markers: tuple[str, ...] = ()
    if not classes:
        if action_flag(action, "is_ability"):
            classes.add(DELIVERY_TARGETED)
        else:
            unknown_markers = ("no_declared_marker",)
    return DeliveryProfile(classes=frozenset(classes), unknown=bool(unknown_markers), unknown_markers=unknown_markers,)
