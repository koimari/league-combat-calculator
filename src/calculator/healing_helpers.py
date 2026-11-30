from __future__ import annotations

from collections.abc import Callable, Container, Iterable, Mapping
from dataclasses import dataclass
from enum import Enum
from functools import partial
from typing import Any

from .cast_event_row import cast_time as cast_event_time
from .damage_event_row import event_raw_damage
from .event_row_field import required_field

HealSource = str | Container[str] | Callable[[str], bool]

_required_ledger_field = partial(required_field, kind="ledger damage event", stamper="fight.ledger.event_rows")


def modifier_at_rank(leveling: Mapping[str, Any], modifier_index: int, rank: int) -> float:
    modifiers = leveling.get("modifiers", [])
    if modifier_index >= len(modifiers):
        return 0.0
    values = modifiers[modifier_index].get("values", [])
    if not values:
        return 0.0
    return float(values[min(max(rank, 1) - 1, len(values) - 1)])


def leveling_value(ability: Mapping[str, Any], attribute: str, rank: int) -> float:
    for effect in ability.get("effects", []):
        for leveling in effect.get("leveling", []):
            if leveling.get("attribute") != attribute:
                continue
            return modifier_at_rank(leveling, 0, rank)
    return 0.0


def leveling_modifier(ability: Mapping[str, Any], attribute: str, rank: int, modifier_index: int = 0) -> float:
    for effect in ability.get("effects", []):
        for leveling in effect.get("leveling", []):
            if leveling.get("attribute") != attribute:
                continue
            return modifier_at_rank(leveling, modifier_index, rank)
    return 0.0


def ability_json(champion_data: Mapping[str, Any], slot: str, index: int = 0) -> dict[str, Any]:
    entries = champion_data.get("abilities", {}).get(slot, [])
    if index >= len(entries):
        return {}
    return entries[index] if isinstance(entries[index], dict) else {}


def leveling_ratio(ability: Mapping[str, Any], attribute: str, unit_substring: str, rank: int) -> float:
    for effect in ability.get("effects", []):
        for leveling in effect.get("leveling", []):
            if leveling.get("attribute") != attribute:
                continue
            for modifier in leveling.get("modifiers", []):
                units = modifier.get("units", [])
                values = modifier.get("values", [])
                if not units or not values:
                    continue
                if unit_substring.lower() not in str(units[0]).lower():
                    continue
                return float(values[min(max(rank, 1) - 1, len(values) - 1)])
    return 0.0


def ledger_source_key(event: Mapping[str, Any]) -> str:
    return str(_required_ledger_field(event, "source_key"))


def ledger_time(event: Mapping[str, Any]) -> float:
    return float(_required_ledger_field(event, "time"))


def ledger_damage(event: Mapping[str, Any]) -> float:
    return float(_required_ledger_field(event, "damage"))


def ledger_sequence(event: Mapping[str, Any]) -> int:
    return int(_required_ledger_field(event, "sequence"))


def ledger_pre_mitigation_damage(event: Mapping[str, Any]) -> float:
    raw = event_raw_damage(event)
    return ledger_damage(event) if raw is None else raw


def attributed_events(events: Iterable[dict[str, Any]], predicate: Callable[[str, dict[str, Any]], bool]) -> list[dict[str, Any]]:
    return [event for event in events if predicate(ledger_source_key(event), event)]


def parsed_rank(ability_damages: Mapping[str, dict[str, Any]], slot: str) -> int:
    try:
        return max(0, int(ability_damages.get(slot, {}).get("rank", 0) or 0))
    except (TypeError, ValueError):
        return 0


def trigger_fields(event: dict[str, Any]) -> dict[str, Any]:
    fields: dict[str, Any] = {"_trigger_source": ledger_source_key(event), "_trigger_time": ledger_time(event)}
    if event.get("sequence") is not None:
        fields["_trigger_sequence"] = int(event["sequence"])
    return fields


def heal_from_damage(
    healing: list[dict[str, Any]],
    event: dict[str, Any],
    amount: float,
    source: str,
    *,
    later_target_amount: float | None = None,
    link_to_damage: bool = True,
) -> None:
    amount = max(0.0, float(amount))
    if amount <= 0.0:
        return
    if link_to_damage and ledger_damage(event) <= 0.0:
        return
    heal: dict[str, Any] = {
        "time": ledger_time(event),
        "amount": amount,
        "source": source,
        "kind": "champion_ability",
        **trigger_fields(event),
    }
    if later_target_amount is not None:
        heal["_later_target_amount"] = max(0.0, float(later_target_amount))
    healing.append(heal)


