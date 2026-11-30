from __future__ import annotations

from collections.abc import Mapping
from types import MappingProxyType

__all__ = ["ROUNDING", "digits_for", "round_field"]

_SURVIVAL_ROUNDING: dict[str, int] = {
    "max_health": 1,
    "ending_health": 1,
    "damage_taken": 1,
    "overkill": 1,
    "health_damage": 1,
    "shield_absorbed": 1,
    "healing_received": 1,
    "overhealing": 1,
    "healing_reduced": 1,
    "support_shield_received": 1,
    "support_shield_expired": 1,
    "temporary_health_received": 1,
    "effective_health": 1,
    "remaining_shield": 1,
    "starting_shield": 1,
    "revive_health_restored": 1,
    "damage_deferral_pending": 1,
    "damage_deferral_cleared": 1,
    "defy_heal_received": 1,
    "permanent_bonus_health_received": 1,
    "temporary_health_until": 3,
    "healing_reduction_until": 3,
    "venom_until": 3,
    "death_time": 3,
    "first_death_time": 3,
    "revive_time": 3,
    "execute_time": 3,
    "stasis_until": 3,
    "invulnerable_until": 3,
    "untargetable_until": 3,
    "spell_shield_until": 3,
    "defy_trigger_time": 3,
    "damage_deferral_fraction": 3,
    "crowd_control_until": 3,
    "crowd_control_immunity_until": 3,
    "action_downtime": 3,
    "guardian.cooldown_until": 3,
    "aftershock.until": 3,
    "force_of_nature.stacks_until": 3,
    "force_of_nature.dynamic_bonus_magic_resistance": 3,
    "jaksho.dynamic_bonus_armor": 3,
    "jaksho.dynamic_bonus_magic_resistance": 3,
    "aftershock.bonus_armor": 3,
    "aftershock.bonus_magic_resistance": 3,
    "ending_health_ratio": 6,
    "venom_factor": 6,
    "grey_health_stored": 6,
    "grey_health_consumed": 6,
}

_SURVIVAL_RECEIPT_ROUNDING: dict[str, int] = {
    "action_downtime_intervals.start": 3,
    "action_downtime_intervals.end": 3,
    "crowd_control_immunity.active_until": 3,
    "spell_shield.triggered_heal.time": 3,
    "cleanse.downtime_after": 6,
    "spell_shield.triggered_heal.amount": 6,
    "spell_shield.triggered_heal.delay": 6,
}

_BREAKDOWN_ROUNDING: dict[str, int] = {
    "total_damage": 1,
    "outgoing_damage_before_death": 1,
    "incoming_damage": 1,
    "support_value": 1,
    "healing_output": 1,
}

_EVENTS_ROUNDING: dict[str, int] = {
    "events.time": 3,
    "events.damage": 1,
    "events.raw_damage": 1,
    "events.pair_damage": 1,
    "events.overkill": 1,
    "events.maw_lifeline_omnivamp_activated": 3,
    "events.threshold_shield_expires_at": 3,
    "events.redirected_amount": 1,
    "events.redirect_fraction": 6,
    "events.incoming_damage_multiplier": 3,
    "events.incoming_damage_reduction": 1,
    "events.cc_duration": 3,
    "events.cc_magnitude": 3,
    "events.wound_duration": 3,
    "events.wound_until": 3,
    "events.grey_health_stored": 1,
    "events.live_amp_bonus": 1,
}

_HEALING_EVENTS_ROUNDING: dict[str, int] = {
    "healing_events.time": 3,
    "healing_events.amount": 1,
    "healing_events.raw_amount": 1,
    "healing_events.applied_amount": 1,
    "healing_events.overheal": 1,
    "healing_events.temporary_health": 1,
    "healing_events.temporary_health_expires_at": 3,
    "healing_events.reduced_amount": 1,
    "healing_events.healing_reduction_factor": 3,
    "healing_events.ichorshield_generated": 1,
    "healing_events.ichorshield_total": 1,
}

