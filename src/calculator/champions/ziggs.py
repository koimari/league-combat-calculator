import re
from collections.abc import Mapping
from typing import Any

from ..ability_prose import CachedSentence
from ..binary_roots import data_value, spell_object
from .engine import SlotCtx, build_parser
from .module_helpers import ranked_slot
from .shared_option_keys import PASSIVE_PROCS_OPTION
from .slot_entries import damage_entry
from .slot_extract import ability_name, extract_cooldown, extract_named, extract_value
from .slotlib import by_option, proc_damage, simple_damage

SHORT_FUSE_AP_RATIO = data_value(spell_object("Ziggs", "ZiggsPassiveBuff"), "APRatio")

_SHORT_FUSE_REFUND = CachedSentence(
    re.compile(r"reduced by\s*(?P<values>\d+\s*/\s*\d+\s*/\s*\d+)\s*\(based on level\)", re.IGNORECASE,),
    missing="Ziggs P: Short Fuse cooldown refund is missing from the cached source",
)

def _short_fuse_refund_seconds(ability: Mapping[str, Any], level: int) -> float:
    values = _SHORT_FUSE_REFUND.level_values(ability)
    breakpoint_index = 0 if level < 7 else (1 if level < 13 else 2)
    return values[breakpoint_index]

def _short_fuse_damage(ctx: SlotCtx, ability: dict[str, Any]) -> float:
    base = extract_value(ability, "Per-Level Scaling", ctx.level)
    return base + SHORT_FUSE_AP_RATIO * ctx.stat("ability_power")

_short_fuse_packet = proc_damage(
    per_proc=_short_fuse_damage,
    dmg_type="magic",
    count_option=PASSIVE_PROCS_OPTION,
    default_count=2,
    phase_order_events=True,
)

def _short_fuse(ctx: SlotCtx) -> dict[str, Any] | None:
    ability = ctx.ability()
    entry = _short_fuse_packet(ctx)
    if ability is None or entry is None:
        return entry
    cooldown_values = [value for modifier in ability.get("cooldown", {}).get("modifiers", []) for value in modifier.get("values", [])]
    if not cooldown_values:
        raise ValueError("Ziggs P: Short Fuse cooldown is missing from the cached source")
    entry["armed_procs"] = {
        "arming_slots": ("Q", "W", "E", "R"),
        "max_stacks": 1,
        "cooldown": float(cooldown_values[0]),
        "cooldown_reduction_per_cast": _short_fuse_refund_seconds(ability, ctx.level),
        "armed_at_start": True,
        "requested": ctx.options.get(PASSIVE_PROCS_OPTION) is not None,
    }
    return entry

@ranked_slot
def _hexplosive_minefield(ctx: SlotCtx, ability: dict[str, Any], rank: int) -> dict[str, Any] | None:

    mines = max(1, int(ctx.option("mines_hit")))
    full = extract_named(ability, "Magic Damage per Mine", rank, ctx.stats, ctx.target)
    reduced = extract_named(ability, "Reduced Damage per Mine", rank, ctx.stats, ctx.target)
    cap = extract_named(ability, "Maximum Total Magic Damage", rank, ctx.stats, ctx.target)
    total = min(full + (mines - 1) * reduced, cap)
    entry = damage_entry(ability_name(ability), rank, extract_cooldown(ability, rank), total, "magic",)
    entry["event_order_certified"] = "single_hit"
    return entry

SLOTS = {
    "Q": simple_damage(attr="Magic Damage", dmg_type="magic", event_order_certified="single_hit"),
    "W": simple_damage(attr="Magic Damage", dmg_type="magic", event_order_certified="single_hit"),
    "E": _hexplosive_minefield,
    "R": by_option(
        "r_sweet_spot",
        {
            True: simple_damage(attr="Epicenter Magic Damage", dmg_type="magic", event_order_certified="single_hit",),
            False: simple_damage(attr="Reduced Damage", dmg_type="magic", event_order_certified="single_hit",),
        },
        default=True,
    ),
    "P": _short_fuse,
}

MODULE_CC = {"Q": "none", "W": "knockback", "E": "slow", "R": "none", "P": "none"}

parse_abilities = build_parser(SLOTS, "Ziggs", cc_kinds=MODULE_CC)
