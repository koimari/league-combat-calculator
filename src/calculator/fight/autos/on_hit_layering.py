from collections.abc import Sequence
from typing import Any

from ... import item_effects
from ...ability_atoms import ability_field
from ..items.energized_packets import _first_auto_damage_by_auto_for_health_walk
from ..ledger.event_ledger import _ordered_damage_events
from ..ledger.event_rows import _damage_type_fields
from ..mitigation import _crit_scaled_raw
from ..resists import _mitigate
from ..results import (CHAMPION_PRODUCER_PREFIX, AbilityItemApplication, AutoAttackResult, OnHitResult, OnHitShare, RotationResult,)
from ..state import FightState, _damage_inputs
from .empower_windows import (_add_empower_window_on_hit, _declared_slot_stacks, _on_hit_declaration, _uniform_swing_schedule,)
from .live_health_on_hit import (_pay_current_health_on_hit, _pay_scheduled_live_health_procs, _swing_event_row,)
from .on_hit_stream import _ability_applied_on_hit_damage, _calculate_phantom_hits
from .swing_profile import _on_hit_effectiveness
from ...champions.armed_procs import armed_swing_times, declared_rule
from ..rotation.cast_resource_lockout import lockout_empowered_swings
from .swing_schedule import _auto_attack_timestamps

def _pay_ability_phantom_on_hits(
    state: FightState,
    result: OnHitResult,
    *,
    apps: Sequence[AbilityItemApplication],
    ability_phantoms: Sequence[int],
    attack_app_indices: Sequence[int],
    phantom_effect: item_effects.PhantomHitEffect | None,
) -> float:
    if not ability_phantoms:
        return 0.0
    assert phantom_effect is not None
    on_hit_seq_index = {}
    seq = 0
    for i, app in enumerate(apps):
        if app.on_hit:
            on_hit_seq_index[i] = seq
            seq += 1
    phantom_ability_damage = 0.0
    phantom_by_type: dict[str, float] = {}
    phantom_events: list[dict[str, Any]] | None = []
    for position in ability_phantoms:
        app = apps[attack_app_indices[position]]
        applied = _ability_applied_on_hit_damage(state, app.effectiveness, app.target_hp)
        for dtype, amount in applied.items():
            phantom_by_type[dtype] = phantom_by_type.get(dtype, 0.0) + amount
        if phantom_events is not None:
            if app.time is None:
                phantom_events = None
            else:
                phantom_events.extend(
                    {"time": float(app.time), "damage": amount, "damage_type": dtype}
                    for dtype, amount in applied.items()
                    if amount > 0
                )
        phantom_ability_damage += sum(applied.values())
        mapped = on_hit_seq_index.get(attack_app_indices[position])
        if mapped is not None:
            result.phantom_ability_stack_positions.add(mapped)
    if phantom_ability_damage <= 0:
        return 0.0
    state.breakdown["on_hit_items_phantom"] = {
        "name": f"{phantom_effect.item_name} phantom hits (ability attacks)",
        "count": len(ability_phantoms),
        "total_damage": phantom_ability_damage,
        **_damage_type_fields(phantom_by_type),
    }
    if phantom_events:
        state.breakdown["on_hit_items_phantom"].update({"damage_events": phantom_events, "event_phase": "ability"})
    return phantom_ability_damage

def _application_times(state: FightState, result: OnHitResult, *, double_shot_extra: int) -> tuple[list[float], list[float]]:
    swing_times = _auto_attack_timestamps(state)
    if len(swing_times) != state.num_auto_attacks:
        return [], []
    application_times: list[float] = []
    for auto_index, swing_time in enumerate(swing_times):
        application_times.append(swing_time)
        if auto_index in result.phantom_hit_autos:
            application_times.append(swing_time)
        if double_shot_extra:
            application_times.append(swing_time)
    return list(swing_times), application_times

def _ability_hit_ledger(state: FightState, rotation: RotationResult) -> list[tuple[str, float]]:
    if not any(ability_info.get("on_hit") for ability_info in state.ability_damages.values()):
        return []
    return [
        (str(event.get("source_key")), float(event["time"]))
        for event in _ordered_damage_events(
            state.breakdown,
            state.ability_damages,
            state.cast_order,
            cast_events=rotation.cast_events,
            roster_target_index=state.ledger_target_index,
        )
        if event.get("phase") == "ability"
        and event.get("source_key") in state.ability_damages
    ]

