import math
from collections.abc import Iterable
from typing import NamedTuple

from ... import attack_cadence, rune_effects
from ...attack_windows import AttackSpeedWindow, attack_times_for_windows, window_bonus_at
from ...interpreters import rearmed_swings
from ...stats import calculate_attack_speed
from ..state import FightState


def _weave_around_bursts(offsets: Iterable[float], blocks: tuple[tuple[float, float], ...]) -> list[float]:
    times: list[float] = []
    for offset in offsets:
        time = offset
        for start, end in blocks:
            if time >= start:
                time += end - start
        times.append(time)
    return times


def _base_auto_attack_timestamps(state: FightState) -> list[float]:
    if state.support_attack_times is not None:
        return list(state.support_attack_times)
    if state.num_auto_attacks <= 0 or state.auto_attack_uptime <= 0:
        return []
    normal_rate = state.attack_speed * state.auto_attack_uptime
    if normal_rate <= 0:
        return []
    phase = state.impact_phase(state.attack_speed)
    burst = state.burst_swings
    if burst is not None:
        ordinary = state.num_auto_attacks - len(burst.times)
        return sorted(burst.times + tuple(_weave_around_bursts(attack_cadence.counted_impacts(ordinary, normal_rate, phase), burst.blocks)))
    if state.as_window_end > 0.0:
        return list(state.as_window_impacts())
    buff = state.declared.charged_strikes.empowered_auto_buff
    empowered = state.empowered_autos if buff is not None else 0
    if empowered <= 0:
        schedule = state.declared.charged_strikes.swing_schedule
        if schedule is not None and schedule.schedules(one_rotation=state.one_rotation):
            times = list(
                rearmed_swings.swing_times(
                    schedule,
                    attack_speed=state.attack_speed,
                    attack_speed_ratio=state.attack_speed_ratio,
                    duration_seconds=state.fight_duration_seconds,
                    phase=phase,
                    uptime=state.auto_attack_uptime,
                    critical_chance=state.champion_stats["critical_strike_chance"] / 100.0,
                )
            )
            if len(times) != state.num_auto_attacks:
                times = attack_cadence.counted_impacts(state.num_auto_attacks, normal_rate, phase)
        else:
            times = attack_cadence.counted_impacts(state.num_auto_attacks, normal_rate, phase)
        return times

    buffed_as = state.attack_speed + state.attack_speed_ratio * buff.bonus_attack_speed_percent / 100.0
    buffed_rate = buffed_as * state.auto_attack_uptime
    if buffed_rate <= 0:
        return attack_cadence.counted_impacts(state.num_auto_attacks, normal_rate, phase)
    return list(
        attack_cadence.impact_times(
            attack_cadence.opener_spans(buffed_rate, empowered, normal_rate, state.fight_duration_seconds), state.impact_phase(buffed_as)
        )[: state.num_auto_attacks]
    )


def _install_swing_count(state: FightState, count: int) -> None:
    state.num_auto_attacks = count
    if state.damage_effects.stacking_pen is not None:
        state.resists.terminus_avg_pen = state.damage_effects.stacking_pen.average_pen(count)
    if state.declared.armor_shred is not None:
        state.resists.bc_reduction = state.declared.armor_shred.average_reduction(count)
    state.resists.resolve_magic()
    state.resists.resolve_armor()


def _actor_as_windows(state: FightState) -> tuple[AttackSpeedWindow, ...]:
    return tuple(window for window in state.event_attack_speed_windows if window.recipient_id == state.event_actor_id)


