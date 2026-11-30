from typing import Any

from .. import healing_helpers as _healing
from ..ability_spec import DamagePart
from ..damage_event_row import event_time as _row_time
from .contract_vocabulary import coverage
from .engine import SlotCtx, build_parser
from .healing_contract import SelfHealCtx, self_healing_rule
from .module_helpers import ranked_slot
from .slot_control import park_control_interval
from .slot_entries import damage_entry, support_cast
from .slot_extract import ability_name, extract_cooldown, extract_named, extract_value
from .slotlib import simple_damage

@ranked_slot
def _equinox(ctx: SlotCtx, ability: dict[str, Any], rank: int) -> dict[str, Any] | None:
    per_hit = extract_named(ability, "Magic Damage", rank, ctx.stats, ctx.target)
    second_hit = bool(ctx.option("e_second_hit"))
    count = 2 if second_hit else 1
    entry = damage_entry(
        ability_name(ability),
        rank,
        extract_cooldown(ability, rank),
        per_hit * count,
        "magic",
        parts=(DamagePart("magic", per_hit, count=count, time_offset=0.0, hit_interval=1.5 if second_hit else None,),),
        detail="Initial hit + eruption" if second_hit else "Initial hit only",
    )
    if second_hit:
        entry["dot_duration"] = 1.5
        park_control_interval(entry, extract_value(ability, "Root Duration", rank), time_offset=1.5,)
    return entry

SLOTS = {
    "Q": simple_damage(attr="Magic Damage", dmg_type="magic", event_order_certified="single_hit"),
    "W": support_cast(
        default_name="Astral Infusion",
        resource_cost=0.0,
        detail="Ally-only heal (sourced by the support scanner); "
        "costs 10% of max health per cast, not modeled as mana.",
    ),
    "E": _equinox,
    "R": support_cast(
        default_name="Wish",
        detail="Team heal (sourced by the support scanner); the "
        "below-40%-health increase is not priced.",
    ),
}

MODULE_CC = {"Q": "slow", "E": "root", "W": "none", "R": "none"}

parse_abilities = build_parser(SLOTS, "Soraka", cc_kinds=MODULE_CC)

MODULE_COVERAGE = coverage(no_damage="P")

def derive_self_healing(ctx: SelfHealCtx) -> list[dict[str, Any]]:
    healing = []
    per_tick, total = ctx.ranked_rows("Q", "Heal per Tick", "Total Heal")
    tick_count = (max(1, min(100, round(total / per_tick))) if per_tick > 0.0 and total > 0.0 else 0)
    for event in ctx.damage_events:
        if _healing.ledger_source_key(event) != "Q" or tick_count <= 0:
            continue
        trigger = _healing.trigger_fields(event)
        healing.extend(
            {
                "time": _row_time(event) + index * 0.2,
                "amount": float(per_tick),
                "source": "Starcall · Rejuvenation",
                "kind": "champion_ability",
                **trigger,
            }
            for index in range(1, tick_count + 1)
        )
    return healing

SELF_HEALING_RULE = self_healing_rule("Soraka")(derive_self_healing)
