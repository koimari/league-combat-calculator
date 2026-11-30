import heapq
from typing import Any

from ... import (item_effects, mana_item_schedules, manaflow_ledger, resource_events, resource_ledger,)
from ...ability_atoms import ability_field
from ..config import declared_option_default
from ..results import CastPlan
from ..state import FightState
from .cast_plan import _cast_admission_events, _CastAdmission, _resource_timeline
from .cast_schedule import _CAST_SCHEDULE_EPS
from .mana_declarations import (
    _auto_restore_decl, _auto_restore_schedule, _enlighten_decl_for, _kill_refund_decl, _kill_refund_decl_for_state,
    _manaflow_hit_identity, _manaflow_ledger_for, _manaflow_swing_rows, _mark_refund_decl, _mark_refund_decl_for_state,
    _return_denied_burst_budget, _walk_row_field,
)

def _apply_mana_resource_limits(state: FightState, plan: CastPlan) -> CastPlan:
    base_maximum = float(state.champion_stats["max_mana"])
    regen = float(state.champion_stats["resource_regen_per_second"])
    owner = str(state.resource_ledger_owner)
    ledger = resource_ledger.ResourceLedger(owner, maximum=base_maximum, current=base_maximum,)
    manaflow = _manaflow_ledger_for(state, owner)
    enlighten_decl = _enlighten_decl_for(state)

    events = _cast_admission_events(state, plan)

    admission = _CastAdmission(state, plan)
    previous_time = 0.0

    spellblade = state.item_spellblade
    mana_restore_per_proc = 0.0
    spellblade_cooldown_ready = float("-inf")
    spellblade_restore_count = 0
    if (
        spellblade is not None
        and (spellblade.mana_restore_base_ad_ratio or spellblade.mana_restore_crit_ratio)
        and state.num_auto_attacks > 0
    ):
        stats = state.champion_stats
        mana_restore_per_proc = item_effects.essence_reaver_mana_restore_per_proc(
            base_attack_damage=stats["base_attack_damage"],
            critical_strike_chance=stats["critical_strike_chance"],
            item_name=spellblade.source.item_name,
        )

    timeline = _resource_timeline(state, events, restore_producer="Catalyst of Aeons")
    enlighten_holder = "Lost Chapter"
    enlighten_level_up = 0.0
    if enlighten_decl is not None:
        unset = declared_option_default("item", enlighten_holder, "enlighten_level_up_seconds")
        enlighten_level_up = float(
            ((state.item_options or {}).get(enlighten_holder) or {}).get("enlighten_level_up_seconds", unset)
            or unset
        )
    if enlighten_decl is not None and enlighten_level_up > 0.0:
        timeline.append((enlighten_level_up, 0, -2, 0, "enlighten", enlighten_holder, 0.0),)
    auto_restore_decl = _auto_restore_decl(state)
    auto_restore_key = auto_restore_decl[0] if auto_restore_decl is not None else None
    auto_restore = auto_restore_decl[1] if auto_restore_decl is not None else None
    auto_restore_rows: list[dict[str, Any]] = []
    auto_restore_denials: list[dict[str, Any]] = []
    if auto_restore is not None:
        ordinary_times, swing_events = _auto_restore_schedule(state, plan)
        auto_restore_rows = [{"kind": "ordinary", "auto_index": index + 1} for index in range(len(ordinary_times))]
        auto_restore_rows.extend(
            {
                "kind": "swing",
                "auto_index": len(ordinary_times) + offset,
                "arming_key": swing["arming_key"],
                "burst_seconds": _walk_row_field(swing, "burst_seconds"),
                "arming_ordinal": swing["arming_ordinal"],
                "swing_index": swing["swing_index"],
            }
            for offset, swing in enumerate(swing_events, start=1)
        )
        timeline.extend((restore_time, 0, -4, row_index, "auto_restore", "", 0.0) for row_index, restore_time in enumerate(ordinary_times))
        for row_index in range(len(ordinary_times), len(auto_restore_rows)):
            swing = swing_events[row_index - len(ordinary_times)]
            if swing["time"] <= state.fight_duration_seconds + _CAST_SCHEDULE_EPS:
                timeline.append((swing["time"], 0, -4, row_index, "auto_swing_restore", "", 0.0))
    manaflow_swings = _manaflow_swing_rows(state, plan, manaflow)
    timeline.extend(
        (swing_row["time"], 0, -5, row_index, "manaflow_on_hit", "", 0.0)
        for row_index, swing_row in enumerate(manaflow_swings)
    )
    heapq.heapify(timeline)

    sequence = 0
    manaflow_hits: list[dict[str, Any]] = []
    enlighten_public: dict[str, Any] | None = None
    pending_marks: list[dict[str, Any]] = []
    mark_refunds: list[dict[str, Any]] = []
    mark_decl_public: dict[str, Any] | None = None
    mark_refund_key = _mark_refund_decl_for_state(state)
    kill_refund_key = _kill_refund_decl_for_state(state)
    while timeline:
        (cast_time, _phase, _order_index, ordinal, kind, key, restore_amount,) = heapq.heappop(timeline)
        regen_amount = max(0.0, cast_time - previous_time) * regen
        previous_time = cast_time
        if regen_amount > 0.0:
            ledger.apply(
                resource_events.ResourceEvent(
                    owner=owner,
                    operation=resource_events.OP_REGEN,
                    amount=regen_amount,
                    time=cast_time,
                    source="base regeneration",
                    sequence=sequence,
                    tier=resource_events.TIER_RESTORE,
                )
            )
            sequence += 1
        if kind == "restore":
            source = ("Catalyst of Aeons (Eternity)" if key else "Essence Reaver (Manaflow)")
            ledger.apply(
                resource_events.ResourceEvent(
                    owner=owner,
                    operation=resource_events.OP_GAIN,
                    amount=restore_amount,
                    time=cast_time,
                    source=source,
                    sequence=sequence,
                    tier=resource_events.TIER_RESTORE,
                )
            )
            sequence += 1
            continue
        if kind == "enlighten":
            enlighten_public = _schedule_enlighten(
                state,
                ledger,
                owner,
                enlighten_decl,
                level_up_time=enlighten_level_up,
                marker_time=cast_time,
                timeline=timeline,
            )
            continue
        if kind == "enlighten_tick":
            ledger.apply(
                resource_events.ResourceEvent(
                    owner=owner,
                    operation=resource_events.OP_GAIN,
                    amount=restore_amount,
                    time=cast_time,
                    source="Lost Chapter \u2014 Enlighten",
                    sequence=sequence,
                    tier=resource_events.TIER_RESTORE,
                    detail={
                        "tick": ordinal,
                        "ticks": (enlighten_decl.ticks if enlighten_decl is not None else 0),
                        "level_up_time": enlighten_level_up,
                    },
                )
            )
            sequence += 1
            continue
        if kind == "manaflow_on_hit" and manaflow is not None:
            swing_row = manaflow_swings[ordinal]
            arming_key = swing_row["arming_key"]
            if arming_key is not None:
                fired = admission.accepted_ordinals.get(arming_key, set())
                if swing_row["arming_ordinal"] not in fired:
                    continue
            hit_receipt, manaflow_event = manaflow.hit(
                time=cast_time,
                hit_identity=f"auto:{swing_row['auto_index']}",
                target_kind=state.target_class,
                trigger=manaflow_ledger.TRIGGER_BASIC_ATTACK,
                sequence=sequence,
            )
            sequence += 1
            manaflow_hits.append(hit_receipt)
            if manaflow_event is not None:
                ledger.apply(manaflow_event)
                sequence += 1
            continue
        if kind in ("auto_restore", "auto_swing_restore"):
            row = auto_restore_rows[ordinal]
            if row["kind"] == "swing":
                arming = admission.accepted_ordinals.get(row["arming_key"], set())
                if row["arming_ordinal"] not in arming:
                    auto_restore_denials.append(
                        {
                            "time": cast_time,
                            "source": auto_restore["source"],
                            "accepted": False,
                            "reason": "arming_cast_denied",
                            "arming_slot": row["arming_key"],
                            "arming_ordinal": row["arming_ordinal"] + 1,
                            "swing_index": row["swing_index"],
                        }
                    )
                    if row["swing_index"] == 1:
                        _return_denied_burst_budget(state, plan, auto_restore_rows, row, timeline=timeline,)
                    continue
            detail: dict[str, Any] = {"slot": auto_restore_key, "auto_index": row["auto_index"], "kind": row["kind"]}
            if row["kind"] == "swing":
                detail["arming_slot"] = row["arming_key"]
                detail["arming_ordinal"] = row["arming_ordinal"] + 1
                detail["swing_index"] = row["swing_index"]
            ledger.apply(
                resource_events.ResourceEvent(
                    owner=owner,
                    operation=resource_events.OP_GAIN,
                    amount=auto_restore["amount"],
                    time=cast_time,
                    source=auto_restore["source"],
                    sequence=sequence,
                    tier=resource_events.TIER_RESTORE,
                    atoms=auto_restore["atoms"],
                    detail=detail,
                )
            )
            sequence += 1
            continue
        info = state.ability_damages[key]
        if admission.recast_parent_denied(info, ordinal):
            admission.omit(key)
            continue
        cost = float(ability_field(info, "resource_cost"))
        if (cost > 0.0 and state.actualizer_active_until > cast_time + _CAST_SCHEDULE_EPS):
            cost *= state.actualizer_resource_cost_multiplier
        spend = ledger.apply(
            resource_events.ResourceEvent(
                owner=owner,
                operation=resource_events.OP_SPEND,
                amount=cost,
                time=cast_time,
                source=f"ability {key} cast",
                sequence=sequence,
                tier=resource_events.TIER_CAST,
                detail={"slot": key, "ordinal": ordinal + 1},
            )
        )
        sequence += 1
        if not spend.accepted:
            admission.omit(key)
            continue
        before = spend.current_before
        remaining = spend.current_after
        admission.spent += cost

        restored = admission.restore_for(info)
        if restored > 0.0:
            restored_receipt = ledger.apply(
                resource_events.ResourceEvent(
                    owner=owner,
                    operation=resource_events.OP_GAIN,
                    amount=restored,
                    time=cast_time,
                    source=f"ability {key} restore",
                    sequence=sequence,
                    tier=resource_events.TIER_RESTORE,
                )
            )
            sequence += 1
            remaining = restored_receipt.current_after
        accepted_ordinal = admission.accept(
            key,
            ordinal,
            cast_time,
            resource_before=before,
            resource_restored=restored,
            resource_after=remaining,
        )

        if manaflow is not None:
            identity = _manaflow_hit_identity(key, accepted_ordinal, info)
            hit_receipt, manaflow_event = manaflow.hit(
                time=cast_time,
                hit_identity=identity,
                target_kind=state.target_class,
                sequence=sequence,
            )
            sequence += 1
            manaflow_hits.append(hit_receipt)
            if manaflow_event is not None:
                ledger.apply(manaflow_event)
                sequence += 1

        mark_refund = _mark_refund_decl(info) if key == mark_refund_key else None
        kill_refund = _kill_refund_decl(info) if key == kill_refund_key else None
        if pending_marks:
            while (pending_marks and cast_time - pending_marks[0]["time"] > pending_marks[0]["window_seconds"] + _CAST_SCHEDULE_EPS):
                expired = pending_marks.pop(0)
                expired["accepted"] = False
                expired["reason"] = "mark_expired"
                expired["detonating_slot"] = None
                expired["detonating_ordinal"] = None
                expired["detonating_cost"] = 0.0
                expired["refund_amount"] = 0.0
                expired["refund_time"] = None
            if pending_marks:
                consumed = pending_marks.pop(0)
                refund_amount = consumed["flat"] + cost
                consumed["accepted"] = True
                consumed["reason"] = "applied"
                consumed["detonating_slot"] = key
                consumed["detonating_ordinal"] = ordinal + 1
                consumed["detonating_cost"] = cost
                consumed["refund_amount"] = refund_amount
                consumed["refund_time"] = cast_time
                ledger.apply(
                    resource_events.ResourceEvent(
                        owner=owner,
                        operation=resource_events.OP_GAIN,
                        amount=refund_amount,
                        time=cast_time,
                        source=consumed["source"],
                        sequence=sequence,
                        tier=resource_events.TIER_RESTORE,
                        atoms=consumed["atoms"],
                        detail={
                            "mark_slot": consumed["mark_slot"],
                            "mark_ordinal": consumed["mark_ordinal"],
                            "detonating_slot": key,
                            "detonating_ordinal": ordinal + 1,
                            "detonating_cost": cost,
                            "flat": consumed["flat"],
                        },
                    )
                )
                sequence += 1
        if mark_refund is not None:
            if mark_decl_public is None:
                mark_decl_public = {
                    "flat": mark_refund["flat"],
                    "window_seconds": mark_refund["window_seconds"],
                    "source": mark_refund["source"],
                    "atoms": [list(atom) for atom in mark_refund["atoms"]],
                    "detonation": mark_refund["detonation"],
                }
            mark_row: dict[str, Any] = {
                "time": cast_time,
                "source": mark_refund["source"],
                "flat": mark_refund["flat"],
                "window_seconds": mark_refund["window_seconds"],
                "atoms": [list(atom) for atom in mark_refund["atoms"]],
                "accepted": False,
                "reason": ("basic_attack_detonation" if mark_refund["detonation"] == "basic_attack" else "armed"),
                "mark_slot": key,
                "mark_ordinal": ordinal + 1,
                "detonating_slot": None,
                "detonating_ordinal": None,
                "detonating_cost": 0.0,
                "refund_amount": 0.0,
                "refund_time": None,
            }
            mark_refunds.append(mark_row)
            if mark_refund["detonation"] == "ability":
                pending_marks.append(mark_row)

        if key == kill_refund_key and kill_refund is not None:
            ledger.apply(
                resource_events.ResourceEvent(
                    owner=owner,
                    operation=resource_events.OP_GAIN,
                    amount=kill_refund["flat"],
                    time=cast_time,
                    source=kill_refund["source"],
                    sequence=sequence,
                    tier=resource_events.TIER_RESTORE,
                    atoms=kill_refund["atoms"],
                    detail={"slot": key, "ordinal": ordinal + 1},
                )
            )
            sequence += 1

        if (mana_restore_per_proc > 0.0 and spellblade is not None and spellblade_restore_count < state.num_auto_attacks):
            proc_time = (max(cast_time, spellblade_cooldown_ready) + spellblade.weave_delay)
            spellblade_cooldown_ready = proc_time + spellblade.cooldown
            if proc_time <= state.fight_duration_seconds + _CAST_SCHEDULE_EPS:
                heapq.heappush(timeline, (proc_time, 0, -1, spellblade_restore_count, "restore", "", mana_restore_per_proc,),)
                spellblade_restore_count += 1

    for mark in pending_marks:
        if not mark["accepted"]:
            expiry = mark["time"] + _walk_row_field(mark, "window_seconds")
            closed = expiry < state.fight_duration_seconds + _CAST_SCHEDULE_EPS
            mark["reason"] = "mark_expired" if closed else "mark_undetonated"

    auto_restore_section: dict[str, Any] | None = None
    if auto_restore is not None:
        auto_restore_section = {
            "declaration": {
                "amount": auto_restore["amount"],
                "source": auto_restore["source"],
                "atoms": [list(atom) for atom in auto_restore["atoms"]],
            },
            "denials": auto_restore_denials,
        }
    mark_refunds_section: dict[str, Any] | None = None
    if mark_decl_public is not None:
        mark_refunds_section = {"declaration": mark_decl_public, "marks": mark_refunds}

    catalyst_section: dict[str, Any] | None = None
    if item_effects.has_item(state.items, "Catalyst of Aeons"):
        declaration = item_effects.catalyst_eternity_declaration()
        heal_rows = mana_item_schedules.catalyst_eternity_heal_schedule(
            ledger.receipts(),
            heal_ratio=declaration["mana_spent_heal_ratio"],
            cap_per_cast=declaration["mana_spent_heal_cap_per_cast"],
            cap_per_second=declaration["mana_spent_heal_cap_per_second"],
        )
        catalyst_section = {"declaration": declaration, "heals": [row.public() for row in heal_rows]}
    return admission.cast_plan(
        resource_remaining=ledger.account.current,
        resource_ledger=_resource_ledger_public(
            ledger,
            manaflow,
            manaflow_hits,
            enlighten_public,
            auto_restore=auto_restore_section,
            mark_refunds=mark_refunds_section,
            catalyst=catalyst_section,
        ),
    )

