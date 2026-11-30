from __future__ import annotations

from typing import Any

from ..ability_spec import DamagePart
from .engine import BUFF, SlotCtx, build_parser
from .module_helpers import named_damage, no_damage, ranked_slot
from .slot_entries import damage_entry
from .slot_extract import ability_name, extract_cooldown, extract_named, extract_value

_spinning_axe = named_damage(
    "Bonus Physical Damage",
    "physical",
    crit_effectiveness=1.0,
    empowers_next_auto=True,
    event_order_certified="single_hit",
    detail="One empowered basic attack; the caught axe readies the next cast.",
)

@ranked_slot
def _blood_rush(_ctx: SlotCtx, ability: dict[str, Any], rank: int) -> dict[str, Any] | None:
    bonus_as = extract_value(ability, "Bonus Attack Speed", rank)
    entry = damage_entry(ability_name(ability), rank, extract_cooldown(ability, rank), 0.0, "physical",)
    entry["stat_buff"] = {"bonus_attack_speed": bonus_as}
    entry["detail"] = (f"{bonus_as:g}% bonus attack speed for the sourced 3-second Blood Rush window.")
    return entry

_blood_rush.phase = BUFF

_stand_aside = named_damage(
    "Physical Damage",
    "physical",
    time_offset=0.25,
    detail="Line hit; the source also applies the selected rank's slow and knock-aside.",
)

@ranked_slot
def _whirling_death(ctx: SlotCtx, ability: dict[str, Any], rank: int) -> dict[str, Any] | None:
    passes = min(max(int(ctx.option("r_passes")), 1), 2)
    per_pass = extract_named(ability, "Physical Damage", rank, ctx.stats, ctx.target)
    entry = damage_entry(ability_name(ability), rank, extract_cooldown(ability, rank), per_pass * passes, "physical",)
    entry["parts"] = (DamagePart("physical", per_pass, count=passes, time_offset=0.0, hit_interval=1.0),)
    entry["event_order_certified"] = "two authored passes"
    entry["detail"] = (f"{passes} authored pass{'es' if passes != 1 else ''}; each pass hits once.")
    return entry

def _league_of_draven(ctx: SlotCtx) -> dict[str, Any] | None:
    stacks = min(max(int(ctx.option("adoration_stacks")), 0), 10000)
    cash_in = bool(ctx.option("adoration_cash_in"))
    reason = (
        f"{stacks} Adoration stack(s); cash-in yields {25 + 2 * stacks} bonus gold."
        if cash_in
        else f"{stacks} Adoration stack(s) retained; cash-in is not assumed."
    )
    return no_damage(ctx, name="League of Draven", reason=reason, slot="P",)

SLOTS = {"P": _league_of_draven, "Q": _spinning_axe, "W": _blood_rush, "E": _stand_aside, "R": _whirling_death}
MODULE_CC = {"Q": "none", "E": "airborne", "R": "none", "P": "none", "W": "none"}

parse_abilities = build_parser(SLOTS, "Draven", cc_kinds=MODULE_CC)
