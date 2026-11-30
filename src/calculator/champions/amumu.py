from typing import Any

from ..ability_spec import DamagePart
from ..binary_roots import data_value, spell_object
from .charge_cadence import ChargeRule
from .engine import SlotCtx, build_parser
from .module_helpers import amp_slot, ranked_slot
from .slot_control import with_control
from .slot_entries import damage_entry
from .slot_extract import ability_name, extract_named
from .slotlib import simple_damage

_AMUMU_P_SPELL = spell_object("Amumu", "AmumuP")
_CURSE_BONUS_FRACTION = data_value(_AMUMU_P_SPELL, "DamageAmp")
_W_TICK_SECONDS = 0.5

def _apply_curse(result: dict[str, Any]) -> None:
    parts = result.get("parts", ())
    magic_parts = [part for part in parts if part.damage_type == "magic"]
    magic = sum(part.amount * part.count for part in magic_parts)
    if magic <= 0:
        return
    result["total_raw"] = magic + magic * _CURSE_BONUS_FRACTION
    result["damage_type"] = "mixed"
    result["parts"] = parts + tuple(
        DamagePart(
            "true",
            part.amount * _CURSE_BONUS_FRACTION,
            count=part.count,
            time_offset=part.time_offset,
            hit_interval=part.hit_interval,
        )
        for part in magic_parts
    )

_cursed_touch_amp = amp_slot("target_cursed", _apply_curse)

def _cursed_touch_display(ctx: SlotCtx) -> None:
    ability = ctx.ability()
    if ability is not None:
        ctx.results["P"] = damage_entry(ability_name(ability), 1, 0.0, 0.0, "true")

@ranked_slot
def _despair(ctx: SlotCtx, ability: dict[str, Any], rank: int) -> dict[str, Any] | None:
    w_seconds = max(0.5, float(ctx.option("w_seconds")))
    per_tick = extract_named(ability, "Magic Damage Per Tick", rank, ctx.stats, ctx.target)
    total_ticks = int(w_seconds / _W_TICK_SECONDS)
    total = per_tick * total_ticks

    return {
        "name": ability_name(ability),
        "rank": rank,
        "cooldown": 0.0,
        "damage_type": "magic",
        "damage_per_tick": per_tick,
        "total_ticks": total_ticks,
        "parts": (DamagePart("magic", total, time_offset=0.0),),
        "total_raw": total,
    }

SLOTS = {
    "P": _cursed_touch_display,
    "Q": with_control(
        simple_damage(attr="Magic Damage", dmg_type="magic", cooldown="recharge", event_order_certified="single_hit",),
        duration_attr="Stun Duration",
    ),
    "W": _despair,
    "E": simple_damage(attr="Magic Damage", dmg_type="magic", event_order_certified="single_hit"),
    "R": with_control(
        simple_damage(attr="Magic Damage", dmg_type="magic", event_order_certified="single_hit"),
        duration_attr="Stun Duration",
    ),
    "curse": _cursed_touch_amp,
}

MODULE_CC = {"Q": "stun", "W": "none", "E": "none", "R": "stun", "P": "none"}

CHARGE_RULES = {
    "Q": ChargeRule(
        why=(
            "Q (Bandage Toss) banks tosses on its cached rechargeRate "
            "(12s at rank 5), which this slot already prices, and its "
            "cached stock is 2. The 3s cached cooldown is only the gap "
            "between two banked tosses."
        ),
    )
}
parse_abilities = build_parser(SLOTS, "Amumu", cc_kinds=MODULE_CC, charge_rules=CHARGE_RULES)
