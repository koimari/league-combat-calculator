from typing import Any

from ..ability_spec import DamagePart
from ..binary_roots import data_value, spell_object
from .engine import SlotCtx
from .module_helpers import ranked_slot
from .packet_module import build_packet_module
from .slot_entries import damage_entry
from .slot_extract import ability_name, extract_cooldown, extract_named, extract_value
from .slotlib import proc_damage

PACKET_SHA256 = "9d82bf325e3fbc81b2fed62c53b2501f2bb7aa95228e266e6daeb24e5e7392d6"

_URGOT_W_SPELL = spell_object("Urgot", "UrgotW")
_W_DURATION = data_value(_URGOT_W_SPELL, "Duration")
_W_ATTACKS_PER_SECOND = data_value(_URGOT_W_SPELL, "WAttacksPerSecond")
_W_SHOTS = int(_W_DURATION * _W_ATTACKS_PER_SECOND)
_W_TICK_INTERVAL = 1.0 / _W_ATTACKS_PER_SECOND

@ranked_slot
def _purge(ctx: SlotCtx, ability: dict[str, Any], rank: int) -> dict[str, Any] | None:
    per_shot = extract_named(ability, "Modified Physical Damage", rank, ctx.stats, ctx.target)
    entry = damage_entry(ability_name(ability), rank, extract_cooldown(ability, rank), per_shot * _W_SHOTS, "physical",)
    entry["parts"] = (DamagePart("physical", per_shot, count=_W_SHOTS, time_offset=0.0, hit_interval=_W_TICK_INTERVAL,),)
    entry["dot_duration"] = _W_DURATION
    entry["detail"] = (
        f"{_W_SHOTS} sourced shots over {_W_DURATION:g}s at the fixed 3.0 "
        "attack speed (Modified Physical Damage x 12); on-hit effects at "
        "50% effectiveness are state."
    )
    return entry

def _echoing_flames_per_proc(ctx: SlotCtx, ability: dict[str, Any]) -> float:
    ad_percent = extract_value(ability, "Per-Level Scaling", ctx.level, 0)
    max_hp_percent = extract_value(ability, "Max Health Damage", ctx.level, 0)
    ad = float(ctx.stat("attack_damage") or 0.0)
    target_max = float(ctx.target_stat("target_max_health") or 0.0)
    return ad_percent / 100.0 * ad + max_hp_percent / 100.0 * target_max

@ranked_slot
def _fear_beyond_death(ctx: SlotCtx, ability: dict[str, Any], rank: int) -> dict[str, Any] | None:
    value = extract_named(ability, "Physical Damage", rank, ctx.stats, ctx.target)
    entry = damage_entry(ability_name(ability), rank, extract_cooldown(ability, rank), value, "physical",)
    entry["parts"] = (DamagePart("physical", value),)
    entry["event_order_certified"] = "single_hit"
    entry["detail"] = (
        "Chem-drill initial physical damage; the Mercy recast below 25% "
        "of the target's maximum health is an execution — a kill "
        "boundary (Pyke R convention), documented not priced.  The "
        "post-execution fear is CC state."
    )
    return entry

_echoing_flames_proc = proc_damage(
    _echoing_flames_per_proc,
    "physical",
    count_option="p_legs",
    default_count=1,
    name="Echoing Flames",
    phase_order_events=True,
)

MODULE_CC = {"Q": "slow", "W": "none", "E": "immobilize", "R": "slow", "P": "none"}

parse_abilities, SLOTS, ASSUMPTIONS, SOURCES, OPTIONS = build_packet_module(
    "Urgot",
    PACKET_SHA256,
    single_hit_slots=frozenset({"Q", "E"}),
    slot_parsers={"P": _echoing_flames_proc, "W": _purge, "R": _fear_beyond_death},
    cc_kinds=MODULE_CC,
)
