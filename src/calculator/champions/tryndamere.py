from typing import Any

from .. import healing_helpers as _healing
from .contract_vocabulary import coverage
from .engine import build_parser
from .healing_contract import SelfHealCtx, self_healing_rule
from .module_helpers import no_damage_parser
from .slot_cc import CC_PER_PART
from .slot_extract import extract_named
from .slotlib import simple_damage

SLOTS = {
    "P": no_damage_parser("P", "Battle Fury is a fury/AD-while-missing state passive; no enemy damage.",),
    "Q": no_damage_parser("Q", "Bloodlust is a heal (Minimum Heal leveling row); no enemy damage.",),
    "W": no_damage_parser("W", "Mocking Shout reduces enemy AD and slows; no enemy damage.",),
    "E": simple_damage(attr="Physical Damage", dmg_type="physical", event_order_certified="single_hit",),
    "R": no_damage_parser("R", "Undying Rage is a minimum-health/fury ultimate; no enemy damage.",),
}

MODULE_COVERAGE = coverage(no_damage="PQWR")

MODULE_CC = {"E": "none", "P": "none", "Q": "none", "W": CC_PER_PART, "R": "none"}

parse_abilities = build_parser(SLOTS, "Tryndamere", cc_kinds=MODULE_CC)

def derive_self_healing(ctx: SelfHealCtx) -> list[dict[str, Any]]:
    healing = []
    q_rank = _healing.parsed_rank(ctx.ability_damages, "Q")
    amount = extract_named(_healing.ability_json(ctx.champion_data, "Q"), "Minimum Heal", q_rank, ctx.champion_stats,)
    healing.extend(
        {"time": cast_time, "amount": amount, "source": "Bloodlust", "kind": "champion_ability", "actor_wide": True}
        for cast_time in _healing.cast_slot_times(ctx.cast_timeline, "Q")
    )
    return healing

SELF_HEALING_RULE = self_healing_rule("Tryndamere")(derive_self_healing)
