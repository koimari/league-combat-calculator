import math
from collections.abc import Iterable, Mapping
from typing import Any

from . import item_effects
from .fight.after.amplifiers import _add_expose_weakness, _apply_damage_amplifiers
from .fight.after.empowered_swings import _reattribute_empowered_swings
from .fight.after.execute_display import _add_execute_display
from .fight.after.fight_notes import _collect_fight_notes
from .fight.after.resistance_windows import (_apply_resistance_windows, serialize_shred_windows,)
from .fight.after.reprice import _add_shadowflame_cinderbloom
from .fight.after.shield_outcome import _resolve_starting_shield_outcome
from .fight.after.stored_damage import _add_stored_damage
from .fight.autos.first_auto_strikes import (_add_first_auto_strikes, _author_energized_ability_procs,)
from .fight.autos.on_hit_healing import _add_first_auto_healing, _add_on_hit_healing
from .fight.autos.on_hit_layering import _layer_on_hit_effects
from .fight.autos.on_hit_stream import _add_lifesteal_events, _add_omnivamp_events
from .fight.autos.simulation import _simulate_auto_attacks
from .fight.autos.spellblade import (_add_spellblade_damage, _prepare_spellblade_attack_schedule,)
from .fight.autos.stacking_strikes import _add_stacking_strikes
from .fight.autos.swing_profile import _on_hit_effectiveness
from .fight.autos.swing_schedule import (_auto_attack_timestamps, _prepare_support_attack_schedule,)
from .fight.config import FightConfig
from .fight.items.actives import _add_auto_cooldown_strikes, _add_item_active_damage
from .fight.items.burns import _add_burn_damage
from .fight.items.cast_procs import _add_item_proc_damage, _add_late_phase_proc_damage
from .fight.items.muramana import _add_per_ability_hit_damage
from .fight.items.secondary_delivery import (_add_bolt_delivery, _add_cleave_delivery, _add_cone_delivery,)
from .fight.items.ultimate_procs import _add_ultimate_proc_damage
from .fight.ledger.breakdown import (_is_auto_stream_key, source_damage_type, source_total_damage,)
from .fight.ledger.coverage import _resolve_timeline_coverage
from .fight.ledger.event_ledger import _ordered_damage_events
from .fight.ledger.execute_stamps import _stamp_execute_thresholds
from .fight.results import SwingStream
from .fight.rotation.ability_rotation import _compute_ability_rotation
from .fight.rotation.dot_ticks import (_add_stacking_dot_damage, _author_ability_dot_events,)
from .fight.rotation.precomputed_procs import _add_precomputed_proc_damage
from .fight.rotation.shaped_charge import _add_shaped_charge_damage
from .fight.runes.keystone_attacks import (
    _add_keystone_fleet_footwork, _add_keystone_grasp_damage, _add_keystone_hail_of_blades, _add_keystone_lethal_tempo,
)
from .fight.runes.keystone_casts import (_add_keystone_aery_damage, _add_keystone_aftershock_damage,)
from .fight.runes.keystone_ledger_walk import (_add_keystone_dark_harvest, _add_keystone_deathfire,)
from .fight.runes.keystone_stacks import (_add_keystone_conqueror, _add_rune_proc_amp_damage, _add_rune_window_amp_damage,)
from .fight.runes.page_damage import (
    _add_dedicated_keystone_receipts, _add_rune_ability_proc_damage, _add_rune_no_damage_receipts, _add_rune_proc_damage,
    _add_rune_receipts_applied_elsewhere,
)
from .fight.setup.combat_state import _resolve_combat_state
from .fight.setup.shield_reaver import _apply_shield_reaver_venom
from .fight.rotation.cast_resource_lockout import apply_lockout_attack_speed
from .fight.setup.stat_buff_ultimates import (_apply_stat_buff_ultimates, _rate_attack_speed_grant,)
from .fight.stacks.ashe import _add_ashe_focus
from .fight.stacks.aurelion_sol import _add_aurelion_sol_stardust
from .fight.stacks.bard import _add_bard_travelers_call
from .fight.stacks.heimerdinger import _add_heimerdinger_w_e
from .fight.stacks.ksante import _add_ksante_path_maker
from .fight.stacks.rengar import _add_rengar_ferocity
from .fight.stacks.senna import _add_senna_souls
from .fight.state import FightState
from .interpreters import on_hit_strike
from .ledger_inputs import ResultProjection, ShieldOutcomeInputs
from .ledger_projection import shield_outcome_projection

def shield_outcome_inputs(config: FightConfig, items: Iterable[dict[str, Any]]) -> ShieldOutcomeInputs:
    return ShieldOutcomeInputs(
        item_names=tuple(item_effects.resolved_item_name(item) for item in items),
        target_threshold_health_heal=config.target_threshold_health_heal,
    )