def _prepare_support_attack_schedule(state: FightState) -> None:
    windows = _actor_as_windows(state)
    if not windows or state.auto_attack_uptime <= 0:
        return
    if state.support_attack_times is not None:
        _install_swing_count(state, len(state.support_attack_times))
        return
    if isinstance(state.keystone_effect, (rune_effects.KeystoneHailOfBladesEffect, rune_effects.KeystoneLethalTempoEffect)):
        return
    schedule = state.declared.charged_strikes.swing_schedule
    if schedule is not None and schedule.schedules(one_rotation=state.one_rotation):
        base_rate = state.as_window_base_rate if state.as_window_end > 0 else state.attack_speed
        active_window = (
            rearmed_swings.ActiveWindow(
                state.as_window_start, state.as_window_end, (state.attack_speed - base_rate) / state.attack_speed_ratio * 100.0
            )
            if state.as_window_end > 0 and state.attack_speed_ratio > 0
            else None
        )
        state.support_attack_times = rearmed_swings.swing_times(
            schedule,
            attack_speed=base_rate,
            attack_speed_ratio=state.attack_speed_ratio,
            duration_seconds=state.fight_duration_seconds,
            phase=state.impact_phase(base_rate),
            uptime=state.auto_attack_uptime,
            critical_chance=state.champion_stats["critical_strike_chance"] / 100.0,
            active_window=active_window,
            extra_windows=windows,
        )
        if state.as_window_end > 0:
            state.as_window_pre_autos = sum(time < state.as_window_start for time in state.support_attack_times)
            state.as_window_autos = sum(state.as_window_start <= time < state.as_window_end for time in state.support_attack_times)
        _install_swing_count(state, len(state.support_attack_times))
        return
    base_rate = state.attack_speed
    if state.as_window_end > 0:
        base_rate = state.as_window_base_rate
        if state.attack_speed_ratio <= 0:
            raise ValueError("The champion attack-speed window requires a positive attack-speed ratio")
        windows += (
            AttackSpeedWindow(
                event_id=f"{state.event_actor_id}:{state.as_window_slot}:active",
                recipient_id=state.event_actor_id,
                start=state.as_window_start,
                end=state.as_window_end,
                bonus_percent=(state.attack_speed - base_rate) / state.attack_speed_ratio * 100.0,
                stack_group="champion_active",
            ),
        )
    state.support_attack_times = attack_times_for_windows(
        windows,
        attack_speed=base_rate,
        ratio=state.attack_speed_ratio,
        duration=state.fight_duration_seconds,
        uptime=state.auto_attack_uptime,
        phase=state.impact_phase(base_rate),
    )
    if state.as_window_end > 0:
        state.as_window_pre_autos = sum(time < state.as_window_start for time in state.support_attack_times)
        state.as_window_autos = sum(state.as_window_start <= time < state.as_window_end for time in state.support_attack_times)
    _install_swing_count(state, len(state.support_attack_times))


class _HailStacks:
    def __init__(self, effect: "rune_effects.KeystoneHailOfBladesEffect") -> None:
        self.effect = effect
        self.stacks = 0
        self.ready_at = float("-inf")
        self.active_until = float("-inf")
        self.activation_times: list[float] = []

    def arm(self, attack_time: float) -> None:
        if self.stacks <= 0 and attack_time + 1e-9 >= self.ready_at:
            self.stacks = self.effect.initial_stacks
            self.active_until = attack_time + self.effect.stack_duration_seconds
            self.activation_times.append(attack_time)

    def spend(self, attack_time: float) -> bool:
        if self.stacks <= 0 or attack_time > self.active_until + 1e-9:
            return False
        self.stacks -= 1
        self.active_until = attack_time + self.effect.stack_duration_seconds
        if self.stacks == 0:
            self.ready_at = attack_time + self.effect.cooldown_seconds
        return True

    def expire(self, time: float) -> bool:
        if time > self.active_until + 1e-9:
            if self.stacks > 0:
                self.stacks = 0
                self.ready_at = max(self.ready_at, self.active_until + self.effect.cooldown_seconds)
            return True
        return False


class HailSchedule(NamedTuple):
    times: list[float]
    active_indexes: list[int]
    activation_times: list[float]


class LethalTempoSchedule(NamedTuple):
    times: list[float]
    bolt_indexes: list[int]
    stack_counts: list[int]
    activation_times: list[float]


