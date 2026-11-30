from typing import Any

from .. import healing_helpers as _healing
from .engine import SlotCtx, build_parser
from .healing_contract import SelfHealCtx, self_healing_rule
from .shared_mechanics import unreachable_innate
from .slot_cc import CC_PER_PART
from .slot_control import with_control
from .slotlib import simple_damage

def _iceborn_subjugation_detail(ctx: SlotCtx, would_be: float) -> str:
    return (
        "Kill-only trigger: whenever a nearby enemy champion dies, "
        "Lissandra spawns a Frozen Thrall that chases for 4 seconds "
        "then shatters for the sourced "
        f"{would_be:g} magic damage (cached 'Per-Level Scaling' at "
        f"champion level {ctx.level}) + 50% AP (prose-only, not "
        "modeled) to nearby enemies. The deterministic 1v1 fight's "
        "target never dies in the model; priced at zero damage as a "
        "documented boundary."
    )

def _iceborn_subjugation(ctx: SlotCtx) -> dict[str, Any] | None:
    return unreachable_innate(ctx, row="Per-Level Scaling", dmg_type="magic", detail=_iceborn_subjugation_detail,)

SLOTS = {
    "P": _iceborn_subjugation,
    "Q": simple_damage(attr="Magic Damage", dmg_type="magic", event_order_certified="single_hit"),
    "W": with_control(
        simple_damage(attr="Magic Damage", dmg_type="magic", event_order_certified="single_hit"),
        duration_attr="Root Duration",
    ),
    "E": simple_damage(attr="Magic Damage", dmg_type="magic", event_order_certified="single_hit"),
    "R": simple_damage(attr="Magic Damage", dmg_type="magic", event_order_certified="single_hit"),
}

MODULE_CC = {"Q": "slow", "W": "root", "E": "none", "R": "slow", "P": CC_PER_PART}

parse_abilities = build_parser(SLOTS, "Lissandra", cc_kinds=MODULE_CC)

def derive_self_healing(ctx: SelfHealCtx) -> list[dict[str, Any]]:
    healing = []
    min_tick, max_tick = ctx.ranked_rows("R", "Minimum Heal per Tick", "Maximum Heal per Tick")
    for payment in ctx.payments(_healing.HealAnchor.CAST_SCHEDULE, "R"):
        trigger = _healing.trigger_fields(payment.event)
        healing.extend(
            {
                "time": payment.cast_time + index * 0.25,
                "amount": 0.0,
                "amount_formula": _healing.missing_health_scaled_heal(min_tick, max_tick),
                "source": "Frozen Tomb",
                "kind": "champion_ability",
                **trigger,
            }
            for index in range(1, 11)
        )
    return healing

SELF_HEALING_RULE = self_healing_rule("Lissandra")(derive_self_healing)
