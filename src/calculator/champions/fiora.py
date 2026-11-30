from __future__ import annotations

from typing import Any

from .. import healing_helpers as _healing
from .engine import SlotCtx, build_parser
from .healing_contract import SelfHealCtx, self_healing_rule
from .inputs import champion_stat
from .module_helpers import (level_row, named_damage, no_damage, no_damage_slot, ranked_slot,)
from .shared_option_keys import W_BLOCKED_SOURCES, W_WINDOW
from .slot_extract import ability_name, extract_named
from .slotlib import proc_damage

_vital_proc = proc_damage(
    level_row("Bonus Damage"),
    "true",
    count_option="p_vitals",
    default_count=0,
    name="Duelist's Dance vital",
    phase_order_events=True,
)

_lunge = named_damage(
    "Physical Damage",
    "physical",
    basic_damage=True,
    applies_item_on_hits={"effectiveness": 1.0, "hits": 1, "triggers": ("on_hit",)},
    event_order_certified="single_hit",
    detail="Lunge's stab applies one full-effectiveness on-hit package.",
)

_riposte = named_damage(
    "Magic Damage",
    "magic",
    time_offset=0.5,
    detail="Defensive stance/stun branch is retained as control state; the shock is one magic hit.",
)

@ranked_slot
def _bladework(ctx: SlotCtx, ability: dict[str, Any], _rank: int) -> dict[str, Any] | None:
    attacks = min(max(int(ctx.option("e_attacks")), 1), 2)
    entry = no_damage(
        ctx,
        name=ability_name(ability),
        reason=(f"{attacks} empowered basic attack(s); first cannot crit and second uses " f"the sourced modified critical damage."),
    )
    if entry is None:
        return None
    entry["empowers_next_auto"] = {"hits": attacks}
    entry["detail"] = ("Bladework's attack timer reset and slow are state-only; on-hit items ride the attacks.")
    return entry

_grand_challenge = no_damage_slot(
    "Vital highlighting and Victory Zone healing are explicit challenge "
    "state, not outgoing damage.",
    name="Grand Challenge",
)

SLOTS = {"P": _vital_proc, "Q": _lunge, "W": _riposte, "E": _bladework, "R": _grand_challenge}
MODULE_CC = {"Q": "none", "W": "slow", "E": "slow", "P": "none", "R": "none"}

parse_abilities = build_parser(SLOTS, "Fiora", cc_kinds=MODULE_CC)

def derive_self_healing(ctx: SelfHealCtx) -> list[dict[str, Any]]:
    healing = []
    p_level = int(champion_stat(ctx.champion_stats, "level"))
    p_heal = extract_named(_healing.ability_json(ctx.champion_data, "P"), "Bonus Damage", p_level, ctx.champion_stats,)
    for event in _healing.attributed_events(ctx.damage_events, lambda source, _event: source == "passive"):
        _healing.heal_from_damage(healing, event, p_heal, "Duelist's Dance")
    return healing

SELF_HEALING_RULE = self_healing_rule("Fiora")(derive_self_healing)
