import re
from typing import Any

from ..ability_prose import CachedSentence
from ..ability_spec import DamagePart
from ..binary_roots import data_value, spell_object, uniform_spell_field
from ..stat_formulas import effective_cooldown
from .charge_cadence import ChargeRule
from .contract_vocabulary import coverage
from .engine import SlotCtx, build_parser
from .module_helpers import ability_slot, clamp, ranked_slot
from .slot_control import extract_recharge
from .slot_entries import attach_self_shield, damage_entry
from .slot_extract import (ability_name, extract_cast_time, extract_cooldown, extract_named, extract_value,)

_VI_Q_SPELL = spell_object("Vi", "ViQ")
_Q_MAX_CHARGE_SECONDS = uniform_spell_field(_VI_Q_SPELL, "mChannelDuration")
_Q_MIN_RANGE = data_value(_VI_Q_SPELL, "MinDashRange")
_Q_MAX_RANGE = _Q_MIN_RANGE + data_value(_VI_Q_SPELL, "ExtraDashRangeAtMaxCharge")
_Q_MIN_SPEED = 1450.0
_Q_MAX_SPEED = 1540.0
_Q_MAX_BONUS_MULTIPLIER = data_value(_VI_Q_SPELL, "MaxDamageMult") - 1.0

_VI_W_SPELL = spell_object("Vi", "ViW")
_W_STACKS_REQUIRED = int(data_value(_VI_W_SPELL, "StacksBeforeEffect")) + 1
_W_ARMOR_REDUCTION_PERCENT = data_value(_VI_W_SPELL, "ShredAmount")
_W_DEBUFF_DURATION = data_value(_VI_W_SPELL, "MarkerBuffDuration")
_W_STACK_DURATION = data_value(_VI_W_SPELL, "SharedBuffsDuration")

_VI_R_SPELL = spell_object("Vi", "ViR")

_ABILITY_HIT = 0
_ATTACK = 1

_R_GRAB_DAMAGE_DELAY = 0.75
_R_GRAB_RANGE = 300.0
_R_INITIAL_SPEED = data_value(_VI_R_SPELL, "RBaseSpeed")

def _q_geometry(ctx: SlotCtx) -> tuple[float, float, float, float]:
    charge = clamp(float(ctx.options.get("q_charge_seconds", _Q_MAX_CHARGE_SECONDS)), 0.0, _Q_MAX_CHARGE_SECONDS,)
    fraction = charge / _Q_MAX_CHARGE_SECONDS
    allowed_range = _Q_MIN_RANGE + (_Q_MAX_RANGE - _Q_MIN_RANGE) * fraction
    requested_distance = max(0.0, float(ctx.option("q_dash_distance")))
    distance = min(requested_distance, allowed_range)
    speed = _Q_MIN_SPEED + (_Q_MAX_SPEED - _Q_MIN_SPEED) * fraction
    return fraction, distance, speed, charge + distance / speed

def _is_primary_target(ctx: SlotCtx) -> bool:
    return int(ctx.target_stat("roster_target_index")) == 0

_P_SHIELD = CachedSentence(
    re.compile(
        r"shield equal to\s+(?P<percent>\d+(?:\.\d+)?)%\s+of her maximum health "
        r"for\s+(?P<seconds>\d+(?:\.\d+)?)\s+seconds",
        re.IGNORECASE,
    ),
    missing=(
        "Vi P (Blast Shield): the cached innate no longer states the shield "
        "('shield equal to N% of her maximum health for N seconds')"
    ),
)

_SHIELD_CARRIERS = ("Q", "E", "R")

def _carry_blast_shield(ctx: SlotCtx, entry: dict[str, Any]) -> dict[str, Any]:
    if any((ctx.results.get(slot) or {}).get("self_shield_events") for slot in _SHIELD_CARRIERS):
        return entry
    ability = ctx.ability("P")
    if ability is None:
        return entry
    shield = _P_SHIELD.match(ability)
    percent = float(shield.group("percent"))
    duration = float(shield.group("seconds"))
    amount = percent / 100.0 * ctx.stat("health")
    if amount <= 0.0:
        return entry
    return attach_self_shield(
        entry,
        amount=amount,
        duration=duration,
        source=ability_name(ability),
        detail=(f"{entry.get('detail', '')}; Blast Shield {percent:g}% of " f"maximum health ({amount:.0f}) for {duration:g}s").strip("; "),
    )