def _schedule_enlighten(
    state: FightState,
    ledger: resource_ledger.ResourceLedger,
    owner: str,
    declaration: mana_item_schedules.EnlightenDeclaration | None,
    *,
    level_up_time: float,
    marker_time: float,
    timeline: list[tuple[float, int, int, int, str, str, float]],
) -> dict[str, Any]:
    if declaration is None:
        return {"triggered": False, "reason": "no_declaration", "level_up_time": level_up_time, "ticks_total": 0, "ticks_within_window": 0}
    if marker_time > state.fight_duration_seconds + _CAST_SCHEDULE_EPS:
        return {
            "declaration": declaration.public(),
            "triggered": False,
            "reason": "outside_fight_window",
            "level_up_time": level_up_time,
            "ticks_total": declaration.ticks,
            "ticks_within_window": 0,
        }
    ticks = mana_item_schedules.enlighten_schedule(
        level_up_time=level_up_time,
        maximum_mana=ledger.account.maximum,
        declaration=declaration,
        sequence=0,
        owner=owner,
    )
    within_window = 0
    for tick in ticks:
        if tick.time > state.fight_duration_seconds + _CAST_SCHEDULE_EPS:
            continue
        within_window += 1
        heapq.heappush(
            timeline,
            (tick.time, 0, -3, int(_walk_row_field(tick.detail, "tick")), "enlighten_tick", "Lost Chapter", tick.amount,),
        )
    return {
        "declaration": declaration.public(),
        "triggered": True,
        "reason": "level_up_restore_scheduled",
        "level_up_time": level_up_time,
        "maximum_mana_at_level_up": round(ledger.account.maximum, 6),
        "ticks_total": declaration.ticks,
        "ticks_within_window": within_window,
    }

