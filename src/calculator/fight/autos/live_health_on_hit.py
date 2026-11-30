from collections.abc import Sequence
from typing import Any

from ...ability_atoms import ability_field
from ..cast_slots import slot_cast_start
from ..ledger.breakdown import source_casts
from ..resists import Resists, _resistance_met_fields
from ..results import AutoAttackResult, OnHitResult
from ..state import FightState, _damage_inputs
from .decaying_health_walk import (AutoSwings, _simulate_current_health_on_hit, _simulate_hp_scaled_on_hit_procs,)
from .empower_windows import _on_hit_declaration
from .on_hit_stream import _schedule_cooldown_procs

def _swing_event_row(
    times: list[float],
    damages: list[float],
    damage_type: str,
    *,
    declarations: list[tuple[Any, ...]] | None = None,
    raws: list[float] | None = None,
    resists: Resists | None = None,
) -> dict[str, Any]:
    declared = declarations or [None] * len(damages)
    stated = raws or [None] * len(damages)
    met = {} if resists is None else _resistance_met_fields(damage_type, resists)
    ordered = sorted(zip(times, damages, declared, stated, strict=False), key=lambda packet: float(packet[0]),)
    return {
        "event_phase": "auto",
        "damage_events": [
            {
                "time": time,
                "damage": damage,
                "damage_type": damage_type,
                **({} if declaration is None else {"declared": declaration}),
                **({} if raw is None else {"raw_damage": raw}),
                **met,
            }
            for time, damage, declaration, raw in ordered
        ],
    }

def _pay_current_health_on_hit(
    state: FightState,
    autos: AutoAttackResult,
    result: OnHitResult,
    *,
    effect: Any,
    application_times: Sequence[float],
    effectiveness: float,
    first_auto_damage_by_auto: Any,
) -> float:
    resists = state.resists
    breakdown = state.breakdown
    magic_amp = state.magic_amp
    num_auto_attacks = state.num_auto_attacks
    decayed = _simulate_current_health_on_hit(
        effect=effect,
        base_inputs=_damage_inputs(state),
        swings=AutoSwings(
            target_health=state.target_health,
            num_auto_attacks=num_auto_attacks,
            auto_damage_per_hit=autos.auto_damage_per_hit,
            other_on_hit_per_hit=result.static_on_hit_per_hit,
            resists=resists,
            magic_amp=magic_amp,
        ),
        phantom_hit_autos=result.phantom_hit_autos,
        double_hit_all=autos.double_shot_info is not None,
        effectiveness=effectiveness,
        first_auto_damage_by_auto=first_auto_damage_by_auto,
    )
    result.current_health_on_hit_avg = (decayed.total_damage / decayed.hits if decayed.hits > 0 else 0.0)
    result.current_health_damage_type = effect.source.damage_type

    source = effect.source
    mechanic = source.previewed_mechanic()
    breakdown[source.breakdown_key] = {
        "name": source.display_name,
        "count": decayed.hits,
        "damage_per_hit": result.current_health_on_hit_avg,
        "total_damage": decayed.total_damage,
        "damage_type": source.damage_type,
        "pair_preview_of": mechanic,
        "declared": _on_hit_declaration(mechanic, sum(proc.raw for proc in decayed.procs),),
    }
    if application_times and len(decayed.procs) == len(application_times):
        breakdown[source.breakdown_key].update(
            _swing_event_row(
                application_times,
                [proc.mitigated for proc in decayed.procs],
                source.damage_type,
                declarations=[_on_hit_declaration(mechanic, proc.raw) for proc in decayed.procs],
                resists=resists,
            )
        )
    return decayed.total_damage

def _pay_scheduled_live_health_procs(
    state: FightState,
    autos: AutoAttackResult,
    result: OnHitResult,
    *,
    swing_times: Sequence[float],
    effectiveness: float,
    running_damage: float,
) -> float:
    resists = state.resists
    breakdown = state.breakdown
    magic_amp = state.magic_amp
    num_auto_attacks = state.num_auto_attacks
    autos_per_second = state.attack_speed * state.auto_attack_uptime
    proc_schedule = swing_times or ([i / autos_per_second for i in range(num_auto_attacks)] if autos_per_second > 0 else [])
    for ability_key, ability_info in state.ability_damages.items():
        on_hit_data = ability_info.get("on_hit")
        if not on_hit_data:
            continue
        if "proc_cooldown" in on_hit_data:
            proc_autos = _schedule_cooldown_procs(proc_schedule, on_hit_data["proc_cooldown"])
        elif "missing_health_amp" in on_hit_data:
            gated = ability_field(on_hit_data, "max_procs", form="on_hit")
            proc_autos = list(range(num_auto_attacks if gated is None else min(num_auto_attacks, int(gated))))
        elif "proc_window" in on_hit_data:
            cast_row = breakdown.get(ability_key)
            row_casts = None if cast_row is None else source_casts(cast_row)
            if row_casts is None or row_casts < 1:
                continue
            start = slot_cast_start(state, ability_key)
            end = start + on_hit_data["proc_window"]
            proc_autos = [
                index for index, time in enumerate(proc_schedule) if start <= time < end
            ] or [index for index, time in enumerate(proc_schedule) if time >= start][
                :1
            ]
        else:
            continue
        if not proc_autos:
            continue
        proc_damages = _simulate_hp_scaled_on_hit_procs(
            on_hit_data,
            AutoSwings(
                target_health=state.target_health,
                num_auto_attacks=num_auto_attacks,
                auto_damage_per_hit=autos.auto_damage_per_hit,
                other_on_hit_per_hit=result.static_on_hit_per_hit
                + result.current_health_on_hit_avg,
                resists=resists,
                magic_amp=magic_amp,
            ),
            proc_autos=proc_autos,
            effectiveness=effectiveness,
        )
        proc_total = sum(proc_damages)
        running_damage += proc_total
        proc_damage_type = ability_field(on_hit_data, "damage_type", form="on_hit")
        breakdown[f"on_hit_ability_{ability_key}"] = {
            "name": on_hit_data.get("name", f"{ability_key} (on-hit)"),
            "count": len(proc_autos),
            "damage_per_hit": proc_total / len(proc_autos),
            "total_damage": proc_total,
            "damage_type": proc_damage_type,
            "unit": "procs",
        }
        if swing_times:
            breakdown[f"on_hit_ability_{ability_key}"].update(
                _swing_event_row([swing_times[i] for i in proc_autos], proc_damages, proc_damage_type, resists=resists,)
            )
    return running_damage
