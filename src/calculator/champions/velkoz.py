from typing import Any

from ..ability_spec import DamagePart
from ..binary_roots import calculation_coefficient, data_value, spell_object
from .charge_cadence import ChargeRule
from .engine import SlotCtx, build_parser
from .module_helpers import ability_slot, ranked_slot
from .shared_mechanics import ticked_channel
from .slot_control import with_control
from .slot_extract import PER_LEVEL_SCALING, ability_name, extract_named
from .slotlib import simple_damage

_VELKOZ_PASSIVE_SPELL = spell_object("Vel'Koz", "VelkozPassive")
_PROC_AP_RATIO = calculation_coefficient(_VELKOZ_PASSIVE_SPELL, "TotalDamage")
_PROC_STACKS = int(data_value(_VELKOZ_PASSIVE_SPELL, "MaxStacks"))

@ability_slot()
def _organic_deconstruction(ctx: SlotCtx, ability: dict[str, Any]) -> dict[str, Any] | None:

    if ctx.option("auto_attacks_only"):
        return None
    applications = sum(1 for slot in ("Q", "W", "E", "R") if slot in ctx.results)
    if applications < _PROC_STACKS:
        return None

    flat = extract_named(ability, PER_LEVEL_SCALING, ctx.level, ctx.stats, ctx.target)
    ap = ctx.stat("ability_power")
    total = flat + _PROC_AP_RATIO * ap
    return {
        "name": ability_name(ability),
        "rank": ctx.level,
        "cooldown": 0.0,
        "damage_type": "true",
        "total_raw": total,
        "parts": (DamagePart("true", total),),
        "proc_count": 1,
        "event_phase": "effect",
        "damage_events": [
            {
                "time": float(ctx.option("fight_duration_seconds") or 0.0),
                "damage_type": "true",
                "damage": total,
                "event_precision": "phase_order",
            }
        ],
        "detail": (f"3 Deconstruction stacks consumed at level {ctx.level} " f"({flat:.2f} + {_PROC_AP_RATIO * 100:g}% AP)"),
    }

_R_TICKS = 13
_R_TICK_INTERVAL_SECONDS = 0.2
_R_CHANNEL_SECONDS = 2.6

@ranked_slot
def _disintegration_ray(ctx: SlotCtx, ability: dict[str, Any], rank: int) -> dict[str, Any] | None:

    return ticked_channel(
        ctx,
        ability,
        rank,
        attr="Damage Per Tick",
        dmg_type="magic",
        ticks=_R_TICKS,
        interval=_R_TICK_INTERVAL_SECONDS,
        dot_duration=_R_CHANNEL_SECONDS,
        detail=lambda per_tick, total: (
            f"full {_R_TICKS}-tick channel ({_R_TICKS} x Damage Per Tick "
            f"{per_tick:.2f} == Maximum Damage {total:.2f} at rank {rank}); "
            "the Researched true-damage conversion is not modeled"
        ),
    )

SLOTS = {
    "Q": simple_damage(attr="Magic Damage", dmg_type="magic", event_order_certified="single_hit"),
    "W": simple_damage(attr="Total Magic Damage", dmg_type="magic", event_order_certified="single_hit"),
    "E": with_control(
        simple_damage(attr="Magic Damage", dmg_type="magic", event_order_certified="single_hit"),
        duration_attr="Knock Up Duration",
    ),
    "R": _disintegration_ray,
    "P": _organic_deconstruction,
}

MODULE_CC = {"Q": "slow", "W": "none", "E": "knockup", "R": "slow", "P": "none"}

CHARGE_RULES = {
    "W": ChargeRule(
        why=(
            "W (Void Rift) banks rifts on its cached rechargeRate (15s "
            "at rank 5), not on the 1.5s gap between two banked casts, "
            "and its cached stock is 2."
        ),
    )
}
parse_abilities = build_parser(SLOTS, "Vel'Koz", cc_kinds=MODULE_CC, charge_rules=CHARGE_RULES)
