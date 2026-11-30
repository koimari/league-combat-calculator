from typing import Any

from ..ability_spec import DamagePart
from ..binary_roots import data_value, spell_object
from .contract_vocabulary import coverage
from .engine import SlotCtx, build_parser
from .module_helpers import (REVIEWED_MODULE_ASSUMPTIONS, at_level, no_damage, ranked_slot,)
from .slot_entries import damage_entry
from .slot_extract import ability_name, extract_cooldown, extract_named, extract_value
from .slotlib import proc_damage, simple_damage, with_item_on_hits

_KATARINA_R_SPELL = spell_object("Katarina", "KatarinaR")
_DEATH_LOTUS_DURATION = data_value(_KATARINA_R_SPELL, "Duration")

@ranked_slot
def _death_lotus(ctx: SlotCtx, ability: dict[str, Any], rank: int) -> dict[str, Any] | None:
    daggers = max(1, min(15, int(ctx.option("r_daggers"))))
    physical = extract_named(ability, "Physical Damage Per Dagger", rank, ctx.stats, ctx.target)
    magic = extract_named(ability, "Magic Damage Per Dagger", rank, ctx.stats, ctx.target)
    interval = _DEATH_LOTUS_DURATION / daggers
    return damage_entry(
        ability_name(ability),
        rank,
        extract_cooldown(ability, rank),
        (physical + magic) * daggers,
        "mixed",
        parts=(
            DamagePart("physical", physical, count=daggers, time_offset=0.166, hit_interval=interval,),
            DamagePart("magic", magic, count=daggers, time_offset=0.166, hit_interval=interval,),
        ),
        detail=(f"{daggers} sourced daggers at 0.166-second cadence; " "on-hit/Grievous Wounds are ordered state."),
    )

_packet_slots = {
    "Q": simple_damage(attr="Magic Damage", dmg_type="magic", event_order_certified="single_hit"),
    "W": lambda ctx: no_damage(ctx, name="Preparation", reason="Dagger toss, movement speed and landing location are utility state.",),
    "E": simple_damage(attr="Magic Damage", dmg_type="magic", event_order_certified="single_hit"),
    "R": _death_lotus,
}
_packet_assumptions = list(REVIEWED_MODULE_ASSUMPTIONS)
_packet_options = [
    {
        "key": "p_daggers",
        "type": "int",
        "default": 1,
        "min": 0,
        "max": 6,
        "label": "Dagger retrieval procs",
        "rotation": {"role": "self_state", "slot": "P"},
    },
    {
        "key": "r_daggers",
        "type": "int",
        "default": 15,
        "min": 1,
        "max": 15,
        "label": "Death Lotus daggers",
        "rotation": {"role": "self_state", "slot": "R"},
    },
]

_AP_RATIO_BANDS: tuple[tuple[int, float], ...] = ((16, 1.00), (11, 0.90), (6, 0.80), (1, 0.70),)

def _spin_damage(ctx: SlotCtx, ability: dict[str, Any]) -> float:
    flat = extract_value(ability, "Bonus Magic Damage", ctx.level, 0)
    bonus_ad_ratio = extract_value(ability, "Bonus Magic Damage", ctx.level, 1) / 100.0
    ad = ctx.stat("bonus_attack_damage")
    ap = ctx.stat("ability_power")
    return flat + bonus_ad_ratio * ad + at_level(_AP_RATIO_BANDS, ctx.level) * ap

_sinister_steel = proc_damage(
    _spin_damage,
    "magic",
    count_option="p_daggers",
    default_count=1,
    name="Voracity (Sinister Steel)",
    phase_order_events=True,
)

GRIEVOUS_WOUNDS_SOURCES = frozenset({"R"})

SLOTS = {**_packet_slots, "P": _sinister_steel}
SLOTS["P"] = with_item_on_hits(SLOTS["P"], effectiveness=1.0, hits=1, triggers=("on_hit",))
SLOTS["E"] = with_item_on_hits(SLOTS["E"], effectiveness=1.0, hits=1, triggers=("on_hit",))

MODULE_CC = {"Q": "none", "E": "none", "R": "none", "P": "none", "W": "none"}

parse_abilities = build_parser(SLOTS, "Katarina", cc_kinds=MODULE_CC)

MODULE_COVERAGE = coverage(no_damage="W")
