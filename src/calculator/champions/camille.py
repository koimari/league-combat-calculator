from typing import Any

from .. import healing_helpers as _healing
from ..ability_spec import DamagePart
from ..binary_roots import calculation_breakpoint_value, data_value, spell_object
from ..damage_event_row import event_damage as _row_damage
from .contract_vocabulary import coverage
from .engine import BUFF, SlotCtx, build_parser
from .healing_contract import SelfHealCtx, self_healing_rule
from .module_helpers import ranked_slot
from .ranked_slots import ranked_at
from .shared_mechanics import with_self_shield
from .slot_control import with_control
from .slot_entries import damage_entry
from .slot_extract import ability_name, extract_cooldown, extract_named, extract_value

def _true_split_parts(amount: float, true_ratio: float, basic_damage: bool = False,) -> tuple[DamagePart, ...]:
    parts = []
    if true_ratio > 0:
        parts.append(DamagePart("true", amount * true_ratio, basic_damage=basic_damage))
    if true_ratio < 1:
        parts.append(DamagePart("physical", amount * (1.0 - true_ratio), basic_damage=basic_damage))
    return tuple(parts)

def _q_true_ratio(ability: dict[str, Any], level: int) -> float:
    return min(extract_value(ability, "Bonus True Damage", level), 100.0) / 100.0

@ranked_slot
def _precision_protocol(ctx: SlotCtx, ability: dict[str, Any], rank: int) -> dict[str, Any] | None:
    bonus = extract_named(ability, "Bonus Physical Damage", rank, ctx.stats, ctx.target)
    total_ad = ctx.stat("attack_damage")
    return {
        "name": ability_name(ability),
        "rank": rank,
        "cooldown": extract_cooldown(ability, rank),
        "damage_type": "physical",
        "total_raw": bonus,
        "parts": (DamagePart("physical", bonus),),
        "event_order_certified": "single_hit",
        "empowers_next_auto": {"swing_parts": (DamagePart("physical", total_ad, basic_damage=True),)},
    }

@ranked_at("Q")
def _precision_protocol_recast(ctx: SlotCtx, ability: dict[str, Any], rank: int) -> dict[str, Any] | None:
    bonus = extract_named(ability, "Increased Mixed Damage", rank, ctx.stats, ctx.target)
    ratio = _q_true_ratio(ability, ctx.level)
    total_ad = ctx.stat("attack_damage")
    return {
        "name": f"{ability_name(ability)} (Q2)",
        "rank": rank,
        "cooldown": extract_cooldown(ability, rank),
        "damage_type": "true" if ratio >= 1.0 else "mixed",
        "total_raw": bonus,
        "parts": _true_split_parts(bonus, ratio),
        "event_order_certified": "single_hit",
        "empowers_next_auto": {"swing_parts": _true_split_parts(total_ad, ratio, basic_damage=True)},
        "recast_of": "Q",
        "spellblade_true_ratio": ratio,
    }

@ranked_slot
def _tactical_sweep(ctx: SlotCtx, ability: dict[str, Any], rank: int) -> dict[str, Any] | None:
    total = extract_named(ability, "Physical Damage", rank, ctx.stats, ctx.target)
    if ctx.option("w_outer_cone"):
        percent = extract_value(ability, "Outer Cone Additional Damage", rank, 0)
        percent += (extract_value(ability, "Outer Cone Additional Damage", rank, 1) * ctx.stat("bonus_attack_damage") / 100.0)
        total += percent / 100.0 * ctx.target_stat("target_max_health")

    return damage_entry(ability_name(ability), rank, extract_cooldown(ability, rank), total, "physical",)

