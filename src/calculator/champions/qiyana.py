from typing import Any

from ..ability_spec import DamagePart
from .engine import ONHIT, SlotCtx, build_parser
from .module_helpers import ability_slot, named_damage, ranked_slot
from .slot_cc import CC_PER_PART
from .slot_entries import ability_on_hit_entry, damage_entry, on_hit_entry
from .slot_extract import ability_name, extract_cooldown, extract_named
from .slotlib import simple_damage

@ability_slot("P")
def _royal_privilege(ctx: SlotCtx, ability: dict[str, Any]) -> dict[str, Any] | None:
    total = extract_named(ability, "Bonus Physical Damage", ctx.level, ctx.stats, ctx.target)
    return on_hit_entry("Royal Privilege", total, "physical")

_royal_privilege.phase = ONHIT

_Q_CC_BY_VARIANT = ("none", None, "none")

def _edge_of_ixtal(ctx: SlotCtx) -> dict[str, Any] | None:
    ability_index = 1 if int(ctx.option("q_variant")) > 0 else 0
    ranked = ctx.ranked("Q", ability_index)
    if ranked is None:
        return None
    ability, rank = ranked
    variant = min(max(int(ctx.option("q_variant")), 0), 2)
    low_health = bool(ctx.option("q_target_below_half"))
    attr = "Increased Damage" if variant == 2 and low_health else "Physical Damage"
    total = extract_named(ability, attr, rank, ctx.stats, ctx.target)
    entry = damage_entry(ability_name(ability), rank, extract_cooldown(ctx.ability("Q", 0) or ability, rank), total, "physical",)
    entry["parts"] = (
        (
            DamagePart("physical", total, time_offset=0.0, cc_kind=_Q_CC_BY_VARIANT[variant])
            if _Q_CC_BY_VARIANT[variant] is not None
            else DamagePart("physical", total, time_offset=0.0)
        ),
    )
    entry["detail"] = ("Terrain element, target below 50% HP" if variant == 2 and low_health else "Elemental Q")
    return entry

@ranked_slot
def _terrashape(ctx: SlotCtx, ability: dict[str, Any], rank: int) -> dict[str, Any] | None:
    total = extract_named(ability, "Bonus Magic Damage", rank, ctx.stats, ctx.target)
    bonus_as = extract_named(ability, "Bonus Attack Speed", rank, ctx.stats, ctx.target)
    entry = ability_on_hit_entry(
        "Terrashape element",
        rank,
        "magic",
        {"name": "Terrashape element (on-hit)", "damage_per_hit": total, "damage_type": "magic"},
    )
    entry["stat_buff"] = {"bonus_attack_speed": bonus_as}
    entry["innate_grant"] = True
    entry["detail"] = (
        f"holding an Element: +{bonus_as:g}% bonus attack speed and {total:g} "
        "bonus magic damage on-hit on every basic attack"
    )
    return entry

_terrashape.phase = ONHIT

_supreme_display = named_damage("Physical Damage", "physical", time_offset=0.0)

SLOTS = {
    "P": _royal_privilege,
    "Q": _edge_of_ixtal,
    "W": _terrashape,
    "E": simple_damage(attr="Physical Damage", dmg_type="physical", event_order_certified="single_hit",),
    "R": _supreme_display,
}

MODULE_CC = {"Q": CC_PER_PART, "E": "none", "R": "stun", "P": "none", "W": "none"}

parse_abilities = build_parser(SLOTS, "Qiyana", cc_kinds=MODULE_CC)
