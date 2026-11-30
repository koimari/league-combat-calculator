from functools import partial
from typing import Any

from ..healing_helpers import ability_json, heal_from_damage, ledger_source_key, parsed_rank
from .contract_vocabulary import coverage
from .engine import DEBUFF, SlotCtx
from .healing_contract import SelfHealCtx, self_healing_rule
from .packet_module import build_packet_module
from .slot_extract import extract_named, extract_value
from .slotlib import with_item_on_hits

PACKET_SHA256 = "d331bfbe1255392c5667aa32b6403badc5674e16c7196822d0a8bee5a94a4f3f"
_E_SHRED_DURATION = 4.0


def _with_empowered_e_armor_shred(parser: Any) -> Any:
    def parse(ctx: SlotCtx) -> dict[str, Any] | None:
        entry = parser(ctx)
        if entry is None:
            return None
        ability = ctx.ability()
        rank = int(entry["rank"])
        if ability is not None and rank > 0:
            shred = extract_value(ability, "Armor Reduction", rank)
            if shred > 0:
                entry["target_debuff"] = {"armor_reduction_percent": shred, "duration": _E_SHRED_DURATION}
        return entry

    parse.phase = DEBUFF
    return parse


MODULE_CC = {"Q": "none", "W": "stun", "E": "none", "R": "none", "P": "none"}

parse_abilities, SLOTS, ASSUMPTIONS, SOURCES, OPTIONS = build_packet_module(
    "Renekton",
    PACKET_SHA256,
    slot_wrappers={"W": partial(with_item_on_hits, effectiveness=1.0, hits=2, triggers=("on_hit",)), "E": _with_empowered_e_armor_shred},
    cc_kinds=MODULE_CC,
    single_hit_slots=frozenset({"Q", "E"}),
    packet_tick_fixes={
        "Ruthless Predator": {"count": 2, "first_tick": 0.0, "tick_interval": 0.2},
        "Dominus": {"count": 30, "first_tick": 0.5, "tick_interval": 0.5, "dot_duration": 15.0},
    },
)

MODULE_COVERAGE = coverage(no_damage="P")


def derive_self_healing(ctx: SelfHealCtx) -> list[dict[str, Any]]:
    healing: list[dict] = []
    ability = ability_json(ctx.champion_data, "Q")
    rank = parsed_rank(ctx.ability_damages, "Q")
    amount = extract_named(ability, "Champion Healing", rank, ctx.champion_stats, {})
    for event in ctx.damage_events:
        if ledger_source_key(event) == "Q":
            heal_from_damage(healing, event, amount, "Cull the Meek")
    return healing


SELF_HEALING_RULE = self_healing_rule("Renekton")(derive_self_healing)
