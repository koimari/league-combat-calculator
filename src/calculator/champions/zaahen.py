from functools import partial
from typing import Any

from .. import healing_helpers as _healing
from ..ability_spec import DamagePart
from ..binary_roots import data_value, spell_object
from .engine import BUFF, SlotCtx
from .healing_contract import SelfHealCtx, self_healing_rule
from .inputs import champion_stat
from .module_helpers import ability_slot, ranked_slot, typed_damage
from .packet_module import build_packet_module
from .slot_cc import CC_PER_PART
from .slot_entries import STEROID_ZERO, damage_entry
from .slot_extract import (ability_name, extract_cooldown, extract_named, extract_value, find_named_leveling, sum_modifiers,)
from .slotlib import with_item_on_hits

PACKET_SHA256 = "3f503513da5502ab7521ed9ad58c654c8729e4f4bc857719f6e74c8ed5cbabb8"

_R_SLAM_DELAY_SECONDS = 0.6

_P_MAX_STACKS = int(data_value(spell_object("Zaahen", "ZaahenPassive"), "MaxStacks"))
_P_STACK_SECONDS = data_value(spell_object("Zaahen", "ZaahenPassive"), "FallOffDuration")
_P_PER_STACK_OCCURRENCE = 0
_P_MAX_STACK_OCCURRENCE = 1

def _determination_percent(ctx: SlotCtx, occurrence: int) -> float:
    ability = ctx.ability("P")
    leveling = find_named_leveling(ability, "Per-Level Scaling", occurrence=occurrence)
    if leveling is None:
        raise ValueError(
            f"Zaahen P: 'Per-Level Scaling' leveling entry #{occurrence} "
            "(per-stack / filled Determination) missing from the ability JSON"
        )
    return sum_modifiers(leveling, ctx.level, level=ctx.level)

@ability_slot("P")
def _cultivation_of_war(ctx: SlotCtx, ability: dict[str, Any]) -> dict[str, Any] | None:
    requested = ctx.options.get("p_determination_stacks")
    per_stack = _determination_percent(ctx, _P_PER_STACK_OCCURRENCE)
    filled = _determination_percent(ctx, _P_MAX_STACK_OCCURRENCE)
    entry = damage_entry(ability_name(ability), ctx.level, 0.0, 0.0, "physical", zero_policy=STEROID_ZERO,)
    if requested is None:
        entry["stat_ramp"] = {
            "per_stack": {"bonus_attack_damage": per_stack / 100.0 * ctx.stat("attack_damage")},
            "max_stacks": _P_MAX_STACKS,
            "stack_duration": _P_STACK_SECONDS,
            "stacks_from_swings": True,
            "stacks_from_ability_casts": True,
            "filled_multiplier": filled / (per_stack * _P_MAX_STACKS),
            "requested": False,
        }
        entry["detail"] = (
            f"{per_stack:g}% AD per Determination stack, up to {_P_MAX_STACKS} "
            f"held for {_P_STACK_SECONDS:g}s each, and {filled:g}% AD once "
            "filled; the fight walks the attacks and abilities that stack "
            "them.  The maximum-stack resurrection is the revive axis, which "
            "has no mid-fight channel"
        )
        return entry
    stacks = min(max(int(requested), 0), _P_MAX_STACKS)
    percent = filled if stacks >= _P_MAX_STACKS else per_stack * stacks
    bonus_ad = percent / 100.0 * ctx.stat("attack_damage")
    ctx.stats["bonus_attack_damage"] = ctx.stat("bonus_attack_damage") + bonus_ad
    ctx.stats["attack_damage"] = ctx.stat("attack_damage") + bonus_ad
    entry["stat_buff"] = {"bonus_attack_damage": bonus_ad}
    entry["detail"] = (
        f"{stacks}/{_P_MAX_STACKS} Determination stack(s) = {percent:g}% "
        f"AD (+{bonus_ad:.2f} bonus attack damage); at maximum stacks the "
        f"per-stack {per_stack:g}% row is replaced by the filled "
        f"{filled:g}% row.  The maximum-stack resurrection is the revive "
        "axis, which has no mid-fight channel"
    )
    return entry

_cultivation_of_war.phase = BUFF