def _require_target_class_support(config: FightConfig, items: list[dict[str, Any]]) -> None:
    denials = item_effects.target_class_denials(
        items,
        config.target_class,
        adjudicated_mechanics=on_hit_strike.adjudicated_target_class_mechanics,
    )
    if denials:
        raise ValueError(f"target_class={config.target_class!r} is not supported by this " "build: " + "; ".join(denials))

def _swing_stream(state: FightState) -> SwingStream:
    times = _auto_attack_timestamps(state)
    return SwingStream(times if len(times) == state.num_auto_attacks else [], _on_hit_effectiveness(state),)

def calculate_fight_damage(
    champion_stats: dict[str, float],
    ability_damages: dict[str, dict[str, Any]],
    items: list[dict[str, Any]],
    config: FightConfig,
    *,
    score_only: bool = False,
    tuple_ledger: bool = False,
    item_options: Mapping[str, Mapping[str, int | float]] | None = None,
    champion_options: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    _require_target_class_support(config, items)

    config, shield_reaver_notes = _apply_shield_reaver_venom(config, items, champion_stats)

    state = _resolve_combat_state(
        champion_stats,
        ability_damages,
        items,
        config,
        item_options=item_options,
        champion_options=champion_options,
    )
    state.score_only = score_only
    state.notes.extend(shield_reaver_notes)

    _apply_stat_buff_ultimates(state)
    _prepare_support_attack_schedule(state)

    rotation = _compute_ability_rotation(state)
    apply_lockout_attack_speed(state, _rate_attack_speed_grant)
    state.ability_cast_times = tuple((str(event["slot"]), float(event["time"])) for event in rotation.cast_events)
    _add_rengar_ferocity(state, rotation)
    _author_ability_dot_events(state, rotation)
    _add_precomputed_proc_damage(state, rotation)
    _add_stacking_dot_damage(state)
    _add_shaped_charge_damage(state, rotation)

    _prepare_spellblade_attack_schedule(state, rotation)
    autos = _simulate_auto_attacks(state)

    on_hits = _layer_on_hit_effects(state, autos, rotation)

    spellblade = _add_spellblade_damage(state, rotation, autos, on_hits)

    _add_burn_damage(state, rotation)

    _add_item_proc_damage(state, rotation)
    _add_ultimate_proc_damage(state, rotation)

    _add_rune_proc_damage(state, rotation)

    _add_rune_ability_proc_damage(state, rotation)

    _add_keystone_dark_harvest(state, rotation)

    _add_rune_no_damage_receipts(state)
    _add_rune_receipts_applied_elsewhere(state)
    _add_dedicated_keystone_receipts(state)

    _add_item_active_damage(state, rotation)

    swings = _swing_stream(state)
    energized_by_ability = _author_energized_ability_procs(state, rotation, swings=swings)
    _add_bolt_delivery(state, on_hits, swings=swings)
    _add_cleave_delivery(state, swings=swings)
    _add_first_auto_strikes(state, rotation, on_hits, spellblade=spellblade, ability_consumed_items=energized_by_ability, swings=swings,)
    empowered_autos = _add_auto_cooldown_strikes(state, swings=swings)
    _add_cone_delivery(state, empowered_autos=empowered_autos, swings=swings)
    _add_stacking_strikes(state, rotation, autos, on_hits, spellblade=spellblade, swings=swings)
    _add_late_phase_proc_damage(state, rotation)
    _add_per_ability_hit_damage(state, rotation)

    _add_on_hit_healing(state, autos, on_hits)
    _add_first_auto_healing(state)
    _add_shadowflame_cinderbloom(state, config, rotation)
    _add_expose_weakness(state, rotation, spellblade)

    _add_keystone_deathfire(state, rotation)

    _add_keystone_conqueror(state, rotation)

    _add_keystone_aery_damage(state, rotation)

    _add_keystone_aftershock_damage(state, rotation)

    _add_keystone_grasp_damage(state, rotation)

    _add_keystone_hail_of_blades(state, rotation)

    _add_keystone_lethal_tempo(state, rotation)

    _add_keystone_fleet_footwork(state, rotation)

    _add_rune_window_amp_damage(state, rotation)

    _add_rune_proc_amp_damage(state, rotation)

    _apply_damage_amplifiers(state, rotation)

    _apply_resistance_windows(state)

    _reattribute_empowered_swings(state, rotation.cast_events)

    _add_stored_damage(state, rotation)

    _add_execute_display(state)

    _collect_fight_notes(state, rotation, on_hits)

    damage_events = _ordered_damage_events(
        state.breakdown,
        state.ability_damages,
        state.cast_order,
        cast_events=rotation.cast_events,
        roster_target_index=state.ledger_target_index,
        light=tuple_ledger,
        lean=score_only,
    )
    if not tuple_ledger:
        _add_lifesteal_events(state, damage_events)
        _add_omnivamp_events(state, damage_events)
        _stamp_execute_thresholds(state, damage_events)
    if (score_only and shield_outcome_projection(shield_outcome_inputs(config, items)) is ResultProjection.SKIPPED_SHIELD_OUTCOME):
        shield_outcome: dict[str, float] = {}
    else:
        shield_outcome = _resolve_starting_shield_outcome(state, config, damage_events)
    _add_senna_souls(state, rotation, shield_outcome, damage_events)
    _add_aurelion_sol_stardust(state, rotation)
    _add_bard_travelers_call(state, rotation)
    _add_heimerdinger_w_e(state, rotation)
    _add_ksante_path_maker(state, rotation)
    _add_ashe_focus(state, rotation)
    timeline_coverage = _resolve_timeline_coverage(
        state,
        items,
        damage_events,
        rotation.control_events,
        shield_outcome,
        threshold_health_heal=config.target_threshold_health_heal,
        score_only=score_only,
    )
    if state.clip_to_window:
        state.notes.append("Damage timed past the fight's end is not counted " "(count_damage_after_fight_end is off).")
    return {
        "breakdown": state.breakdown,
        "total_damage": state.total_damage,
        "effective_mr": state.resists.effective_mr,
        "effective_armor": state.resists.effective_armor,
        "keystone": config.keystone,
        "notes": state.notes,
        "cast_timeline": rotation.cast_events,
        "resource_spent": rotation.resource_spent,
        "resource_remaining": rotation.resource_remaining,
        "resource_ledger": rotation.resource_ledger,
        "resource_restore_events": [
            {"time": round(float(time), 6), "amount": round(float(amount), 6), "source": "Catalyst of Aeons (Eternity)"}
            for time, amount in state.resource_restore_events
            if math.isfinite(float(time)) and math.isfinite(float(amount))
        ],
        "timeline_coverage": timeline_coverage,
        "damage_events": damage_events,
        "control_events": rotation.control_events,
        "champion_shred_windows": serialize_shred_windows(state),
        **shield_outcome,
        "phantom_hit_autos": on_hits.phantom_hit_autos,
        "phantom_hit_count": on_hits.phantom_hit_count,
        "item_state_receipts": [] if score_only else item_effects.item_state_receipts(
            items,
            item_options,
            fight_duration_seconds=config.fight_duration_seconds,
            is_melee=state.is_melee,
            bonus_health=float(champion_stats["bonus_health"]),
            bonus_mana=float(champion_stats["bonus_mana"]),
            max_mana=float(champion_stats["max_mana"]),
            total_attack_damage=float(champion_stats["attack_damage"]),
            total_move_speed=float(champion_stats["move_speed"]),
            lethality=float(champion_stats["lethality"]),
        ),
    }

def split_auto_vs_ability(breakdown: Mapping[str, dict[str, Any]],) -> tuple[float, float]:
    auto_attack_damage = 0.0
    ability_damage = 0.0
    redistributed_damage = 0.0

    for key, entry in breakdown.items():
        if entry.get("informational"):
            continue
        dmg = source_total_damage(entry)
        if dmg is None:
            continue
        if "auto_attack_fraction" in entry:
            fraction = float(entry["auto_attack_fraction"])
            auto_attack_damage += dmg * fraction
            ability_damage += dmg * (1.0 - fraction)
        elif _is_auto_stream_key(key):
            auto_attack_damage += dmg
        elif key.startswith("damage_amp_"):
            redistributed_damage += dmg
        else:
            ability_damage += dmg

    pre_amp_total = auto_attack_damage + ability_damage
    if pre_amp_total > 0:
        auto_ratio = auto_attack_damage / pre_amp_total
        auto_attack_damage += redistributed_damage * auto_ratio
        ability_damage += redistributed_damage * (1 - auto_ratio)

    return auto_attack_damage, ability_damage

def split_by_damage_type(breakdown: Mapping[str, dict[str, Any]],) -> dict[str, float]:
    totals = {"physical": 0.0, "magic": 0.0, "true": 0.0}
    redistributed_damage = 0.0

    for entry in breakdown.values():
        if entry.get("informational"):
            continue
        by_type = entry.get("damage_by_type")
        if by_type is not None:
            for dtype, amount in by_type.items():
                totals[dtype] += amount
            continue
        damage = source_total_damage(entry)
        if damage is None:
            continue
        damage_type = source_damage_type(entry)
        if damage_type in totals:
            totals[damage_type] += damage
        else:
            redistributed_damage += damage

    typed_total = sum(totals.values())
    if typed_total > 0:
        for dtype, typed in totals.items():
            totals[dtype] = typed + redistributed_damage * (typed / typed_total)

    return totals
