from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from .delivery_classes import (
    DELIVERY_AREA,
    DELIVERY_BASIC_ATTACK,
    DELIVERY_CLASSES,
    DELIVERY_PROJECTILE,
    DeliveryProfile,
    action_flag,
    classify_delivery,
)
from .delivery_facts import CombatantFacts, DefenseWindow, PacketFacts, _attacker_name, stable_event_key
from .state_timeline import SourceReceipt


@dataclass(frozen=True, slots=True)
class SourceSelection:
    blocked_sources: tuple[str, ...] = ()
    blocked_event_ids: tuple[str, ...] = ()

    def selects(self, action: PacketFacts, attacker: CombatantFacts | None) -> tuple[bool, str]:
        if not self.blocked_sources and not self.blocked_event_ids:
            return True, ""
        event_id = str(action.event_id or "")
        if self.blocked_event_ids and event_id and event_id in self.blocked_event_ids:
            return True, ""
        source_key = str(action.source_key or "")
        source = str(action.source or "")
        attacker_name = _attacker_name(attacker)
        candidates = {
            source_key.casefold(),
            source.casefold(),
            f"{attacker_name}:{source_key}".casefold(),
            f"{attacker_name} {source_key}".casefold(),
        }
        if any(str(selected).casefold() in candidates for selected in self.blocked_sources):
            return True, ""
        return False, "source_not_selected"

    def public_receipt(self) -> dict[str, Any]:
        return {"blocked_sources": list(self.blocked_sources), "blocked_event_ids": list(self.blocked_event_ids)}


@dataclass(frozen=True, slots=True)
class DeliveryAcceptance:
    requires_skillshot: bool = True
    blocks_basic_attacks: bool = False
    area_damage_reduction: float = 0.0
    accepts_unknown: bool = False

    def accepts(self, action: PacketFacts, profile: DeliveryProfile) -> tuple[bool, str]:
        if profile.unknown and not self.accepts_unknown:
            return False, "unknown_delivery"
        basic_attack = action_flag(action, "basic_attack")
        area_damage = action_flag(action, "area_damage")
        skillshot = action_flag(action, "skillshot")
        matches_basic = self.blocks_basic_attacks and basic_attack
        matches_area = self.area_damage_reduction > 0.0 and area_damage
        if (self.blocks_basic_attacks or self.area_damage_reduction > 0.0) and not (matches_basic or matches_area):
            return False, "delivery_not_accepted"
        if not matches_basic and not matches_area and self.requires_skillshot and not skillshot:
            return False, "delivery_not_accepted"
        return True, ""

    def accepts_deliveries(self) -> tuple[str, ...]:
        if not self.requires_skillshot and not self.blocks_basic_attacks and self.area_damage_reduction <= 0.0:
            return DELIVERY_CLASSES
        accepted: list[str] = []
        if self.blocks_basic_attacks:
            accepted.append(DELIVERY_BASIC_ATTACK)
        if self.area_damage_reduction > 0.0:
            accepted.append(DELIVERY_AREA)
        if not self.blocks_basic_attacks and self.area_damage_reduction <= 0.0:
            accepted.append(DELIVERY_PROJECTILE)
        return tuple(accepted)

    def public_receipt(self) -> dict[str, Any]:
        return {
            "requires_skillshot": self.requires_skillshot,
            "blocks_basic_attacks": self.blocks_basic_attacks,
            "area_damage_reduction": round(self.area_damage_reduction, 6),
            "accepts_unknown": self.accepts_unknown,
            "accepts_deliveries": list(self.accepts_deliveries()),
        }


@dataclass(frozen=True, slots=True)
class DefenseEligibility:
    name: str
    window: DefenseWindow
    selection: SourceSelection = SourceSelection()
    acceptance: DeliveryAcceptance = DeliveryAcceptance()
    source: SourceReceipt | None = None

    def decide(self, action: PacketFacts, attacker: CombatantFacts | None) -> EligibilityDecision:
        profile = classify_delivery(action)
        event_time = float(action.time)
        if not self.window.active_at(event_time):
            return EligibilityDecision(eligible=False, reason="outside_window", delivery=profile, event_key=stable_event_key(action))
        selected, selection_reason = self.selection.selects(action, attacker)
        if not selected:
            return EligibilityDecision(eligible=False, reason=selection_reason, delivery=profile, event_key=stable_event_key(action))
        accepted, delivery_reason = self.acceptance.accepts(action, profile)
        if not accepted:
            return EligibilityDecision(eligible=False, reason=delivery_reason, delivery=profile, event_key=stable_event_key(action))
        return EligibilityDecision(eligible=True, reason="", delivery=profile, event_key=stable_event_key(action))

    def public_receipt(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "window": self.window.public_receipt(),
            "selection": self.selection.public_receipt(),
            "acceptance": self.acceptance.public_receipt(),
            "source": self.source.public() if self.source is not None else None,
        }


@dataclass(frozen=True, slots=True)
class EligibilityDecision:
    eligible: bool
    reason: str = ""
    delivery: DeliveryProfile = field(default_factory=DeliveryProfile)
    event_key: str = ""

    def public_receipt(self) -> dict[str, Any]:
        return {"eligible": self.eligible, "reason": self.reason, "delivery": self.delivery.public_receipt(), "event_key": self.event_key}


__all__ = ["DefenseEligibility", "DeliveryAcceptance", "EligibilityDecision", "SourceSelection"]