def _w_trigger_slot(ctx: SlotCtx) -> str | None:
    if ctx.rank_for("W") < 1:
        return None
    stacks = int(clamp(float(ctx.option("denting_blows_starting_stacks")), 0.0, 2.0,))
    if ctx.rank_for("Q") > 0:
        stacks += 1
        if stacks >= _W_STACKS_REQUIRED:
            return "Q"
    stacks %= _W_STACKS_REQUIRED
    if ctx.rank_for("E") > 0 and _is_primary_target(ctx):
        stacks += 1
        if stacks >= _W_STACKS_REQUIRED:
            return "E"
    return None

def _w_percent(ctx: SlotCtx) -> float:
    ability = ctx.ability("W")
    if ability is None:
        raise ValueError("Vi W data is unavailable")
    rank = ctx.rank_for("W")
    base_percent = extract_value(ability, "Bonus Physical Damage", rank)
    per_100_bonus_ad = extract_value(ability, "Bonus Physical Damage", rank, modifier_index=1)
    return base_percent + per_100_bonus_ad * float(ctx.stat("bonus_attack_damage")) / (100.0)

def _w_shred_debuff() -> dict[str, float]:
    return {"armor_reduction_percent": _W_ARMOR_REDUCTION_PERCENT, "duration": _W_DEBUFF_DURATION}

def _w_proc(ctx: SlotCtx, hit_time: float) -> dict[str, Any]:
    ability = ctx.ability("W")
    if ability is None:
        raise ValueError("Vi W data is unavailable")
    max_health = float(ctx.target_stat("target_max_health"))
    percent = _w_percent(ctx)
    raw = max_health * percent / 100.0

    def max_health_damage(_missing_ratio: float, live_target_max_health: float | None = None,) -> float:
        live_max = (max_health if live_target_max_health is None else live_target_max_health)
        return live_max * percent / 100.0

    return {
        "name": ability_name(ability),
        "breakdown_key": "passive_proc_W",
        "parts": (DamagePart("physical", raw, hp_scaled_damage=max_health_damage, time_offset=hit_time,),),
        "target_debuff": _w_shred_debuff(),
        "detail": (f"third stack: {percent:g}% target max HP, then " f"{_W_ARMOR_REDUCTION_PERCENT:g}% armor reduction"),
    }

def _timed_window(ctx: SlotCtx) -> float | None:
    duration = ctx.options.get("fight_duration_seconds")
    return None if duration is None else float(duration)

def _timed_cast_starts(ctx: SlotCtx, duration: float) -> dict[str, list[float]]:
    haste = ctx.stat("ability_haste") + ctx.stat("basic_ability_haste")
    keys: list[str] = []
    cast_times: dict[str, float] = {}
    cooldowns: dict[str, float] = {}
    q_ability = ctx.ability("Q")
    if q_ability is not None and ctx.rank_for("Q") >= 1:
        keys.append("Q")
        cast_times["Q"] = clamp(float(ctx.option("q_charge_seconds")), 0.0, _Q_MAX_CHARGE_SECONDS)
        cooldowns["Q"] = effective_cooldown(extract_cooldown(q_ability, ctx.rank_for("Q")), haste)
    e_ability = ctx.ability("E")
    if e_ability is not None and ctx.rank_for("E") >= 1:
        keys.append("E")
        cast_times["E"] = 0.0
        cooldowns["E"] = effective_cooldown(extract_recharge(e_ability, ctx.rank_for("E")), haste)

    times: dict[str, list[float]] = {"Q": [], "E": []}
    next_ready = dict.fromkeys(keys, 0.0)
    pending = set(keys)
    now = 0.0
    while pending and now <= duration + 1e-9:
        ready = [key for key in keys if key in pending and next_ready[key] <= now + 1e-9]
        if not ready:
            now = min(next_ready[key] for key in pending)
            continue
        key = ready[0]
        times[key].append(now)
        if cooldowns[key] <= 0:
            pending.remove(key)
        else:
            next_ready[key] = now + cast_times[key] + cooldowns[key]
        now += cast_times[key]
    return times

