from collections.abc import Callable, Mapping, Sequence
from dataclasses import replace
from typing import Any

from ...ability_atoms import ability_field
from ...ability_spec import DamagePart
from ...champions import get_champion_cast_echo
from ...champions.armed_procs import declared_rule, stack_levels_for_casts
from ...champions.cast_echo import echoed_casts
from ...control_spec import IMMOBILIZING_CC_KINDS, ControlEvent
from ...trigger_stream import is_immobilizing_event
from ..autos.swing_schedule import (_auto_attack_timestamps, _prepare_hail_attack_schedule, _prepare_lethal_tempo_attack_schedule,)
from ..cast_control_marker import _entry_control_scope
from ..results import CastPlan, CastPricing, RotationResult
from ..setup.target_debuffs import _ability_mr, _make_shred_ramp
from ..stacks.rengar import _build_ferocity_timeline
from ..state import FightState, _crit_profile
from .burst_autos import _apply_empowered_burst_autos, _resolve_scheduled_auto_rides
from .cast_parts import _apply_post_hit_proc, _evaluate_cast_parts
from .cast_plan import _resolve_cast_plan
from .cast_schedule import (
    _CAST_SCHEDULE_EPS, CooldownRefunds, _disclose_ultimate_cast_rule, _schedule_shared_casts, declares_swing_cooldown_refund,
)
from .cast_slot import (_apply_ability_item_on_hits, _apply_slot_target_debuff, _author_control_events, _forced_swing_parts,)
from .resource_admission import _apply_resource_limits
from .stack_timeline import _build_stack_timeline

def _graded_parts(
    parts: tuple[DamagePart, ...],
    grades_at: Callable[[float], Mapping[str, str]],
    cast_time: float,
    delay_seconds: float = 0.0,
) -> tuple[DamagePart, ...]:
    graded = []
    for part in parts:
        offset = (part.time_offset or 0.0) + delay_seconds
        grades = grades_at(cast_time + offset)
        graded.append(replace(part, time_offset=offset, cc_kind=grades.get(part.cc_kind, part.cc_kind),))
    return tuple(graded)

def _immobilized_windows(state: FightState, ability_damages: Mapping[str, Any], plan: CastPlan,) -> tuple[tuple[float, float], ...]:
    windows = []
    for slot, info in ability_damages.items():
        for control in ability_field(info, "control_events"):
            if control.kind not in IMMOBILIZING_CC_KINDS:
                continue
            if state.combat_events is None and not control.scope.reaches(state.roster_target_index):
                continue
            offset = float(control.time_offset or 0.0)
            interval = float(control.hit_interval or 0.0)
            for cast_time in plan.times.get(slot, ()):
                for index in range(control.count):
                    start = float(cast_time) + offset + interval * index
                    windows.append((start, start + float(control.duration)))
        for part in info["parts"]:
            if not part.cc_duration or not is_immobilizing_event({"cc_kind": part.cc_kind}):
                continue
            for cast_time in plan.times.get(slot, ()):
                start = float(cast_time) + (part.time_offset or 0.0)
                windows.append((start, start + part.cc_duration))
    return tuple(windows)

def _with_stack_levels(
    state: FightState,
    *,
    ability_info: Mapping[str, Any],
    plan: CastPlan,
    ability_key: str,
    pricing: tuple[CastPricing, ...] | None,
) -> tuple[CastPricing, ...] | None:
    payload = ability_info.get("stack_window")
    if not payload:
        return pricing
    rule = declared_rule({ability_key: {"name": ability_key, "armed_procs": payload}})
    if rule is None:
        return pricing
    cast_times = plan.times[ability_key]
    levels = stack_levels_for_casts(
        rule[1],
        cast_times,
        _auto_attack_timestamps(state),
        _stacking_ability_hit_times(
            state,
            rule[1].arming_slots,
            state.ability_cast_times,
            own_slot=ability_key,
            own_cast_times=cast_times,
        ),
    )
    base = pricing if pricing is not None else (CastPricing(),) * len(cast_times)
    return tuple(replace(price, stack_level=level) for price, level in zip(base, levels))