def _hail_attack_schedule(state: FightState, effect: "rune_effects.KeystoneHailOfBladesEffect") -> HailSchedule:
    base_rate = state.attack_speed * state.auto_attack_uptime
    if base_rate <= 0.0 or state.fight_duration_seconds <= 0.0 or effect.initial_stacks <= 0 or effect.stack_duration_seconds <= 0.0:
        return HailSchedule([], [], [])

    windows = _actor_as_windows(state)
    bonus_percent = effect.bonus_attack_speed_percent(state.is_melee)
    active_rate = calculate_attack_speed(state.attack_speed, state.attack_speed_ratio, bonus_percent) * state.auto_attack_uptime
    if active_rate <= 0.0:
        return HailSchedule([], [], [])

    times: list[float] = []
    active_indexes: list[int] = []
    hail = _HailStacks(effect)
    opening_rate = (
        calculate_attack_speed(state.attack_speed, state.attack_speed_ratio, window_bonus_at(windows, 0.0)) * state.auto_attack_uptime
    )
    current = state.impact_phase(state.attack_speed) / opening_rate
    duration = state.fight_duration_seconds

    while current < duration - 1e-12:
        attack_index = len(times)
        times.append(current)
        hail.arm(current)
        if hail.spend(current):
            active_indexes.append(attack_index)
        win_bonus = window_bonus_at(windows, current)
        cur_base_rate = calculate_attack_speed(state.attack_speed, state.attack_speed_ratio, win_bonus) * state.auto_attack_uptime
        cur_active_rate = (
            calculate_attack_speed(state.attack_speed, state.attack_speed_ratio, bonus_percent + win_bonus) * state.auto_attack_uptime
        )
        next_time = current + (1.0 / cur_active_rate if hail.stacks > 0 else 1.0 / cur_base_rate)
        if hail.expire(next_time):
            next_time = current + 1.0 / cur_base_rate
        current = next_time

    return HailSchedule(times, active_indexes, hail.activation_times)


def _prepare_hail_attack_schedule(state: FightState) -> None:
    effect = state.keystone_effect
    if not isinstance(effect, rune_effects.KeystoneHailOfBladesEffect):
        return
    schedule = _hail_attack_schedule(state, effect)
    state.hail_attack_times = tuple(schedule.times)
    state.hail_active_attack_indices = tuple(schedule.active_indexes)
    state.hail_activation_times = tuple(schedule.activation_times)
    _install_swing_count(state, len(schedule.times))


def _lethal_tempo_stacks_at(
    effect: "rune_effects.KeystoneLethalTempoEffect", stacks: int, last_attack: float | None, attack_time: float
) -> int:
    if last_attack is None or attack_time < last_attack + effect.stack_duration_seconds:
        return stacks
    elapsed = attack_time - (last_attack + effect.stack_duration_seconds)
    expired = 1 + math.floor(elapsed / effect.expiry_step_seconds + 1e-9)
    return max(0, stacks - expired)