def _denting_stream(ctx: SlotCtx, duration: float) -> list[tuple[float, int]]:
    swings = ctx.ambient_swings(duration)
    events = [(time, _ATTACK) for time in swings]
    if not ctx.option("auto_attacks_only"):
        starts = _timed_cast_starts(ctx, duration)
        q_hit_offset = _q_geometry(ctx)[3]
        events.extend((start + q_hit_offset, _ABILITY_HIT) for start in starts["Q"])
        if not swings and _is_primary_target(ctx):
            events.extend((start, _ABILITY_HIT) for start in starts["E"])
    events.sort()
    return events

@ability_slot()
def _denting_blows_timed(ctx: SlotCtx, ability: dict[str, Any]) -> dict[str, Any] | None:
    duration = _timed_window(ctx)
    if duration is None or ctx.rank_for("W") < 1:
        return None

    stacks = int(clamp(float(ctx.option("denting_blows_starting_stacks")), 0.0, 2.0))
    last_application = 0.0 if stacks else None
    proc_times: list[float] = []
    for time, _kind in _denting_stream(ctx, duration):
        if last_application is not None and time - last_application > (_W_STACK_DURATION):
            stacks = 0
        stacks += 1
        last_application = time
        if stacks >= _W_STACKS_REQUIRED:
            proc_times.append(time)
            stacks = 0
            last_application = None
    if not proc_times:
        return None

    percent = _w_percent(ctx)
    raw = float(ctx.target_stat("target_max_health")) * percent / 100.0
    procs = len(proc_times)
    return {
        "name": ability_name(ability),
        "damage_type": "physical",
        "total_raw": raw * procs,
        "parts": (DamagePart("physical", raw),),
        "proc_count": procs,
        "damage_events": [{"time": time, "damage_type": "physical", "damage": raw, "event_precision": "exact"} for time in proc_times],
        "event_phase": "effect",
        "target_max_health_sensitive": True,
        "unit": "procs",
        "detail": (f"{procs} third-stack proc(s) ({percent:g}% target max HP each) " f"over {duration:g}s"),
    }

@ranked_slot
def _vault_breaker(ctx: SlotCtx, ability: dict[str, Any], rank: int) -> dict[str, Any] | None:
    minimum = extract_named(ability, "Minimum Physical Damage", rank, ctx.stats, ctx.target)
    fraction, distance, speed, hit_time = _q_geometry(ctx)
    multiplier = 1.0 + _Q_MAX_BONUS_MULTIPLIER * fraction
    raw = minimum * multiplier
    entry = damage_entry(ability_name(ability), rank, extract_cooldown(ability, rank), raw, "physical",)
    entry["cast_time"] = fraction * _Q_MAX_CHARGE_SECONDS
    entry["parts"] = (DamagePart("physical", raw, time_offset=hit_time),)
    entry["detail"] = (f"{fraction * _Q_MAX_CHARGE_SECONDS:.2f}s charge; " f"{distance:.0f} range at {speed:.0f} speed")
    if _timed_window(ctx) is not None:
        if "W" in ctx.results:
            entry["target_debuff"] = _w_shred_debuff()
    elif _w_trigger_slot(ctx) == "Q":
        entry["post_hit_proc"] = _w_proc(ctx, hit_time)
        entry["target_max_health_sensitive"] = True
    return _carry_blast_shield(ctx, entry)

def _e_hit_time(ctx: SlotCtx) -> float:
    q_time = _q_geometry(ctx)[3] if ctx.rank_for("Q") > 0 else 0.0
    delay = clamp(float(ctx.option("e_attack_delay")), 0.0, 2.0,)
    return q_time + delay