@ranked_slot
def _darkin_glaive(ctx: SlotCtx, ability: dict[str, Any], rank: int) -> dict[str, Any] | None:

    try:
        variant = int(ctx.option("q_variant"))
    except (TypeError, ValueError):
        variant = 0
    variant = max(0, min(variant, 2))
    attributes = ("Total Physical Damage", "Physical Damage per Hit", "Bonus Physical Damage",)
    attribute = attributes[variant]
    sourced_amount = extract_named(ability, attribute, rank, ctx.stats, ctx.target)
    count = 2 if variant < 2 else 1
    amount = sourced_amount / 2.0 if variant == 0 else sourced_amount
    entry = damage_entry(
        ability_name(ability),
        rank,
        extract_cooldown(ability, rank),
        sourced_amount if variant != 1 else sourced_amount * count,
        "physical",
    )
    entry["parts"] = (
        DamagePart(
            "physical",
            amount=amount,
            count=count,
            time_offset=0.0,
            hit_interval=0.0,
            cc_kind="knockup" if variant == 2 else "none",
        ),
    )
    entry["detail"] = f"Q variant: {attribute}."
    return entry

_darkin_glaive.phase = "damage"

def _dreaded_return(ctx: SlotCtx) -> dict[str, Any] | None:
    return typed_damage(ctx, "Total Physical Damage", "physical", time_offset=0.0)

MODULE_CC = {"Q": CC_PER_PART, "W": "stun", "E": "none", "R": "none", "P": "none"}

def _with_r_armor_pen(parser: Any) -> Any:
    def parse(ctx: SlotCtx) -> dict[str, Any] | None:
        entry = parser(ctx)
        if entry is None:
            return None
        ability = ctx.ability()
        rank = int(entry["rank"])
        if ability is not None and rank > 0:
            pen = extract_value(ability, "Armor Penetration", rank)
            if pen > 0:
                entry["stat_buff"] = {"armor_penetration_percent": pen}
                entry["innate_grant"] = True
        return entry

    return parse

parse_abilities, SLOTS, ASSUMPTIONS, SOURCES, OPTIONS = build_packet_module(
    "Zaahen",
    PACKET_SHA256,
    assumption_overrides=(
        "The Darkin Glaive prices both strikes (Physical Damage per Hit x 2 "
        "== Total Physical Damage).",
        "Dreaded Return prices both legs: the cached Total Physical Damage row, "
        "70/110/150/190/230.",
        "It adds 80% bonus AD and equals Initial + Subsequent Physical Damage.",
        "W's aggregate is declared at the cast boundary; the glaive's travel to "
        "maximum range is not authored.",
    ),
    single_hit_slots=frozenset({"E"}),
    packet_part_timings={"R": {"time_offset": _R_SLAM_DELAY_SECONDS}},
    slot_parsers={"Q": _darkin_glaive, "W": _dreaded_return, "P": _cultivation_of_war},
    slot_wrappers={"Q": partial(with_item_on_hits, effectiveness=1.0, hits=1, triggers=("on_hit",)), "R": _with_r_armor_pen},
    cc_kinds=MODULE_CC,
)

def derive_self_healing(ctx: SelfHealCtx) -> list[dict[str, Any]]:
    healing = []
    q_rank = _healing.parsed_rank(ctx.ability_damages, "Q")
    q_heal_pct = _healing.leveling_value(_healing.ability_json(ctx.champion_data, "Q"), "Champion Healing", q_rank)
    q_heal = q_heal_pct / 100.0 * champion_stat(ctx.champion_stats, "health")
    for payment in ctx.payments(_healing.HealAnchor.CAST, "Q"):
        _healing.heal_from_damage(healing, payment.event, q_heal, "The Darkin Glaive", link_to_damage=False,)
    r_rank = _healing.parsed_rank(ctx.ability_damages, "R")
    r_heal = extract_named(_healing.ability_json(ctx.champion_data, "R"), "Healing per Champion hit", r_rank, ctx.champion_stats, {},)
    for payment in ctx.payments(_healing.HealAnchor.CAST, "R"):
        _healing.heal_from_damage(healing, payment.event, r_heal, "Grim Deliverance", link_to_damage=False,)
    return healing

SELF_HEALING_RULE = self_healing_rule("Zaahen")(derive_self_healing)
