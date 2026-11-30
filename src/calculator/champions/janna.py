from __future__ import annotations

from typing import Any

from ..ability_spec import DamagePart
from ..cast_event_row import cast_time as _row_cast_time
from .engine import SlotCtx, build_parser
from .healing_contract import SelfHealCtx, self_healing_rule
from .module_helpers import (ability_slot, between_rows, named_damage, no_damage, ranked_slot,)
from .slot_entries import damage_entry, on_hit_entry
from .slot_extract import ability_name, extract_cooldown

@ability_slot()
def _tailwind(ctx: SlotCtx, ability: dict[str, Any]) -> dict[str, Any] | None:
    bonus_ms = max(0.0, float(ctx.option("bonus_movement_speed")))
    value = 0.30 * bonus_ms
    entry = on_hit_entry(ability_name(ability), value, "magic")
    entry["detail"] = (f"30% of the explicit {bonus_ms:g} bonus movement speed is bonus magic damage " f"on attacks and Zephyr.")
    return entry

@ranked_slot
def _howling_gale(ctx: SlotCtx, ability: dict[str, Any], rank: int) -> dict[str, Any] | None:
    charge = min(max(float(ctx.option("q_charge")), 0.0), 1.0)
    value = between_rows(ctx, ability, rank, "Minimum Magic Damage", high="Maximum Magic Damage", fraction=charge,)
    entry = damage_entry(ability_name(ability), rank, extract_cooldown(ability, rank), value, "magic",)
    entry["parts"] = (DamagePart("magic", value, time_offset=1.25),)
    entry["detail"] = (f"{charge:.2f} charge fraction; knock-up and recast direction are utility state.")
    return entry

_zephyr = named_damage(
    "Magic Damage",
    "magic",
    event_order_certified="single_hit",
    detail=("Passive movement speed and active slow are sourced utility; the active " "is one magic hit."),
)

SLOTS = {
    "P": _tailwind,
    "Q": _howling_gale,
    "W": _zephyr,
    "E": lambda ctx: no_damage(ctx, name="Eye of the Storm", reason="Shield and bonus attack damage are ally-facing defensive utility.",),
    "R": lambda ctx: no_damage(
        ctx,
        name="Monsoon",
        reason=("Knockback and channelled healing are utility; the parent entry has no " "outgoing champion damage formula."),
    ),
}
MODULE_CC = {"Q": "knockup", "W": "slow", "P": "none", "E": "none", "R": "knockback"}

parse_abilities = build_parser(SLOTS, "Janna", cc_kinds=MODULE_CC)

def derive_self_healing(ctx: SelfHealCtx) -> list[dict[str, Any]]:
    healing: list[dict] = []
    per_tick, total = ctx.ranked_rows("R", "Heal Per Tick", "Total Heal")
    tick_count = (max(1, min(100, round(total / per_tick))) if per_tick > 0.0 and total > 0.0 else 12)
    if per_tick > 0.0:
        for cast_index, cast in enumerate(ctx.cast_timeline or []):
            if cast.get("slot") != "R":
                continue
            start = _row_cast_time(cast)
            healing.extend(
                {
                    "time": start + index * 0.25,
                    "amount": float(per_tick),
                    "source": "Monsoon",
                    "kind": "champion_ability",
                    "actor_wide": True,
                    "target_scope": "self_and_all_teammates",
                    "_event_id": f"janna:r:{cast_index}:{index}",
                }
                for index in range(1, tick_count + 1)
            )
    return healing

SELF_HEALING_RULE = self_healing_rule("Janna")(derive_self_healing)
