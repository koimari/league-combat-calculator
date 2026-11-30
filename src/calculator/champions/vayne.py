from typing import Any

from ..control_spec import ControlScope
from .contract_vocabulary import coverage
from .engine import SlotCtx, build_parser
from .module_helpers import ranked_slot
from .slot_control import with_control_event
from .slot_entries import ability_on_hit_entry
from .slot_extract import ability_name, pct_health_per_hit
from .slotlib import by_option, simple_damage, stat_buff

_SILVER_BOLTS_STACKS = 3

_tumble_damage = simple_damage(attr="Bonus Physical Damage", dmg_type="physical", event_order_certified="single_hit",)

def _tumble(ctx: SlotCtx) -> dict[str, Any] | None:
    entry = _tumble_damage(ctx)
    if entry is not None:
        reduction = ctx.stat("tumble_cd_reduction_percent")
        entry["cooldown"] *= 1.0 - reduction / 100.0
        if ctx.options.get("q_tumble_reset") is True:
            entry["empowers_next_auto"] = {"hits": 1, "attack_speed": float("inf")}
        else:
            entry["empowers_next_auto"] = True
    return entry

@ranked_slot
def _silver_bolts(ctx: SlotCtx, ability: dict[str, Any], rank: int) -> dict[str, Any] | None:

    per_hit = pct_health_per_hit(
        ability,
        "Bonus True Damage",
        rank,
        ctx.target,
        floor_attr="Minimum Bonus Damage",
        stacks_required=_SILVER_BOLTS_STACKS,
    )
    if per_hit is None:
        return None

    name = ability_name(ability)
    return ability_on_hit_entry(
        name,
        rank,
        "true",
        {"name": name, "damage_per_hit": per_hit, "damage_type": "true", "stacks_required": _SILVER_BOLTS_STACKS},
    )

_condemn_damage = by_option(
    "condemn_wall",
    {
        True: with_control_event(
            simple_damage(attr="Total Physical Damage", dmg_type="physical", event_order_certified="single_hit",),
            kind="stun",
            duration_attr="Stun Duration",
            effect_index=1,
            scope=ControlScope.ONE_TARGET,
        ),
        False: simple_damage(attr="Physical Damage", dmg_type="physical", event_order_certified="single_hit",),
    },
    default=True,
)

def _condemn(ctx: SlotCtx) -> dict[str, Any] | None:
    entry = _condemn_damage(ctx)
    if entry is not None:
        entry["control_scope"] = ControlScope.ONE_TARGET
    return entry

SLOTS = {
    "R": stat_buff(
        "Bonus Attack Damage",
        "bonus_attack_damage",
        apply_to=("attack_damage", "bonus_attack_damage"),
        couples=("tumble_cd_reduction_percent", "Tumble Cooldown Reduction"),
    ),
    "Q": _tumble,
    "W": _silver_bolts,
    "E": _condemn,
}

MODULE_CC = {"Q": "none", "E": "knockback", "W": "none", "R": "none"}

parse_abilities = build_parser(SLOTS, "Vayne", cc_kinds=MODULE_CC)

MODULE_COVERAGE = coverage(no_damage="P")
