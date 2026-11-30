from typing import Any

from ..ability_spec import DamagePart
from .contract_vocabulary import coverage
from .engine import SlotCtx
from .module_helpers import ranked_slot
from .packet_module import build_packet_module
from .slot_entries import damage_entry
from .slot_extract import ability_name, extract_cooldown, extract_named

PACKET_SHA256 = "3bd191171432197d87f1d33ec2ab9bf3f483d15f73f892c373a32c249fd764db"

_BLAST_DELAY_SECONDS = 0.528

_R_BARRAGE_INTERVAL_SECONDS = 0.627

@ranked_slot
def _rite_of_the_arcane(ctx: SlotCtx, ability: dict[str, Any], rank: int) -> dict[str, Any] | None:
    recasts = round(extract_named(ability, "Number of Recasts", rank))
    per_shot = extract_named(ability, "Magic Damage", rank, ctx.stats, ctx.target)
    stacks = min(max(int(ctx.option("r_arcane_perfection")), 0), 6)
    if stacks > 0:
        maximum_stacks = round(extract_named(ability, "Maximum Stacks", rank))
        per_stack = extract_named(ability, "Increased Damage per Stack", rank, ctx.stats, ctx.target)
        parts = []
        total = 0.0
        for index in range(recasts):
            shot_stacks = min(index, stacks, maximum_stacks)
            amount = per_shot + shot_stacks * per_stack
            parts.append(DamagePart("magic", amount, time_offset=_R_BARRAGE_INTERVAL_SECONDS * (index + 1),))
            total += amount
        entry = damage_entry(ability_name(ability), rank, extract_cooldown(ability, rank), total, "magic",)
        entry["parts"] = tuple(parts)
        entry["detail"] = (
            f"{recasts} Arcane Barrages at the sourced 0.627s cadence with "
            f"{stacks} Arcane Perfection stack(s) (per-stack bonus capped "
            f"at the sourced {maximum_stacks}); all barrages land on the "
            "single duel target"
        )
        return entry
    total = per_shot * recasts
    entry = damage_entry(ability_name(ability), rank, extract_cooldown(ability, rank), total, "magic",)
    entry["parts"] = (
        DamagePart("magic", per_shot, count=recasts, time_offset=_R_BARRAGE_INTERVAL_SECONDS, hit_interval=_R_BARRAGE_INTERVAL_SECONDS,),
    )
    entry["detail"] = (f"{recasts} Arcane Barrages x {per_shot:.2f} == Total Magic Damage " f"{total:.2f} at rank {rank} (0.627s cadence)")
    return entry

MODULE_CC = {"Q": "none", "W": "slow", "E": "stun", "R": "none", "P": "none"}

parse_abilities, SLOTS, ASSUMPTIONS, SOURCES, OPTIONS = build_packet_module(
    "Xerath",
    PACKET_SHA256,
    single_hit_slots=frozenset({"E"}),
    packet_part_timings={"Q": {"time_offset": _BLAST_DELAY_SECONDS}, "W": {"time_offset": _BLAST_DELAY_SECONDS}},
    slot_parsers={"R": _rite_of_the_arcane},
    cc_kinds=MODULE_CC,
)

MODULE_COVERAGE = coverage(no_damage="P")
