from __future__ import annotations

from collections.abc import Mapping
from typing import Any, NamedTuple

from ..ability_spec import DamageClass
from ..resistance import apply_resistance

class BasicAttackSwing(NamedTuple):
    crit_chance: float
    crit_raw_amount: float
    basic_damage_flat_reduction: float = 0.0
    basic_damage_flat_reduction_cap: float = 0.0
    instances: int = 1

    def less_flat_reduction(self, branch: float) -> float:
        flat = float(self.basic_damage_flat_reduction)
        cap = float(self.basic_damage_flat_reduction_cap)
        instances = int(self.instances)
        if branch <= 0.0 or flat <= 0.0 or cap <= 0.0 or instances <= 0:
            return branch
        per_instance = branch / instances
        return max(0.0, branch - min(flat, per_instance * cap) * instances)

    def blended(self, non_crit: float, crit: float) -> float:
        weight = min(1.0, max(0.0, float(self.crit_chance)))
        return weight * crit + (1.0 - weight) * non_crit

class RoutingProvenance(NamedTuple):
    router_rule_id: str
    damage_share: float

class AuthoredDeclaration(NamedTuple):
    rule_id: str
    raw_amount: float
    attack_class: str
    effective_resistance: float | None = None
    swing: BasicAttackSwing | None = None
    routing: RoutingProvenance | None = None

    def routed_by(self, routing: RoutingProvenance) -> AuthoredDeclaration:
        return self._replace(routing=routing)

    def delivered_as_a_swing(self, swing: BasicAttackSwing) -> AuthoredDeclaration:
        return self._replace(swing=swing)

    def repriced_at(self, effective_resistance: float) -> AuthoredDeclaration:
        return self._replace(effective_resistance=float(effective_resistance))

    def rescaled_by(self, factor: float) -> AuthoredDeclaration:
        return self._replace(raw_amount=float(self.raw_amount) * float(factor))

def restate_declaration(
    event: Mapping[str, Any],
    *,
    resistance: float | None = None,
    scale: float | None = None,
    onto: dict[str, Any] | None = None,
) -> None:
    declared = event.get("declared")
    if declared is None:
        return
    declaration = AuthoredDeclaration(*declared)
    if resistance is not None:
        declaration = declaration.repriced_at(resistance)
    if scale is not None:
        declaration = declaration.rescaled_by(scale)
    (event if onto is None else onto)["declared"] = tuple(declaration)

class DeclaredPacket(NamedTuple):
    raw_amount: float
    damage_type: str
    rule_id: str
    holder_amp: float = 1.0
    effective_resistance: float | None = None
    swing: BasicAttackSwing | None = None
    routing: RoutingProvenance | None = None

    @property
    def amped_raw(self) -> float:
        return float(self.raw_amount) * float(self.holder_amp)

    @property
    def amped_crit_raw(self) -> float:
        swing = self.swing
        if swing is None:
            return self.amped_raw
        return float(swing.crit_raw_amount) * float(self.holder_amp)

NO_RESISTANCE_PUBLISHED = "no_effective_resistance_published"

UNPRICEABLE_DAMAGE_TYPE = "unpriceable_damage_type"

class DeclaredPrice(NamedTuple):
    amount: float | None
    resistance: float | None
    refusal: str = ""

def mitigate_declared(raw_amount: float, damage_type: str, resistance: float) -> float:
    raw = max(0.0, float(raw_amount))
    if damage_type == "true":
        return raw
    return apply_resistance(raw, resistance)

def route_declared_packet(source: DeclaredPacket, routing: RoutingProvenance) -> DeclaredPacket:
    share = float(routing.damage_share)
    if not 0.0 <= share <= 1.0:
        raise ValueError(
            f"{routing.router_rule_id!r} routes {share!r} of "
            f"{source.rule_id!r}'s declared magnitude; a share is a fraction "
            "of the packet being re-delivered and this one is not"
        )
    routed = source.raw_amount * share
    swing = source.swing
    return source._replace(
        raw_amount=routed,
        routing=routing,
        swing=(None if swing is None else swing._replace(crit_raw_amount=swing.crit_raw_amount * share)),
    )

def unroute_declared_packet(packet: DeclaredPacket | None) -> DeclaredPacket | None:
    if packet is None or packet.routing is None:
        return packet
    share = float(packet.routing.damage_share)
    if share <= 0.0:
        raise ValueError(
            f"{packet.routing.router_rule_id!r} routed {packet.rule_id!r} at "
            "a zero share; there is no magnitude left to recover"
        )
    swing = packet.swing
    return packet._replace(
        raw_amount=packet.raw_amount / share,
        routing=None,
        swing=(None if swing is None else swing._replace(crit_raw_amount=swing.crit_raw_amount / share)),
    )

def price_declared_packet(
    packet: DeclaredPacket,
    *,
    baseline_effective_armor: float | None,
    baseline_effective_mr: float | None,
    dynamic_bonus_armor: float = 0.0,
    dynamic_bonus_magic_resistance: float = 0.0,
) -> DeclaredPrice:
    damage_class = DamageClass.named(packet.damage_type)
    if damage_class is None:
        return DeclaredPrice(None, None, UNPRICEABLE_DAMAGE_TYPE)
    if not damage_class.is_mitigable:
        return DeclaredPrice(_priced_at(packet, 0.0), None)
    term = damage_class.resistance_term
    baseline = term(armor=baseline_effective_armor, magic_resistance=baseline_effective_mr)
    delta = term(armor=dynamic_bonus_armor, magic_resistance=dynamic_bonus_magic_resistance)
    if packet.effective_resistance is not None:
        baseline = packet.effective_resistance
    if baseline is None:
        return DeclaredPrice(None, None, NO_RESISTANCE_PUBLISHED)
    resistance = float(baseline) + max(0.0, float(delta or 0.0))
    return DeclaredPrice(_priced_at(packet, resistance), resistance)

def _priced_at(packet: DeclaredPacket, resistance: float) -> float:
    swing = packet.swing
    if swing is None:
        return mitigate_declared(packet.amped_raw, packet.damage_type, resistance)
    return swing.blended(
        swing.less_flat_reduction(mitigate_declared(packet.amped_raw, packet.damage_type, resistance)),
        swing.less_flat_reduction(mitigate_declared(packet.amped_crit_raw, packet.damage_type, resistance)),
    )

__all__ = [
    'NO_RESISTANCE_PUBLISHED', 'UNPRICEABLE_DAMAGE_TYPE', 'AuthoredDeclaration', 'BasicAttackSwing', 'DeclaredPacket',
    'DeclaredPrice', 'RoutingProvenance', 'mitigate_declared', 'price_declared_packet', 'route_declared_packet',
    'unroute_declared_packet',
]
