from typing import Any

from ..ability_spec import DamagePart
from .engine import SlotCtx
from .module_helpers import innate_on_hit, ranked_slot
from .packet_module import build_packet_module
from .slot_entries import damage_entry
from .slot_extract import ability_name, extract_cooldown, extract_named, extract_value

_W_SECOND_INSTANCE_DELAY = 1.25

PACKET_SHA256 = "66ae84d11488386be94ff6ac41a99478d1d5d6394c98003813b547dbda249172"

_staggering_blow = innate_on_hit("Per-Level Scaling", "physical")

@ranked_slot
def _titans_wrath(ctx: SlotCtx, ability: dict[str, Any], rank: int) -> dict[str, Any] | None:
    total = extract_named(ability, "Total Magic Damage", rank, ctx.stats, ctx.target)
    entry = damage_entry(ability_name(ability), rank, extract_cooldown(ability, rank), total, "magic",)
    half = total / 2.0
    entry["parts"] = (
        DamagePart("magic", amount=half, time_offset=0.0),
        DamagePart("magic", amount=half, time_offset=_W_SECOND_INSTANCE_DELAY),
    )
    entry["detail"] = (
        f"Pain of Wrath Total Magic Damage ({total:g}) split across the two "
        f"sourced instances: half immediately, half after "
        f"{_W_SECOND_INSTANCE_DELAY:g}s"
    )
    return entry

@ranked_slot
def _depth_charge(ctx: SlotCtx, ability: dict[str, Any], rank: int) -> dict[str, Any] | None:
    increased = extract_named(ability, "Increased Damage", rank, ctx.stats, ctx.target)
    immobilize_duration = extract_value(ability, "Knock Up Duration", rank)
    entry = damage_entry(
        ability_name(ability),
        rank,
        extract_cooldown(ability, rank),
        increased,
        "magic",
        event_order_certified="single_hit",
    )
    entry["parts"] = (DamagePart("magic", amount=increased, cc_duration=immobilize_duration,),)
    entry["detail"] = (
        "Primary-target final eruption (Increased Damage); the chase "
        "eruptions along the charge's path hit other enemies and are not "
        "priced in the single-target fight"
    )
    return entry

MODULE_CC = {"Q": "immobilize", "W": "none", "E": "slow", "R": "immobilize", "P": "root"}

parse_abilities, SLOTS, ASSUMPTIONS, SOURCES, OPTIONS = build_packet_module(
    "Nautilus",
    PACKET_SHA256,
    single_hit_slots=frozenset({"Q", "E"}),
    slot_parsers={"P": _staggering_blow, "W": _titans_wrath, "R": _depth_charge},
    cc_kinds=MODULE_CC,
)
