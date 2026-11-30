from typing import Any

from .. import healing_helpers as _healing
from ..damage_event_row import event_damage as _row_damage
from .charge_cadence import ChargeRule
from .contract_vocabulary import coverage
from .engine import SlotCtx
from .healing_contract import SelfHealCtx, self_healing_rule
from .inputs import champion_stat
from .packet_module import build_packet_module
from .ranked_slots import ranked_at
from .slot_entries import damage_entry
from .slot_extract import ability_name, extract_cooldown, extract_named

PACKET_SHA256 = "95ce830b00c9c829930974899e20cda18a55eb0bb6ab1cc16360b57113671fe5"

_Q_CRIT_MULTIPLIER_AT_MAX = 1.91
_NILAH_Q_HEAL_TO_SHIELD_MAX_RATIO = 0.20
_NILAH_R_HEAL_TO_SHIELD_MIN_RATIO = 0.20
_NILAH_EXCESS_SHIELD_DURATION_SECONDS = 6.0

@ranked_at("Q", 0)
def _formless_blade(ctx: SlotCtx, ability: dict[str, Any], rank: int) -> dict[str, Any] | None:
    min_damage = extract_named(ability, "Minimum Physical Damage", rank, ctx.stats, ctx.target)
    crit_chance = min(max(float(ctx.stat("critical_strike_chance")) / 100.0, 0.0), 1.0)
    multiplier = 1.0 + (_Q_CRIT_MULTIPLIER_AT_MAX - 1.0) * crit_chance
    total = min_damage * multiplier
    entry = damage_entry(
        ability_name(ability),
        rank,
        extract_cooldown(ability, rank),
        total,
        "physical",
        event_order_certified="single_hit",
    )
    entry["detail"] = ("Minimum Physical Damage row (0% crit) scaled by " f"{multiplier:.4f} = 1 + 0.91 x {crit_chance:.2f} crit chance")
    return entry

MODULE_CC = {"Q": "none", "E": "none", "R": "slow", "P": "none", "W": "none"}

CHARGE_RULES = {
    "E": ChargeRule(
        why=(
            "E (Slipstream) banks dashes on its cached rechargeRate "
            "(12s at rank 5), not on the 0.5s gap between two banked "
            "dashes, and its cached stock is 2."
        ),
    )
}

parse_abilities, SLOTS, ASSUMPTIONS, SOURCES, OPTIONS = build_packet_module(
    "Nilah",
    PACKET_SHA256,
    packet_tick_fixes={"Apotheosis": {"count": 4, "first_tick": 0.25, "tick_interval": 0.25, "dot_duration": 1.0}},
    single_hit_slots=frozenset({"E"}),
    slot_parsers={"Q": _formless_blade},
    cc_kinds=MODULE_CC,
    charge_rules=CHARGE_RULES,
)

MODULE_COVERAGE = coverage(no_damage="PW")

def derive_self_healing(ctx: SelfHealCtx) -> list[dict[str, Any]]:
    healing = []
    crit = max(0.0, min(100.0, champion_stat(ctx.champion_stats, "critical_strike_chance"),),)
    q_ratio = 0.20 * crit / 100.0
    r_ratio = 0.20 + 0.30 * crit / 100.0
    for payment in ctx.payments(_healing.HealAnchor.DAMAGING_HIT, lambda source: source in {"Q", "auto_attacks", "R"},):
        event = payment.event
        source = _healing.ledger_source_key(event)
        if source in ("Q", "auto_attacks") and q_ratio > 0.0:
            _healing.heal_from_damage(healing, event, _row_damage(event) * q_ratio, "Formless Blade",)
        elif source == "R" and r_ratio > 0.0:
            _healing.heal_from_damage(healing, event, _row_damage(event) * r_ratio, "Apotheosis",)
    return healing

SELF_HEALING_RULE = self_healing_rule("Nilah")(derive_self_healing)