def _hookshot(ctx: SlotCtx) -> dict[str, Any] | None:
    ranked = ctx.ranked_sub("E")
    if ranked is None:
        return None
    hookshot, wall_dive, rank = ranked

    damage = extract_named(wall_dive, "Physical Damage", rank, ctx.stats, ctx.target)
    entry = damage_entry(
        ability_name(hookshot),
        rank,
        extract_cooldown(hookshot, rank),
        damage,
        "physical",
        event_order_certified="single_hit",
    )
    bonus_as = extract_value(wall_dive, "Bonus Attack Speed", rank)
    if bonus_as > 0:
        entry["stat_buff"] = {"bonus_attack_speed": bonus_as}
    return entry

_hookshot.phase = BUFF

@ranked_slot
def _hextech_ultimatum(_ctx: SlotCtx, ability: dict[str, Any], rank: int) -> dict[str, Any] | None:
    percent = extract_value(ability, "Bonus Magic Damage", rank)
    window = extract_value(ability, "Zone Duration", rank)
    name = ability_name(ability)
    return {
        "name": name,
        "rank": rank,
        "cooldown": extract_cooldown(ability, rank),
        "damage_type": "magic",
        "total_raw": 0.0,
        "parts": (),
        "detail": (
            f"No upfront damage — rider requires basic attacks: each auto on "
            f"the trapped target deals {percent:g}% of current health as "
            f"bonus magic damage for {window:g}s"
        ),
        "on_hit": {"name": f"{name} (rider)", "damage_type": "magic", "current_health_percent": percent, "proc_window": window},
    }

_CAMILLE_P_SPELL = spell_object("Camille", "CamillePassive")
ADAPTIVE_DEFENSES_DURATION_SECONDS = data_value(_CAMILLE_P_SPELL, "ShieldDuration")

def adaptive_defenses_ratio(level: int) -> float:
    return calculation_breakpoint_value(_CAMILLE_P_SPELL, "ShieldAmount", level)

SLOTS = {
    "E": _hookshot,
    "Q": _precision_protocol,
    "Q2": _precision_protocol_recast,
    "W": with_self_shield(
        _tactical_sweep,
        shield=lambda ctx: adaptive_defenses_ratio(ctx.level) * ctx.stat("health"),
        window=ADAPTIVE_DEFENSES_DURATION_SECONDS,
        source="Adaptive Defenses",
        detail=lambda ctx, shield: (
            f"W carries Adaptive Defenses' pre-fight shield: {shield:g} "
            f"({adaptive_defenses_ratio(ctx.level) * 100:g}% of max HP) for "
            f"{ADAPTIVE_DEFENSES_DURATION_SECONDS:g}s; the physical/magic "
            "adaptation boundary is documented in ASSUMPTIONS"
        ),
    ),
    "R": _hextech_ultimatum,
}

SLOTS["E"] = with_control(SLOTS["E"], duration_attr="Stun Duration", source=("E", 1), effect_index=1,)
MODULE_CC = {"Q": "none", "Q2": "none", "W": "slow", "E": "immobilize", "R": "knockback"}

parse_abilities = build_parser(SLOTS, "Camille", cc_kinds=MODULE_CC)

MODULE_COVERAGE = coverage()
COVERAGE_CHANNELS = {"P": ("self_shield_events",)}

def derive_self_healing(ctx: SelfHealCtx) -> list[dict[str, Any]]:
    healing = []
    w_ability = _healing.ability_json(ctx.champion_data, "W")
    w_rank = _healing.parsed_rank(ctx.ability_damages, "W")
    base_raw = extract_named(w_ability, "Physical Damage", w_rank, ctx.champion_stats, {})
    for payment in ctx.payments(_healing.HealAnchor.CAST, "W"):
        event = payment.event
        raw = _healing.ledger_pre_mitigation_damage(event)
        post = _row_damage(event)
        outer_raw = max(0.0, raw - base_raw)
        amount = outer_raw * (post / raw) if raw > 0.0 else 0.0
        _healing.heal_from_damage(healing, event, amount, "Tactical Sweep")
    return healing

SELF_HEALING_RULE = self_healing_rule("Camille")(derive_self_healing)
