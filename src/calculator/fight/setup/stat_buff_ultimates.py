from collections.abc import Mapping
from dataclasses import dataclass
from functools import partial

from ... import attack_cadence, item_effects
from ...ability_atoms import ability_field, ability_sub_payload, declared_payload, required_declaration
from ...champions import stat_ramp
from ...interpreters import rearmed_swings
from ...stats import calculate_attack_speed, resolve_move_speed
from ..cast_slots import _slot_is_cast, slot_cast_start
from ..config import BASE_CRIT_MULTIPLIER
from ..rotation.cast_schedule import NO_REFUNDS, _schedule_shared_casts
from ..state import FightState, _crit_profile


@dataclass(frozen=True, slots=True)
class KitRamp:
    ramp: rearmed_swings.DecayingStackRamp
    stacks_from_swings: bool
    stacks_from_ability_casts: bool


def _kit_swing_ramp(state: FightState) -> KitRamp | None:
    declared = declared_payload(state.ability_damages, "swing_ramp", one="one swing stream carries one kit ramp")
    if declared is None:
        return None
    owner, payload = declared
    required = partial(required_declaration, payload, owner=owner, mechanic="swing_ramp")
    per_stack = float(required("per_stack"))
    max_stacks = int(required("max_stacks"))
    stack_duration = float(required("stack_duration"))
    first_stack = payload.get("first_stack")
    stacks_from_swings = payload.get("stacks_from_swings")
    stacks_from_ability_casts = payload.get("stacks_from_ability_casts")
    if stacks_from_swings is False and not stacks_from_ability_casts:
        raise ValueError(f"{owner}: swing_ramp stacks on neither the swings nor the ability " "casts, so nothing would ever stack it")
    return KitRamp(
        ramp=rearmed_swings.DecayingStackRamp(
            per_stack=per_stack,
            max_stacks=max_stacks,
            stack_duration=stack_duration,
            first_stack=None if first_stack is None else float(first_stack),
        ),
        stacks_from_swings=stacks_from_swings is not False,
        stacks_from_ability_casts=bool(stacks_from_ability_casts),
    )


def _kit_ability_stack_times(state: FightState, kit: KitRamp) -> tuple[float, ...]:
    if not kit.stacks_from_ability_casts:
        return ()
    return _cast_schedule_times(state)


def _swing_schedule_for(state: FightState) -> tuple[rearmed_swings.SwingSchedule | None, KitRamp | None]:
    build = state.declared.charged_strikes.swing_schedule
    kit = _kit_swing_ramp(state)
    if kit is None:
        return build, None
    if build is None:
        return (rearmed_swings.SwingSchedule(ramp=None, window=None, schedules_single_rotation=False), kit)
    return build, kit


