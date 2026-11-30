from typing import Any

from .. import healing_helpers as _healing
from .contract_vocabulary import coverage
from .healing_contract import SelfHealCtx, self_healing_rule
from .inputs import champion_stat
from .packet_module import build_packet_module
from .slot_extract import extract_named

PACKET_SHA256 = "2590188ce529af2e9f91b00238597c2b85f6f388447f0e0f4f34f6e9c4b692f3"

MODULE_CC = {"Q": "airborne", "W": "none", "E": "slow", "R": "knockup", "P": "none"}

parse_abilities, SLOTS, ASSUMPTIONS, SOURCES, OPTIONS = build_packet_module(
    "Nami",
    PACKET_SHA256,
    packet_tick_fixes={"Tidecaller's Blessing": {"count": 3, "first_tick": 0.5, "tick_interval": 1.0}},
    single_hit_slots=frozenset({"Q", "W", "R"}),
    cc_kinds=MODULE_CC,
    assumption_overrides=(
        "W (Ebb and Flow) emits two ally heal packets per cast on the selected "
        "teammate.",
        "The first is the sourced 55 to 155 + 40% AP Heal row.",
        "The bounce is 60% + 30% per 100 AP of the original, never below Minimum "
        "Heal (93 + 24% AP at rank 5).",
        "Cached prose cuts each bounce by 20% + 15% per 100 AP, and Minimum is 60% of "
        "Heal at every rank.",
        "The enemy bounce keeps the full Magic Damage row: the first-bounce cut is "
        "not separately priced.",
        "P (Surging Tides) grants nearby allies bonus movement speed after an ability "
        "cast.",
        "It is ally-utility state with no enemy damage, emits the zero-damage row, "
        "and is not a cast slot.",
    ),
)
MODULE_COVERAGE = coverage(no_damage="P")

def derive_self_healing(ctx: SelfHealCtx) -> list[dict[str, Any]]:
    healing = []
    w_rank = _healing.parsed_rank(ctx.ability_damages, "W")
    w_ability = _healing.ability_json(ctx.champion_data, "W")
    base = extract_named(w_ability, "Heal", w_rank, ctx.champion_stats, {})
    floor = extract_named(w_ability, "Minimum Heal", w_rank, ctx.champion_stats, {})
    ap = champion_stat(ctx.champion_stats, "ability_power")
    amount = max(floor, base * (0.80 + 0.15 * ap / 100.0))
    for payment in ctx.payments(_healing.HealAnchor.CAST, "W"):
        event = payment.event
        _healing.heal_from_damage(healing, event, amount, "Ebb and Flow", link_to_damage=False)
    return healing

SELF_HEALING_RULE = self_healing_rule("Nami")(derive_self_healing)
