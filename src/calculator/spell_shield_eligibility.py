from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from .defense_composition import FullBlockRule, UseBudget
from .delivery_classes import DeliveryProfile, action_flag, classify_delivery
from .delivery_facts import (CombatantFacts, DefenseWindow, PacketFacts, _attacker_name, stable_event_key,)
from .spell_shield_rearm import SPELL_SHIELD_REARM_RULE, SpellShieldRearmClock
from .state_timeline import SourceReceipt

SPELL_SHIELD_ONE_USE_RULE = (
    "One shield use blocks ONE hostile ability instance; every packet of "
    "the same cast follows the same block decision without spending again."
)

SPELL_SHIELD_CONTROL_ONLY_RULE = (
    "A control-only hostile ability packet consumes the shield: Sivir E "
    "blocks 'a hostile effect' (no damage requirement; the notes list any "
    "blocked effect, including champion abilities), and each Annul item "
    "'blocks the next hostile ability'."
)

SPELL_SHIELD_BASIC_ATTACK_RULE = (
    "Champion basic attacks do not consume the shield.  The cached Sivir "
    "notes list only monster basic attacks ('Dragon's basic attacks') as "
    "blockable effects; the model has no monster-AA tag, so the gate "
    "stays ability-only (declared narrowing, recorded as follow-up)."
)

SPELL_SHIELD_PRIOR_DISPOSAL_RULE = (
    "A prior defense that destroys or fully blocks an incoming packet "
    "must NOT spend the spell shield (walk order: stasis and "
    "invulnerability, then projectile destroy/full block, then the spell "
    "shield gate)."
)

_SPELL_SHIELD_WIKI = SourceReceipt(
    label="Local League Wiki cache — Sivir E and Annul item descriptions",
    url="https://wiki.leagueoflegends.com",
)

@dataclass(frozen=True, slots=True)
class SpellShieldRuleDeclaration:
    rule: str
    source: SourceReceipt = _SPELL_SHIELD_WIKI

    def public_receipt(self) -> dict[str, Any]:
        return {"rule": self.rule, "source": self.source.public()}

def spell_shield_rules_receipt() -> list[dict[str, Any]]:
    return [
        SpellShieldRuleDeclaration(SPELL_SHIELD_ONE_USE_RULE).public_receipt(),
        SpellShieldRuleDeclaration(SPELL_SHIELD_CONTROL_ONLY_RULE).public_receipt(),
        SpellShieldRuleDeclaration(SPELL_SHIELD_BASIC_ATTACK_RULE).public_receipt(),
        SpellShieldRuleDeclaration(SPELL_SHIELD_PRIOR_DISPOSAL_RULE).public_receipt(),
        SpellShieldRuleDeclaration(SPELL_SHIELD_REARM_RULE).public_receipt(),
    ]

def _control_only_packet(action: Any) -> bool:
    try:
        amount = float(getattr(action, "amount", 0.0) or 0.0)
    except (TypeError, ValueError):
        amount = 0.0
    return amount <= 0.0

@dataclass(frozen=True, slots=True)
class SpellShieldAcceptance:
    requires_ability: bool = True
    blocks_basic_attacks: bool = False
    blocks_control_only: bool = True
    accepts_unknown: bool = False

    def accepts(self, action: PacketFacts, profile: DeliveryProfile) -> tuple[bool, str]:
        if profile.unknown and not self.accepts_unknown:
            return False, "unknown_delivery"
        if action_flag(action, "basic_attack") and not self.blocks_basic_attacks:
            return False, "basic_attack_not_blocked"
        if self.requires_ability and not action_flag(action, "is_ability"):
            return False, "not_an_ability"
        if not self.blocks_control_only and _control_only_packet(action):
            return False, "control_only_not_blocked"
        return True, ""

    def public_receipt(self) -> dict[str, Any]:
        return {
            "requires_ability": self.requires_ability,
            "blocks_basic_attacks": self.blocks_basic_attacks,
            "blocks_control_only": self.blocks_control_only,
            "accepts_unknown": self.accepts_unknown,
        }

def resolve_cast_identity(action: PacketFacts) -> tuple[str, str]:
    instance = action.ability_instance
    if instance is not None and str(instance):
        return str(instance), "sourced"
    source_key = str(action.source_key or "")
    raw_time = action.time
    if raw_time is None and not source_key:
        return "", "unknown"
    try:
        event_time = float(raw_time or 0.0)
    except (TypeError, ValueError):
        return "", "unknown"
    return f"{source_key}:{round(event_time, 9)}", "derived"