def _stacking_ability_hit_times(
    state: FightState,
    slots: frozenset[str],
    cast_times: Sequence[tuple[str, float]] = (),
    *,
    own_slot: str = "",
    own_cast_times: Sequence[float] = (),
) -> tuple[float, ...]:
    times: list[float] = []
    if own_slot and (not slots or own_slot in slots):
        if not isinstance(state.breakdown.get(own_slot), Mapping):
            times += [float(time) for time in own_cast_times]
    for key, row in state.breakdown.items():
        if not isinstance(row, Mapping):
            continue
        if slots and key not in slots:
            continue
        damage = row.get("total_damage")
        if damage is None or float(damage) <= 0.0:
            continue
        events = row.get("damage_events")
        authored = [
            float(event["time"])
            for event in (events if isinstance(events, list) else ())
            if isinstance(event, Mapping) and event.get("phase") == "ability"
        ]
        if authored:
            times += authored
            continue
        times += [time for cast_key, time in cast_times if cast_key == key]
    return tuple(sorted(times))

def _compute_ability_rotation(state: FightState) -> RotationResult:
    resists = state.resists
    breakdown = state.breakdown
    ability_damages = state.ability_damages

    result = RotationResult()
    vile_decay_stacks = 0
    mitigated_damage_dealt = 0.0
    landed_ledger: list[tuple[float, float]] = []

    def _landed_by(instant: float) -> float:
        return sum(amount for when, amount in landed_ledger if when < instant - _CAST_SCHEDULE_EPS)

    first_ability_key: str | None = None

    refund = _crit_profile(state).cooldown_refund
    result.navori_refund = refund.fraction if refund is not None else 0.0
    result.has_navori = result.navori_refund > 0
    result.autos_per_second = (
        state.attack_speed * state.auto_attack_uptime
        if result.navori_refund > 0 or declares_swing_cooldown_refund(state)
        else 0.0
    )

    basic_ability_haste = state.champion_stats["basic_ability_haste"]

    timed_mode = state.combat_events is not None or not (state.one_rotation or state.auto_attacks_only)
    schedule = (_schedule_shared_casts(state, CooldownRefunds.of(result), basic_ability_haste) if timed_mode else {})
    _disclose_ultimate_cast_rule(state, timed_mode)

    requested_plan = _resolve_cast_plan(state, schedule)
    plan = _apply_resource_limits(state, requested_plan)
    if state.combat_events is not None and plan.counts != requested_plan.counts:
        raise ValueError("combat_events contains a cast with insufficient resource")
    result.last_cast_time = plan.last_cast_time
    result.resource_spent = plan.resource_spent
    result.resource_remaining = plan.resource_remaining
    result.resource_ledger = plan.resource_ledger
    cast_event_order = {slot: index for index, slot in enumerate(state.cast_order)}
    result.cast_events = sorted(
        (
            {
                "time": round(cast_time, 3),
                "slot": ability_key,
                "name": ability_damages[ability_key].get("name", ability_key),
                "ordinal": ordinal + 1,
                "cast_id": f"{ability_key}:{ordinal + 1}",
                "target_id": f"target:{state.roster_target_index}",
                "resource_cost": float(ability_field(ability_damages[ability_key], "resource_cost")),
                **plan.resource_by_cast.get((ability_key, ordinal), {}),
            }
            for ability_key, times in plan.times.items()
            for ordinal, cast_time in enumerate(times)
        ),
        key=lambda event: (event["time"], cast_event_order.get(event["slot"], len(cast_event_order)), event["ordinal"],),
    )
    if plan.omitted_for_resource:
        omitted_counts = {key: plan.omitted_for_resource.count(key) for key in dict.fromkeys(plan.omitted_for_resource)}
        detail = ", ".join(f"{key} x{count}" for key, count in omitted_counts.items())
        state.notes.append(f"Started at full resource; insufficient resource omitted {detail}.")
    _apply_empowered_burst_autos(state, plan)
    _prepare_hail_attack_schedule(state)
    _prepare_lethal_tempo_attack_schedule(state)
    _resolve_scheduled_auto_rides(state, plan)
    state.stack_timeline = _build_stack_timeline(state, plan)
    timeline = state.stack_timeline
    state.ferocity_timeline = _build_ferocity_timeline(state, plan)
    ferocity_timeline = state.ferocity_timeline
    if ferocity_timeline is not None:
        ledger_section = result.resource_ledger
        if not isinstance(ledger_section, dict):
            ledger_section = {}
            result.resource_ledger = ledger_section
        rule = ferocity_timeline.stack.rule
        stack = ferocity_timeline.stack
        result.resource_ledger = {
            "contract": "resource_ledger_v1",
            "owner": "main",
            "kind": "ferocity",
            "opening_maximum": rule.max_stacks,
            "opening_current": ferocity_timeline.starting_stacks,
            "closing_maximum": rule.max_stacks,
            "closing_current": stack.stacks,
            "base_maximum": rule.max_stacks,
            "bonus_maximum": 0,
            "receipts": ferocity_timeline.receipts,
            "declaration": rule.public_receipt(),
            "state_transitions": stack.public_receipt()["transitions"],
        }

    cast_echo = (get_champion_cast_echo(state.champion_name) if state.champion_name is not None else None)
    echo_flags = (echoed_casts(cast_echo, plan.times, state.cast_order) if cast_echo is not None else {})

    for ability_key in state.cast_order:
        if ability_key not in ability_damages:
            continue
        ability_info = ability_damages[ability_key]

        num_casts = plan.counts[ability_key]
        pricing = (
            tuple(timeline.cast_pricing(ability_key, ordinal, cast_time) for ordinal, cast_time in enumerate(plan.times[ability_key]))
            if timeline is not None
            else None
        )
        pricing = _with_stack_levels(state, ability_info=ability_info, plan=plan, ability_key=ability_key, pricing=pricing,)
        ferocity_timeline = state.ferocity_timeline
        ferocity_empowered = (
            tuple(ferocity_timeline.cast_empowered(ability_key, ordinal) for ordinal in range(num_casts))
            if ferocity_timeline is not None
            else None
        )
        ferocity_parts = ability_info.get("ferocity_parts")
        echo_parts = None
        if ferocity_empowered is None and cast_echo is not None:
            flags = echo_flags.get(ability_key, ())
            if any(flags) or cast_echo.grades_landing(ability_key):
                windows = _immobilized_windows(state, ability_damages, plan)

                def _held(at: float) -> bool:
                    return any(start <= at < end for start, end in windows)

                def _landing(at: float, slot: str = ability_key) -> Mapping[str, str]:
                    return cast_echo.landing_regraded(slot, immobilized=_held(at))

                def _echo(at: float, slot: str = ability_key) -> Mapping[str, str]:
                    return cast_echo.regraded(slot, immobilized=_held(at))

                base = tuple(ability_info["parts"])
                echo_parts = tuple(
                    _graded_parts(base, _landing, cast_time)
                    + (_graded_parts(base, _echo, cast_time, cast_echo.delay_seconds) if echoes else ())
                    for cast_time, echoes in zip(plan.times[ability_key], flags)
                )
                ferocity_empowered = (True,) * len(echo_parts)

        if ability_key == "R" and num_casts > 0:
            resists.mark_ult_cast()

        result.total_ability_casts += num_casts
        result.total_ability_hits += num_casts * sum(
            part.count
            for part in ability_info["parts"]
            if part.amount > 0 or part.hp_scaled_damage is not None
        )
        damage_type = ability_info["damage_type"]

        ability_stacks = 0
        if resists.mr_shred is not None and resists.mr_shred.accrues_on(damage_type):
            vile_decay_stacks = min(vile_decay_stacks + 1, resists.mr_shred.max_stacks,)
            ability_stacks = vile_decay_stacks
        ability_mr = _ability_mr(resists, ability_stacks)

        parts, forced_swings = _forced_swing_parts(state, result, ability_info, num_casts)
        shred_ramp = _make_shred_ramp(resists, ability_info, ability_stacks)
        cast_times = plan.times.get(ability_key, ())
        if state.combat_events is not None:
            reaches_every_enemy = bool(ability_info.get("area_damage"))
            selected_times = {
                event.time
                for event in state.combat_events
                if event.caster_id == state.event_actor_id
                and event.slot == ability_key
                and (reaches_every_enemy or event.recipient_id == state.event_target_id)
            }
            cast_times = tuple(time for time in cast_times if time in selected_times)
        authored_controls = tuple(ability_field(ability_info, "control_events"))
        for control in authored_controls:
            if not isinstance(control, ControlEvent):
                raise TypeError(f"{ability_key} control_events must contain ControlEvent")
        control_specs = tuple(
            control
            for control in authored_controls
            if state.combat_events is not None
            or control.scope.reaches(state.roster_target_index)
        )
        serialized_controls = _author_control_events(
            state,
            result,
            ability_key,
            ability_info,
            control_specs=control_specs,
            cast_times=cast_times,
            plan=plan,
        )
        priced = _evaluate_cast_parts(
            state,
            parts,
            len(cast_times) if state.combat_events is not None else num_casts,
            ability_mr,
            mitigated_damage_dealt,
            on_hit=shred_ramp.stage if shred_ramp is not None else None,
            pricing=pricing,
            cast_times=cast_times,
            single_hit_event_certified=(ability_info.get("event_order_certified") == "single_hit"),
            damage_over_time=bool(ability_info.get("dot_duration") or ability_info.get("dot_tick_interval")),
            ferocity_empowered=ferocity_empowered,
            empowered_parts=ferocity_parts,
            empowered_parts_by_cast=echo_parts,
            cc_reviewed=bool(ability_info.get("cc_reviewed")),
            cc_scope=_entry_control_scope(ability_info),
            landed_by=_landed_by,
        )
        ability_total = priced.total
        first_part_damage = priced.first_part_first_cast
        ability_by_type = priced.by_type
        ability_events = priced.damage_events
        if ability_info.get("cast_while_disabled"):
            for event in ability_events:
                event["cast_while_disabled"] = True

        ability_amp = state.ability_amp
        active_event_damage = 0.0
        event_base_damage = sum(float(event["damage"]) for event in ability_events)
        if state.actualizer_active_until > 0.0:
            if ability_events:
                active_event_damage = sum(
                    float(event["damage"])
                    for event in ability_events
                    if float(event["time"])
                    < state.actualizer_active_until - _CAST_SCHEDULE_EPS
                )
                if event_base_damage > 0.0:
                    ability_total += active_event_damage * (ability_amp - 1.0)
            elif cast_times:
                active_casts = sum(1 for time in cast_times[:num_casts] if float(time) < state.actualizer_active_until - _CAST_SCHEDULE_EPS)
                ability_total *= 1.0 + (ability_amp - 1.0) * active_casts / max(1, num_casts)
            else:
                ability_total *= ability_amp
        else:
            ability_total *= ability_amp

        cast_instances = ability_field(ability_info, "cast_instances")
        if num_casts > 0 and ability_total > 0.0:
            result.total_muramana_procs += cast_instances * num_casts

        if first_ability_key is None and num_casts > 0 and ability_total > 0.0:
            first_ability_key = ability_key
            if damage_type == "mixed":
                result.first_ability_damage = first_part_damage
            else:
                result.first_ability_damage = ability_total / num_casts

        breakdown[ability_key] = {
            "name": ability_info["name"],
            "casts": num_casts,
            "total_damage": ability_total,
            "damage_type": damage_type,
            "total_raw": sum(float(part.amount) * max(1, int(part.count)) for part in parts),
        }
        if bool(ability_info.get("skillshot")) or any(part.skillshot for part in parts):
            breakdown[ability_key]["skillshot"] = True
        if bool(ability_info.get("area_damage")):
            breakdown[ability_key]["area_damage"] = True
        if ability_info.get("self_shield_events") is not None:
            breakdown[ability_key]["self_shield_events"] = ability_info["self_shield_events"]
        timing_is_authored = bool(parts) and all(
            part.time_offset is not None
            and (part.count <= 1 or part.hit_interval is not None)
            for part in parts
        )
        has_dynamic_part = any(part.hp_scaled_damage is not None for part in parts)
        single_hit_certified = ability_info.get("event_order_certified") == "single_hit"
        if (timing_is_authored or has_dynamic_part or (single_hit_certified and ability_events)) and ability_events:
            breakdown[ability_key]["damage_events"] = [
                {
                    **event,
                    "damage": event["damage"]
                    * (
                        ability_amp
                        if state.actualizer_active_until <= 0.0
                        or float(event["time"])
                        < state.actualizer_active_until - _CAST_SCHEDULE_EPS
                        else 1.0
                    ),
                }
                for event in ability_events
            ]
            breakdown[ability_key]["event_phase"] = "ability"
        if forced_swings > 0:
            breakdown[ability_key]["basic_attack"] = True
            detail = f"{num_casts} cast{'' if num_casts == 1 else 's'}"
            detail += f", {forced_swings} attack{'' if forced_swings == 1 else 's'}"
            if state.crit_chance > 0:
                detail += f" @ {round(state.crit_chance * 100)}% crit"
            breakdown[ability_key]["detail"] = detail
        active_damage_types = {dtype for dtype, amount in ability_by_type.items() if amount > 0}
        if damage_type == "mixed" or len(active_damage_types) > 1:
            base_type_sum = sum(amount for amount in ability_by_type.values() if amount > 0)
            eff_amp = (ability_total / base_type_sum if base_type_sum > 0.0 else state.ability_amp)
            breakdown[ability_key]["damage_by_type"] = {dtype: amount * eff_amp for dtype, amount in ability_by_type.items() if amount > 0}
        if "detail" in ability_info:
            breakdown[ability_key]["detail"] = ability_info["detail"]
        if control_specs:
            breakdown[ability_key]["control_events"] = serialized_controls
        state.total_damage += ability_total
        mitigated_damage_dealt += ability_total
        if ability_events:
            landed_ledger.extend(
                (
                    float(event["time"]),
                    float(event["damage"])
                    * (
                        ability_amp
                        if (
                            state.actualizer_active_until <= 0.0
                            or float(event["time"])
                            < state.actualizer_active_until - _CAST_SCHEDULE_EPS
                        )
                        else 1.0
                    ),
                )
                for event in ability_events
            )
        elif ability_total:
            landed_ledger.append((float("-inf"), ability_total))

        mitigated_damage_dealt = _apply_ability_item_on_hits(
            state,
            result,
            ability_key,
            ability_info,
            num_casts,
            ability_events=ability_events,
            plan=plan,
            running_damage=mitigated_damage_dealt,
        )

        post_hit_total = _apply_post_hit_proc(
            state,
            ability_key,
            ability_info,
            num_casts,
            cast_times=plan.times.get(ability_key, ()),
            running_damage=mitigated_damage_dealt,
            pricing=pricing,
        )
        mitigated_damage_dealt += post_hit_total

        _apply_slot_target_debuff(state, ability_key, ability_info, num_casts, plan=plan, shred_ramp=shred_ramp,)

    resists.apply_shred_stacks(vile_decay_stacks)

    return result
