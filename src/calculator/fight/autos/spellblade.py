from typing import Any

from ... import item_effects
from ...ability_atoms import ability_field
from ...ability_spec import AttackClass

from ...survival.pricing import AuthoredDeclaration
from ..ledger.breakdown import source_casts
from ..ledger.event_rows import _damage_type_fields
from ..resists import _mitigate, _resistance_met_fields
from ..results import AutoAttackResult, OnHitResult, RotationResult, SpellbladeResult
from ..state import FightState, _damage_inputs
from .swing_profile import _on_hit_effectiveness

def _spellblade_proc_times(rotation: RotationResult, effect: item_effects.SpellbladeEffect, procs: int,) -> list[float]:
    if procs <= 0:
        return []
    cast_times = sorted(float(event["time"]) for event in rotation.cast_events)
    onhit_times = sorted(
        float(application.time)
        for application in rotation.ability_item_applications
        if application.on_hit and application.time is not None
    )
    times: list[float] = []
    cooldown_ends = float("-inf")
    for cast_time in cast_times:
        if len(times) == procs:
            break
        armed = max(cast_time, cooldown_ends)
        proc_time = next((hit for hit in onhit_times if hit >= armed), armed + effect.weave_delay)
        times.append(proc_time)
        cooldown_ends = proc_time + effect.cooldown
    return times if len(times) == procs else []

def _prepare_spellblade_attack_schedule(state: FightState, rotation: RotationResult) -> None:
    effect = state.item_spellblade
    if effect is None or effect.bonus_attack_speed_percent <= 0.0:
        return
    onhit_applications = [application for application in rotation.ability_item_applications if application.on_hit]
    consuming_attacks = (state.num_auto_attacks + rotation.forced_basic_attacks + len(onhit_applications))
    attack_limit = (consuming_attacks if state.num_auto_attacks > 0 else rotation.forced_swing_casts + len(onhit_applications))
    if attack_limit <= 0:
        return
    procs = min(rotation.total_ability_casts, 1 + int(state.fight_duration_seconds / (effect.cooldown + effect.weave_delay)), attack_limit,)
    proc_times = _spellblade_proc_times(rotation, effect, procs)
    if len(proc_times) != procs:
        return
    state.spellblade_proc_times = tuple(proc_times)
    state.spellblade_attack_speed_percent = effect.bonus_attack_speed_percent

def _add_spellblade_true_rider(
    state: FightState,
    source: item_effects.DamageSource,
    raw_per_proc: float,
    procs: int,
    *,
    proc_times: list[float],
) -> None:
    ratio = max((ability_field(info, "spellblade_bonus_true_ratio") for info in state.ability_damages.values()), default=0.0,)
    if ratio <= 0 or procs <= 0:
        return

    rider_total = raw_per_proc * ratio * procs
    state.breakdown[f"{source.breakdown_key}_bonus_true"] = {
        "name": f"{source.display_name} (bonus true damage)",
        "count": procs,
        "damage_per_hit": rider_total / procs,
        "unit": "procs",
        "total_damage": rider_total,
        "damage_type": "true",
    }
    if len(proc_times) == procs:
        state.breakdown[f"{source.breakdown_key}_bonus_true"]["damage_events"] = [
            {"time": proc_time, "damage": rider_total / procs, "damage_type": "true"}
            for proc_time in proc_times
        ]
    state.total_damage += rider_total

def _spellblade_declaration(mechanic_id: str, raw_amount: float) -> tuple[Any, ...]:
    return tuple(AuthoredDeclaration(mechanic_id, raw_amount, AttackClass.OTHER.value,))

