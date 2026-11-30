import math
from collections.abc import Iterable, Mapping, Sequence
from typing import Any, NamedTuple

from ...cast_event_row import cast_slot
from ...damage_event_row import event_damage, event_damage_type
from ..cast_control_marker import _declared_cc_marker
from ..empower_declaration import _empower_hits
from ..ledger.breakdown import (source_casts, source_damage_per_hit, source_hit_count, source_total_damage,)
from ..ledger.event_rows import _ledger_total, _row_damage_parts, _row_time
from ..state import FightState

_TIME_EPSILON = 1e-9

class _EmpoweredSwings(NamedTuple):
    info: dict[str, Any]
    row: dict[str, Any]
    count: int
    times: tuple[float, ...]
    declared: bool

def _empowered_swing_consumers(state: FightState, available: int, cast_events: Iterable[dict[str, Any]]) -> list[_EmpoweredSwings]:
    consumers: list[_EmpoweredSwings] = []
    for ability_key in state.cast_order:
        info = state.ability_damages.get(ability_key)
        row = state.breakdown.get(ability_key)
        if info is None or row is None:
            continue
        empower = info.get("empowers_next_auto")
        if not empower:
            continue
        burst = state.burst_swings
        landed = burst.landed(ability_key) if burst is not None else 0
        hits = _empower_hits(empower)
        casts = source_casts(row)
        if not landed and casts is None:
            continue
        swings = min(landed or casts * hits, available)
        if swings <= 0:
            continue
        declared = burst.by_ability.get(ability_key, ()) if burst is not None else ()
        declared = declared or state.empowered_ride_times.get(ability_key, ())
        times = declared or tuple(float(event["time"]) for event in cast_events if cast_slot(event) == ability_key for _ in range(hits))
        consumers.append(_EmpoweredSwings(info, row, swings, times[:swings], bool(declared)))
        available -= swings
    return consumers

def _claim_swings(
    ledger: list[dict[str, Any]], consumers: Sequence[_EmpoweredSwings]
) -> tuple[list[list[dict[str, Any]]], list[dict[str, Any]]]:
    swing_times = [float(event["time"]) for event in ledger]
    free = sorted(range(len(ledger)), key=swing_times.__getitem__)
    claims: list[list[dict[str, Any]]] = [[] for _ in consumers]
    for index in sorted(range(len(consumers)), key=lambda i: not consumers[i].declared):
        consumer = consumers[index]
        for hit in range(consumer.count):
            at = consumer.times[hit] if hit < len(consumer.times) else math.inf
            position = next((position for position, swing in enumerate(free) if swing_times[swing] >= at - _TIME_EPSILON), len(free) - 1,)
            claims[index].append(ledger[free.pop(position)])
    return claims, [ledger[swing] for swing in sorted(free)]

def _author_empowered_swing_events(consumer: "_EmpoweredSwings", swing_events: Sequence[Mapping[str, Any]]) -> None:
    row = consumer.row
    if not swing_events:
        return
    authored = row.get("damage_events")
    if isinstance(authored, list):
        marker = _declared_cc_marker(consumer.info)
        authored.extend({**swing, **marker, "event_precision": "exact"} for swing in swing_events)
        authored.sort(key=_row_time)
        return
    if len(consumer.times) != len(swing_events):
        return
    own = _row_damage_parts(row)
    priced = source_total_damage(row)
    if priced is None or not math.isclose(sum(amount for _, amount in own), priced, rel_tol=1e-9, abs_tol=1e-6,):
        return
    marker = _declared_cc_marker(consumer.info)
    events: list[dict[str, Any]] = []
    for time, swing in zip(consumer.times, swing_events, strict=False):
        for damage_type, amount in own:
            events.append({"time": time, "damage_type": damage_type, "damage": amount / len(swing_events), **marker})
        events.append({"time": time, "damage_type": event_damage_type(swing), "damage": event_damage(swing), **marker})
    row["damage_events"] = events

def _reattribute_empowered_swings(state: FightState, cast_events: list[dict[str, Any]]) -> None:
    auto_row = state.breakdown.get("auto_attacks")
    if not auto_row:
        return
    original_count = source_hit_count(auto_row)
    per_hit = source_damage_per_hit(auto_row)
    if original_count is None or per_hit is None or original_count <= 0 or per_hit <= 0:
        return
    consumers = _empowered_swing_consumers(state, original_count, cast_events)
    if not consumers:
        return
    remaining = original_count - sum(consumer.count for consumer in consumers)
    ledger = auto_row.get("damage_events")
    if not isinstance(ledger, list) or len(ledger) != original_count:
        ledger = None

    claims, kept = (_claim_swings(ledger, consumers) if ledger is not None else (None, None))
    for index, consumer in enumerate(consumers):
        if claims is None:
            swings: list[dict[str, Any]] = []
            moved = consumer.count * per_hit
        else:
            swings = claims[index]
            moved = _ledger_total(swings)
            if len(consumer.times) == consumer.count:
                consumer = consumer._replace(times=tuple(float(swing["time"]) for swing in swings))
        _author_empowered_swing_events(consumer, swings)
        row = consumer.row
        row["total_damage"] += moved
        auto_row["total_damage"] -= moved
        casts = source_casts(row) or 0
        base = row.get("detail") or f"{casts} cast{'' if casts == 1 else 's'}"
        row["detail"] = f"{base}, incl. basic attack"

    auto_row["count"] = remaining
    if kept is not None:
        auto_row["damage_events"] = kept
        auto_row["damage_per_hit"] = (auto_row["total_damage"] / remaining if remaining else 0.0)
    elif isinstance(auto_row.get("damage_events"), list):
        auto_row["damage_events"] = auto_row["damage_events"][:remaining]
    _recount_kept_crit_split(auto_row, kept, remaining, original_count)

def _recount_kept_crit_split(auto_row: dict[str, Any], kept: list[dict[str, Any]] | None, remaining: int, original_count: int,) -> None:
    if auto_row.get("num_crits") is None:
        return
    crits = (
        sum(1 for event in kept if event.get("critical_strike"))
        if kept is not None
        else round(auto_row["num_crits"] * remaining / original_count)
    )
    auto_row["num_crits"] = crits
    auto_row["num_non_crits"] = remaining - crits
    if crits == 0:
        auto_row["crit_damage_per_hit"] = None
    if crits == remaining:
        auto_row["non_crit_damage_per_hit"] = None
