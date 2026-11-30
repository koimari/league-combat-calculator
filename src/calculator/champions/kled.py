from typing import Any

from ..ability_spec import DamagePart
from ..binary_roots import data_value, spell_object
from .contract_vocabulary import coverage
from .engine import SlotCtx, build_parser
from .module_helpers import (REVIEWED_MODULE_ASSUMPTIONS, ability_slot, no_damage, ranked_slot,)
from .shared_mechanics import empowered_auto_entry
from .slot_cc import CC_PER_PART
from .slot_entries import damage_entry
from .slot_extract import ability_name, extract_cooldown, extract_named
from .slotlib import simple_damage

_Q_TETHER_SECONDS = data_value(spell_object("Kled", "KledQ"), "TetherPopTime")

@ranked_slot
def _bear_trap(ctx: SlotCtx, ability: dict[str, Any], rank: int) -> dict[str, Any] | None:
    impact = extract_named(ability, "Physical Damage", rank, ctx.stats, ctx.target)
    pulls = bool(ctx.option("q_pull"))
    total = (extract_named(ability, "Total Physical Damage", rank, ctx.stats, ctx.target) if pulls else impact)
    parts = [DamagePart("physical", impact, time_offset=0.0, cc_kind="none")]
    if pulls:
        parts.append(DamagePart("physical", total - impact, time_offset=_Q_TETHER_SECONDS, cc_kind="pull",))
    entry = damage_entry(ability_name(ability), rank, extract_cooldown(ability, rank), total, "physical",)
    entry["parts"] = tuple(parts)
    entry["detail"] = "trap hit at the cast" + (
        f", then the tether's pull {_Q_TETHER_SECONDS:g}s later"
        if pulls
        else " (the tether is broken before it pulls)"
    )
    return entry

@ability_slot()
def _violent_tendencies(ctx: SlotCtx, ability: dict[str, Any]) -> dict[str, Any] | None:
    rank = ctx.rank_for()
    value = extract_named(ability, "Additional Physical Damage", rank, ctx.stats, ctx.target)
    return empowered_auto_entry(
        ability,
        rank,
        "physical",
        value,
        cooldown=0.0,
        on_hit={"name": "Violent Tendencies (first three attacks)", "damage_per_hit": 0.0, "damage_type": "physical"},
        target_max_health_sensitive=True,
        detail=("Fourth attack of the four-hit Violent Tendencies sequence; 150% " "attack speed is state."),
    )

@ranked_slot
def _charge(ctx: SlotCtx, ability: dict[str, Any], rank: int) -> dict[str, Any] | None:
    fraction = max(0.0, min(1.0, float(ctx.option("charge_fraction"))))
    low = extract_named(ability, "Minimum Magic Damage", rank, ctx.stats, ctx.target)
    high = extract_named(ability, "Maximum Magic Damage", rank, ctx.stats, ctx.target)
    value = low + (high - low) * fraction
    return {
        "name": ability_name(ability),
        "rank": rank,
        "cooldown": extract_cooldown(ability, rank),
        "damage_type": "magic",
        "total_raw": value,
        "parts": (DamagePart("magic", value, time_offset=0.5),),
        "target_max_health_sensitive": True,
        "detail": (f"Charge fraction {fraction:.2f}; shield and team movement are " "utility state."),
    }

SLOTS = {
    "P": lambda ctx: no_damage(
        ctx,
        name="Skaarl the Cowardly Lizard",
        reason=("Mounted/dismounted health pool, remount and damage cutoff are " "participant state."),
    ),
    "Q": _bear_trap,
    "W": _violent_tendencies,
    "E": simple_damage(attr="Total Physical Damage", dmg_type="physical"),
    "R": _charge,
}
MODULE_CC = {"Q": CC_PER_PART, "W": "none", "R": "knockback", "P": "none", "E": "none"}

parse_abilities = build_parser(SLOTS, "Kled", cc_kinds=MODULE_CC)

GRIEVOUS_WOUNDS_SOURCES = frozenset()

MODULE_COVERAGE = coverage(no_damage="P")
