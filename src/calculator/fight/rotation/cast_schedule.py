from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from ... import item_effects
from ...ability_atoms import ability_field
from ...stats import effective_cooldown
from ...trigger_stream import is_immobilizing_event
from ...champions.cast_arming import declared_rules, ready_at
from ..cast_control_marker import _declared_cc_marker
from ..cast_slots import _base_slot, _slot_is_cast, slot_cast_start
from ..empower_declaration import _empower_cooldown_delay
from .cast_resource_lockout import LockoutWalk, declared_rule
from ..results import RotationResult
from ..state import FightState

@dataclass(frozen=True, slots=True)
class CooldownRefunds:
    navori_refund: float = 0.0
    autos_per_second: float = 0.0

    @classmethod
    def of(cls, result: "RotationResult") -> "CooldownRefunds":
        return cls(navori_refund=result.navori_refund, autos_per_second=result.autos_per_second,)

NO_REFUNDS = CooldownRefunds()

def _attack_paid_cooldown(
    base_cd: float,
    autos_per_second: float,
    *,
    refund_percent: float = 0.0,
    flat_refund: float = 0.0,
    refund_window: tuple[float, float] | None = None,
    cooldown_start: float = 0.0,
) -> float:
    if base_cd <= 0 or autos_per_second <= 0:
        return base_cd
    if refund_percent <= 0 and flat_refund <= 0:
        return base_cd

    retain = 1.0 - refund_percent
    auto_interval = 1.0 / autos_per_second
    remaining = base_cd
    elapsed = 0.0

    next_auto = auto_interval
    while remaining > 0:
        if next_auto > remaining:
            elapsed += remaining
            break
        elapsed += next_auto
        remaining -= next_auto
        if refund_percent > 0:
            remaining *= retain
        if flat_refund > 0 and _inside(refund_window, cooldown_start + elapsed):
            remaining -= flat_refund
        next_auto = auto_interval

    return elapsed

def _inside(window: tuple[float, float] | None, moment: float) -> bool:
    if window is None:
        return False
    start, end = window
    return start - _CAST_SCHEDULE_EPS <= moment < end + _CAST_SCHEDULE_EPS

@dataclass(frozen=True, slots=True)
class _SwingRefund:
    owner: str
    seconds_per_attack: float
    slots: frozenset[str]
    start: float
    end: float

def declares_swing_cooldown_refund(state: "FightState") -> bool:
    return any(isinstance(info, Mapping) and info.get("swing_cooldown_refund") for info in state.ability_damages.values())

def _kit_swing_refund(state: "FightState") -> "_SwingRefund | None":
    declared = [
        (key, info["swing_cooldown_refund"])
        for key, info in state.ability_damages.items()
        if isinstance(info, Mapping) and info.get("swing_cooldown_refund")
    ]
    if len(declared) > 1:
        raise ValueError(
            f"rows {sorted(key for key, _ in declared)!r} each declare "
            "swing_cooldown_refund; how two flat refunds on one attack "
            "combine is not sourced, so the engine refuses rather than choosing"
        )
    if not declared:
        return None
    key, payload = declared[0]
    seconds = float(payload["seconds_per_attack"])
    window = float(payload["window_seconds"])
    slots = frozenset(str(slot) for slot in payload["slots"])
    if seconds <= 0.0 or window <= 0.0 or not slots:
        raise ValueError(
            f"{key!r} declares a swing_cooldown_refund with no effect "
            f"(seconds_per_attack={seconds!r}, window_seconds={window!r}, "
            f"slots={sorted(slots)!r}); every number of the rule is sourced"
        )
    if not _slot_is_cast(key, state.ability_damages[key], list(state.cast_order), casts_nothing=state.auto_attacks_only,):
        return None
    start = slot_cast_start(state, key)
    return _SwingRefund(key, seconds, slots, start, start + window)

def _immobilize_ability_haste(state: "FightState", ability_info: Mapping[str, Any]) -> float:
    if not is_immobilizing_event(_declared_cc_marker(ability_info)):
        return 0.0
    return item_effects.immobilize_ability_haste(state.items)

def _effective_timed_cooldown(
    state: "FightState",
    refunds: "CooldownRefunds",
    ability_key: str,
    ability_info: dict,
    *,
    basic_ability_haste: float,
    control_applies: bool = True,
    own_casts: Sequence[float] = (),
    now: float | None = None,
    cooldown_start: float | None = None,
) -> float:
    base_cd = ability_field(ability_info, "cooldown")
    if now is not None:
        base_cd = _stack_shortened(ability_info, base_cd, own_casts, now)
    slot = _base_slot(ability_key)
    total_haste = state.ability_haste
    if slot in ("Q", "W", "E"):
        total_haste += basic_ability_haste
    elif slot == "R":
        total_haste += float(state.champion_stats["ultimate_haste"])
    if control_applies:
        total_haste += _immobilize_ability_haste(state, ability_info)
    cd = effective_cooldown(base_cd, total_haste)
    navori = refunds.navori_refund if slot in ("Q", "W", "E") else 0.0
    kit = _kit_swing_refund(state) if cooldown_start is not None else None
    flat = (kit.seconds_per_attack if kit is not None and (ability_key in kit.slots or slot in kit.slots) else 0.0)
    if cd > 0 and (navori > 0 or flat > 0):
        cd = _attack_paid_cooldown(
            cd,
            refunds.autos_per_second,
            refund_percent=navori,
            flat_refund=flat,
            refund_window=(kit.start, kit.end) if flat > 0 else None,
            cooldown_start=cooldown_start or 0.0,
        )
    return cd

