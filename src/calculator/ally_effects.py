import math
import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from .interpreters.ally_packet import AllyPacketSlot, resolve_slots
from .item_behavior import AllyProducer
from .item_source import effect_text

_PRODUCER = AllyProducer.RAPIDS

_CACHED_STATS: tuple[tuple[str, str], ...] = (("abilityPower", "bonus_ability_power"), ("abilityHaste", "bonus_ability_haste"),)

@dataclass(frozen=True, slots=True)
class AllyStatEffect:
    source: str
    ability_power: float = 0.0
    ability_haste: float = 0.0
    duration: float = 0.0
    assumption: str = ""

def _required_flat_stat(passive: Mapping[str, Any], *, item_name: str, stat_name: str) -> float:
    stats = passive.get("stats")
    if not isinstance(stats, Mapping):
        raise ValueError(f"{item_name} Rapids is missing its cached stats mapping")
    stat = stats.get(stat_name)
    if not isinstance(stat, Mapping) or "flat" not in stat:
        raise ValueError(f"{item_name} Rapids is missing numeric {stat_name}.flat")
    value = stat["flat"]
    if isinstance(value, bool):
        raise ValueError(f"{item_name} Rapids {stat_name}.flat must be numeric")
    try:
        parsed = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{item_name} Rapids {stat_name}.flat must be numeric") from exc
    if not math.isfinite(parsed):
        raise ValueError(f"{item_name} Rapids {stat_name}.flat must be finite")
    return parsed

def _required_cached_duration(passive: Mapping[str, Any], *, item_name: str) -> float:
    duration_match = re.search(r"for\s+(\d+(?:\.\d+)?)\s+seconds?", effect_text(passive), flags=re.IGNORECASE,)
    if duration_match is None:
        raise ValueError(f"{item_name} Rapids is missing numeric duration")
    try:
        duration = float(duration_match.group(1))
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{item_name} Rapids duration must be numeric") from exc
    if not math.isfinite(duration):
        raise ValueError(f"{item_name} Rapids duration must be finite")
    return duration

def _agree(*, item_name: str, key: str, declared: float, cached: float) -> None:
    if declared != cached:
        raise ValueError(
            f"{item_name} Rapids declares {key}={declared} and its cached "
            f"record now reads {cached}; the declaration is the number both "
            "engines price, so a refreshed source that disagrees is a review, "
            "not a silent second answer"
        )

def _cached_producer_passive(item: Mapping[str, Any], *, item_name: str) -> Mapping[str, Any] | None:
    for passive in item.get("passives", []):
        if not isinstance(passive, Mapping):
            raise ValueError(f"{item_name} Rapids passive must be a mapping")
        if str(passive.get("name", "")).lower() == _PRODUCER.value:
            return passive
    return None

def _stat_effect(passive: Mapping[str, Any], slot: AllyPacketSlot) -> AllyStatEffect:
    owner = slot.owner
    for stat_name, key in _CACHED_STATS:
        _agree(
            item_name=owner,
            key=key,
            declared=slot.value(key),
            cached=_required_flat_stat(passive, item_name=owner, stat_name=stat_name),
        )
    _agree(item_name=owner, key="duration", declared=slot.value("duration"), cached=_required_cached_duration(passive, item_name=owner),)
    return AllyStatEffect(
        source=f"{owner} — Rapids",
        ability_power=slot.value("bonus_ability_power"),
        ability_haste=slot.value("bonus_ability_haste"),
        duration=slot.value("duration"),
        assumption="The ally healed or shielded the attacker immediately before combat.",
    )

def resolve_ally_stat_effects(items: tuple[dict[str, Any], ...],) -> tuple[AllyStatEffect, ...]:
    by_name = {str(item.get("name", "")): item for item in items}
    declared: dict[str, AllyPacketSlot] = {slot.owner: slot for slot in resolve_slots(by_name).get(_PRODUCER, ())}
    effects: list[AllyStatEffect] = []
    for item_name, item in by_name.items():
        passive = _cached_producer_passive(item, item_name=item_name)
        slot = declared.get(item_name)
        if slot is None:
            if passive is not None:
                raise ValueError(
                    f"{item_name}'s cached record carries a Rapids passive and "
                    f"no {_PRODUCER.value} producer is declared for it; an "
                    "undeclared ally buff is a review, not a zero"
                )
            continue
        if passive is None:
            raise ValueError(f"{item_name} is missing its Rapids passive")
        effects.append(_stat_effect(passive, slot))
    return tuple(effects)

def combine_ally_stat_effects(effects: tuple[AllyStatEffect, ...],) -> dict[str, float]:
    return {
        "ability_power": sum(effect.ability_power for effect in effects),
        "ability_haste": sum(effect.ability_haste for effect in effects),
    }

def ally_stat_disclosures(effects: tuple[AllyStatEffect, ...]) -> tuple[str, ...]:
    for effect in effects:
        if not effect.assumption.strip():
            raise ValueError(
                f"{effect.source} declares no assumption; an ally effect is "
                "priced on a premise the request did not state, and the "
                "premise is published beside the number"
            )
    return tuple(f"{effect.source}: {effect.assumption}" for effect in effects)
