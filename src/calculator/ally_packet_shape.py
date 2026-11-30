from __future__ import annotations

import math
from collections.abc import Collection, Iterable, Mapping
from functools import lru_cache
from types import MappingProxyType
from typing import Any

from .ability_spec import AttackClass, Authority, DamageClass
from .capabilities import SUPPORT_TARGET_SCOPES
from .interpreters.ally_packet import AllyPacketSlot
from .interpreters.resistance_shred import ShredSlot, walk_slot
from .item_behavior import AllyProducer, FightFacts, Resistance
from .item_effects import input_option_float_value
from .roster_composition import Combatant
from .survival.classify import SUPPORT_RANK_KEY
from .survival.phases import TransitionRank
from .trigger_stream import CAPABILITIES, cross_participant_packet_source

_DAMAGE_MODIFIER_KIND = "damage_modifier"

_MISSING = object()

def _same_side(attacker: Any, actor: Any) -> bool:
    left = "main" if attacker.team in {"main", "ally"} else attacker.team
    right = "main" if actor.team in {"main", "ally"} else actor.team
    return left == right

def _allies(attacker: Combatant, all_actors: Iterable[Combatant]) -> list[Combatant]:
    attacker_id = getattr(attacker, "participant_id", None)
    return [actor for actor in all_actors if getattr(actor, "participant_id", None) != attacker_id and _same_side(attacker, actor)]

def _item_names(attacker: Combatant) -> set[str]:
    return {str(item.get("name", "")) for item in attacker.items}

def _option(attacker: Any, item_name: str, key: str, default: float = 0.0) -> float:
    request = getattr(attacker, "request", None)
    item_options = getattr(request, "item_options", {}) or {}
    options = item_options.get(item_name, {})
    value = options.get(key, default) if isinstance(options, Mapping) else default
    if isinstance(value, bool):
        raise ValueError(f"{item_name}.{key} must be numeric")
    try:
        parsed = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{item_name}.{key} must be numeric") from exc
    if not math.isfinite(parsed):
        raise ValueError(f"{item_name}.{key} must be finite")
    return parsed

def _producer(slots: Mapping[AllyProducer, tuple[AllyPacketSlot, ...]], producer: AllyProducer) -> AllyPacketSlot | None:
    found = slots.get(producer, ())
    if len(found) > 1:
        raise ValueError(
            f"{[slot.owner for slot in found]} all declare the "
            f"{producer.value} producer and no rule says how two of them "
            "combine"
        )
    return found[0] if found else None

def _shred_ramp(attacker: Any, names: Collection[str], resistance: Resistance, producer: str) -> ShredSlot:
    slot = walk_slot(
        sorted(frozenset(names)),
        resistance,
        facts=FightFacts(
            level=int(attacker.level),
            fight_duration_seconds=0.0,
            target_bonus_health=0.0,
            holder_is_melee=bool(attacker.stats.get("is_melee", False)),
        ),
    )
    if slot is None:
        raise ValueError(
            f"{attacker.participant_id} declares the {producer} producer and no "
            f"{resistance.value} resistance_shred rule; the walk would stage a "
            "reduction packet whose ramp no declaration states"
        )
    return slot

def _active_seconds(attacker: Any, slot: AllyPacketSlot | None) -> float:
    if slot is None:
        return 0.0
    return _active_seconds_for(attacker, slot.owner)

def _active_seconds_for(attacker: Any, item_name: str) -> float:
    request = getattr(attacker, "request", None)
    item_options = getattr(request, "item_options", None) or {}
    return input_option_float_value(list(attacker.items), item_options, item_name, "active_seconds")

