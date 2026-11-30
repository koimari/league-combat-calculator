from typing import Any

from ..ability_spec import DamagePart
from .contract_vocabulary import coverage
from .engine import SlotCtx
from .module_helpers import ability_slot
from .packet_module import build_packet_module
from .slot_entries import damage_entry
from .slot_extract import ability_name, extract_cooldown, extract_named
from .slotlib import simple_damage

PACKET_SHA256 = "254423a49d0d309eafb437ffdb27709166a149f7ea2bc6aa1f21cf01f1b747a8"

_W_BOLTS = 3
_W_SUMMONER_VARIANTS = {
    1: "Heal (mimicked Spell Shard): heals Zoe; no enemy damage modeled.",
    2: "Barrier (mimicked Spell Shard): shields Zoe; no enemy damage modeled.",
    3: "Smite (mimicked Spell Shard): true damage to monsters/minions; no "
    "champion damage modeled.",
}

@ability_slot("W")
def _spell_thief(ctx: SlotCtx, ability: dict[str, Any]) -> dict[str, Any] | None:
    rank = ctx.rank_for()
    if rank < 1:
        return None
    summoner = int(ctx.option("w_summoner"))
    if summoner != 0:
        reason = _W_SUMMONER_VARIANTS.get(summoner, "Unknown summoner Spell Shard mimic.")
        return damage_entry(ability_name(ability), rank, extract_cooldown(ability, rank), 0.0, "magic", parts=(), detail=reason,)
    total = extract_named(ability, "Total Magic Damage", rank, ctx.stats, ctx.target)
    entry = damage_entry(ability_name(ability), rank, extract_cooldown(ability, rank), total, "magic",)
    entry["parts"] = (DamagePart("magic", amount=total / _W_BOLTS, count=_W_BOLTS,),)
    entry["detail"] = (f"{_W_BOLTS} bolts of {total / _W_BOLTS:g} = the wiki Total Magic " "Damage row")
    return entry

MODULE_CC = {"Q": "none", "E": "sleep", "P": "none", "W": "none", "R": "none"}

parse_abilities, SLOTS, ASSUMPTIONS, SOURCES, OPTIONS = build_packet_module(
    "Zoe",
    PACKET_SHA256,
    single_hit_slots=frozenset({"Q", "E"}),
    slot_parsers={
        "Q": simple_damage(attr="Maximum Magic Damage", dmg_type="magic", event_order_certified="single_hit",),
        "W": _spell_thief,
    },
    cc_kinds=MODULE_CC,
)

MODULE_COVERAGE = coverage(no_damage="R")