_SUPPORT_EVENTS_ROUNDING: dict[str, int] = {
    "support_events.time": 3,
    "support_events.amount": 6,
    "support_events.raw_amount": 6,
    "support_events.applied_amount": 6,
    "support_events.duration": 3,
    "support_events.expires_at": 3,
    "support_events.bonus_attack_speed_percent": 6,
    "support_events.on_hit_magic_damage": 6,
    "support_events.ability_power": 6,
    "support_events.ability_haste": 6,
    "support_events.bonus_move_speed_percent": 6,
    "support_events.slow_percent": 6,
    "support_events.chain_fraction": 6,
    "support_events.multiplier": 6,
    "support_events.cooldown": 6,
    "support_events.charges_consumed": 6,
    "support_events.beam_delay": 6,
    "support_events.armor_reduction_percent": 6,
    "support_events.mr_reduction_percent": 6,
    "support_events.armor_reduction_flat": 6,
    "support_events.mr_reduction_flat": 6,
    "support_events.stack_count": 6,
    "support_events.current_mana": 6,
    "support_events.mana_threshold": 6,
    "support_events.nearby_enemy_count": 6,
    "support_events.multi_target_multiplier": 6,
    "support_events.cooldown_until": 6,
    "support_events.gold_amount": 6,
    "support_events.ward_uses": 6,
    "support_events.quest_threshold": 6,
    "support_events.minion_kills": 6,
    "support_events.bonus_armor": 6,
    "support_events.bonus_magic_resistance": 6,
    "support_events.bonus_health": 6,
    "support_events.permanent_bonus_health": 6,
    "support_events.slow_resist_percent": 6,
    "support_events.aftershock_duration": 6,
    "support_events.aftershock_cooldown": 6,
    "support_events.glacial_ray_count": 6,
    "support_events.glacial_zone_radius_units": 6,
    "support_events.glacial_zone_width_units": 6,
    "support_events.glacial_zone_duration": 6,
    "support_events.glacial_slow_percent": 6,
    "support_events.glacial_damage_reduction_ratio": 6,
    "support_events.stormraider_damage_threshold_ratio": 6,
    "support_events.stormraider_damage_window_seconds": 6,
    "support_events.stormraider_trigger_damage": 6,
    "support_events.stormraider_target_max_health": 6,
    "support_events.stormraider_cooldown_seconds": 6,
    "support_events.fleet_starting_charges": 6,
    "support_events.fleet_charge_cap": 6,
    "support_events.fleet_move_speed_duration_seconds": 6,
    "support_events.stacks_before": 6,
    "support_events.stacks_after": 6,
    "support_events.stacks_gained": 6,
    "support_events.max_stacks": 6,
    "support_events.adaptive_force": 6,
    "support_events.shield_gate_time": 6,
    "support_events.activation_delay": 6,
    "support_events.on_block_heal_amount": 6,
    "support_events.on_block_heal_delay": 6,
    "support_events.reduced_amount": 6,
    "support_events.overheal": 6,
    "support_events.healing_reduction_factor": 6,
}

_OBJECTIVE_ROUNDING: dict[str, int] = {
    "objective.main_team_damage_before_death": 1,
    "objective.enemy_team_damage_before_death": 1,
    "objective.focus_damage_before_death": 1,
    "objective.focus_support_value": 1,
    "objective.focus_healing": 1,
    "objective.main_team_effective_health": 1,
    "objective.enemy_team_effective_health": 1,
    "objective.total_support_value": 1,
    "objective.total_healing_reduced": 1,
}

_TABLES = (
    _SURVIVAL_ROUNDING,
    _SURVIVAL_RECEIPT_ROUNDING,
    _BREAKDOWN_ROUNDING,
    _EVENTS_ROUNDING,
    _HEALING_EVENTS_ROUNDING,
    _SUPPORT_EVENTS_ROUNDING,
    _OBJECTIVE_ROUNDING,
)
_FLAT: dict[str, int] = {}
for _table in _TABLES:
    _COLLISIONS = set(_FLAT) & set(_table)
    if _COLLISIONS:
        raise ValueError("two views declare a precision for the same leaf: " + ", ".join(sorted(_COLLISIONS)))
    _FLAT.update(_table)

ROUNDING: Mapping[str, int] = MappingProxyType(_FLAT)

def digits_for(field: str) -> int:
    try:
        return ROUNDING[field]
    except KeyError:
        raise KeyError(
            f"{field!r} has no declared precision; add it to "
            f"program.precision.ROUNDING rather than rounding at the call site"
        ) from None

def round_field(field: str, value: float) -> float:
    d = _FLAT.get(field)
    if d is None:
        return round(float(value), digits_for(field))
    return round(float(value), d)