def _add_spellblade_damage(state: FightState, rotation: RotationResult, autos: AutoAttackResult, on_hits: OnHitResult,) -> SpellbladeResult:
    resists = state.resists
    result = SpellbladeResult()

    effect = state.item_spellblade
    if effect is not None:
        result.item = effect.source.item_name

    onhit_applications = [a for a in rotation.ability_item_applications if a.on_hit]
    consuming_attacks = (state.num_auto_attacks + rotation.forced_basic_attacks + len(onhit_applications))
    if effect is not None and consuming_attacks > 0:
        source = effect.source
        sb_effectiveness = _on_hit_effectiveness(state)
        if state.num_auto_attacks == 0 and onhit_applications:
            sb_effectiveness = max(
                [a.effectiveness for a in onhit_applications]
                + ([sb_effectiveness] if rotation.forced_basic_attacks else [])
            )
        raw_sb = source.raw_damage(_damage_inputs(state)) * sb_effectiveness
        effective_sb_cd = effect.cooldown + effect.weave_delay

        result.damage_per_proc = _mitigate(raw_sb, source.damage_type, resists, state.magic_amp)

        attack_limit = (consuming_attacks if state.num_auto_attacks > 0 else rotation.forced_swing_casts + len(onhit_applications))
        result.procs = min(rotation.total_ability_casts, 1 + int(state.fight_duration_seconds / effective_sb_cd), attack_limit,)
        timed = _spellblade_proc_times(rotation, effect, result.procs)
        proc_times = [time for time in timed if state.lands_in_window(time)]
        if timed:
            result.procs = len(proc_times)

        converted_ratio = 0.0
        converted = 0
        for key, info in state.ability_damages.items():
            ratio = ability_field(info, "spellblade_true_ratio")
            if ratio > 0:
                converted_ratio = max(converted_ratio, ratio)
                row = state.breakdown.get(key)
                row_casts = None if row is None else source_casts(row)
                converted += 0 if row_casts is None else row_casts
        converted = min(converted, result.procs)
        converted_per_proc = raw_sb * converted_ratio + result.damage_per_proc * (1.0 - converted_ratio)

        plain = result.procs - converted
        sb_total = result.damage_per_proc * plain + converted_per_proc * converted

        if plain > 0 or converted == 0:
            plain_row: dict[str, Any] = {
                "name": source.display_name,
                "count": plain,
                "damage_per_hit": result.damage_per_proc,
                "unit": "procs",
                "total_damage": result.damage_per_proc * plain,
                "damage_type": source.damage_type,
            }
            if plain > 0:
                plain_row["pair_preview_of"] = source.previewed_mechanic()
                plain_row["declared"] = _spellblade_declaration(source.previewed_mechanic(), raw_sb * plain)
            state.breakdown[source.breakdown_key] = plain_row
            if proc_times:
                plain_row["damage_events"] = [
                    {
                        "time": proc_time,
                        "damage": result.damage_per_proc,
                        "damage_type": source.damage_type,
                        **({"declared": _spellblade_declaration(source.previewed_mechanic(), raw_sb)} if plain > 0 else {}),
                        **_resistance_met_fields(source.damage_type, resists),
                    }
                    for proc_time in proc_times[converted:]
                ]
        if converted > 0:
            converted_by_type = {"true": raw_sb * converted_ratio * converted}
            if converted_ratio < 1.0:
                converted_by_type[source.damage_type] = (result.damage_per_proc * (1.0 - converted_ratio) * converted)
            state.breakdown[f"{source.breakdown_key}_true"] = {
                "name": f"{source.display_name} (true conversion)",
                "count": converted,
                "damage_per_hit": converted_per_proc,
                "unit": "procs",
                "total_damage": converted_per_proc * converted,
                **_damage_type_fields(converted_by_type),
            }
            if proc_times:
                state.breakdown[f"{source.breakdown_key}_true"]["damage_events"] = [
                    {"time": proc_time, "damage": amount, "damage_type": dtype, **_resistance_met_fields(dtype, resists)}
                    for proc_time in proc_times[:converted]
                    for dtype, amount in (
                        ("true", raw_sb * converted_ratio),
                        (source.damage_type, result.damage_per_proc * (1.0 - converted_ratio),),
                    )
                    if amount > 0
                ]
        state.total_damage += sb_total
        _add_spellblade_true_rider(state, source, raw_sb, result.procs, proc_times=proc_times)

        stats = state.champion_stats
        if effect.mana_restore_base_ad_ratio or effect.mana_restore_crit_ratio:
            mana_per_proc = effect.mana_restore_base_ad_ratio * stats[
                "base_attack_damage"
            ] + effect.mana_restore_crit_ratio * min(
                stats["critical_strike_chance"] / 100.0, 1.0
            )
            result.mana_restored = mana_per_proc * result.procs
            state.breakdown[f"mana_{result.item}"] = {
                "name": f"{result.item} (Manaflow)",
                "count": result.procs,
                "proc_times": list(proc_times),
                "amount_per_proc": mana_per_proc,
                "total_amount": result.mana_restored,
                "unit": "mana",
            }
        if effect.self_heal_ap_ratio or effect.self_heal_bonus_health_ratio:
            heal_per_proc = (
                effect.self_heal_ap_ratio * stats["ability_power"]
                + effect.self_heal_bonus_health_ratio * stats["bonus_health"]
            )
            result.self_healing = heal_per_proc * result.procs
            state.breakdown[f"heal_{result.item}"] = {
                "name": f"{result.item} (self-heal)",
                "count": result.procs,
                "proc_times": list(proc_times),
                "amount_per_proc": heal_per_proc,
                "total_amount": result.self_healing,
                "unit": "health",
            }

    if effect is not None and result.procs > 0 and effect.double_on_hit:
        result.double_on_hit_procs = result.procs
        extra_by_type = {dtype: amount * result.double_on_hit_procs for dtype, amount in on_hits.static_on_hit_by_type().items()}
        extra_shares = [
            {
                "producer": share.producer_id,
                "damage_type": share.damage_type,
                "damage": share.mitigated * result.double_on_hit_procs,
                "raw_damage": share.raw * result.double_on_hit_procs,
            }
            for share in on_hits.static_on_hit_shares
            if share.mitigated > 0.0
        ]
        raw_by_type: dict[str, float] = {}
        for share in on_hits.static_on_hit_shares:
            raw_by_type[share.damage_type] = (raw_by_type.get(share.damage_type, 0.0) + share.raw)

        if on_hits.has_current_health_on_hit and state.num_auto_attacks > 0:
            ch_type = on_hits.current_health_damage_type
            extra_by_type[ch_type] = extra_by_type.get(ch_type, 0.0) + (on_hits.current_health_on_hit_avg * result.double_on_hit_procs)
            raw_by_type.pop(ch_type, None)

        extra_on_hit = sum(extra_by_type.values())
        if extra_on_hit > 0:
            state.breakdown[f"double_on_hit_{result.item}"] = {
                "name": f"{result.item} (Double On-Hit)",
                "count": result.double_on_hit_procs,
                "damage_per_hit": extra_on_hit / result.double_on_hit_procs,
                "unit": "procs",
                "total_damage": extra_on_hit,
                **_damage_type_fields(extra_by_type),
                "on_hit_shares": extra_shares,
            }
            if len(proc_times) == result.double_on_hit_procs:
                state.breakdown[f"double_on_hit_{result.item}"]["damage_events"] = [
                    {
                        "time": proc_time,
                        "damage": amount / result.double_on_hit_procs,
                        "damage_type": dtype,
                        **({"raw_damage": raw_by_type[dtype]} if dtype in raw_by_type else {}),
                        **_resistance_met_fields(dtype, resists),
                    }
                    for proc_time in proc_times
                    for dtype, amount in extra_by_type.items()
                    if amount > 0
                ]
            state.total_damage += extra_on_hit

    if autos.double_shot_info:
        result.double_on_hit_procs += state.num_auto_attacks

    return result
