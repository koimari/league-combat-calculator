from __future__ import annotations

from typing import Any

from .ability_spec import AttackClass, Authority, DamageClass
from .ally_packet_shape import _packet, _same_side, _shred_ramp
from .item_behavior import AllyProducer, PacketKind, Resistance
from .support_context import SupportCtx
from .support_event_view import _stack_triggers, _target_by_id
from .survival.phases import TransitionRank

def _unmake_packets(ctx: SupportCtx) -> list[dict[str, Any]]:
    unmake = ctx.producer(AllyProducer.UNMAKE)
    if unmake is None:
        return []
    attacker = ctx.attacker
    all_actors = ctx.all_actors
    packets: list[dict[str, Any]] = []
    unmake.declared(PacketKind.DAMAGE_MODIFIER)
    curse = unmake.value("magic_damage_amp")
    packets.extend(
        _packet(
            attacker=attacker,
            target=target,
            time=0.0,
            kind=PacketKind.DAMAGE_MODIFIER.value,
            source="Abyssal Mask — Unmake",
            amount=curse,
            multiplier=1.0 + curse,
            all_sources=True,
            persistent=True,
            rank=TransitionRank.AURA_ARM,
            range_assumption="within_700_units",
            damage_classes=frozenset({DamageClass.MAGIC}),
            attack_classes=frozenset(AttackClass),
            authority=Authority.SPLIT,
            owner=attacker.participant_id,
        )
        for target in (actor for actor in all_actors if not _same_side(attacker, actor))
    )
    return packets

def _expose_weakness_packets(ctx: SupportCtx) -> list[dict[str, Any]]:
    expose_weakness = ctx.producer(AllyProducer.EXPOSE_WEAKNESS)
    if expose_weakness is None:
        return []
    attacker = ctx.attacker
    all_actors = ctx.all_actors
    damage_events = ctx.damage_events
    packets: list[dict[str, Any]] = []
    expose_weakness.declared(PacketKind.DAMAGE_MODIFIER)
    expose_key = ("expose_weakness_melee" if bool(attacker.stats["is_melee"]) else "expose_weakness_ranged")
    spellblade_key = f"spellblade_{expose_weakness.owner}"
    for event in _stack_triggers(damage_events):
        if event.source_key != spellblade_key:
            continue
        target = _target_by_id(all_actors, event.target_id)
        if target is None:
            continue
        rate = expose_weakness.value(expose_key)
        packets.append(
            _packet(
                attacker=attacker,
                target=target,
                time=event.time,
                kind=PacketKind.DAMAGE_MODIFIER.value,
                source="Bloodsong — Expose Weakness",
                amount=rate,
                duration=expose_weakness.value("expose_weakness_duration"),
                multiplier=1.0 + rate,
                all_sources=True,
                cooldown=expose_weakness.value("expose_weakness_cooldown"),
                damage_classes=frozenset(DamageClass),
                attack_classes=frozenset(AttackClass),
                authority=Authority.COUPLED_AUTHORITATIVE_WITH_PAIR_PREVIEW,
                trigger_event_id=event.event_id or None,
            )
        )
    return packets

def _resistance_shred_packets(ctx: SupportCtx) -> list[dict[str, Any]]:
    carve = ctx.producer(AllyProducer.CARVE)
    vile_decay = ctx.producer(AllyProducer.VILE_DECAY)
    if carve is None and vile_decay is None:
        return []
    attacker = ctx.attacker
    names = ctx.names
    all_actors = ctx.all_actors
    damage_events = ctx.damage_events
    packets: list[dict[str, Any]] = []
    reduction_stacks: dict[tuple[str, str], int] = {}
    armor_shred = (None if carve is None else _shred_ramp(attacker, names, Resistance.ARMOR, "carve"))
    mr_shred = (None if vile_decay is None else _shred_ramp(attacker, names, Resistance.MAGIC_RESIST, "vile_decay"))
    for event in _stack_triggers(damage_events):
        target = _target_by_id(all_actors, event.target_id)
        if target is None:
            continue
        damage_type = event.damage_type
        source_id = event.event_id
        if armor_shred is not None and damage_type == "physical":
            key = (target.participant_id, "armor")
            stacks = min(armor_shred.max_stacks, reduction_stacks.get(key, 0) + 1,)
            reduction_stacks[key] = stacks
            percent = stacks * armor_shred.per_stack
            packets.append(
                _packet(
                    attacker=attacker,
                    target=target,
                    time=event.time,
                    kind=PacketKind.DAMAGE_MODIFIER.value,
                    source="Black Cleaver — Carve",
                    amount=percent,
                    duration=carve.value("armor_reduction_duration"),
                    armor_reduction_percent=percent,
                    resistance_type="armor",
                    damage_classes=frozenset({DamageClass.PHYSICAL}),
                    attack_classes=frozenset(AttackClass),
                    authority=Authority.SPLIT,
                    owner=attacker.participant_id,
                    trigger_event_id=source_id,
                    stack_count=stacks,
                )
            )
        if mr_shred is not None and damage_type == "magic" and event.is_ability:
            key = (target.participant_id, "mr")
            stacks = min(mr_shred.max_stacks, reduction_stacks.get(key, 0) + 1,)
            reduction_stacks[key] = stacks
            percent = stacks * mr_shred.per_stack
            packets.append(
                _packet(
                    attacker=attacker,
                    target=target,
                    time=event.time,
                    kind=PacketKind.DAMAGE_MODIFIER.value,
                    source="Bloodletter's Curse — Vile Decay",
                    amount=percent,
                    duration=vile_decay.value("mr_reduction_duration"),
                    mr_reduction_percent=percent,
                    resistance_type="magic_resistance",
                    damage_classes=frozenset({DamageClass.MAGIC}),
                    attack_classes=frozenset(AttackClass),
                    authority=Authority.SPLIT,
                    owner=attacker.participant_id,
                    trigger_event_id=source_id,
                    stack_count=stacks,
                )
            )
    return packets
