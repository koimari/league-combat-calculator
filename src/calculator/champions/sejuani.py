from typing import Any

from ..ability_spec import DamagePart
from .engine import SlotCtx
from .module_helpers import ranked_slot
from .packet_module import build_packet_module
from .slot_cc import CC_PER_PART
from .slot_entries import damage_entry
from .slot_extract import (ability_name, extract_cooldown, find_named_leveling, sum_modifiers,)

PACKET_SHA256 = "ea21bda8a36a602ed96aad725ac6f585d0e3db982035f7c61a78ebc50db90152"

@ranked_slot
def _winters_wrath(ctx: SlotCtx, ability: dict[str, Any], rank: int) -> dict[str, Any] | None:

    def sejuani_max_health(unit: str, value: float) -> float | None:
        if unit == "% of her maximum health":
            return value / 100.0 * float(ctx.stat("health") or 0.0)
        return None

    first = find_named_leveling(ability, "Physical Damage", 0)
    second = find_named_leveling(ability, "Physical Damage", 1)
    swing_one = (sum_modifiers(first, rank, ctx.stats, ctx.target, sejuani_max_health) if first is not None else 0.0)
    swing_two = (sum_modifiers(second, rank, ctx.stats, ctx.target, sejuani_max_health) if second is not None else 0.0)
    entry = damage_entry(ability_name(ability), rank, extract_cooldown(ability, rank), swing_one + swing_two, "physical",)
    entry["parts"] = (
        DamagePart("physical", swing_one, time_offset=0.0, cc_kind="none"),
        DamagePart("physical", swing_two, time_offset=0.0, cc_kind="slow"),
    )
    entry["detail"] = (
        "both flail swings priced (first 5-45 + 30% AP + 4% max HP; second "
        "5-85 + 60% AP + 8% max HP == Total Physical Damage 10-130 + 90% "
        "AP + 12% max HP); the %max-HP terms use Sejuani's own live health"
    )
    return entry

MODULE_CC = {"Q": "knockup", "W": CC_PER_PART, "E": "immobilize", "R": "stun", "P": "none"}

parse_abilities, SLOTS, ASSUMPTIONS, SOURCES, OPTIONS = build_packet_module(
    "Sejuani",
    PACKET_SHA256,
    single_hit_slots=frozenset({"Q", "E", "R"}),
    slot_parsers={"W": _winters_wrath},
    cc_kinds=MODULE_CC,
)
