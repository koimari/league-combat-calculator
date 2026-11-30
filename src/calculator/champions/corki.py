import math
from typing import Any

from ..ability_spec import DamagePart
from ..binary_roots import data_value, spell_object
from ..stat_formulas import effective_cooldown
from .charge_cadence import ChargeRule
from .engine import ONHIT, SlotCtx, build_parser
from .module_helpers import ability_slot, ranked_slot
from .slot_control import extract_recharge
from .slot_entries import damage_entry
from .slot_extract import (ability_name, extract_cast_time, extract_cooldown, extract_named, extract_value,)
from .slotlib import simple_damage

_PASSIVE_TRUE_AD_RATIO = 0.20
_CORKI_W_SPELL = spell_object("Corki", "CarpetBomb")
_W_TICKS = int(data_value(_CORKI_W_SPELL, "MaximumTicks"))
_W_DURATION = _W_TICKS / data_value(_CORKI_W_SPELL, "TicksPerSecond")
_CORKI_E_SPELL = spell_object("Corki", "GGun")
_E_DURATION = data_value(_CORKI_E_SPELL, "SprayDuration")
_E_TICKS_PER_SECOND = data_value(_CORKI_E_SPELL, "TicksPerSecond")
_E_TICKS = int(_E_DURATION * _E_TICKS_PER_SECOND)
_W_TICK_INTERVAL = _W_DURATION / _W_TICKS
_E_TICK_INTERVAL = _E_DURATION / _E_TICKS
_E_SHRED_LINGER = data_value(_CORKI_E_SPELL, "ShredDuration")
_E_MAX_SHRED_STACKS = int(data_value(_CORKI_E_SPELL, "ShredCap"))
_R_MAX_CHARGES = 4
_R_BIG_ONE_CYCLE = 3
_R_AUTO_RECHARGE_MIN = 2.0
_R_AUTO_RECHARGE_MAX = 6.0

def _fraction_option(ctx: SlotCtx, key: str) -> float:
    return min(max(float(ctx.option(key)), 0.0), 1.0)

def _ticks_at_uptime(ticks: int, uptime: float) -> int:
    return math.floor(ticks * uptime + 0.5)

@ability_slot()
def _hextech_munitions(_ctx: SlotCtx, ability: dict[str, Any]) -> dict[str, Any] | None:
    return {
        "name": ability_name(ability),
        "damage_type": "true",
        "total_raw": 0.0,
        "parts": (),
        "basic_attack_true_ratio": _PASSIVE_TRUE_AD_RATIO,
        "spellblade_bonus_true_ratio": _PASSIVE_TRUE_AD_RATIO,
    }

_hextech_munitions.phase = ONHIT

@ranked_slot
def _valkyrie(ctx: SlotCtx, ability: dict[str, Any], rank: int) -> dict[str, Any] | None:

    uptime = _fraction_option(ctx, "w_patch_uptime")
    ticks = _ticks_at_uptime(_W_TICKS, uptime)
    per_tick = (extract_named(ability, "Total Magic Damage", rank, ctx.stats, ctx.target) / _W_TICKS)

    entry = damage_entry(ability_name(ability), rank, extract_cooldown(ability, rank), per_tick * ticks, "magic",)
    entry["parts"] = (DamagePart("magic", per_tick, count=ticks, time_offset=_W_TICK_INTERVAL, hit_interval=_W_TICK_INTERVAL,),)
    entry["dot_duration"] = _W_DURATION * uptime
    entry["dot_tick_interval"] = _W_TICK_INTERVAL
    entry["detail"] = f"{ticks} tick(s) of one blazing patch over {_W_DURATION:g}s"
    return entry

@ranked_slot
def _gatling_gun(ctx: SlotCtx, ability: dict[str, Any], rank: int) -> dict[str, Any] | None:

    uptime = _fraction_option(ctx, "e_cone_uptime")
    ticks = _ticks_at_uptime(_E_TICKS, uptime)
    per_tick = (extract_named(ability, "Total Physical Damage", rank, ctx.stats, ctx.target) / _E_TICKS)
    stacks = min(_E_MAX_SHRED_STACKS, ticks)

    entry: dict[str, Any] = {
        "name": ability_name(ability),
        "rank": rank,
        "cooldown": extract_cooldown(ability, rank),
        "damage_type": "physical",
        "total_raw": per_tick * ticks,
        "parts": (
            (DamagePart("physical", per_tick, count=ticks, time_offset=_E_TICK_INTERVAL, hit_interval=_E_TICK_INTERVAL,),)
            if ticks
            else ()
        ),
        "dot_duration": _E_DURATION * uptime,
        "dot_tick_interval": _E_TICK_INTERVAL,
    }
    if stacks > 0:
        shred = extract_value(ability, "Resistances Reduction Per Stack", rank) * stacks
        entry["target_debuff"] = {
            "armor_reduction_flat": shred,
            "mr_reduction_flat": shred,
            "stacks": stacks,
            "duration": _E_DURATION + _E_SHRED_LINGER,
        }
        entry["detail"] = (
            f"{ticks} tick(s) over {_E_DURATION:g}s; shreds {shred:g} armor and "
            f"magic resist over {stacks} stack(s), one per tick"
        )
    return entry

