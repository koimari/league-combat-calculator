from __future__ import annotations

from collections.abc import Iterable, Mapping, MutableMapping
from typing import Any

from ..breakdown_row import breakdown_total_damage
from ..composed_event_row import row_target, row_time
from ..heal_event_row import healed_amount, healed_time
from ..item_behavior import PacketKind
from ..program.views import receipt as _receipt_view
from ..program.walk import ObjectiveFold
from ..survival import BARRIER_GRANT_KINDS, TransitionRank, action_key
from .records import SECONDARY_TARGETING_KINDS, Ledgers, Roster, Walked
from .utility import _utility_outcome_receipt

def _annotate_overheal(healing_events: Iterable[MutableMapping[str, Any]]) -> None:
    for event in healing_events:
        if event.get("overheal") is not None:
            continue
        amount = healed_amount(event)
        event["overheal"] = max(0.0, float(event.get("reduced_amount", amount)) - float(event.get("applied_amount", amount)),)

def _target_allocation_receipt(
    public_events: Iterable[Mapping[str, Any]],
    target_count: int,
    breakdown_rows: Iterable[Mapping[str, Any]] = (),
) -> dict[str, Any]:
    rows = [event.get("targeting") for event in public_events if isinstance(event.get("targeting"), Mapping)]
    rows.extend(row.get("targeting") for row in breakdown_rows if isinstance(row.get("targeting"), Mapping))
    for row in breakdown_rows:
        sources = row.get("sources")
        if not isinstance(sources, list):
            continue
        rows.extend(
            source.get("targeting")
            for source in sources
            if isinstance(source, Mapping)
            and isinstance(source.get("targeting"), Mapping)
        )
    secondary = [row for row in rows if str(row.get("kind", "")) in SECONDARY_TARGETING_KINDS]
    missing = [row for row in secondary if row.get("allocated_target_index") is None]
    return {
        "contract": "ordered_roster_target_allocation_v1",
        "target_count": max(0, int(target_count)),
        "secondary_packet_count": len(secondary),
        "allocated_secondary_packet_count": len(secondary) - len(missing),
        "complete": not missing,
        "policy": "roster_index_from_engine_targeting" if secondary else "none",
        "unallocated_reasons": (["secondary packet is missing allocated_target_index"] if missing else []),
    }

def _published_support_phase(event: Mapping[str, Any]) -> TransitionRank:
    return (TransitionRank.BARRIER_GRANT if event.get("kind") in BARRIER_GRANT_KINDS else TransitionRank.RECOVERY)

SELF_SHIELD_CARRIER_DENIAL = "self_shield_carrier_skipped"

def _self_shield_carrier_denials(
    support_events: Iterable[Mapping[str, Any]],
    damage_events: Iterable[Mapping[str, Any]],
) -> list[dict[str, Any]]:
    ordered_damage = [event for event in damage_events if isinstance(event, Mapping) and event.get("attacker")]
    skipped_by_id = {
        str(event.get("_event_id", "")): event
        for event in ordered_damage
        if event.get("skipped_reason") and event.get("_event_id")
    }
    ability_packets: dict[str, list[Mapping[str, Any]]] = {}
    for event in ordered_damage:
        if event.get("is_ability") and event.get("skipped_reason") != "outside_window":
            ability_packets.setdefault(str(event["attacker"]), []).append(event)
    for packets in ability_packets.values():
        packets.sort(key=row_time)

    denials: list[dict[str, Any]] = []
    for rider in support_events:
        if not isinstance(rider, Mapping) or not rider.get("_self_shield_rider"):
            continue
        if rider.get("skipped_reason") != "trigger_event_skipped":
            continue
        carrier_id = str(rider.get("_trigger_event_id", ""))
        carrier = skipped_by_id.get(carrier_id)
        if carrier is None:
            continue
        holder = str(rider.get("attacker", ""))
        carrier_time = row_time(carrier)
        candidates = [event for event in ability_packets.get(holder, ()) if row_time(event) >= carrier_time]
        if not candidates or any(not event.get("skipped_reason") for event in candidates):
            continue
        last_candidate = candidates[-1]
        denials.append(
            {
                "time": round(carrier_time, 3),
                "kind": PacketKind.ITEM_DENIAL.value,
                "source": str(rider.get("source", "")),
                "reason": SELF_SHIELD_CARRIER_DENIAL,
                "attacker": holder,
                "target": str(rider.get("target", holder)),
                "event_id": str(rider.get("_event_id", "")),
                "carrier_event_id": carrier_id,
                "carrier_skipped_reason": str(carrier.get("skipped_reason", "")),
                "last_candidate_event_id": str(last_candidate.get("_event_id", "")),
                "last_candidate_skipped_reason": str(last_candidate.get("skipped_reason", "")),
                "withheld_amount": round(float(rider.get("amount", 0.0) or 0.0), 3),
            }
        )
    return denials

