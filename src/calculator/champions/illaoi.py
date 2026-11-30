from __future__ import annotations

from typing import Any

from .. import healing_helpers as _healing
from ..ability_spec import DamagePart
from ..damage_event_row import event_time as _row_time
from .engine import ONHIT, SlotCtx, build_parser
from .healing_contract import SelfHealCtx, self_healing_rule
from .module_helpers import ability_slot, named_damage, no_damage, ranked_slot
from .slot_entries import damage_entry
from .slot_extract import ability_name, extract_cooldown, extract_named, extract_value

@ability_slot()
def _tentacle(ctx: SlotCtx, ability: dict[str, Any]) -> dict[str, Any] | None:
    count = min(max(int(ctx.option("p_tentacles")), 0), 12)
    if count <= 0:
        return None
    value = extract_named(ability, "Bonus Physical Damage", ctx.level, ctx.stats, ctx.target)
    q = ctx.ability("Q")
    increase = extract_value(q, "Damage Increase", ctx.rank_for("Q")) if q else 0.0
    value *= 1.0 + increase / 100.0
    return {
        "name": ability_name(ability),
        "damage_type": "physical",
        "total_raw": value * count,
        "parts": (DamagePart("physical", value, count=1, time_offset=0.0, hit_interval=0.5),),
        "proc_count": count,
        "event_phase": "effect",
        "damage_events": [
            {"time": i * 0.5, "damage_type": "physical", "damage": value, "event_precision": "phase_order"}
            for i in range(count)
        ],
        "detail": (f"{count} Tentacle strike(s), including the sourced Q rank increase of " f"{increase:g}%."),
    }

_tentacle.phase = ONHIT

@ranked_slot
def _harsh_lesson(ctx: SlotCtx, ability: dict[str, Any], rank: int) -> dict[str, Any] | None:
    target_max = float(ctx.target_stat("target_max_health") or 0.0)
    pct = extract_value(ability, "Additional Physical Damage", rank) / 100.0
    ad_ratio = extract_value(ability, "Additional Physical Damage", rank, 1) / 100.0
    minimum = extract_value(ability, "Minimum Physical Damage", rank)
    value = max(minimum, pct * target_max + ad_ratio * ctx.stat("attack_damage"))
    entry = damage_entry(ability_name(ability), rank, extract_cooldown(ability, rank), value, "physical",)
    entry["parts"] = (DamagePart("physical", value, basic_damage=True, time_offset=0.1),)
    entry["empowers_next_auto"] = True
    entry["applies_item_on_hits"] = {"effectiveness": 1.0, "hits": 1, "triggers": ("on_hit",)}
    entry["detail"] = (f"Empowered attack: max-health ratio {pct:.3f}, AD ratio {ad_ratio:.3f}, " f"minimum {minimum:g}.")
    return entry

_leap_of_faith = named_damage(
    "Physical Damage",
    "physical",
    time_offset=0.4,
    detail="One area slam; the champion-hit tentacle summons and Harsh Lesson cooldown "
    "reduction are explicit state.",
)

SLOTS = {
    "P": _tentacle,
    "Q": lambda ctx: no_damage(
        ctx,
        name="Tentacle Smash",
        reason=("The active commands a Tentacle; its damage is represented by the " "explicit Tentacle proc count."),
    ),
    "W": _harsh_lesson,
    "E": lambda ctx: no_damage(
        ctx,
        name="Test of Spirit",
        reason=(
            "Spirit health/armor/magic-resist redirection and Vessel spawning are "
            "target-state branches, not direct outgoing damage."
        ),
    ),
    "R": _leap_of_faith,
}
MODULE_CC = {"W": "none", "R": "none", "P": "none", "Q": "none", "E": "slow"}

parse_abilities = build_parser(SLOTS, "Illaoi", cc_kinds=MODULE_CC)

def derive_self_healing(ctx: SelfHealCtx) -> list[dict[str, Any]]:
    healing = []
    tentacle_hits = _healing.attributed_events(ctx.damage_events, lambda source, _event: source == "passive")
    healing.extend(
        {
            "time": _row_time(event),
            "amount": 0.0,
            "amount_formula": lambda current_health, maximum_health: (max(0.0, maximum_health - current_health) * 0.05),
            "source": "Prophet of an Elder God",
            "kind": "champion_passive",
            **_healing.trigger_fields(event),
        }
        for event in tentacle_hits
    )
    return healing

SELF_HEALING_RULE = self_healing_rule("Illaoi")(derive_self_healing)