def _stack_shortened(ability_info: Mapping[str, Any], cooldown: float, own_casts: Sequence[float], now: float,) -> float:
    payload = ability_info.get("stack_scaled_cooldown")
    if not payload:
        return cooldown
    for required in ("by_stacks", "stack_seconds"):
        if payload.get(required) is None:
            raise ValueError(f"stack_scaled_cooldown declares no {required!r}; every number " "of the rule is sourced by the module")
    by_stacks = [float(value) for value in payload["by_stacks"]]
    if not by_stacks or any(value <= 0.0 for value in by_stacks):
        raise ValueError(
            "stack_scaled_cooldown's by_stacks holds a cooldown at or below "
            "zero, which would let the slot recast without the clock moving"
        )
    window = float(payload["stack_seconds"])
    live = sum(1 for cast in own_casts if now - cast < window)
    level = min(live, len(by_stacks) - 1)
    return cooldown * by_stacks[level] / by_stacks[0]

def _cooldown_ready_at(state: "FightState", cooldown_start: float, cooldown: float) -> float:
    if (
        cooldown <= 0.0
        or state.actualizer_active_until <= cooldown_start + _CAST_SCHEDULE_EPS
        or state.actualizer_basic_cooldown_multiplier >= 1.0
    ):
        return cooldown_start + cooldown
    progress_rate = 1.0 / state.actualizer_basic_cooldown_multiplier
    active_seconds = state.actualizer_active_until - cooldown_start
    active_progress = active_seconds * progress_rate
    if active_progress >= cooldown:
        return cooldown_start + cooldown / progress_rate
    return state.actualizer_active_until + (cooldown - active_progress)

_CAST_SCHEDULE_EPS = 1e-9

def _ridden_parent_slot(info: Mapping[str, Any]) -> str | None:
    parent = info.get("recast_of")
    if not parent:
        return None
    return parent if float(ability_field(info, "cooldown")) > 0 else None

def _lockout_walk(state: "FightState") -> LockoutWalk | None:
    if state.one_rotation or state.auto_attacks_only:
        return None
    rule = declared_rule(state.ability_damages)
    return LockoutWalk(rule) if rule is not None else None

def _schedule_authored_casts(state: "FightState", refunds: "CooldownRefunds", basic_ability_haste: float) -> dict[str, list[float]]:
    times: dict[str, list[float]] = {key: [] for key in state.cast_order}
    ready: dict[str, float] = {}
    hands_free = 0.0
    walk = _lockout_walk(state)
    for event in state.combat_events or ():
        if event.caster_id != state.event_actor_id:
            continue
        key = event.slot
        info = state.ability_damages.get(key)
        if info is None or key not in times:
            raise ValueError(f"Cast {event.id}: {key} is unavailable at this rank")
        if event.time >= state.fight_duration_seconds:
            raise ValueError(f"Cast {event.id}: time must precede the fight end")
        if event.time + _CAST_SCHEDULE_EPS < max(hands_free, ready.get(key, 0.0)):
            raise ValueError(f"Cast {event.id}: cast time or cooldown is still active")
        if times[key] and key == "R" and not state.ultimate_recasts:
            raise ValueError(f"Cast {event.id}: this ultimate supports one cast")
        cast_time = ability_field(info, "cast_time")
        hands_free = event.time + cast_time
        if walk is not None:
            locked = walk.cast(key, event.time, hands_free)
            if locked > 0.0:
                hands_free = max(hands_free, locked)
        cooldown_start = hands_free + _empower_cooldown_delay(info.get("empowers_next_auto"))
        cooldown = _effective_timed_cooldown(
            state,
            refunds,
            key,
            info,
            basic_ability_haste=basic_ability_haste,
            control_applies=event.caster_id.startswith("enemy:")
            != event.recipient_id.startswith("enemy:"),
            own_casts=[*times[key], event.time],
            now=event.time,
            cooldown_start=cooldown_start,
        )
        if times[key] and cooldown <= 0:
            raise ValueError(f"Cast {event.id}: this slot has no certified recast cooldown")
        ready[key] = _cooldown_ready_at(state, cooldown_start, cooldown)
        times[key].append(event.time)
    return times