def _rate_attack_speed_grant(state: FightState, key: str, bonus_as_pct: float, window_seconds: float | None) -> None:
    base_as = state.attack_speed
    if window_seconds is not None and state.as_window_slot:
        raise ValueError(f"{key} places a second attack-speed window; the fight holds " f"one, already placed by {state.as_window_slot}")
    cast_start = slot_cast_start(state, key) if window_seconds is not None else 0.0
    state.attack_speed = calculate_attack_speed(base_as, state.attack_speed_ratio, bonus_as_pct)
    active_window = None
    if window_seconds is not None:
        state.as_window_slot = key
        state.as_window_start = cast_start
        state.as_window_end = cast_start + window_seconds
        state.as_window_base_rate = base_as
        active_window = rearmed_swings.ActiveWindow(cast_start, state.as_window_end, bonus_as_pct)
    ramp, kit_ramp = _swing_schedule_for(state)
    if ramp is not None and (kit_ramp is not None or ramp.schedules(one_rotation=state.one_rotation)):
        opening_as = base_as if active_window is not None else state.attack_speed
        extra_windows = tuple(w for w in state.event_attack_speed_windows if w.recipient_id == state.event_actor_id)
        times = rearmed_swings.swing_times(
            ramp,
            attack_speed=opening_as,
            attack_speed_ratio=state.attack_speed_ratio,
            duration_seconds=state.fight_duration_seconds,
            phase=state.impact_phase(opening_as),
            uptime=state.auto_attack_uptime,
            critical_chance=state.champion_stats["critical_strike_chance"] / 100.0,
            active_window=active_window,
            extra_windows=extra_windows,
            kit_ramp=None if kit_ramp is None else kit_ramp.ramp,
            kit_ramp_stacks_swings=(True if kit_ramp is None else kit_ramp.stacks_from_swings),
            kit_ability_stack_times=(() if kit_ramp is None else _kit_ability_stack_times(state, kit_ramp)),
        )
        state.support_attack_times = times
        state.num_auto_attacks = len(times)
        if active_window is not None:
            state.as_window_pre_autos = sum(t < active_window.start for t in times)
            state.as_window_autos = sum(active_window.start <= t < active_window.end for t in times)
        return
    if active_window is None:
        state.num_auto_attacks = attack_cadence.impact_count(
            state.attack_speed * state.auto_attack_uptime, state.fight_duration_seconds, state.impact_phase(state.attack_speed)
        )
        return
    times = state.as_window_impacts()
    state.as_window_pre_autos = sum(t < active_window.start for t in times)
    state.as_window_autos = sum(active_window.start <= t < active_window.end for t in times)
    state.num_auto_attacks = len(times)


def _resolve_stat_ramp(state: FightState) -> None:
    declared = stat_ramp.declared_rule(state.ability_damages)
    if declared is None:
        return
    owner, rule = declared
    swings = state.support_attack_times or state.ambient_impacts()
    casts = _cast_schedule_times(state) if rule.stacks_from_ability_casts else ()
    level = stat_ramp.mean_stack_level(rule, swings, casts, state.fight_duration_seconds)
    for info in state.ability_damages.values():
        if isinstance(info, Mapping) and info.get("stat_ramp"):
            standing = info.get("stat_buff")
            grant = {} if standing is None else dict(standing)
            grant.update(rule.grant(level))
            info["stat_buff"] = grant
            info["detail"] = f"{info.get('detail', owner)} (fight mean {level:.2f} stacks)"


def _cast_schedule_times(state: FightState, slots: frozenset[str] = frozenset()) -> tuple[float, ...]:
    schedule = _schedule_shared_casts(state, NO_REFUNDS, float(state.champion_stats["basic_ability_haste"]))
    return tuple(sorted(time for key, times in schedule.items() if not slots or key in slots for time in times))


