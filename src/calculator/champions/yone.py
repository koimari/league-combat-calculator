from __future__ import annotations

from typing import Any

from ..ability_spec import DamagePart
from ..binary_roots import data_value, spell_object
from .engine import SlotCtx
from .module_helpers import ability_slot, no_damage, ranked_slot
from .packet_module import build_packet_module
from .shared_option_keys import GATHERING_STORM_OPTION
from .slot_cc import CC_PER_PART
from .slot_entries import damage_entry
from .slot_extract import ability_name, extract_cooldown, extract_named, extract_value
from .yasuo_yone import (crit_conversion_certification, crit_conversion_payload, gathering_storm_thrust,)

CERTIFIED_CONSTANTS, ATOM_IDS = crit_conversion_certification("1142fbe0a600fcc8")
certified_constants, atom_ids = CERTIFIED_CONSTANTS, ATOM_IDS

_E_SPIRIT_FORM_SECONDS = data_value(spell_object("Yone", "YoneE"), "ReturnTimer")

_R_GUST_DELAY_SECONDS = 0.3

PACKET_SHA256 = "806d48d7af49a8e38076a40e8ab180ee25751185eb1c7a31caf2b97e338aaaf1"

@ability_slot()
def _way_of_the_hunter(ctx: SlotCtx, ability: dict[str, Any]) -> dict[str, Any] | None:
    entry = no_damage(
        ctx,
        name=ability_name(ability),
        reason=(
            "Soul Unbound's mark stores 25/27.5/30/32.5/35% of post-"
            "mitigation damage dealt during Spirit Form (E row); the "
            "mark itself deals no direct damage."
        ),
    )
    if entry is not None:
        entry["crit_modifier"] = crit_conversion_payload()
        entry["certified_constants"] = dict(CERTIFIED_CONSTANTS)
        entry["atom_ids"] = dict(ATOM_IDS)
    return entry

_mortal_steel = gathering_storm_thrust("Yone")

def _mixed_damage_entry(ctx: SlotCtx, *, attributes: tuple[tuple[str, str], ...], time_offset: float,) -> dict[str, Any] | None:
    ranked = ctx.ranked()
    if ranked is None:
        return None
    ability, rank = ranked
    parts = tuple(
        DamagePart(damage_type, extract_named(ability, attribute, rank, ctx.stats, ctx.target), time_offset=time_offset,)
        for damage_type, attribute in attributes
    )
    total = sum(part.amount for part in parts)
    entry = damage_entry(ability.get("name", f"Ability {ctx.slot}"), rank, extract_cooldown(ability, rank), total, "mixed",)
    entry["parts"] = parts
    entry["total_raw"] = total
    entry["detail"] = "Sourced physical and magic damage instances"
    return entry

def _spirit_cleave(ctx: SlotCtx) -> dict[str, Any] | None:
    return _mixed_damage_entry(ctx, attributes=(("physical", "Physical Damage"), ("magic", "Magic Damage"),), time_offset=0.0,)

def _fate_sealed(ctx: SlotCtx) -> dict[str, Any] | None:
    return _mixed_damage_entry(
        ctx,
        attributes=(("magic", "Magic Damage"), ("physical", "Physical Damage"),),
        time_offset=_R_GUST_DELAY_SECONDS,
    )

@ranked_slot
def _soul_unbound(_ctx: SlotCtx, ability: dict[str, Any], rank: int) -> dict[str, Any] | None:
    ratio = extract_value(ability, "Damage Stored", rank, 0) / 100.0
    entry = damage_entry(ability_name(ability), rank, extract_cooldown(ability, rank), 0.0, "true",)
    entry["parts"] = ()
    entry["stored_damage"] = {
        "ratio": ratio,
        "duration": _E_SPIRIT_FORM_SECONDS,
        "source_slots": ("Q", "W", "R"),
        "include_auto_attacks": True,
    }
    entry["detail"] = (
        f"{ratio * 100:g}% of post-mitigation physical and magic champion "
        "damage during Spirit Form, re-dealt as true damage at the "
        "five-second auto-recast"
    )
    return entry

MODULE_CC = {"Q": CC_PER_PART, "W": "none", "R": "pull", "P": "none", "E": "none"}

parse_abilities, SLOTS, ASSUMPTIONS, SOURCES, OPTIONS = build_packet_module(
    "Yone",
    PACKET_SHA256,
    assumption_overrides=(
        "Q3 (Gathering Storm at 2 stacks) deals the same sourced damage as a normal "
        "Q.",
        "Its empower is the 0.75s knock-up, crowd-control state, so q_gathering_storm "
        "only moves the detail.",
        "P (Way of the Hunter) soul mark is state",
        "E (Soul Unbound) stores the sourced share of post-mitigation physical and "
        "magic champion damage.",
        "That covers Q, W, R and basic attacks inside each five-second Spirit Form "
        "window.",
        "The fight engine emits the stored amount as a true-damage recast event.",
        "W (Spirit Cleave) uses the sourced physical row followed by the sourced magic row.",
        "R (Fate Sealed) uses the sourced magic row followed by the sourced physical row.",
    ),
    single_hit_slots=frozenset({"W"}),
    slot_parsers={"W": _spirit_cleave, "R": _fate_sealed, "P": _way_of_the_hunter, "Q": _mortal_steel, "E": _soul_unbound},
    slot_order=("P", "Q", "W", "R", "E"),
    cc_kinds=MODULE_CC,
)