def _resource_ledger_public(
    ledger: resource_ledger.ResourceLedger,
    manaflow: manaflow_ledger.ManaflowLedger | None,
    manaflow_hits: list[dict[str, Any]],
    enlighten_public: dict[str, Any] | None,
    *,
    auto_restore: dict[str, Any] | None = None,
    mark_refunds: dict[str, Any] | None = None,
    catalyst: dict[str, Any] | None = None,
) -> dict[str, Any]:
    account = ledger.account
    section: dict[str, Any] = {
        "contract": "resource_ledger_v1",
        "owner": account.owner,
        "kind": account.kind,
        "opening_maximum": round(account.base_maximum, 6),
        "opening_current": round(account.base_maximum, 6),
        "closing_maximum": round(account.maximum, 6),
        "closing_current": round(account.current, 6),
        "base_maximum": round(account.base_maximum, 6),
        "bonus_maximum": round(account.bonus_maximum, 6),
        "receipts": [receipt.public() for receipt in ledger.receipts()],
    }
    if manaflow is not None:
        section["manaflow"] = {
            "declaration": manaflow.declaration.public(),
            "authored_bonus_mana": round(
                manaflow.bonus_total
                - sum(float(_walk_row_field(hit, "bonus_delta")) for hit in manaflow_hits),
                6,
            ),
            "hits": manaflow_hits,
            "use_count": manaflow.use_count,
            "bonus_total": round(manaflow.bonus_total, 6),
            "stored_charges": manaflow.stored_charges,
        }
    if enlighten_public is not None:
        section["enlighten"] = enlighten_public
    if auto_restore is not None:
        section["auto_restore"] = auto_restore
    if mark_refunds is not None:
        section["mark_refunds"] = mark_refunds
    if catalyst is not None:
        section["catalyst"] = catalyst
    return section
