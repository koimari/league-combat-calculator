from typing import Any

from .. import healing_helpers as _healing
from ..ability_spec import DamagePart
from .contract_vocabulary import coverage
from .engine import SlotCtx, build_parser
from .healing_contract import self_healing_rule
from .module_helpers import (REVIEWED_MODULE_ASSUMPTIONS, innate_on_hit, no_damage, ranked_slot,)
from .slot_entries import damage_entry
from .slot_extract import ability_name, extract_cooldown, extract_named
from .slotlib import simple_damage

_unseen_threat_hit = innate_on_hit(
    "Bonus Magic Damage",
    "magic",
    name="Unseen Threat",
    detail=("One empowered next basic attack after Kha'Zix leaves enemy vision; " "isolation is a target-state option."),
)

def _unseen_threat(ctx: SlotCtx) -> dict[str, Any] | None:
    if not bool(ctx.option("p_ready")):
        return no_damage(ctx, name="Unseen Threat", reason="The isolated-stealth empowered attack is not armed in this scenario.",)
    return _unseen_threat_hit(ctx)

@ranked_slot
def _taste_their_fear(ctx: SlotCtx, ability: dict[str, Any], rank: int) -> dict[str, Any] | None:
    isolated = bool(ctx.option("q_isolated"))
    attribute = "Isolated Target Physical Damage" if isolated else "Physical Damage"
    value = extract_named(ability, attribute, rank, ctx.stats, ctx.target)
    return damage_entry(
        ability_name(ability),
        rank,
        extract_cooldown(ability, rank),
        value,
        "physical",
        event_order_certified="single_hit",
        parts=(DamagePart("physical", value),),
        detail=("Isolated target branch is explicit; nearby-allies state disables " "the 210% branch."),
    )

SLOTS = {
    "P": _unseen_threat,
    "Q": _taste_their_fear,
    "W": simple_damage(attr="Physical Damage", dmg_type="physical", event_order_certified="single_hit"),
    "E": simple_damage(attr="Physical Damage", dmg_type="physical", event_order_certified="single_hit"),
    "R": lambda ctx: no_damage(
        ctx,
        name="Void Assault",
        reason=("Invisibility, evolution and movement speed are state; the recast " "does not deal enemy damage."),
    ),
}

MODULE_CC = {"Q": "none", "W": "none", "E": "none", "P": "slow", "R": "none"}

parse_abilities = build_parser(SLOTS, "Kha'Zix", cc_kinds=MODULE_CC)

MODULE_COVERAGE = coverage(no_damage="R")

SELF_HEALING_RULE = self_healing_rule("Kha'Zix")(
    lambda ctx: _healing.cast_heals(
        "W",
        "Void Spike",
        ctx.damage_events,
        ctx.cast_timeline,
        amount=ctx.ranked_rows("W", "Heal")[0],
        link_to_damage=False,
    )
)
