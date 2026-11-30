from typing import Any

from .. import healing_helpers as _healing
from ..damage_event_row import event_time as _row_time
from .contract_vocabulary import coverage
from .engine import build_parser
from .healing_contract import SelfHealCtx, self_healing_rule
from .inputs import champion_stat
from .slot_control import with_control
from .slot_entries import attach_self_shield, support_cast
from .slot_extract import extract_named
from .slotlib import simple_damage

_P_SHIELD_BASE_LEVEL_1 = 30.0
_P_SHIELD_BASE_LEVEL_18 = 247.94
_P_SHIELD_AP_RATIO = 0.95
_P_SHIELD_DURATION_SECONDS = 10.0

def _p_shield_amount(level: int, ability_power: float) -> float:
    base = _P_SHIELD_BASE_LEVEL_1 + (_P_SHIELD_BASE_LEVEL_18 - _P_SHIELD_BASE_LEVEL_1) * ((level - 1) / 17.0)
    return base + _P_SHIELD_AP_RATIO * ability_power

def _q_with_p_shield(ctx: Any) -> dict[str, Any] | None:
    entry = simple_damage(attr="Magic Damage", dmg_type="magic", event_order_certified="single_hit",)(ctx)
    if entry is None or int(entry.get("rank", 0) or 0) < 1:
        return entry
    shield = _p_shield_amount(ctx.level, ctx.stat("ability_power"))
    return attach_self_shield(
        entry,
        amount=shield,
        duration=_P_SHIELD_DURATION_SECONDS,
        source="Fey Feathers",
        detail=(
            f"Q cast also grants the periodic Fey Feathers self-shield "
            f"({shield:g} for {_P_SHIELD_DURATION_SECONDS:g}s, 30:247.94 "
            f"by level + 95% AP; until-broken modeled as the window)"
        ),
    )

SLOTS = {
    "Q": _q_with_p_shield,
    "W": simple_damage(attr="Magic Damage", dmg_type="magic", event_order_certified="single_hit"),
    "R": with_control(
        simple_damage(attr="Magic Damage", dmg_type="magic", event_order_certified="single_hit"),
        duration_attr="Disable Duration",
    ),
    "E": support_cast(
        default_name="Battle Dance",
        detail="Ally shield (sourced by the support scanner); the free "
        "recast within 5s is not modeled.",
    ),
}

MODULE_CC = {"Q": "none", "W": "knockup", "R": "charm", "E": "none"}

parse_abilities = build_parser(SLOTS, "Rakan", cc_kinds=MODULE_CC)

MODULE_COVERAGE = coverage()
COVERAGE_CHANNELS = {"P": ("self_shield_events",)}

def derive_self_healing(ctx: SelfHealCtx) -> list[dict[str, Any]]:
    healing = []
    level = max(1, int(champion_stat(ctx.champion_stats, "level")))
    heal = extract_named(_healing.ability_json(ctx.champion_data, "Q"), "Heal", level, ctx.champion_stats)
    if heal > 0.0:
        for payment in ctx.payments(_healing.HealAnchor.CAST, "Q"):
            event = payment.event
            healing.append(
                {"time": _row_time(event) + 3.0, "amount": heal, "source": "Gleaming Quill", "kind": "champion_ability", "actor_wide": True}
            )
    return healing

SELF_HEALING_RULE = self_healing_rule("Rakan")(derive_self_healing)
