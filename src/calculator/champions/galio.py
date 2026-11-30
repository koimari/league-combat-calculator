import math
import re
from typing import Any

from ..ability_prose import CachedSentence
from ..ability_spec import DamagePart
from ..binary_roots import data_value, spell_object, uniform_spell_field
from .engine import SlotCtx, build_parser
from .module_helpers import ability_slot, named_damage, ranked_slot
from .shared_option_keys import PASSIVE_PROCS_OPTION
from .slot_entries import damage_entry
from .slot_extract import (ability_name, extract_cast_time, extract_cooldown, extract_named,)

_Q_TORNADO_FIRST_TICK = 0.75
_W_DAMAGE_CAP_TIME = 1.25
_W_DAMAGE_STEP = 0.16
_W_RECAST_LOCKOUT = 0.4
_E_DASH_SPEED = 2300.0

_GALIO_Q_SPELL = spell_object("Galio", "GalioQ")
_Q_TORNADO_TICKS = int(data_value(_GALIO_Q_SPELL, "TornadoTicks"))
_Q_TORNADO_TICK_INTERVAL = (data_value(_GALIO_Q_SPELL, "SuperQDuration") / _Q_TORNADO_TICKS)
_W_MAX_CHARGE = data_value(spell_object("Galio", "GalioW"), "MaxChargeDuration")
_R_LANDING_TIME = uniform_spell_field(spell_object("Galio", "GalioR"), "mChannelDuration")

_SMASH_REDUCTION = CachedSentence(
    re.compile(r"cooldown is reduced by (?P<value>\d+(?:\.\d+)?) seconds"),
    missing=("Galio P: the cached innate no longer states Colossal Smash's " "cooldown reduction ('cooldown is reduced by N seconds')"),
)

@ability_slot()
def _colossal_smash(ctx: SlotCtx, ability: dict[str, Any]) -> dict[str, Any] | None:
    conversions = max(0, int(ctx.option(PASSIVE_PROCS_OPTION)))
    total_modified_raw = extract_named(ability, "Bonus Magic Damage", ctx.level, ctx.stats, ctx.target,)
    total_ad = float(ctx.stat("attack_damage"))
    return {
        "name": ability_name(ability),
        "armed_procs": {
            "arming_slots": ("Q", "W", "E", "R"),
            "max_stacks": 1,
            "cooldown": extract_cooldown(ability, ctx.rank_for()),
            "cooldown_reduction_per_cast": _SMASH_REDUCTION.value(ability),
            "armed_at_start": True,
            "requested": ctx.options.get(PASSIVE_PROCS_OPTION) is not None,
        },
        "auto_attack_conversion": {
            "name": ability_name(ability),
            "count": conversions,
            "bonus_raw": max(0.0, total_modified_raw - total_ad),
            "damage_type": "magic",
        },
    }

@ranked_slot
def _winds_of_war(ctx: SlotCtx, ability: dict[str, Any], rank: int) -> dict[str, Any] | None:

    cast_time = extract_cast_time(ability)
    gust = extract_named(ability, "Magic Damage", rank, ctx.stats, ctx.target)
    ap = float(ctx.stat("ability_power"))
    target_max_health = float(ctx.target_stat("target_max_health"))
    per_tick = target_max_health * (0.02 + ap * 0.0001)

    def max_health_tick(_missing_ratio: float, live_target_max_health: float | None = None,) -> float:
        live_max = (target_max_health if live_target_max_health is None else live_target_max_health)
        return live_max * (0.02 + ap * 0.0001)

    total = gust + per_tick * _Q_TORNADO_TICKS
    entry = damage_entry(ability_name(ability), rank, extract_cooldown(ability, rank), total, "magic",)
    entry["parts"] = (
        DamagePart("magic", gust, time_offset=cast_time),
        DamagePart(
            "magic",
            per_tick,
            hp_scaled_damage=max_health_tick,
            count=_Q_TORNADO_TICKS,
            time_offset=_Q_TORNADO_FIRST_TICK,
            hit_interval=_Q_TORNADO_TICK_INTERVAL,
        ),
    )
    entry["cast_time"] = cast_time
    entry["target_max_health_sensitive"] = True
    entry["detail"] = "1 gust + 4 tornado ticks over 2 seconds"
    return entry

@ranked_slot
def _shield_of_durand(ctx: SlotCtx, ability: dict[str, Any], rank: int) -> dict[str, Any] | None:

    charge = min(_W_MAX_CHARGE, max(0.0, float(ctx.options.get("w_charge_seconds", _W_DAMAGE_CAP_TIME))),)
    if charge >= _W_DAMAGE_CAP_TIME - 1e-9:
        steps = 8
    else:
        steps = min(7, math.floor((charge + 1e-9) / _W_DAMAGE_STEP))
    multiplier = 1.0 + 0.25 * steps
    minimum = extract_named(ability, "Minimum Magic Damage", rank, ctx.stats, ctx.target,)
    total = minimum * multiplier
    entry = damage_entry(ability_name(ability), rank, extract_cooldown(ability, rank), total, "magic",)
    entry["parts"] = (DamagePart("magic", total, time_offset=charge),)
    entry["cast_time"] = charge + _W_RECAST_LOCKOUT
    entry["detail"] = f"{charge:g}s charge · {multiplier:g}× minimum damage"
    return entry

@ranked_slot
def _justice_punch(ctx: SlotCtx, ability: dict[str, Any], rank: int) -> dict[str, Any] | None:
    distance = min(650.0, max(250.0, float(ctx.option("e_dash_distance"))),)
    hit_delay = extract_cast_time(ability) + distance / _E_DASH_SPEED
    total = extract_named(ability, "Magic Damage", rank, ctx.stats, ctx.target)
    entry = damage_entry(ability_name(ability), rank, extract_cooldown(ability, rank), total, "magic",)
    entry["parts"] = (DamagePart("magic", total, time_offset=hit_delay),)
    entry["cast_time"] = hit_delay
    entry["detail"] = f"champion hit after {hit_delay:.2f}s"
    return entry

_heros_entrance = named_damage(
    "Magic Damage",
    "magic",
    time_offset=_R_LANDING_TIME,
    cast_time=_R_LANDING_TIME,
    detail="impact after 2.75s channel; allied cast target assumed",
)

SLOTS = {"Q": _winds_of_war, "W": _shield_of_durand, "E": _justice_punch, "R": _heros_entrance, "P": _colossal_smash}

MODULE_CC = {"Q": "none", "W": "taunt", "E": "knockup", "R": "knockback", "P": "none"}

parse_abilities = build_parser(SLOTS, "Galio", cc_kinds=MODULE_CC)
