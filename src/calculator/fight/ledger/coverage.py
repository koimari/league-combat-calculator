import math
from collections.abc import Iterable, Mapping, Sequence
from typing import Any, NamedTuple

from ... import item_effects
from ...ability_atoms import ability_field, ability_payload
from ...interpreters import ally_packet, threshold_defense
from ...item_behavior import PacketKind, PacketTrigger, Recipients
from ...survival.actions import event_timestamp
from ...trigger_stream import Stream, authored_triggers
from ..state import FightState
from .breakdown import source_casts, source_damage_events, source_total_damage

def _event_timeline_coverage(
    breakdown: Mapping[str, Any],
    ability_damages: dict[str, dict[str, Any]],
    cast_order: list[str],
    *,
    num_auto_attacks: int = 0,
    lean: bool = False,
) -> dict[str, Any]:
    exact: list[str] = []
    coarse: list[str] = []
    cast_keys = set(cast_order)
    for key, entry in breakdown.items():
        if entry.get("withheld_reason"):
            coarse.append(key)
            continue
        if entry.get("informational"):
            continue
        row_total = source_total_damage(entry)
        if row_total is None or row_total <= 0:
            continue
        damage_events = source_damage_events(entry)
        event_total = None
        has_boundary = False
        if isinstance(damage_events, list) and damage_events:
            event_total = 0.0
            for event in damage_events:
                event_total += float(event["damage"])
                if (not has_boundary and isinstance(event, dict) and event.get("event_precision") == "cast_boundary"):
                    has_boundary = True
        if has_boundary:
            coarse.append(key)
            continue
        if event_total is not None and math.isclose(event_total, row_total, rel_tol=1e-9, abs_tol=1e-6,):
            exact.append(key)
            continue
        entry_casts = source_casts(entry)
        if key in cast_keys and entry_casts is not None and entry_casts > 0:
            info = ability_payload(ability_damages, key)
            if float(ability_field(info, "dot_duration")) > 0:
                coarse.append(key)
            else:
                exact.append(key)
            continue
        coarse.append(key)
    complete = not coarse
    coupled_auto_sources = {
        key
        for key, info in ability_damages.items()
        if info.get("requires_auto_timeline_coupling")
        and num_auto_attacks > 0
        and key in breakdown
        and (coupled_casts := source_casts(breakdown[key])) is not None
        and coupled_casts > 0
    }
    if lean:
        if coupled_auto_sources:
            return {
                "complete": False,
                "exact_sources": list(set(exact) - coupled_auto_sources),
                "coarse_sources": list(set(coarse) | coupled_auto_sources),
            }
        return {"complete": complete, "exact_sources": exact, "coarse_sources": coarse}
    coverage = {
        "complete": complete,
        "certification": ("event_order_certified" if complete else "partial_event_order"),
        "exact_sources": sorted(exact),
        "coarse_sources": sorted(coarse),
        "note": (
            "Every active damage source has authored event or cast-boundary order."
            if complete
            else (f"{len(coarse)} active damage source" f"{' uses' if len(coarse) == 1 else 's use'} coarse phase ordering.")
        ),
    }
    if coupled_auto_sources:
        coverage["complete"] = False
        coverage["certification"] = "partial_event_order"
        coverage["exact_sources"] = sorted(set(coverage["exact_sources"]) - coupled_auto_sources)
        coverage["coarse_sources"] = sorted(set(coverage["coarse_sources"]) | coupled_auto_sources)
        names = ", ".join(sorted(coupled_auto_sources))
        coverage["note"] = (
            f"{names} modifies attacks on the ambient auto stream; its bonus "
            "damage is included, but per-hit auto coupling is not yet "
            "event-order certified."
        )
    return coverage

def _control_armed_holder_shields(items: Iterable[dict[str, Any]],) -> tuple[ally_packet.AllyPacketSlot, ...]:
    return tuple(
        slot
        for slots in ally_packet.resolve_slots([item_effects.resolved_item_name(item) for item in items]).values()
        for slot in slots
        if slot.trigger is PacketTrigger.CROWD_CONTROL
        and slot.emits(PacketKind.SHIELD, Recipients.SELF)
    )

class ControlArming(NamedTuple):
    complete: bool
    source: str
    note: str
    armed_by: str

def _control_armed_event_coverage(
    items: list[dict[str, Any]],
    damage_events: list[dict[str, Any]],
    control_events: list[dict[str, Any]] | None = None,
    *,
    is_melee: bool = False,
) -> ControlArming:
    rows = [row for row in (*damage_events, *(control_events or ())) if isinstance(row, Mapping)]
    ledger = {"damage_events": rows}
    armed_by = ""
    for slot in _control_armed_holder_shields(items):
        rule = slot.control_arming
        for row in rows:
            branch = rule.match(row, is_melee=is_melee)
            if branch and not armed_by:
                armed_by = (
                    f"{slot.owner} — "
                    f"{slot.producer.value.replace('_', ' ').title()} armed by "
                    f"{row.get('source') or row.get('source_key')} ({branch}) at "
                    f"{round(event_timestamp(row), 3)}s"
                )
                break
        unreviewed = [
            trigger
            for trigger in authored_triggers(ledger, streams=frozenset({Stream.DAMAGE}), holder=slot.owner,)
            if trigger.is_ability and not trigger.cc_reviewed
        ]
        if not unreviewed:
            continue
        return ControlArming(
            False,
            slot.rule.mechanic_id.replace(".", "_"),
            f"{slot.owner}'s {slot.producer.value.replace('_', ' ').title()} "
            "arms on an authored immobilize/slow, and "
            f"{sorted({str(trigger.source_key) for trigger in unreviewed})} "
            "reached the ledger with no reviewed crowd-control state.",
            armed_by,
        )
    return ControlArming(True, "", "", armed_by)

def _resolve_timeline_coverage(
    state: FightState,
    items: list[dict[str, Any]],
    damage_events: Sequence[Any],
    control_events: Sequence[Any],
    shield_outcome: Mapping[str, Any],
    *,
    threshold_health_heal: float,
    score_only: bool,
) -> dict[str, Any]:
    coverage = _event_timeline_coverage(
        state.breakdown,
        state.ability_damages,
        state.cast_order,
        num_auto_attacks=state.num_auto_attacks,
        lean=score_only,
    )
    arming = _control_armed_event_coverage(items, damage_events, control_events, is_melee=bool(state.is_melee),)
    if arming.armed_by:
        coverage["control_armed_by"] = arming.armed_by
    if not arming.complete:
        coverage["complete"] = False
        coverage["certification"] = "partial_event_order"
        coverage["coarse_sources"] = sorted(set(coverage["coarse_sources"]) | {arming.source})
        coverage["note"] = arming.note
    if (
        threshold_health_heal > 0
        and shield_outcome["threshold_health_triggered"]
        and not shield_outcome["threshold_health_cadence_certified"]
    ):
        coverage["complete"] = False
        coverage["certification"] = "partial_event_order"
        coverage["coarse_sources"] = sorted(set(coverage["coarse_sources"]) | {threshold_defense.threshold_health_coverage_source()})
        coverage["note"] = (
            f"{threshold_defense.threshold_health_owner()}'s sourced total "
            "healing is spread over its window; its declaration authors no "
            "heal tick cadence to certify that timing against."
        )
    return coverage