@dataclass(frozen=True, slots=True)
class SpellShieldEligibility:
    name: str
    window: DefenseWindow
    acceptance: SpellShieldAcceptance = SpellShieldAcceptance()
    block_rule: str = SPELL_SHIELD_ONE_USE_RULE
    source: SourceReceipt | None = None

    def decide(self, action: PacketFacts, _attacker: CombatantFacts | None) -> SpellShieldDecision:
        profile = classify_delivery(action)
        event_key = stable_event_key(action)
        event_time = float(getattr(action, "time", 0.0) or 0.0)
        if not self.window.active_at(event_time):
            return SpellShieldDecision(eligible=False, reason="outside_window", delivery=profile, event_key=event_key,)
        accepted, acceptance_reason = self.acceptance.accepts(action, profile)
        if not accepted:
            return SpellShieldDecision(eligible=False, reason=acceptance_reason, delivery=profile, event_key=event_key,)
        cast_identity, cast_kind = resolve_cast_identity(action)
        if cast_kind == "unknown":
            return SpellShieldDecision(
                eligible=False,
                reason="unknown_cast_identity",
                delivery=profile,
                event_key=event_key,
                cast_identity="",
                cast_identity_kind="unknown",
            )
        return SpellShieldDecision(
            eligible=True,
            reason="",
            delivery=profile,
            event_key=event_key,
            cast_identity=cast_identity,
            cast_identity_kind=cast_kind,
        )

    def public_receipt(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "window": self.window.public_receipt(),
            "acceptance": self.acceptance.public_receipt(),
            "block_rule": self.block_rule,
            "source": self.source.public() if self.source is not None else None,
        }

@dataclass(frozen=True, slots=True)
class SpellShieldDecision:
    eligible: bool
    reason: str = ""
    delivery: DeliveryProfile = field(default_factory=DeliveryProfile)
    cast_identity: str = ""
    cast_identity_kind: str = "unknown"
    event_key: str = ""

    def public_receipt(self) -> dict[str, Any]:
        return {
            "eligible": self.eligible,
            "reason": self.reason,
            "delivery": self.delivery.public_receipt(),
            "cast_identity": self.cast_identity,
            "cast_identity_kind": self.cast_identity_kind,
            "event_key": self.event_key,
        }

@dataclass(frozen=True, slots=True)
class TriggeredHealRule:
    amount: float
    delay: float
    source: str
    source_atoms: tuple[dict[str, Any], ...] = ()

    def public_receipt(self) -> dict[str, Any]:
        return {
            "amount": round(self.amount, 6),
            "delay": round(self.delay, 6),
            "source": self.source,
            "source_atoms": [dict(atom) for atom in self.source_atoms],
        }

@dataclass(frozen=True, slots=True)
class SpellShieldComposition:
    full_block: FullBlockRule = field(default_factory=lambda: FullBlockRule(mode="all", blocks_true_damage=True))
    uses: UseBudget = field(default_factory=lambda: UseBudget(action_mode="spell_shield", uses=1, consume="per_cast"))
    triggered_heal: TriggeredHealRule | None = None

    def public_receipt(self) -> dict[str, Any]:
        return {
            "full_block": self.full_block.public_receipt(),
            "uses": self.uses.public_receipt(),
            "triggered_heal": (self.triggered_heal.public_receipt() if self.triggered_heal is not None else None),
        }

def spell_shield_group_key(attacker: CombatantFacts | None, cast_identity: str) -> tuple[str, ...]:
    attacker_name = _attacker_name(attacker) if attacker is not None else ""
    if attacker_name:
        return (attacker_name, cast_identity)
    return (cast_identity,)

def spell_shield_block_decision(
    used: bool,
    blocked_cast: tuple[str, ...] | None,
    cast_identity: str,
    attacker: CombatantFacts | None = None,
    *,
    rearm: SpellShieldRearmClock | None = None,
    event_time: float | None = None,
    consumed_at: float | None = None,
    last_champion_damage_at: float | None = None,
) -> tuple[bool, str]:
    key = spell_shield_group_key(attacker, cast_identity)
    if not used:
        return True, ""
    if blocked_cast == key:
        return True, "same_cast"
    if (
        rearm is not None
        and event_time is not None
        and consumed_at is not None
        and rearm.rearmed_at(event_time, consumed_at, last_champion_damage_at)
    ):
        return True, "rearmed"
    return False, "use_consumed"
