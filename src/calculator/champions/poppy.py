from typing import Any

from ..ability_spec import DamagePart
from .engine import SlotCtx
from .module_helpers import innate_on_hit
from .packet_module import build_packet_module
from .slot_control import with_control
from .slot_entries import damage_entry
from .slot_extract import ability_name, extract_cooldown, extract_named

PACKET_SHA256 = "b6f179d37816f86a3c589048738bf588034d2340535ad6dde533391daf113d90"

_iron_ambassador = innate_on_hit("Bonus Magic Damage", "magic")

def _keepers_verdict(packet_r):
    def parse(ctx: SlotCtx) -> dict[str, Any] | None:
        if not bool(ctx.option("r_charged")):
            return packet_r(ctx)
        ranked = ctx.ranked("R")
        if ranked is None:
            return None
        ability, rank = ranked
        total = extract_named(ability, "Increased Damage", rank, ctx.stats, ctx.target)
        entry = damage_entry(
            ability_name(ability),
            rank,
            extract_cooldown(ability, rank),
            total,
            "physical",
            event_order_certified="single_hit",
        )
        entry["parts"] = (DamagePart("physical", total),)
        entry["detail"] = ("fully-charged Keeper's Verdict ('Increased Damage' row 200-400 " "+ 90% bonus AD == 2x the uncharged row)")
        return entry

    return parse

MODULE_CC = {"Q": "slow", "W": "knockup", "E": "immobilize", "R": "knockup", "P": "none"}

parse_abilities, SLOTS, ASSUMPTIONS, SOURCES, OPTIONS = build_packet_module(
    "Poppy",
    PACKET_SHA256,
    assumption_overrides=("Poppy Q's sourced Hammer Shock field ruptures 1 second after impact; " "the packet emits both physical hits.",),
    packet_part_timings={"Q": {"count": 2, "time_offset": 0.0, "hit_interval": 1.0, "total_multiplier": 2.0}},
    single_hit_slots=frozenset({"W", "E", "R"}),
    slot_parsers={"P": _iron_ambassador},
    slot_wrappers={"R": _keepers_verdict, "E": lambda compiled: with_control(compiled, duration_attr="Stun Duration")},
    cc_kinds=MODULE_CC,
)
