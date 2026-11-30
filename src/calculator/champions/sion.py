from typing import Any

from ..ability_spec import DamagePart
from .contract_vocabulary import coverage
from .engine import SlotCtx, build_parser
from .module_helpers import no_damage_parser, ranked_slot
from .slot_cc import CC_PER_PART
from .slot_entries import damage_entry
from .slot_extract import ability_name, extract_cooldown, extract_named
from .slotlib import simple_damage


@ranked_slot
def _decimating_smash(ctx: SlotCtx, ability: dict[str, Any], rank: int) -> dict[str, Any] | None:
    fraction = max(0.0, min(1.0, float(ctx.option("q_charge_fraction"))))
    low = extract_named(ability, "Minimum Physical Damage", rank, ctx.stats, ctx.target)
    high = extract_named(ability, "Maximum Physical Damage", rank, ctx.stats, ctx.target)
    value = low + (high - low) * fraction
    charged = fraction >= 0.5
    return damage_entry(
        ability_name(ability),
        rank,
        extract_cooldown(ability, rank),
        value,
        "physical",
        event_order_certified="single_hit",
        parts=(DamagePart("physical", value, cc_kind="immobilize" if charged else "slow"),),
        detail=(f"Minimum/Maximum Physical Damage rows interpolated by charge " f"fraction {fraction:.2f}"),
    )


@ranked_slot
def _roar_of_the_slayer(ctx: SlotCtx, ability: dict[str, Any], rank: int) -> dict[str, Any] | None:
    value = extract_named(ability, "Magic Damage", rank, ctx.stats, ctx.target)
    return {
        "name": ability_name(ability),
        "rank": rank,
        "cooldown": extract_cooldown(ability, rank),
        "damage_type": "magic",
        "total_raw": value,
        "parts": (DamagePart("magic", value),),
        "event_order_certified": "single_hit",
        "target_debuff": {"armor_reduction_percent": 25.0, "duration": 4.0},
        "detail": (
            "Magic Damage row plus the cached 25% armor reduction for 4 "
            "seconds (wiki prose on E); the shred applies after E's own "
            "hit."
        ),
    }


SLOTS = {
    "P": no_damage_parser("P", "Glory in Death is a post-death reanimation state; no enemy damage."),
    "Q": _decimating_smash,
    "W": simple_damage(attr="Magic Damage", dmg_type="magic", event_order_certified="single_hit"),
    "E": _roar_of_the_slayer,
    "R": simple_damage(attr="Maximum Physical Damage", dmg_type="physical", event_order_certified="single_hit"),
}

MODULE_CC = {"Q": CC_PER_PART, "W": "none", "E": "slow", "R": "slow", "P": "none"}

MODULE_COVERAGE = coverage(no_damage="P")

parse_abilities = build_parser(SLOTS, "Sion", cc_kinds=MODULE_CC)