def _lethal_tempo_attack_schedule(
    state: FightState, effect: "rune_effects.KeystoneLethalTempoEffect", attack_times: list[float] | None = None
) -> LethalTempoSchedule:
    base_rate = state.attack_speed * state.auto_attack_uptime
    if (
        base_rate <= 0.0
        or state.fight_duration_seconds <= 0.0
        or effect.max_stacks <= 0
        or effect.stack_duration_seconds <= 0.0
        or effect.expiry_step_seconds <= 0.0
    ):
        return LethalTempoSchedule([], [], [], [])

    generated = attack_times is None
    times = [] if generated else sorted(float(time) for time in attack_times or ())

    bolt_indexes: list[int] = []
    stack_counts: list[int] = []
    activation_times: list[float] = []
    stacks = 0
    last_attack: float | None = None

    def swing(attack_time: float) -> None:
        nonlocal stacks, last_attack
        stacks = _lethal_tempo_stacks_at(effect, stacks, last_attack, attack_time)
        if stacks <= 0:
            stacks = 0
            activation_times.append(attack_time)
        stacks = min(effect.max_stacks, stacks + 1)
        if stacks >= effect.max_stacks:
            bolt_indexes.append(len(stack_counts))
        stack_counts.append(stacks)
        last_attack = attack_time

    if generated:
        windows = _actor_as_windows(state)
        opening_rate = (
            calculate_attack_speed(state.attack_speed, state.attack_speed_ratio, window_bonus_at(windows, 0.0)) * state.auto_attack_uptime
        )
        current = state.impact_phase(state.attack_speed) / opening_rate
        while current < state.fight_duration_seconds - 1e-12:
            times.append(current)
            swing(current)
            bonus_percent = effect.attack_speed_percent(state.is_melee, stacks) + window_bonus_at(windows, current)
            rate = calculate_attack_speed(state.attack_speed, state.attack_speed_ratio, bonus_percent) * state.auto_attack_uptime
            if rate <= 0.0:
                break
            current += 1.0 / rate
        return LethalTempoSchedule(times, bolt_indexes, stack_counts, activation_times)

    for attack_time in times:
        swing(attack_time)
    return LethalTempoSchedule(times, bolt_indexes, stack_counts, activation_times)


def _prepare_lethal_tempo_attack_schedule(state: FightState) -> None:
    effect = state.keystone_effect
    if not isinstance(effect, rune_effects.KeystoneLethalTempoEffect):
        return
    schedule = _lethal_tempo_attack_schedule(state, effect)
    state.lethal_attack_times = tuple(schedule.times)
    state.lethal_bolt_attack_indices = tuple(schedule.bolt_indexes)
    state.lethal_stack_counts = tuple(schedule.stack_counts)
    state.lethal_activation_times = tuple(schedule.activation_times)
    _install_swing_count(state, len(schedule.times))


def _auto_attack_timestamps(state: FightState) -> list[float]:
    times = (
        list(state.hail_attack_times)
        if state.hail_attack_times
        else (list(state.lethal_attack_times) if state.lethal_attack_times else _base_auto_attack_timestamps(state))
    )
    return _apply_spellblade_attack_speed(state, times)


def _restore_stream_attack_timestamps(state: FightState) -> list[float]:
    if state.hail_attack_times:
        return list(state.hail_attack_times)
    if state.lethal_attack_times:
        return list(state.lethal_attack_times)
    effect = state.keystone_effect
    if isinstance(effect, rune_effects.KeystoneHailOfBladesEffect):
        times = _hail_attack_schedule(state, effect).times
    elif isinstance(effect, rune_effects.KeystoneLethalTempoEffect):
        times = _lethal_tempo_attack_schedule(state, effect).times
    else:
        times = []
    return list(times) if times else _base_auto_attack_timestamps(state)


def _apply_spellblade_attack_speed(state: FightState, times: list[float]) -> list[float]:
    bonus_percent = state.spellblade_attack_speed_percent
    proc_times = state.spellblade_proc_times
    if bonus_percent <= 0.0 or not proc_times or len(times) < 2:
        return times
    normal_rate = state.attack_speed * state.auto_attack_uptime
    buffed_rate = calculate_attack_speed(state.attack_speed, state.attack_speed_ratio, bonus_percent) * state.auto_attack_uptime
    if normal_rate <= 0.0 or buffed_rate <= normal_rate:
        return times
    normal_interval = 1.0 / normal_rate
    buffed_interval = 1.0 / buffed_rate
    advance = normal_interval - buffed_interval
    adjusted = list(times)
    next_swing = 0
    for proc_time in proc_times:
        while next_swing < len(adjusted) and adjusted[next_swing] < proc_time:
            next_swing += 1
        if next_swing >= len(adjusted) - 1:
            break
        gap = adjusted[next_swing + 1] - adjusted[next_swing]
        clamped_advance = min(advance, max(0.0, gap))
        for index in range(next_swing + 1, len(adjusted)):
            adjusted[index] -= clamped_advance
        next_swing += 1
    return adjusted
