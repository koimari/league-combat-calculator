from typing import Any

from ..binary_roots import data_value, spell_object
from ..damage_event_row import event_time as _row_time
from ..healing_helpers import HealAnchor, ability_json, parsed_rank, trigger_fields
from .engine import BUFF, SlotCtx
from .healing_contract import SelfHealCtx, self_healing_rule
from .module_helpers import ability_slot, named_damage
from .packet_module import build_packet_module
from .slot_entries import STEROID_ZERO, damage_entry
from .slot_extract import ability_name, extract_named

_NUNU_PASSIVE_SPELL = spell_object("Nunu", "NunuPassive")
_P_BONUS_ATTACK_SPEED = data_value(_NUNU_PASSIVE_SPELL, "ASIncrease") * 100.0
_P_BONUS_MOVEMENT_SPEED = data_value(_NUNU_PASSIVE_SPELL, "MSIncrease") * 100.0

@ability_slot("P")
def _call_of_the_freljord(ctx: SlotCtx, ability: dict[str, Any]) -> dict[str, Any] | None:
    entry = damage_entry(ability_name(ability), ctx.level, 0.0, 0.0, "physical", zero_policy=STEROID_ZERO,)
    entry["stat_buff"] = {"bonus_attack_speed": _P_BONUS_ATTACK_SPEED}
    entry["detail"] = (
        f"+{_P_BONUS_ATTACK_SPEED:g}% bonus attack speed, refreshed by "
        "every damaging cast and auto against the target; the "
        f"+{_P_BONUS_MOVEMENT_SPEED:g}% movement speed, the ally copy of "
        "the buff and Willump's secondary-target cleave have no channel"
    )
    return entry

_call_of_the_freljord.phase = BUFF

_consume = named_damage(
    "Champion Magic Damage",
    "magic",
    event_order_certified="single_hit",
    detail="Champion Magic Damage basis (60-220 + 65% AP + 5% bonus "
    "health); the Non-Champion True Damage row (400-1200) is the "
    "minion/monster branch and is not priced in a champion duel.",
)

PACKET_SHA256 = "a41876fad651b2f3fca034c6a2c1ba7e0bdab4d8874850a2decd86e65b420920"

MODULE_CC = {"Q": "none", "W": "immobilize", "E": "slow", "R": "slow", "P": "none"}

parse_abilities, SLOTS, ASSUMPTIONS, SOURCES, OPTIONS = build_packet_module(
    "Nunu & Willump",
    PACKET_SHA256,
    packet_tick_fixes={
        "Snowball Barrage": {
            "base": [15.0, 22.5, 30.0, 37.5, 45.0],
            "ratios": [{"stat": "ap", "values": [0.12, 0.12, 0.12, 0.12, 0.12]}],
            "count": 3,
            "first_tick": 0.0,
            "tick_interval": 0.2,
        }
    },
    single_hit_slots=frozenset({"W", "R"}),
    slot_parsers={"Q": _consume, "P": _call_of_the_freljord},
    cc_kinds=MODULE_CC,
)

def derive_self_healing(ctx: SelfHealCtx) -> list[dict[str, Any]]:
    base = extract_named(
        ability_json(ctx.champion_data, "Q"),
        "Base Champion Heal",
        parsed_rank(ctx.ability_damages, "Q"),
        ctx.champion_stats,
        {},
    )

    def consume_heal(current_health: float, maximum_health: float, base_amount: float = base,) -> float:
        if maximum_health > 0.0 and current_health < maximum_health * 0.5:
            return base_amount * 1.5
        return base_amount

    return [
        {
            "time": _row_time(payment.event),
            "amount": 0.0,
            "amount_formula": consume_heal,
            "source": "Consume",
            "kind": "champion_ability",
            **trigger_fields(payment.event),
        }
        for payment in ctx.payments(HealAnchor.CAST, "Q")
    ]

SELF_HEALING_RULE = self_healing_rule("Nunu & Willump")(derive_self_healing)
