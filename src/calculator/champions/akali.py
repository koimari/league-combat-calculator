from typing import Any

from ..ability_spec import DamagePart
from .engine import SlotCtx, build_parser
from .module_helpers import level_row, ranked_slot
from .shared_option_keys import PASSIVE_PROCS_OPTION
from .slot_cc import CC_PER_PART
from .slot_entries import damage_entry
from .slot_extract import ability_name, extract_cooldown, extract_named, extract_value
from .slotlib import proc_damage, simple_damage

@ranked_slot
def _twilight_shroud(_ctx: SlotCtx, ability: dict[str, Any], rank: int) -> dict[str, Any] | None:
    duration = extract_value(ability, "Shroud Duration", rank)
    return {
        "name": ability_name(ability),
        "rank": rank,
        "cooldown": extract_cooldown(ability, rank),
        "damage_type": "magic",
        "parts": (),
        "total_raw": 0.0,
        "resource_restore": 100.0,
        "resource_maximum_bonus": 100.0,
        "resource_maximum_bonus_duration": duration,
        "detail": "Restores 100 energy and raises maximum energy by 100",
    }

@ranked_slot
def _perfect_execution(ctx: SlotCtx, ability: dict[str, Any], rank: int) -> dict[str, Any] | None:

    r1_damage = extract_named(ability, "Magic Damage", rank, ctx.stats)
    r2_min = extract_named(ability, "Minimum Magic Damage", rank, ctx.stats)
    r2_max = extract_named(ability, "Maximum Magic Damage", rank, ctx.stats)

    span = r2_max - r2_min
    return damage_entry(
        ability_name(ability),
        rank,
        extract_cooldown(ability, rank),
        r1_damage + r2_max,
        "magic",
        parts=(
            DamagePart("magic", r1_damage, time_offset=0.25),
            DamagePart("magic", hp_scaled_damage=lambda missing: r2_min + span * missing, time_offset=2.75,),
        ),
    )

SLOTS = {
    "Q": simple_damage(attr="Magic Damage", dmg_type="magic"),
    "W": _twilight_shroud,
    "E": simple_damage(attr="Total Magic Damage", dmg_type="magic"),
    "R": _perfect_execution,
    "P": proc_damage(
        per_proc=level_row("Bonus Magic Damage"),
        dmg_type="magic",
        count_option=PASSIVE_PROCS_OPTION,
        phase_order_events=True,
    ),
}

MODULE_CC = {"R": "none", "P": "none", "Q": CC_PER_PART, "W": "none", "E": "none"}

parse_abilities = build_parser(SLOTS, "Akali", cc_kinds=MODULE_CC)
