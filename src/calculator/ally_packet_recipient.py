from __future__ import annotations

from collections.abc import Mapping
from functools import cache
from types import MappingProxyType
from typing import Any

from .ally_packet_shape import _producer, producer_item
from .interpreters.ally_packet import AllyPacketSlot, resolve_slots
from .item_behavior import AllyProducer, LevelSubject, PacketKind
from .roster_composition import Combatant

_CHAIN_KINDS: Mapping[str, PacketKind] = MappingProxyType({"heal": PacketKind.HEAL, "shield": PacketKind.SHIELD})

_CHAIN_FRACTION_KEYS: Mapping[PacketKind, str] = MappingProxyType(
    {PacketKind.HEAL: "heal_chain_fraction", PacketKind.SHIELD: "shield_chain_fraction"}
)


def _ramp_value(slot: AllyPacketSlot, key: str, *, holder: Any, recipient: Any) -> float:
    subject = slot.level_subject(key)
    level = holder.level if subject is LevelSubject.HOLDER else recipient.level
    return slot.level_value(key, level)


RECIPIENT_RAMP_KEY = "_recipient_level_ramp"

RETARGETABLE_SCOPES: frozenset[str] = frozenset(
    {
        "one_teammate",
        "explicit_selected_ally",
        "healed_or_shielded_ally",
        "most_wounded_ally",
        "nearest_most_wounded_ally",
        "other_nearest_wounded_ally",
    }
)


def _recipient_amount(slot: AllyPacketSlot, key: str, *, holder: Any, recipient: Any, scope: str) -> dict[str, Any]:
    fields: dict[str, Any] = {"amount": _ramp_value(slot, key, holder=holder, recipient=recipient)}
    if slot.level_subject(key) is LevelSubject.RECIPIENT and scope in RETARGETABLE_SCOPES:
        fields[RECIPIENT_RAMP_KEY] = (slot.producer.value, key)
    return fields


@cache
def reprice_slot(owner: str, producer_value: str) -> AllyPacketSlot | None:
    return _producer(resolve_slots({owner}), AllyProducer(producer_value))


def repriced_for_recipient(template: Mapping[str, Any], recipient: Combatant) -> dict[str, Any]:
    stamp = template.get(RECIPIENT_RAMP_KEY)
    if stamp is None:
        return dict(template)
    producer_value, key = stamp
    source = str(template["source"])
    owner = producer_item(source)
    slot = reprice_slot(owner, producer_value)
    if slot is None:
        raise ValueError(
            f"{source!r} is priced at its recipient's level, but {owner!r} "
            f"declares no {producer_value!r} producer to re-read it through"
        )
    return {**template, "amount": slot.level_value(key, recipient.level)}
