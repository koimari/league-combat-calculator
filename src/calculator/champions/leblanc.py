import math
from typing import Any

from ..ability_spec import DamagePart
from ..binary_roots import data_value, spell_object
from .contract_vocabulary import coverage
from .engine import SlotCtx, build_parser
from .module_helpers import (REVIEWED_MODULE_ASSUMPTIONS, ability_slot, no_damage, ranked_slot,)
from .slot_cc import CC_PER_PART
from .slot_entries import damage_entry
from .slot_extract import ability_name, extract_cooldown, extract_named
from .slotlib import simple_damage

@ability_slot()
def _sigil_of_malice(ctx: SlotCtx, ability: dict[str, Any]) -> dict[str, Any] | None:
    rank = ctx.rank_for()
    attribute = ("Total Magic Damage" if bool(ctx.option("q_consume")) else "Magic Damage")
    value = extract_named(ability, attribute, rank, ctx.stats, ctx.target)
    return damage_entry(
        ability_name(ability),
        rank,
        extract_cooldown(ability, rank),
        value,
        "magic",
        parts=(DamagePart("magic", value),),
        detail=("Sigil orb plus optional mark consumption are one explicitly " "ordered target sequence."),
    )

_E_TETHER_SECONDS = data_value(spell_object("LeBlanc", "LeblancE"), "TetherDuration")

@ranked_slot
def _ethereal_chains(ctx: SlotCtx, ability: dict[str, Any], rank: int) -> dict[str, Any] | None:
    initial = extract_named(ability, "Magic Damage", rank, ctx.stats, ctx.target)
    completes = bool(ctx.option("e_chain_complete"))
    parts = [DamagePart("magic", initial, time_offset=0.0, cc_kind="none")]
    total = initial
    if completes:
        fracture = extract_named(ability, "Fracture Magic Damage", rank, ctx.stats, ctx.target)
        cached_total = extract_named(ability, "Total Damage", rank, ctx.stats, ctx.target)
        if not math.isclose(initial + fracture, cached_total, rel_tol=1e-9):
            raise ValueError(
                "LeBlanc E: the cached 'Magic Damage' plus 'Fracture Magic "
                "Damage' no longer equals 'Total Damage' - the two-hit "
                "split authored here has changed upstream"
            )
        parts.append(DamagePart("magic", fracture, time_offset=_E_TETHER_SECONDS, cc_kind="root",))
        total = cached_total
    entry = damage_entry(ability_name(ability), rank, extract_cooldown(ability, rank), total, "magic",)
    entry["parts"] = tuple(parts)
    entry["detail"] = "chain hit at the cast" + (
        f", then the tether's fracture {_E_TETHER_SECONDS:g}s later"
        if completes
        else " (the tether is broken before it fractures)"
    )
    return entry

@ability_slot()
def _mimic(ctx: SlotCtx, ability: dict[str, Any]) -> dict[str, Any] | None:
    rank = ctx.rank_for()
    choice = str(ctx.option("r_mimic"))
    attribute = {"Q": "Total Magic Damage", "W": "Magic Damage", "E": "Total Magic Damage"}.get(choice, "Total Magic Damage")
    value = extract_named(ability, attribute, rank, ctx.stats, ctx.target)
    return damage_entry(
        ability_name(ability),
        rank,
        extract_cooldown(ability, rank),
        value,
        "magic",
        parts=(DamagePart("magic", value, time_offset=0.2, cc_kind=None if choice == "E" else "none",),),
        detail=(f"Mimic variant {choice}; copied basic-ability effects remain in " "the explicit variant choice."),
    )

SLOTS = {
    "P": lambda ctx: no_damage(
        ctx,
        name="Mirror Image",
        reason=("Clone spawning, invisibility and pet movement are state; the " "clone's basic attacks deal no damage."),
    ),
    "Q": _sigil_of_malice,
    "W": simple_damage(attr="Magic Damage", dmg_type="magic", event_order_certified="single_hit"),
    "E": _ethereal_chains,
    "R": _mimic,
}
MODULE_CC = {"W": "none", "E": CC_PER_PART, "R": CC_PER_PART, "P": "none", "Q": "none"}

parse_abilities = build_parser(SLOTS, "LeBlanc", cc_kinds=MODULE_CC)

MODULE_COVERAGE = coverage(no_damage="P")