def _apply_stat_buff_ultimates(state: FightState) -> None:
    stats = state.champion_stats
    resists = state.resists
    withheld: list[str] = []
    _resolve_stat_ramp(state)

    for key, ability_info in state.ability_damages.items():
        stat_buff = ability_info.get("stat_buff")
        if not stat_buff:
            continue
        if ability_info.get("cast_resource_lockout"):
            continue
        if not _slot_is_cast(key, ability_info, state.cast_order, state.auto_attacks_only):
            if state.auto_attacks_only:
                withheld.append(str(ability_info.get("name", key)))
            continue
        for stat_key, buff_value in stat_buff.items():
            stats[stat_key] = stats.get(stat_key, 0.0) + buff_value
        if "base_attack_damage" in stat_buff:
            steraks_delta = item_effects.steraks_bonus_ad(state.items, stat_buff["base_attack_damage"])
            if steraks_delta:
                stats["bonus_attack_damage"] = stats["bonus_attack_damage"] + steraks_delta
        if "bonus_attack_damage" in stat_buff or "base_attack_damage" in stat_buff:
            stats["attack_damage"] = stats["base_attack_damage"] + stats["bonus_attack_damage"]
        if "move_speed_percent" in stat_buff or "move_speed_flat" in stat_buff:
            stats["move_speed"] = resolve_move_speed(stats["move_speed_flat"], stats["move_speed_percent"])
        if "magic_penetration_percent" in stat_buff:
            resists.magic_pen_percent = stats["magic_penetration_percent"] / 100.0
            resists.resolve_magic()
        if "armor_penetration_percent" in stat_buff:
            resists.armor_pen_percent = stats["armor_penetration_percent"] / 100.0
            resists.resolve_armor()
        if "armor_penetration_bonus_percent" in stat_buff:
            resists.armor_pen_bonus_percent = stats["armor_penetration_bonus_percent"] / 100.0
            resists.resolve_armor()
        if "bonus_health" in stat_buff:
            stats["health"] = stats["health"] + stat_buff["bonus_health"]
            bloodmail_delta = item_effects.bloodmail_bonus_ad(state.items, stat_buff["bonus_health"])
            if bloodmail_delta:
                stats["bonus_attack_damage"] = stats["bonus_attack_damage"] + bloodmail_delta
                stats["attack_damage"] = stats["base_attack_damage"] + stats["bonus_attack_damage"]
        if "base_health" in stat_buff:
            stats["health"] = stats["health"] + stat_buff["base_health"]
        if "bonus_attack_speed" in stat_buff:
            bonus_as_pct = stat_buff["bonus_attack_speed"]
            active_duration = (ability_sub_payload(ability_info, "auto_attack_override")).get("active_duration")
            _rate_attack_speed_grant(state, key, bonus_as_pct, float(active_duration) if active_duration else None)
            stats["attack_speed"] = state.attack_speed
        if "total_attack_speed_percent" in stat_buff:
            state.attack_speed *= 1.0 + stat_buff["total_attack_speed_percent"] / 100.0
            stats["attack_speed"] = state.attack_speed
            state.num_auto_attacks = attack_cadence.impact_count(
                state.attack_speed * state.auto_attack_uptime, state.fight_duration_seconds, state.impact_phase(state.attack_speed)
            )

    if _kit_swing_ramp(state) is not None and not state.support_attack_times:
        _rate_attack_speed_grant(state, "", 0.0, None)
        stats["attack_speed"] = state.attack_speed

    if withheld:
        state.notes.append(
            "Autos-only performs no cast, so no ability stat grant applies: "
            + ", ".join(sorted(set(withheld)))
            + ". The mode reports the champion's unbuffed attack speed and "
            "auto damage; pick the timed mode to buy a steroid with a cast."
        )

    crit_damage_bonus = _crit_profile(state).damage_bonus
    state.crit_chance = min(stats["critical_strike_chance"] / 100.0, 1.0)
    state.crit_multiplier = BASE_CRIT_MULTIPLIER + crit_damage_bonus

    for ability_info in state.ability_damages.values():
        crit_modifier = ability_info.get("crit_modifier")
        if not crit_modifier:
            continue
        chance_multiplier = float(ability_field(crit_modifier, "crit_chance_multiplier", form="crit_modifier"))
        raw_crit_percent = float(stats["critical_strike_chance"])
        state.crit_chance = min(raw_crit_percent / 100.0 * chance_multiplier, 1.0)
        damage_factor = float(ability_field(crit_modifier, "crit_damage_multiplier_factor", form="crit_modifier"))
        state.crit_multiplier = (BASE_CRIT_MULTIPLIER + crit_damage_bonus) * damage_factor
        excess_percent = raw_crit_percent * chance_multiplier - 100.0
        per_percent = float(ability_field(crit_modifier, "excess_crit_bonus_ad_per_percent", form="crit_modifier"))
        if excess_percent > 0.0 and per_percent > 0.0:
            stats["bonus_attack_damage"] = stats["bonus_attack_damage"] + excess_percent * per_percent
            stats["attack_damage"] = stats["base_attack_damage"] + stats["bonus_attack_damage"]
        break
