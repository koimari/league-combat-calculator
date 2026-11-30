import re
from typing import Any

from .. import healing_helpers as _healing
from ..ability_prose import CachedSentence
from ..cast_event_row import cast_time as _row_cast_time
from .charge_cadence import ChargeRule
from .engine import ONHIT, SlotCtx
from .healing_contract import SelfHealCtx, self_healing_rule
from .module_helpers import rank_gated_no_damage_parser
from .packet_module import build_packet_module
from .shared_mechanics import per_level_on_hit
from .slot_extract import extract_named

PACKET_SHA256 = "fce2851d13e50c61a320c2195e1618e540b56a81742d3e44cfaa4a0ffe2c163f"

_FIRED_UP_PROCS_PER_CAST = 1

_FIRED_UP_AP_RATIO = 0.20

def _fired_up_detail(burn: float, procs: int) -> str:
    return (
        f"{procs} enchanted hit(s) applying the sourced burn {burn:.2f} "
        "(10 : 50 based on level + 20% of Milio's AP over 1.5s, priced at "
        "the hit); the 7% / 11% / 15% of the enchanted target's AD on the "
        "same hit has no cached row and no sourced level breakpoints"
    )

_ENCHANTMENT = CachedSentence(
    re.compile(r"grant an enchantment for (?P<value>\d+(?:\.\d+)?) seconds"),
    missing=("Milio P: the cached innate no longer states the enchantment's life " "('grant an enchantment for N seconds')"),
)

def _fired_up(ctx: SlotCtx) -> dict[str, Any] | None:
    entry = per_level_on_hit(ctx, ap_ratio=_FIRED_UP_AP_RATIO, count_option="p_procs", detail=_fired_up_detail,)
    ability = ctx.ability("P")
    if entry is None or ability is None:
        return entry
    entry["armed_procs"] = {
        "arming_slots": ("Q", "W", "E", "R"),
        "max_stacks": 1,
        "per_cast": 1,
        "stack_seconds": _ENCHANTMENT.value(ability),
        "spent_by_ability_hits": True,
        "armed_at_start": False,
        "requested": ctx.options.get("p_procs") is not None,
    }
    return entry

_fired_up.phase = ONHIT

_RANK_GATED_R = rank_gated_no_damage_parser(
    "R",
    reason="The pinned Wiki packet contains no enemy-damage formula for "
    "this slot; it is modeled as a non-damaging/state-only ability.",
)

MODULE_CC = {"Q": "stun", "P": "none", "W": "none", "E": "none", "R": "none"}

CHARGE_RULES = {
    "E": ChargeRule(
        why=(
            "E (Warm Hugs) banks casts on its cached rechargeRate (13s "
            "at rank 5); the cached cooldown is the gap between two "
            "banked casts, and the cached stock is 2."
        ),
    )
}

parse_abilities, SLOTS, ASSUMPTIONS, SOURCES, OPTIONS = build_packet_module(
    "Milio",
    PACKET_SHA256,
    single_hit_slots=frozenset({"Q"}),
    slot_parsers={"P": _fired_up, "R": _RANK_GATED_R},
    cc_kinds=MODULE_CC,
    charge_rules=CHARGE_RULES,
)

def derive_self_healing(ctx: SelfHealCtx) -> list[dict[str, Any]]:
    healing = []
    r_rank = _healing.parsed_rank(ctx.ability_damages, "R")
    heal = extract_named(_healing.ability_json(ctx.champion_data, "R"), "Heal", r_rank, ctx.champion_stats,)
    if heal > 0.0:
        for cast_index, cast in enumerate(ctx.cast_timeline or []):
            if cast.get("slot") != "R":
                continue
            healing.append(
                {
                    "time": _row_cast_time(cast),
                    "amount": heal,
                    "source": "Breath of Life",
                    "kind": "champion_ability",
                    "actor_wide": True,
                    "target_scope": "self_and_all_teammates",
                    "_event_id": f"milio:r:{cast_index}",
                }
            )
    w_rank = _healing.parsed_rank(ctx.ability_damages, "W")
    w_ability = _healing.ability_json(ctx.champion_data, "W")
    w_per_tick = extract_named(w_ability, "Heal per Tick", w_rank, ctx.champion_stats)
    w_total = extract_named(w_ability, "Total Heal", w_rank, ctx.champion_stats)
    w_tick_count = (max(1, min(100, round(w_total / w_per_tick))) if w_per_tick > 0.0 and w_total > 0.0 else 25)
    if w_per_tick > 0.0:
        for cast in ctx.cast_timeline or []:
            if cast.get("slot") != "W":
                continue
            start = _row_cast_time(cast)
            healing.extend(
                {
                    "time": start + index * 0.24,
                    "amount": float(w_per_tick),
                    "source": "Cozy Campfire",
                    "kind": "champion_ability",
                    "actor_wide": True,
                }
                for index in range(1, w_tick_count + 1)
            )
    return healing

SELF_HEALING_RULE = self_healing_rule("Milio")(derive_self_healing)
