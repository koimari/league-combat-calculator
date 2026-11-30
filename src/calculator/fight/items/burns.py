from typing import Any

from ...ability_atoms import ability_field
from ...ability_spec import AttackClass
from ...survival.pricing import AuthoredDeclaration
from ..cast_slots import _damaging_cast_times
from ..ledger.event_rows import _row_declaration_share
from ..resists import _mitigate, _resistance_met_fields
from ..results import RotationResult
from ..rotation.dot_ticks import _periodic_damage_events
from ..state import FightState, _damage_inputs

def _periodic_declaration(mechanic_id: str, raw_amount: float) -> tuple[Any, ...]:
    return tuple(AuthoredDeclaration(mechanic_id, raw_amount, AttackClass.OTHER.value,))

def _declared_periodic_ticks(
    events: list[dict[str, float | str]],
    declaration: tuple[Any, ...],
    total_damage: float,
) -> list[dict[str, float | str]]:
    for event in events:
        share = _row_declaration_share(declaration, float(event["damage"]), total_damage)
        if share is not None:
            event["declared"] = share
    return events

def _add_burn_damage(state: FightState, rotation: RotationResult) -> None:
    resists = state.resists
    ability_damages = state.ability_damages
    lit_burns = (state.declared.periodics.burns if _damaging_cast_times(state, rotation) else ())

    for effect in lit_burns:
        source = effect.source
        raw_burn = source.raw_damage(_damage_inputs(state))
        burn_duration = effect.duration
        r_info = ability_damages.get("R")
        r_extra = 0
        if r_info and resists.ult_cast:
            r_extra = ability_field(r_info, "cast_instances") - 1
        inter_cast_delay = 0.5
        cast_spread = (rotation.total_ability_casts - 1 + r_extra) * inter_cast_delay

        champion_dot_tail = max((ability_field(info, "dot_duration") for info in ability_damages.values()), default=0.0,)
        dot_refresh_end = max(cast_spread, rotation.last_cast_time) + champion_dot_tail
        if resists.ult_cast:
            for ultimate_proc in state.declared.cast_procs.ultimate_procs:
                r_start = cast_spread - r_extra * inter_cast_delay
                hatefog_end = r_start + ultimate_proc.duration
                dot_refresh_end = max(dot_refresh_end, hatefog_end)

        effective_burn_time = dot_refresh_end + burn_duration
        if state.clip_to_window:
            effective_burn_time = min(effective_burn_time, state.fight_duration_seconds)
        if effective_burn_time > burn_duration:
            burn_multiplier = effective_burn_time / burn_duration
            raw_burn *= burn_multiplier
        burn_mitigated = _mitigate(raw_burn, "magic", resists, state.magic_amp)

        declaration = _periodic_declaration(source.previewed_mechanic(), raw_burn)
        state.breakdown[source.breakdown_key] = {
            "name": source.display_name,
            "total_damage": burn_mitigated,
            "damage_type": source.damage_type,
            "pair_preview_of": source.previewed_mechanic(),
            "declared": declaration,
            "damage_events": _declared_periodic_ticks(
                _periodic_damage_events(burn_mitigated, source.damage_type, effective_burn_time, effect.tick_interval, resists=resists,),
                declaration,
                burn_mitigated,
            ),
            "event_phase": "effect",
        }
        state.total_damage += burn_mitigated

    for source in state.declared.periodics.auras:
        raw_immolate = source.raw_damage(_damage_inputs(state))
        raw_immolate *= state.fight_duration_seconds
        immolate_mitigated = _mitigate(raw_immolate, source.damage_type, resists, state.magic_amp)

        declaration = _periodic_declaration(source.previewed_mechanic(), raw_immolate)
        state.breakdown[source.breakdown_key] = {
            "name": source.display_name,
            "total_damage": immolate_mitigated,
            "damage_type": source.damage_type,
            "pair_preview_of": source.previewed_mechanic(),
            "declared": declaration,
        }
        if source.event_interval is not None:
            state.breakdown[source.breakdown_key]["damage_events"] = (
                _declared_periodic_ticks(
                    _periodic_damage_events(
                        immolate_mitigated,
                        source.damage_type,
                        state.fight_duration_seconds,
                        source.event_interval,
                        resists=resists,
                    ),
                    declaration,
                    immolate_mitigated,
                )
            )
            state.breakdown[source.breakdown_key]["event_phase"] = "effect"
        state.total_damage += immolate_mitigated

    for effect in state.declared.periodics.intervals:
        source = effect.source
        procs = (int(state.fight_duration_seconds / effect.interval) if effect.interval > 0 else 0)
        raw_periodic = source.raw_damage(_damage_inputs(state)) * procs
        if raw_periodic > 0:
            periodic_mitigated = _mitigate(raw_periodic, source.damage_type, resists, state.magic_amp)
            combat_start = min((float(event["time"]) for event in rotation.cast_events), default=0.0,)
            damage_per_proc = periodic_mitigated / procs if procs else 0.0
            declaration = _periodic_declaration(source.previewed_mechanic(), raw_periodic)
            damage_events = [
                {
                    "time": combat_start + (index + 1) * effect.interval,
                    "damage_type": source.damage_type,
                    "damage": damage_per_proc,
                    "event_precision": "exact",
                    "target_range_units": state.declared.periodics.range_units[source.breakdown_key],
                    "target_scope": "enemy_champions_within_range",
                    "declared": _row_declaration_share(declaration, damage_per_proc, periodic_mitigated),
                    **_resistance_met_fields(source.damage_type, resists),
                }
                for index in range(procs)
            ]
            row = {
                "name": source.display_name,
                "total_damage": periodic_mitigated,
                "damage_type": source.damage_type,
                "pair_preview_of": source.previewed_mechanic(),
                "declared": declaration,
                "damage_events": damage_events,
                "event_phase": "effect",
            }
            if effect.self_heal_post_mitigation_multiplier > 0.0:
                row["self_heal_post_mitigation_multiplier"] = (effect.self_heal_post_mitigation_multiplier)
            state.breakdown[source.breakdown_key] = row
            state.total_damage += periodic_mitigated