def _layer_on_hit_effects(state: FightState, autos: AutoAttackResult, rotation: RotationResult,) -> OnHitResult:
    resists = state.resists
    breakdown = state.breakdown
    num_auto_attacks = state.num_auto_attacks
    magic_amp = state.magic_amp

    on_hit_effectiveness = _on_hit_effectiveness(state)

    on_hit_total = 0.0
    current_health_effect = next((effect for effect in state.per_hit_strikes if effect.tracks_current_health), None,)
    result = OnHitResult(has_current_health_on_hit=current_health_effect is not None)

    phantom_effect = state.damage_effects.phantom_hit
    apps = rotation.ability_item_applications
    attack_app_indices: list[int] = []
    if phantom_effect is not None and apps:
        wants_on_attack = phantom_effect.counter_trigger == "on_attack"
        attack_app_indices = [i for i, app in enumerate(apps) if (app.on_attack if wants_on_attack else app.on_hit)]
    ability_phantoms, result.phantom_hit_autos = _calculate_phantom_hits(
        num_auto_attacks, phantom_effect, leading_attacks=len(attack_app_indices)
    )
    result.phantom_hit_count = len(result.phantom_hit_autos)

    on_hit_total += _pay_ability_phantom_on_hits(
        state,
        result,
        apps=apps,
        ability_phantoms=ability_phantoms,
        attack_app_indices=attack_app_indices,
        phantom_effect=phantom_effect,
    )

    double_shot_extra = num_auto_attacks if autos.double_shot_info else 0
    on_hit_hits = num_auto_attacks + result.phantom_hit_count + double_shot_extra
    swing_times, application_times = _application_times(state, result, double_shot_extra=double_shot_extra)

    damage_inputs = _damage_inputs(state)
    for effect in (*state.per_hit_strikes, *state.class_restricted_strikes,):
        if effect.tracks_current_health:
            continue

        source = effect.source
        mechanic = source.previewed_mechanic()
        raw_per_hit = source.raw_damage(damage_inputs) * on_hit_effectiveness
        if raw_per_hit <= 0:
            continue

        per_hit = _mitigate(raw_per_hit, source.damage_type, resists, magic_amp)

        hits = on_hit_hits
        item_damage = per_hit * hits
        on_hit_total += item_damage
        result.static_on_hit_per_hit += per_hit
        result.static_on_hit_shares.append(OnHitShare(mechanic, source.damage_type, per_hit, raw_per_hit))

        declaration = _on_hit_declaration(mechanic, raw_per_hit)
        breakdown[source.breakdown_key] = {
            "name": source.display_name,
            "count": hits,
            "damage_per_hit": per_hit,
            "total_damage": item_damage,
            "damage_type": source.damage_type,
            "pair_preview_of": mechanic,
            "declared": _on_hit_declaration(mechanic, raw_per_hit * hits),
        }
        if application_times:
            breakdown[source.breakdown_key].update(
                _swing_event_row(
                    application_times,
                    [per_hit] * hits,
                    source.damage_type,
                    declarations=[declaration] * hits,
                    resists=resists,
                )
            )

    ability_hit_ledger = _ability_hit_ledger(state, rotation)
    ability_hit_times = [time for _, time in ability_hit_ledger]
    combined_application_times = ability_hit_times + application_times

    for ability_key, ability_info in state.ability_damages.items():
        on_hit_data = ability_info.get("on_hit")
        if not on_hit_data:
            continue
        if ("proc_cooldown" in on_hit_data or "proc_window" in on_hit_data or "missing_health_amp" in on_hit_data):
            continue
        if "empower_window" in on_hit_data:
            on_hit_total += _add_empower_window_on_hit(
                state,
                rotation,
                ability_key,
                on_hit_data,
                auto_times=(list(swing_times) if swing_times else _uniform_swing_schedule(state, num_auto_attacks)),
                ability_hit_times=ability_hit_times,
                effectiveness=on_hit_effectiveness,
                swing_event_row=_swing_event_row,
            )
            continue
        counts_ability_hits = bool(on_hit_data.get("count_ability_hits"))
        carries_on_ability_on_hits = bool(on_hit_data.get("applies_on_ability_on_hits"))
        slot_stacks, slot_stack_times = _declared_slot_stacks(on_hit_data, ability_hit_ledger)
        if (num_auto_attacks == 0 and not counts_ability_hits and not carries_on_ability_on_hits and slot_stacks == 0):
            continue

        raw_base = float(ability_field(on_hit_data, "damage_per_hit", form="on_hit"))
        if raw_base <= 0:
            continue

        dmg_type = ability_field(on_hit_data, "damage_type", form="on_hit")
        crit_effectiveness = float(ability_field(on_hit_data, "crit_effectiveness", form="on_hit"))
        raw_base = _crit_scaled_raw(state, raw_base, crit_effectiveness, dmg_type)
        raw_per_hit = raw_base * on_hit_effectiveness
        per_hit = _mitigate(raw_per_hit, dmg_type, resists, magic_amp)

        hits = (on_hit_hits + (rotation.total_ability_hits if counts_ability_hits else 0) + slot_stacks)

        carrier_effectiveness: list[float] | None = None
        carrier_times: list[float] | None = None
        leading_carrier_hits = 0
        if carries_on_ability_on_hits:
            carrier_effectiveness = []
            carrier_times = []
            on_hit_position = 0
            for app in apps:
                if not app.on_hit:
                    continue
                carrier_effectiveness.append(app.effectiveness)
                if app.time is not None:
                    carrier_times.append(float(app.time))
                else:
                    carrier_times = None
                if on_hit_position in result.phantom_ability_stack_positions:
                    carrier_effectiveness.append(app.effectiveness)
                    if carrier_times is not None:
                        carrier_times.append(float(app.time))
                on_hit_position += 1
            leading_carrier_hits = len(carrier_effectiveness)
            for auto_index in range(num_auto_attacks):
                carrier_effectiveness.append(on_hit_effectiveness)
                if carrier_times is not None:
                    if auto_index < len(application_times):
                        carrier_times.append(float(application_times[auto_index]))
                    else:
                        carrier_times = None
                if auto_index in result.phantom_hit_autos:
                    carrier_effectiveness.append(on_hit_effectiveness)
                    if carrier_times is not None:
                        if auto_index < len(application_times):
                            carrier_times.append(float(application_times[auto_index]))
                        else:
                            carrier_times = None
                if autos.double_shot_info:
                    carrier_effectiveness.append(on_hit_effectiveness)
                    if carrier_times is not None:
                        if auto_index < len(application_times):
                            carrier_times.append(float(application_times[auto_index]))
                        else:
                            carrier_times = None
            hits = len(carrier_effectiveness)

        max_procs = ability_field(on_hit_data, "max_procs", form="on_hit")
        armed = (declared_rule({ability_key: ability_info}) if ability_info.get("armed_procs") else None)
        if armed is not None and not armed[1].requested:
            max_procs = len(
                armed_swing_times(
                    armed[1],
                    state.ability_cast_times,
                    (tuple(application_times) if application_times else tuple(_uniform_swing_schedule(state, num_auto_attacks))),
                    tuple(ability_hit_times),
                )
            )
            if max_procs == 0:
                continue
        if max_procs is None and ability_info.get("cast_resource_lockout"):
            max_procs = lockout_empowered_swings(
                state,
                (tuple(application_times) if application_times else tuple(_uniform_swing_schedule(state, num_auto_attacks))),
            )
            if max_procs == 0:
                continue
        if max_procs is not None:
            hits = min(hits, int(max_procs))

        stacks_required = ability_field(on_hit_data, "stacks_required", form="on_hit")
        ramping = bool(on_hit_data.get("ramping"))
        stack_ramp = on_hit_data.get("stack_ramp")

        stampable = (
            bool(application_times)
            and leading_carrier_hits == 0
            and not (counts_ability_hits and rotation.total_ability_hits > 0)
            and slot_stacks == 0
            and hits <= len(application_times)
        )
        slot_stack_application_times = slot_stack_times + application_times
        slot_stack_stampable = (slot_stacks > 0 and len(slot_stack_times) == slot_stacks and len(slot_stack_application_times) >= hits)
        carrier_stampable = (carrier_effectiveness is not None and carrier_times is not None and len(carrier_times) >= hits)
        if carrier_stampable:
            stampable = True
        ability_counter_stampable = (counts_ability_hits and rotation.total_ability_hits > 0 and len(combined_application_times) >= hits)
        if ability_counter_stampable:
            stampable = True
        event_times: list[float] | None = None
        event_damages: list[float] | None = None
        event_raws: list[float] | None = None
        if stack_ramp:
            raw_per_stack = (
                _crit_scaled_raw(state, float(stack_ramp["damage_per_stack"]), crit_effectiveness, dmg_type,)
                * on_hit_effectiveness
            )
            per_stack = _mitigate(raw_per_stack, dmg_type, resists, magic_amp)
            max_stacks = int(stack_ramp["max_stacks"])
            stacked_hits = sum(min(k, max_stacks) for k in range(hits))
            ability_on_hit_damage = per_hit * hits + per_stack * stacked_hits
            if stampable:
                event_times = application_times[:hits]
                event_damages = [per_hit + min(k, max_stacks) * per_stack for k in range(hits)]
                event_raws = [raw_per_hit + min(k, max_stacks) * raw_per_stack for k in range(hits)]
        elif ramping:
            procs = hits // max(1, stacks_required)
            if carrier_effectiveness is not None and stacks_required <= 1:
                carrier_raws = [raw_base * effectiveness * stack for stack, effectiveness in enumerate(carrier_effectiveness, start=1)]
                carrier_damages = [_mitigate(raw, dmg_type, resists, magic_amp) for raw in carrier_raws]
                ability_on_hit_damage = sum(carrier_damages)
                if stampable:
                    event_times = (carrier_times[:hits] if carrier_stampable else application_times[:hits])
                    event_damages = carrier_damages
                    event_raws = carrier_raws
            else:
                ability_on_hit_damage = per_hit * procs * (procs + 1) / 2.0
                if stampable:
                    interval = max(1, stacks_required)
                    event_times = [application_times[j * interval - 1] for j in range(1, procs + 1)]
                    event_damages = [per_hit * j for j in range(1, procs + 1)]
                    event_raws = [raw_per_hit * j for j in range(1, procs + 1)]
        elif stacks_required > 1 and counts_ability_hits:
            ability_on_hit_damage = (per_hit * stacks_required * (hits // stacks_required))
            if ability_counter_stampable:
                event_times = [combined_application_times[j * stacks_required - 1] for j in range(1, hits // stacks_required + 1)]
                event_damages = [per_hit * stacks_required] * (hits // stacks_required)
                event_raws = [raw_per_hit * stacks_required] * (hits // stacks_required)
        else:
            ability_on_hit_damage = per_hit * hits
            if slot_stack_stampable:
                event_times = slot_stack_application_times[:hits]
            elif stampable:
                event_times = application_times[:hits]
            if event_times is not None:
                event_damages = [per_hit] * hits
                event_raws = [raw_per_hit] * hits
        on_hit_total += ability_on_hit_damage
        if max_procs is None and not ramping and not stack_ramp:
            static_share = per_hit
        elif on_hit_hits > 0:
            static_share = ability_on_hit_damage / on_hit_hits
        else:
            static_share = 0.0
        mechanic = f"{CHAMPION_PRODUCER_PREFIX}{ability_key}"
        if static_share > 0:
            result.static_on_hit_per_hit += static_share
            result.static_on_hit_shares.append(
                OnHitShare(mechanic, dmg_type, static_share, static_share / per_hit * raw_per_hit if per_hit > 0 else 0.0,)
            )

        ability_name = on_hit_data.get("name", f"{ability_key} (on-hit)")
        if stacks_required > 1:
            proc_count = hits // stacks_required
            if ramping and proc_count > 0:
                damage_per_proc = ability_on_hit_damage / proc_count
            else:
                damage_per_proc = per_hit * stacks_required
            breakdown[f"on_hit_ability_{ability_key}"] = {
                "name": ability_name,
                "count": proc_count,
                "damage_per_hit": damage_per_proc,
                "total_damage": ability_on_hit_damage,
                "damage_type": dmg_type,
                "unit": "procs",
                "mechanic": mechanic,
            }
        else:
            breakdown[f"on_hit_ability_{ability_key}"] = {
                "name": ability_name,
                "count": hits,
                "damage_per_hit": (ability_on_hit_damage / hits if stack_ramp and hits else per_hit),
                "total_damage": ability_on_hit_damage,
                "damage_type": dmg_type,
                "mechanic": mechanic,
            }
        if event_times is not None and event_damages is not None:
            breakdown[f"on_hit_ability_{ability_key}"].update(
                _swing_event_row(event_times, event_damages, dmg_type, raws=event_raws, resists=resists,)
            )

    first_auto_damage_by_auto = _first_auto_damage_by_auto_for_health_walk(
        state,
        rotation,
        num_auto_attacks,
        swing_times,
        effectiveness=on_hit_effectiveness,
    )
    if current_health_effect is not None and num_auto_attacks > 0:
        on_hit_total += _pay_current_health_on_hit(
            state,
            autos,
            result,
            effect=current_health_effect,
            application_times=application_times,
            effectiveness=on_hit_effectiveness,
            first_auto_damage_by_auto=first_auto_damage_by_auto,
        )

    if num_auto_attacks > 0:
        on_hit_total = _pay_scheduled_live_health_procs(
            state,
            autos,
            result,
            swing_times=swing_times,
            effectiveness=on_hit_effectiveness,
            running_damage=on_hit_total,
        )

    state.total_damage += on_hit_total
    return result