def ranked_rows(
    champion_data: Mapping[str, Any],
    ability_damages: Mapping[str, dict[str, Any]],
    champion_stats: dict[str, float],
    slot: str,
    *attributes: str,
) -> tuple[float, ...]:
    from .champions.slot_extract import extract_named

    ability = ability_json(champion_data, slot, 0)
    rank = parsed_rank(ability_damages, slot)
    return tuple(extract_named(ability, attribute, rank, champion_stats, {}) for attribute in attributes)


def cast_heals(
    slot: str,
    source: str,
    damage_events: list[dict[str, Any]],
    cast_timeline: list[dict[str, Any]] | None,
    *,
    amount: float = 0.0,
    amount_formula: Callable[[float, float], float] | None = None,
    skip_casts: int = 0,
    link_to_damage: bool = True,
) -> list[dict[str, Any]]:
    healing: list[dict[str, Any]] = []
    for index, payment in enumerate(payments(HealAnchor.CAST, slot, damage_events, cast_timeline)):
        if index < skip_casts:
            continue
        event = payment.event
        if amount_formula is None:
            heal_from_damage(healing, event, amount, source, link_to_damage=link_to_damage)
            continue
        fields = trigger_fields(event)
        healing.append(
            {
                "time": fields["_trigger_time"],
                "amount": amount,
                "amount_formula": amount_formula,
                "source": source,
                "kind": "champion_ability",
                **fields,
            }
        )
    return healing


def flat_plus_missing_heal(flat: float, missing_pct: float) -> Callable[[float, float], float]:

    def amount_formula(current_health: float, maximum_health: float) -> float:
        return flat + max(0.0, maximum_health - current_health) * missing_pct / 100.0

    return amount_formula


def missing_health_scaled_heal(minimum: float, maximum: float) -> Callable[[float, float], float]:
    minimum = max(0.0, float(minimum))
    maximum = max(minimum, float(maximum))

    def amount_formula(current_health: float, maximum_health: float) -> float:
        if maximum_health <= 0.0:
            return minimum
        missing_ratio = max(0.0, maximum_health - current_health) / maximum_health
        return minimum + (maximum - minimum) * missing_ratio

    return amount_formula


def cast_slot_times(cast_timeline: list[dict[str, Any]] | None, slot: str) -> list[float]:
    return sorted(cast_event_time(cast) for cast in (cast_timeline or []) if cast.get("slot") == slot)


class HealAnchor(Enum):
    CAST = "cast"
    DAMAGING_HIT = "damaging_hit"
    CAST_SCHEDULE = "cast_schedule"


_CAST_MATCH_TOLERANCE = 1e-3


@dataclass(frozen=True, slots=True)
class Payment:
    cast_time: float
    event: dict[str, Any]


def _events_matching(source: HealSource, damage_events: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    if callable(source):
        return [event for event in damage_events if source(ledger_source_key(event))]
    if isinstance(source, str):
        return [event for event in damage_events if ledger_source_key(event) == source]
    return [event for event in damage_events if ledger_source_key(event) in source]


def _attributing_cast(cast_times: Iterable[float], event_time: float) -> float | None:
    attributed: float | None = None
    for cast_time in cast_times:
        if cast_time <= event_time + _CAST_MATCH_TOLERANCE:
            attributed = cast_time
        else:
            break
    return attributed


def takedown_payments(count: int, damage_events: list[dict[str, Any]]) -> list[Payment]:
    if count <= 0:
        return []
    hits = payments(HealAnchor.DAMAGING_HIT, lambda _source: True, damage_events)
    hits.sort(key=lambda payment: payment.cast_time)
    return hits[: int(count)]


def payments(
    anchor: HealAnchor, source: HealSource, damage_events: list[dict[str, Any]], cast_timeline: list[dict[str, Any]] | None = None
) -> list[Payment]:
    events = _events_matching(source, damage_events)
    if anchor is HealAnchor.DAMAGING_HIT:
        return [Payment(ledger_time(event), event) for event in events if ledger_damage(event) > 0.0]
    if not isinstance(source, str):
        raise ValueError(f"{anchor} needs one slot to match casts, got {source!r}")
    cast_times = cast_slot_times(cast_timeline, source)
    activations: dict[float, dict[str, Any]] = {}
    for event in events:
        event_time = ledger_time(event)
        cast_time = _attributing_cast(cast_times, event_time)
        if cast_time is None:
            cast_time = event_time
        held = activations.get(cast_time)
        if held is None or event_time < ledger_time(held):
            activations[cast_time] = event
    return [Payment(cast_time, activations[cast_time]) for cast_time in sorted(activations)]