def _missile_count(ctx: SlotCtx, ability: dict[str, Any], rank: int) -> tuple[int, str]:
    charges = int(ctx.options.get("r_starting_charges", _R_MAX_CHARGES))
    charges = min(max(charges, 0), _R_MAX_CHARGES)

    duration = ctx.options.get("fight_duration_seconds")
    if duration is None:
        return charges, f"{charges} stored charge(s) fired"
    duration = float(duration)

    haste = ctx.stat("ability_haste")
    recharge = effective_cooldown(extract_recharge(ability, rank), haste)
    autos = len(ctx.ambient_swings(duration))
    crit_chance = min(ctx.stat("critical_strike_chance") / 100.0, 1.0)
    per_auto = _R_AUTO_RECHARGE_MIN + crit_chance * (_R_AUTO_RECHARGE_MAX - _R_AUTO_RECHARGE_MIN)
    recharged = int((duration + autos * per_auto) // recharge) if recharge > 0 else 0

    between_casts = effective_cooldown(extract_cooldown(ability, rank), haste) + extract_cast_time(ability)
    trigger_cap = (1 + int(duration / between_casts) if between_casts > 0 else charges + recharged)
    missiles = max(0, min(charges + recharged, trigger_cap))
    return missiles, (
        f"{charges} stored + {recharged} recharged in {duration:g}s "
        f"({autos} auto(s) x {per_auto:.1f}s off the timer); the "
        f"{between_casts:.1f}s trigger cycle fits {trigger_cap}"
    )

@ranked_slot
def _missile_barrage(ctx: SlotCtx, ability: dict[str, Any], rank: int) -> dict[str, Any] | None:

    regular = extract_named(ability, "Physical Damage", rank, ctx.stats, ctx.target)
    big_one = extract_named(ability, "Big One Physical Damage", rank, ctx.stats, ctx.target)

    missiles, ammo_detail = _missile_count(ctx, ability, rank)
    cycle = min(max(int(ctx.option("r_big_one_cycle_position")), 0), 2)
    big_ones = (cycle + missiles) // _R_BIG_ONE_CYCLE

    parts = tuple(
        DamagePart("physical", big_one if (cycle + index + 1) % _R_BIG_ONE_CYCLE == 0 else regular, time_offset=0.0,)
        for index in range(missiles)
    )
    return {
        "name": ability_name(ability),
        "rank": rank,
        "cooldown": extract_recharge(ability, rank),
        "damage_type": "physical",
        "total_raw": regular * (missiles - big_ones) + big_one * big_ones,
        "parts": parts,
        "cast_instances": missiles,
        "detail": (f"{missiles} missile(s) incl. {big_ones} Big One(s): {ammo_detail}"),
    }

SLOTS = {
    "Q": simple_damage(attr="Magic Damage", dmg_type="magic", event_order_certified="single_hit"),
    "W": _valkyrie,
    "E": _gatling_gun,
    "R": _missile_barrage,
    "P": _hextech_munitions,
}

MODULE_CC = {"Q": "none", "W": "none", "E": "none", "R": "none", "P": "none"}

CHARGE_RULES = {
    "R": ChargeRule(
        why=(
            "R (Missile Barrage) banks missiles on its cached 20s "
            "rechargeRate, which this slot already prices. The stock is "
            "not declared here because this module spends it itself: "
            "the R walk fires the stored charges and the ones that "
            "recharge inside the window, accelerated by basic attacks, "
            "so a second pool in the shared scheduler would fire every "
            "missile twice."
        ),
        charges=1,
    )
}
parse_abilities = build_parser(SLOTS, "Corki", cc_kinds=MODULE_CC, charge_rules=CHARGE_RULES)