def _compose_receipt(focus_id: str, roster: Roster, ledgers: Ledgers, walked: Walked) -> dict[str, Any]:
    focus_row = next((row for row in walked.public_breakdown if row["participant_id"] == focus_id), None,)
    focus_support = sum(
        float(event.get("applied_amount", 0.0))
        for events in ledgers.support_effects.values()
        for event in events
        if event.get("attacker") == focus_id
    )
    focus_healing = sum(float(event.get("applied_amount", 0.0)) for event in ledgers.healing.get(focus_id, []))
    public_events = sorted(
        (event for events in ledgers.outgoing.values() for event in events),
        key=lambda event: event.get("_sk")
        or action_key(
            row_time(event),
            (TransitionRank.REACTIVE if event.get("_reactive") else TransitionRank.DAMAGE),
            row_target(event),
            event,
        ),
    )
    public_healing_events = sorted(
        (event for events in ledgers.healing.values() for event in events),
        key=lambda event: event.get("_sk")
        or action_key(healed_time(event), TransitionRank.RECOVERY, str(event.get("attacker", "")), event,),
    )
    _annotate_overheal(public_healing_events)
    public_support_events = sorted(
        (event for events in ledgers.support_effects.values() for event in events),
        key=lambda event: (
            float(event.get("time", 0.0)),
            _published_support_phase(event),
            str(event.get("target", "")),
            str(event.get("attacker", "")),
            str(event.get("_event_id", "")),
        ),
    )
    ledgers.item_denial_receipts.extend(_self_shield_carrier_denials(public_support_events, public_events))
    support_by_actor = {
        actor.participant_id: [event for event in public_support_events if event.get("attacker") == actor.participant_id]
        for actor in roster.all_actors
    }
    outgoing_by_actor = {
        actor.participant_id: [event for event in public_events if event.get("attacker") == actor.participant_id]
        for actor in roster.all_actors
    }
    utility_by_actor = {
        actor.participant_id: _utility_outcome_receipt(
            actor,
            support_by_actor[actor.participant_id],
            outgoing_by_actor[actor.participant_id],
        )
        for actor in roster.all_actors
    }
    objective = ObjectiveFold(
        main_team_damage_before_death=sum(row["total_damage"] for row in walked.public_breakdown if row["team"] in {"main", "ally"}),
        enemy_team_damage_before_death=sum(row["total_damage"] for row in walked.public_breakdown if row["team"] == "enemy"),
        surviving_main_team=sum(
            1
            for actor in roster.all_actors
            if actor.team in {"main", "ally"}
            and walked.survival[actor.participant_id]["survived_window"]
        ),
        focus_damage_before_death=(float(breakdown_total_damage(focus_row)) if focus_row else 0.0),
        focus_support_value=focus_support,
        focus_healing=focus_healing,
        main_team_effective_health=sum(
            float(walked.survival[actor.participant_id]["effective_health"])
            for actor in roster.all_actors
            if actor.team in {"main", "ally"}
        ),
        enemy_team_effective_health=sum(
            float(walked.survival[actor.participant_id]["effective_health"])
            for actor in roster.all_actors
            if actor.team == "enemy"
        ),
        total_support_value=sum(walked.support_by_attacker.values()),
        total_healing_reduced=sum(float(state["healing_reduced"]) for state in walked.survival.values()),
    )
    return _receipt_view.receipt(
        walked.program,
        walked.result.projected(
            damage_events=public_events,
            healing_events=public_healing_events,
            support_events=public_support_events,
            utility_by_actor=utility_by_actor,
            target_allocation=_target_allocation_receipt(public_events, len(roster.enemy_actors), walked.public_breakdown),
            item_denial_receipts=ledgers.item_denial_receipts,
            objective=objective,
        ),
    )
