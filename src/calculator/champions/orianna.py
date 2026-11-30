from typing import Any

from .engine import ONHIT, SlotCtx, build_parser
from .module_helpers import ability_slot, ranked_slot
from .shared_mechanics import reduced_secondary_hits
from .slot_control import with_control
from .slot_entries import damage_entry, on_hit_entry
from .slot_extract import ability_name, extract_cooldown, extract_named, find_named_leveling, sum_modifiers
from .slotlib import simple_damage


@ability_slot()
def _clockwork_windup(ctx: SlotCtx, ability: dict[str, Any]) -> dict[str, Any] | None:
    base_row = find_named_leveling(ability, "Bonus Magic Damage")
    per_stack_row = find_named_leveling(ability, "Per-Level Scaling")
    full_row = find_named_leveling(ability, "Bonus Magic Damage", occurrence=1)
    if base_row is None or per_stack_row is None or full_row is None:
        raise ValueError(
            "Orianna P: expected 'Bonus Magic Damage' (0-stack), "
            "'Per-Level Scaling' (per-stack increment), and a second "
            "'Bonus Magic Damage' (2-stack) leveling row in the passive JSON"
        )

    base = sum_modifiers(base_row, ctx.level, ctx.stats, ctx.target)
    per_stack = sum_modifiers(per_stack_row, ctx.level, ctx.stats, ctx.target)
    full = sum_modifiers(full_row, ctx.level, ctx.stats, ctx.target)

    max_stacks = round((full - base) / per_stack) if per_stack > 0 else 0
    if max_stacks < 1 or abs(base + max_stacks * per_stack - full) > 0.5:
        raise ValueError(
            f"Orianna P: full-stack row ({full:g}) is not base ({base:g}) "
            f"+ N x per-stack ({per_stack:g}) — the passive JSON shape "
            "changed; re-derive the stack ramp"
        )

    entry = on_hit_entry(ability_name(ability), base, "magic")
    entry["on_hit"]["stack_ramp"] = {"damage_per_stack": per_stack, "max_stacks": max_stacks}
    return entry


_clockwork_windup.phase = ONHIT


@ranked_slot
def _command_attack(ctx: SlotCtx, ability: dict[str, Any], rank: int) -> dict[str, Any] | None:

    return reduced_secondary_hits(
        ctx,
        ability,
        rank,
        dmg_type="magic",
        primary_row="Magic Damage",
        reduced_row="Reduced Damage",
        option="q_secondary_targets",
        lead="primary target",
        noun="secondary target(s)",
        certify_single_hit=False,
    )


@ranked_slot
def _command_protect(ctx: SlotCtx, ability: dict[str, Any], rank: int) -> dict[str, Any] | None:

    total = 0.0
    if ctx.option("e_passes_through_target"):
        total = extract_named(ability, "Magic Damage", rank, ctx.stats, ctx.target)
    return damage_entry(ability_name(ability), rank, extract_cooldown(ability, rank), total, "magic", event_order_certified="single_hit")


SLOTS = {
    "Q": _command_attack,
    "W": simple_damage(attr="Magic Damage", dmg_type="magic", event_order_certified="single_hit"),
    "E": _command_protect,
    "R": simple_damage(attr="Magic Damage", dmg_type="magic", event_order_certified="single_hit"),
    "P": _clockwork_windup,
}
SLOTS["R"] = with_control(SLOTS["R"], duration_attr="Stun Duration")

MODULE_CC = {"Q": "none", "W": "slow", "E": "none", "R": "stun", "P": "none"}

parse_abilities = build_parser(SLOTS, "Orianna", cc_kinds=MODULE_CC)
