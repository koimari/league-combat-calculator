from typing import Any

from ..ability_spec import DamagePart
from ..binary_roots import data_value, spell_object
from ..cast_dependency import CastDependency
from .contract_vocabulary import coverage
from .engine import SlotCtx, build_parser
from .module_helpers import no_damage_parser, ranked_slot
from .slot_entries import damage_entry
from .slot_extract import ability_name, extract_cooldown, extract_value
from .slotlib import simple_damage

_ZED_R_SPELL = spell_object("Zed", "ZedR")
_DEATH_MARK_DETONATION_DELAY = data_value(_ZED_R_SPELL, "RDeathMarkDuration")

@ranked_slot
def _death_mark(ctx: SlotCtx, ability: dict[str, Any], rank: int) -> dict[str, Any] | None:

    ad_percent = extract_value(ability, "Physical Damage", rank, 0)
    stored_percent = extract_value(ability, "Physical Damage", rank, 1)
    ad_damage = (ad_percent / 100.0) * float(ctx.stat("attack_damage"))

    stored_pool = 0.0
    for slot in ("Q", "E"):
        entry = ctx.results.get(slot)
        if isinstance(entry, dict):
            stored_pool += float(entry.get("total_raw", 0.0) or 0.0)
    stored_damage = (stored_percent / 100.0) * stored_pool

    total = ad_damage + stored_damage
    return damage_entry(
        ability_name(ability),
        rank,
        extract_cooldown(ability, rank),
        total,
        "physical",
        parts=(DamagePart("physical", total, time_offset=_DEATH_MARK_DETONATION_DELAY,),),
        detail=(
            f"100% AD ({ad_damage:.2f}) + {stored_percent:g}% of stored "
            f"pre-mitigation spell damage ({stored_damage:.2f}); detonates "
            "3s after the mark"
        ),
    )

SLOTS = {
    "P": no_damage_parser(
        "P",
        "Contempt for the Weak is a % max-HP on-hit rider on basic attacks; "
        "no separate enemy-damage formula is priced for the passive slot.",
    ),
    "Q": simple_damage(attr="Physical Damage", dmg_type="physical", event_order_certified="single_hit",),
    "W": no_damage_parser("W", "Living Shadow is a shadow/utility placement; no enemy damage.",),
    "E": simple_damage(attr="Physical Damage", dmg_type="physical", event_order_certified="single_hit",),
    "R": _death_mark,
}

MODULE_COVERAGE = coverage(no_damage="PW")

_WIKI_SOURCE = "https://wiki.leagueoflegends.com/en-us/Zed@4026038"

_SHADOW_MIMICS_Q_AND_E = (
    "Living Shadow's Shadow mimics Razor Shuriken and Shadow Slash "
    "'regardless of range', so the same cast is one instance before the "
    "Shadow is placed and two after it. The Shadow's copies are outside "
    "this module's single-instance pricing, which is why the ordering is "
    "declared rather than priced: the rotation still has to open on the "
    "placement for the kit it models to be the kit Zed casts."
)

CAST_DEPENDENCIES = (
    CastDependency(slot="Q", requires="W", kind="damage_enabler", reason=_SHADOW_MIMICS_Q_AND_E, source=_WIKI_SOURCE,),
    CastDependency(slot="E", requires="W", kind="damage_enabler", reason=_SHADOW_MIMICS_Q_AND_E, source=_WIKI_SOURCE,),
)

MODULE_CC = {"Q": "none", "E": "none", "R": "none", "P": "none", "W": "none"}

parse_abilities = build_parser(SLOTS, "Zed", cc_kinds=MODULE_CC)