def _schedule_shared_casts(state: "FightState", refunds: "CooldownRefunds", basic_ability_haste: float,) -> dict[str, list[float]]:
    if state.combat_events is not None:
        return _schedule_authored_casts(state, refunds, basic_ability_haste)
    duration = state.fight_duration_seconds
    walk = _lockout_walk(state)
    seen: set[str] = set()
    keys: list[str] = []
    for key in state.cast_order:
        info = state.ability_damages.get(key)
        if info is None:
            continue
        parent = _ridden_parent_slot(info)
        if not (parent and parent in seen):
            keys.append(key)
        seen.add(key)
    cooldowns = {
        key: _effective_timed_cooldown(state, refunds, key, state.ability_damages[key], basic_ability_haste=basic_ability_haste,)
        for key in keys
    }
    cast_times = {key: ability_field(state.ability_damages[key], "cast_time") for key in keys}
    cooldown_delays = {key: _empower_cooldown_delay(state.ability_damages[key].get("empowers_next_auto")) for key in keys}
    once_only_ultimate = not state.ultimate_recasts
    single_cast = {key for key in keys if cooldowns[key] <= 0 or (once_only_ultimate and _base_slot(key) == "R")}

    pools = {key: float(ability_field(state.ability_damages[key], "charge_pool")) for key in keys}
    between_casts = {key: float(ability_field(state.ability_damages[key], "charge_between_casts")) for key in keys}
    stock = dict(pools)
    stock_time = dict.fromkeys(keys, 0.0)

    times: dict[str, list[float]] = {key: [] for key in keys}
    next_ready = dict.fromkeys(keys, 0.0)
    for key, rule in declared_rules(state.ability_damages).items():
        if key in next_ready:
            armed = ready_at(rule, state.ambient_impacts(),)
            next_ready[key] = min(armed, duration + 1.0)
    pending = set(keys)
    now = 0.0
    while pending and now <= duration + _CAST_SCHEDULE_EPS:
        if walk is not None and walk.blocked_until() > now + _CAST_SCHEDULE_EPS:
            now = walk.blocked_until()
            continue
        ready = [key for key in keys if key in pending and next_ready[key] <= now + _CAST_SCHEDULE_EPS]
        if not ready:
            now = min(next_ready[key] for key in pending)
            continue
        key = ready[0]
        times[key].append(now)
        if walk is not None:
            walk.cast(key, now, now + cast_times[key])
        if key in single_cast:
            pending.remove(key)
        else:
            cooldown_start = now + cast_times[key] + cooldown_delays[key]
            next_ready[key] = _cooldown_ready_at(
                state,
                cooldown_start,
                _effective_timed_cooldown(
                    state,
                    refunds,
                    key,
                    state.ability_damages[key],
                    basic_ability_haste=basic_ability_haste,
                    own_casts=times[key],
                    now=now,
                    cooldown_start=cooldown_start,
                ),
            )
            if pools[key] > 1.0:
                next_ready[key] = _charge_ready_at(
                    state,
                    stock,
                    stock_time,
                    key,
                    now=now,
                    cooldown_start=cooldown_start,
                    recharge=cooldowns[key],
                    pool=pools[key],
                    gap=between_casts[key],
                )
        now += cast_times[key]
    if walk is not None:
        state.lockout_windows = tuple(walk.windows)
    return times

def _charge_ready_at(
    state: "FightState",
    stock: dict[str, float],
    stock_time: dict[str, float],
    key: str,
    *,
    now: float,
    cooldown_start: float,
    recharge: float,
    pool: float,
    gap: float,
) -> float:
    banked = min(pool, stock[key] + _accrued(stock_time[key], now, recharge)) - 1.0
    stock[key] = banked
    stock_time[key] = now
    if banked >= 1.0:
        return now + gap
    if recharge <= 0.0:
        return now + gap
    ready = _cooldown_ready_at(state, cooldown_start, recharge * (1.0 - banked))
    return max(ready, now + gap)

def _accrued(start: float, end: float, recharge: float) -> float:
    if recharge <= 0.0 or end <= start:
        return 0.0
    return (end - start) / recharge

def _disclose_ultimate_cast_rule(state: "FightState", timed_mode: bool) -> None:
    if timed_mode is False or state.ultimate_recasts:
        return
    for key, info in state.ability_damages.items():
        if _base_slot(key) != "R" or not _slot_is_cast(key, info, state.cast_order):
            continue
        cooldown = effective_cooldown(ability_field(info, "cooldown"), state.ability_haste + float(state.champion_stats["ultimate_haste"]),)
        if 0.0 < cooldown <= state.fight_duration_seconds:
            state.notes.append(
                f"{info.get('name', key)} is cast once: the timed scheduler "
                "recasts an ultimate only for a module that certifies it "
                "(ULTIMATE_RECASTS), so ultimate haste does not change this "
                f"fight even though the hasted cooldown is {cooldown:.1f}s."
            )
