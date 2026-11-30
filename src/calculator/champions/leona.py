from typing import Any

from .engine import ONHIT, SlotCtx, build_parser
from .module_helpers import REVIEWED_MODULE_ASSUMPTIONS, ability_slot, delayed_damage
from .shared_mechanics import empowered_auto_entry
from .slot_extract import extract_cooldown, extract_named
from .slotlib import proc_damage, simple_damage

def _sunlight(ctx: SlotCtx) -> dict[str, Any] | None:
    result = proc_damage(
        lambda current, ability: extract_named(ability, "Per-Level Scaling", current.level, current.stats, current.target,),
        "magic",
        count_option="p_marks",
        default_count=1,
        name="Sunlight (ally detonation)",
        phase_order_events=True,
    )(ctx)
    if result:
        result["detail"] = ("One sourced ally-triggered Sunlight detonation per marked target; " "marking is ordered state.")
    return result

@ability_slot()
def _shield_of_daybreak(ctx: SlotCtx, ability: dict[str, Any]) -> dict[str, Any] | None:
    rank = ctx.rank_for()
    value = extract_named(ability, "Bonus Magic Damage", rank, ctx.stats, ctx.target)
    return empowered_auto_entry(
        ability,
        rank,
        "magic",
        value,
        cooldown=extract_cooldown(ability, rank),
        detail="One empowered basic attack; the stun is control state.",
    )

_sunlight.phase = ONHIT

_W_DETONATION_SECONDS = 3.0
_R_IMPACT_SECONDS = 0.625

SLOTS = {
    "P": _sunlight,
    "Q": _shield_of_daybreak,
    "W": delayed_damage(delay=_W_DETONATION_SECONDS, attr="Magic Damage", dmg_type="magic"),
    "E": simple_damage(attr="Magic Damage", dmg_type="magic", event_order_certified="single_hit"),
    "R": delayed_damage(delay=_R_IMPACT_SECONDS, attr="Magic Damage", dmg_type="magic"),
}
MODULE_CC = {"Q": "stun", "W": "none", "E": "root", "R": "slow", "P": "none"}

parse_abilities = build_parser(SLOTS, "Leona", cc_kinds=MODULE_CC)

_ECLIPSE_FLAT_REDUCTION_RANKED = (8.0, 12.0, 16.0, 20.0, 24.0)
_ECLIPSE_REDUCTION_CAP = 0.50
_ECLIPSE_BONUS_RESIST_RANKED = (20.0, 27.5, 35.0, 42.5, 50.0)
