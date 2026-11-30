from collections.abc import Mapping
from operator import itemgetter
from typing import Any

from ...ability_atoms import ability_field, ability_payload
from ...cast_event_row import cast_slot
from ...cast_event_row import cast_time as cast_event_time
from ..cast_control_marker import _declared_cc_marker, _entry_control_scope
from .breakdown import (source_casts, source_hit_count, source_total_damage, source_total_raw,)
from .event_rows import (
    _AUTO_EVENT_FIELDS, _EVENT_PHASE_ORDER, _NO_EVENT_FIELDS, _VAMP_SOURCE_PREFIXES, _damage_event_row, _row_damage_parts,
    _row_declaration_share,
)

def _ordered_damage_events(
    breakdown: Mapping[str, Any],
    ability_damages: dict[str, dict[str, Any]],
    cast_order: list[str],
    *,
    cast_events: list[dict[str, Any]] | None = None,
    light: bool = False,
    lean: bool = False,
    roster_target_index: int | None = None,
) -> list[Any]:
    events: list[Any] = []
    sequence = 0
    typed_totals = {"physical": 0.0, "magic": 0.0, "true": 0.0}

    def add(
        source_key: str,
        damage_type: str,
        damage: float,
        *,
        time: float,
        ordinal: int,
        phase: str,
        fields: Mapping[str, Any] = _NO_EVENT_FIELDS,
    ) -> None:
        nonlocal sequence
        if damage <= 0 or damage_type not in {"physical", "magic", "true"}:
            return
        typed_totals[damage_type] += damage
        events.append(
            _damage_event_row(
                light,
                lean,
                source_key,
                damage_type,
                damage=damage,
                time=time,
                sequence=sequence,
                order_value=float(sequence),
                phase=phase,
                ordinal=ordinal,
                fields=fields,
                is_ability=source_key in cast_order,
                vamp_source=source_key.startswith(_VAMP_SOURCE_PREFIXES),
                shield_events=None,
            )
        )
        sequence += 1

    def add_declared_events(source_key: str, entry: Mapping[str, Any], *, default_phase: str,) -> bool:
        nonlocal sequence
        declared_events = entry.get("damage_events")
        if not isinstance(declared_events, list):
            return False
        phase = str(entry.get("event_phase", default_phase))
        if phase not in _EVENT_PHASE_ORDER:
            phase = default_phase
        is_ability_source = source_key in cast_order
        vamp_source = source_key.startswith(_VAMP_SOURCE_PREFIXES)
        shield_events = entry.get("self_shield_events")
        if not isinstance(shield_events, list):
            shield_events = None
        entry_facts = {fact: True for fact in ("skillshot", "area_damage", "cast_while_disabled") if bool(entry.get(fact))}
        for ordinal, event in enumerate(declared_events, start=1):
            if not isinstance(event, dict):
                continue
            damage = float(event["damage"])
            damage_type = str(event["damage_type"])
            if damage <= 0 or damage_type not in {"physical", "magic", "true"}:
                continue
            order = event.get("timeline_order")
            typed_totals[damage_type] += damage
            events_append(
                _damage_event_row(
                    light,
                    lean,
                    source_key,
                    damage_type,
                    damage=damage,
                    time=float(event["time"]),
                    sequence=sequence,
                    order_value=float(sequence) if order is None else float(order),
                    phase=phase,
                    ordinal=ordinal,
                    fields=event if not entry_facts else {**entry_facts, **event},
                    is_ability=is_ability_source,
                    vamp_source=vamp_source,
                    shield_events=shield_events,
                )
            )
            sequence += 1
        return True

    events_append = events.append
    timeline_by_slot: dict[str, list[dict[str, Any]]] | None = None

    last_ability_time = 0.0
    for key in cast_order:
        entry = breakdown.get(key)
        if not entry or entry.get("informational"):
            continue
        casts = source_casts(entry)
        if casts is None or casts <= 0:
            continue
        if add_declared_events(key, entry, default_phase="ability"):
            continue
        if timeline_by_slot is None:
            timeline_by_slot = {}
            for cast_event in cast_events or []:
                timeline_by_slot.setdefault(cast_slot(cast_event), []).append(cast_event)
        slot_timeline = timeline_by_slot.get(key, [])
        info = ability_payload(ability_damages, key)
        instances = max(1, int(ability_field(info, "cast_instances")))
        raw_total = source_total_raw(entry)
        authored_parts = tuple(ability_field(info, "parts"))
        cc_scope = _entry_control_scope(info)
        cc_part = next(
            (
                part
                for part in authored_parts
                if part.cc_kind is not None
                and (cc_scope is None or roster_target_index is None or cc_scope.reaches(roster_target_index))
            ),
            None,
        )
        cc_damage_type = cc_part.damage_type if cc_part is not None else None
        cc_fields: dict[str, Any] = {}
        if cc_part is not None:
            durations = [float(part.cc_duration) for part in authored_parts if part.cc_duration > 0.0]
            atoms = tuple(atom for part in authored_parts for atom in part.control_source_atoms if isinstance(atom, Mapping))
            cc_fields = {
                "cc_kind": str(cc_part.cc_kind),
                **({"cc_duration": max(durations)} if durations else {}),
                **({"control_source_atoms": atoms} if atoms else {}),
            }
        cast_fields = {
            **(_declared_cc_marker(info, roster_target_index=roster_target_index) if info.get("empowers_next_auto") else {}),
            "basic_attack": bool(entry.get("basic_attack")),
            "cc_reviewed": bool(info.get("cc_reviewed")),
            "skillshot": bool(entry.get("skillshot")),
            "area_damage": bool(entry.get("area_damage")),
            "cast_while_disabled": bool(entry.get("cast_while_disabled")),
            "raw_damage": (raw_total / (casts * instances) if raw_total is not None and raw_total > 0.0 else None),
        }
        for cast_index in range(casts):
            cast_time = (cast_event_time(slot_timeline[cast_index]) if cast_index < len(slot_timeline) else 0.0)
            last_ability_time = max(last_ability_time, cast_time)
            for dtype, amount in _row_damage_parts(entry):
                per_instance = amount / (casts * instances)
                for instance_index in range(instances):
                    add(
                        key,
                        dtype,
                        per_instance,
                        time=cast_time,
                        ordinal=cast_index * instances + instance_index + 1,
                        phase="ability",
                        fields=(cast_fields if dtype != cc_damage_type else {**cast_fields, **cc_fields}),
                    )

    auto = breakdown.get("auto_attacks")
    if (auto and not auto.get("informational") and not add_declared_events("auto_attacks", auto, default_phase="auto")):
        counted = source_hit_count(auto)
        hits = 1 if counted is None else max(1, counted)
        for dtype, amount in _row_damage_parts(auto):
            for hit_index in range(hits):
                add(
                    "auto_attacks",
                    dtype,
                    amount / hits,
                    time=last_ability_time,
                    ordinal=hit_index + 1,
                    phase="auto",
                    fields=_AUTO_EVENT_FIELDS,
                )

    skipped = set(cast_order) | {"auto_attacks", "execute"}
    untyped: list[tuple[str, float]] = []
    for key, entry in breakdown.items():
        if key in skipped or entry.get("informational"):
            continue
        if add_declared_events(key, entry, default_phase="effect"):
            continue
        parts = _row_damage_parts(entry)
        if parts:
            row_total = sum(amount for _, amount in parts)
            for dtype, amount in parts:
                add(
                    key,
                    dtype,
                    amount,
                    time=last_ability_time,
                    ordinal=1,
                    phase="effect",
                    fields={
                        "declared": _row_declaration_share(entry.get("declared"), amount, row_total),
                        "skillshot": bool(entry.get("skillshot")),
                        "area_damage": bool(entry.get("area_damage")),
                        "cast_while_disabled": bool(entry.get("cast_while_disabled")),
                    },
                )
        else:
            damage = source_total_damage(entry)
            if damage is not None and damage > 0:
                untyped.append((key, damage))

    distribution_totals = tuple(typed_totals.items())
    typed_total = (typed_totals["physical"] + typed_totals["magic"] + typed_totals["true"])
    if typed_total > 0:
        for key, damage in untyped:
            for dtype, typed_damage in distribution_totals:
                if typed_damage > 0:
                    add(key, dtype, damage * typed_damage / typed_total, time=last_ability_time, ordinal=1, phase="amplifier",)

    events.sort(key=itemgetter(0) if light else itemgetter("_lk"))
    return events