@ranked_slot
def _relentless_force(ctx: SlotCtx, ability: dict[str, Any], rank: int) -> dict[str, Any] | None:
    flat = extract_value(ability, "Physical Damage", rank)
    total_ad = float(ctx.stat("attack_damage"))
    ability_power = float(ctx.stat("ability_power"))
    hit_time = _e_hit_time(ctx)
    primary = _is_primary_target(ctx)

    if primary:
        rider = flat + 0.10 * total_ad + ability_power
        entry = damage_entry(ability_name(ability), rank, extract_recharge(ability, rank), rider, "physical",)
        entry["parts"] = (DamagePart("physical", rider, time_offset=hit_time),)
        entry["empowers_next_auto"] = {"authored_timing": {"first_attack_delay": hit_time, "attack_interval": 1.0}}
        entry["applies_item_on_hits"] = {"effectiveness": 1.0, "hits": 1, "triggers": ("on_hit", "on_attack")}
        entry["detail"] = "primary empowered attack (attack reset)"
        if _timed_window(ctx) is None and _w_trigger_slot(ctx) == "E":
            entry["post_hit_proc"] = _w_proc(ctx, hit_time)
            entry["target_max_health_sensitive"] = True
    else:
        raw = flat + 1.10 * total_ad + ability_power
        entry = damage_entry(ability_name(ability), rank, extract_recharge(ability, rank), raw, "physical",)
        entry["parts"] = (DamagePart("physical", raw, time_offset=hit_time),)
        entry["detail"] = "secondary cone target; no crit or W stack"
    if _timed_window(ctx) is not None and "W" in ctx.results and "Q" not in ctx.results:
        entry["target_debuff"] = _w_shred_debuff()
    return _carry_blast_shield(ctx, entry)

@ranked_slot
def _cease_and_desist(ctx: SlotCtx, ability: dict[str, Any], rank: int) -> dict[str, Any] | None:
    raw = extract_named(ability, "Physical Damage", rank, ctx.stats, ctx.target)
    sequence_start = (_e_hit_time(ctx) if ctx.rank_for("E") > 0 else (_q_geometry(ctx)[3] if ctx.rank_for("Q") > 0 else 0.0))
    distance = clamp(float(ctx.option("r_start_distance")), _R_GRAB_RANGE, 800.0)
    approach = max(0.0, distance - _R_GRAB_RANGE) / _R_INITIAL_SPEED
    cast_time = extract_cast_time(ability)
    hit_time = sequence_start + cast_time + approach + _R_GRAB_DAMAGE_DELAY
    entry = damage_entry(ability_name(ability), rank, extract_cooldown(ability, rank), raw, "physical",)
    entry["parts"] = (DamagePart("physical", raw, time_offset=hit_time),)
    entry["detail"] = ("primary grab" if _is_primary_target(ctx) else "enemy crossed in R path")
    return _carry_blast_shield(ctx, entry)

CAST_ORDER = ("Q", "E", "R")
CUSTOM_CAST_ORDER_REFUSAL = ("Vi uses the certified Q -> E -> R sequence; custom cast orders are not " "available yet.")

SLOTS = {"W": _denting_blows_timed, "Q": _vault_breaker, "E": _relentless_force, "R": _cease_and_desist}

MODULE_CC = {"Q": "knockback", "E": "none", "R": "knockup", "W": "none"}

CHARGE_RULES = {
    "E": ChargeRule(
        why=(
            "E (Excessive Force) banks charges on its cached "
            "rechargeRate (8s at rank 5), which this slot already "
            "prices. The cached stock of 2 is not spent here because "
            "this module keeps its own cast sequence and schedules E "
            "itself, where a pool in the shared scheduler reaches "
            "nothing."
        ),
        charges=1,
    )
}
parse_abilities = build_parser(SLOTS, "Vi", cc_kinds=MODULE_CC, charge_rules=CHARGE_RULES)

MODULE_COVERAGE = coverage()
COVERAGE_CHANNELS = {"P": ("self_shield_events",)}
