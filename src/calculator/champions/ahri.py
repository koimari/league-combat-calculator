from typing import Any

from .. import healing_helpers as _healing
from ..ability_spec import DamagePart
from .contract_vocabulary import coverage
from .engine import SlotCtx, build_parser
from .healing_contract import SelfHealCtx, self_healing_rule
from .inputs import champion_stat
from .module_helpers import ability_slot, ranked_slot
from .slot_entries import damage_entry
from .slot_extract import (ability_name, extract_auto, extract_cooldown, extract_named, extract_value,)
from .slotlib import simple_damage

@ability_slot()
def _essence_theft(ctx: SlotCtx, ability: dict[str, Any]) -> dict[str, Any] | None:
    fragments = max(0, int(ctx.option("p_essence_fragments")))
    if fragments < 9:
        return None
    return damage_entry(
        ability_name(ability),
        ctx.level,
        0.0,
        0.0,
        "magic",
        parts=(),
        detail=(
            f"{fragments} Essence Fragment(s): at 9 stacks the passive heals "
            "35 : 95 (based on level) (+ 20% AP); the champion-takedown heal "
            "(75 : 165 by level + 30% AP) is a kill boundary, not a fight "
            "receipt."
        ),
    )

@ranked_slot
def _fox_fire(ctx: SlotCtx, ability: dict[str, Any], rank: int) -> dict[str, Any] | None:

    initial = extract_named(ability, "Primary Magic Damage", rank, ctx.stats)
    subsequent = extract_named(ability, "Subsequent Magic Damage", rank, ctx.stats)

    return damage_entry(
        ability_name(ability),
        rank,
        extract_cooldown(ability, rank),
        initial + (subsequent * 2),
        "magic",
        parts=(DamagePart("magic", initial), DamagePart("magic", subsequent, count=2),),
    )

@ranked_slot
def _spirit_rush(ctx: SlotCtx, ability: dict[str, Any], rank: int) -> dict[str, Any] | None:
    per_cast, damage_type = extract_auto(ability, rank, ctx.stats, ctx.target)
    casts = 3
    return {
        "name": ability_name(ability),
        "rank": rank,
        "parts": (DamagePart(damage_type, per_cast, count=casts),),
        "cast_instances": casts,
        "total_raw": per_cast * casts,
        "damage_type": damage_type,
    }

@ranked_slot
def _charm(ctx: SlotCtx, ability: dict[str, Any], rank: int) -> dict[str, Any] | None:
    damage = extract_auto(ability, rank, ctx.stats, ctx.target)[0]
    return damage_entry(
        ability_name(ability),
        rank,
        extract_cooldown(ability, rank),
        damage,
        "magic",
        event_order_certified="single_hit",
        parts=(DamagePart("magic", damage, cc_duration=extract_value(ability, "Disable Duration", rank),),),
    )

SLOTS = {
    "P": _essence_theft,
    "Q": simple_damage(attr="Damage Per Pass", dmg_type="mixed", casts=2, event_order_certified="single_hit",),
    "W": _fox_fire,
    "E": _charm,
    "R": _spirit_rush,
}

MODULE_COVERAGE = coverage(no_damage="P")

MODULE_CC = {"E": "immobilize", "Q": "none", "P": "none", "W": "none", "R": "none"}

parse_abilities = build_parser(SLOTS, "Ahri", cc_kinds=MODULE_CC)

def derive_self_healing(ctx: SelfHealCtx) -> list[dict[str, Any]]:
    healing = []
    if "passive" in ctx.ability_damages:
        level = int(champion_stat(ctx.champion_stats, "level"))
        heal = extract_named(_healing.ability_json(ctx.champion_data, "P"), "Heal", level, ctx.champion_stats,)
        for event in ctx.damage_events:
            source = _healing.ledger_source_key(event)
            if source not in {"Q", "W", "E", "R"}:
                continue
            _healing.heal_from_damage(healing, event, heal, "Essence Theft", link_to_damage=False,)
            break
    return healing

SELF_HEALING_RULE = self_healing_rule("Ahri")(derive_self_healing)