def _packet(
    *,
    attacker: Any,
    target: Any,
    time: float,
    kind: str,
    source: str,
    amount: float = 0.0,
    duration: float = 0.0,
    target_scope: str = "one_teammate",
    rank: TransitionRank | None = None,
    authority: Authority | None = None,
    damage_classes: frozenset[DamageClass] | None = None,
    attack_classes: frozenset[AttackClass] | None = None,
    **fields: Any,
) -> dict[str, Any]:
    if not math.isfinite(float(amount)) or float(amount) < 0.0:
        raise ValueError(f"{source} packet amount must be finite and non-negative")
    if not math.isfinite(float(duration)) or float(duration) < 0.0:
        raise ValueError(f"{source} packet duration must be finite and non-negative")
    if target_scope not in SUPPORT_TARGET_SCOPES:
        raise ValueError(
            f"{source} packet target_scope {target_scope!r} is outside the "
            f"closed support scope vocabulary: {sorted(SUPPORT_TARGET_SCOPES)}"
        )
    attacker_id = getattr(attacker, "participant_id", None)
    target_id = getattr(target, "participant_id", None)
    if kind != "item_denial" and (
        not isinstance(attacker_id, str)
        or not attacker_id.strip()
        or not isinstance(target_id, str)
        or not target_id.strip()
    ):
        raise ValueError(f"{source} applied packet requires participant identity")
    if kind == _DAMAGE_MODIFIER_KIND:
        _check_cross_participant_authority(source, authority, fields.get("owner"))
        _check_declared_classes(source, damage_classes, attack_classes)
        _check_aura_arming(source, fields.get("persistent"), rank)
        fields = {"damage_classes": damage_classes, "attack_classes": attack_classes, **fields}
    return {
        "time": float(time),
        "kind": kind,
        "amount": float(amount),
        "duration": float(duration),
        "source": source,
        "source_key": source,
        "attacker": attacker_id,
        "target": target_id,
        "target_scope": target_scope,
        "target_policy": "explicit_selected_roster_target",
        "target_selection_key": fields.get("target_selection_key", f"{kind}:{source}"),
        "_item_support": True,
        **({SUPPORT_RANK_KEY: rank} if rank is not None else {}),
        **fields,
    }

@lru_cache(maxsize=1)
def _declared_authorities() -> Mapping[str, Authority]:
    return MappingProxyType(
        {
            source: capability.authority
            for capability in sorted(CAPABILITIES.values(), key=lambda cap: cap.mechanic)
            if (source := cross_participant_packet_source(capability)) is not None
        }
    )

def _check_cross_participant_authority(source: str, authority: Authority | None, owner: Any) -> None:
    declared = _declared_authorities().get(source)
    if declared is None:
        raise ValueError(
            f"{source} modifies another participant's damage but names no "
            "Authority; every damage_modifier packet declares one (D-07)"
        )
    if authority is not declared:
        raise ValueError(f"{source} was built with authority={authority} but its packet " f"declares {declared.value}")
    if owner is not None and declared is not Authority.SPLIT:
        raise ValueError(
            f"{source} declares {declared.value} and carries owner={owner!r}; "
            "only SPLIT has a pair-side half for the walk to skip"
        )
    if owner is None and declared is Authority.SPLIT:
        raise ValueError(
            f"{source} declares SPLIT and carries no owner; the pair-local "
            "half is unreachable to the walk's skip and the holder is priced "
            "twice"
        )

def _check_declared_classes(
    source: str,
    damage_classes: frozenset[DamageClass] | None,
    attack_classes: frozenset[AttackClass] | None,
) -> None:
    for name, declared, vocabulary in (("damage_classes", damage_classes, DamageClass), ("attack_classes", attack_classes, AttackClass),):
        if not declared:
            raise ValueError(
                f"{source} modifies another participant's damage and declares "
                f"no {name}; a non-empty frozenset of "
                f"{vocabulary.__name__} is required and empty-means-all is "
                "banned (D-04)"
            )
        if not all(isinstance(member, vocabulary) for member in declared):
            raise ValueError(f"{source} declares {name} holding something other than " f"{vocabulary.__name__} members")

def _check_aura_arming(source: str, persistent: Any, rank: TransitionRank | None) -> None:
    if not persistent:
        return
    if rank is not TransitionRank.AURA_ARM:
        raise ValueError(
            f"{source} is a persistent damage_modifier and declares "
            f"rank={rank}; a persistent modifier is an aura already in "
            "force and must declare TransitionRank.AURA_ARM, or it prices "
            "nothing at its own timestamp (C4)"
        )

def producer_item(source: str) -> str:
    return source.split(" — ", 1)[0].strip()
