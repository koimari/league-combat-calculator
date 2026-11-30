from typing import Any

from ..ability_spec import DamagePart
from ..binary_roots import data_value, spell_object
from .engine import BUFF, DEBUFF, SlotCtx, build_parser
from .module_helpers import ability_slot, ranked_slot
from .slot_entries import damage_entry
from .slot_extract import (ability_name, extract_cooldown, extract_named, extract_value, find_named_leveling, sum_modifiers,)
from .slotlib import simple_damage
from .stat_grants import with_attack_speed_window

_WUKONG_Q_SPELL = spell_object("MonkeyKing", "MonkeyKingDoubleAttack")
_WUKONG_R_SPELL = spell_object("MonkeyKing", "MonkeyKingSpinToWin")
Q_SHRED_DURATION = data_value(_WUKONG_Q_SPELL, "ShredDuration")
_MK_PASSIVE_SPELL = spell_object("MonkeyKing", "MonkeyKingPassive")
_STONE_SKIN_MAX_STACKS = int(data_value(_MK_PASSIVE_SPELL, "MaxStacks"))
_STONE_SKIN_STACK_SECONDS = data_value(_MK_PASSIVE_SPELL, "StackDuration")

_R_TICK_INTERVAL = data_value(_WUKONG_R_SPELL, "SecondsPerTick")
_E_ATTACK_SPEED_SECONDS = data_value(spell_object("MonkeyKing", "MonkeyKingNimbus"), "AttackSpeedDuration")

@ability_slot("P")
def _stone_skin(ctx: SlotCtx, ability: dict[str, Any]) -> dict[str, Any] | None:
    base = find_named_leveling(ability, "Per-Level Scaling", 0)
    per_stack = find_named_leveling(ability, "Per-Level Scaling", 1)
    if base is None or per_stack is None:
        return None
    max_stacks, seconds = _STONE_SKIN_MAX_STACKS, _STONE_SKIN_STACK_SECONDS
    base_armor = sum_modifiers(base, ctx.level)
    per_stack_armor = sum_modifiers(per_stack, ctx.level)
    requested = ctx.options.get("stone_skin_stacks")
    entry = damage_entry("Stone Skin", ctx.level, 0.0, 0.0, "physical")
    if requested is None:
        ctx.stats["armor"] = ctx.stat("armor") + base_armor
        entry["stat_buff"] = {"armor": base_armor}
        entry["stat_ramp"] = {
            "per_stack": {"armor": per_stack_armor},
            "max_stacks": max_stacks,
            "stack_duration": seconds,
            "stacks_from_swings": True,
            "stacks_from_ability_casts": True,
            "requested": False,
        }
        entry["detail"] = (
            f"+{base_armor:.2f} innate bonus armor, and +{per_stack_armor:.2f} "
            f"more per Strength of Stone stack, up to {max_stacks} held for "
            f"{seconds:g}s each; the fight walks the attacks and abilities "
            "that stack them"
        )
        return entry
    stacks = min(max(int(requested), 0), max_stacks)
    armor = base_armor + stacks * per_stack_armor
    ctx.stats["armor"] = ctx.stat("armor") + armor
    entry["stat_buff"] = {"armor": armor}
    entry["detail"] = f"{stacks} Strength of Stone stack(s); +{armor:.2f} bonus armor"
    return entry

_stone_skin.phase = BUFF

@ranked_slot
def _crushing_blow(ctx: SlotCtx, ability: dict[str, Any], rank: int) -> dict[str, Any] | None:
    bonus = extract_named(ability, "Bonus Physical Damage", rank, ctx.stats, ctx.target)
    entry = damage_entry(ability_name(ability), rank, extract_cooldown(ability, rank), bonus, "physical",)
    entry["parts"] = (DamagePart("physical", bonus, time_offset=0.0),)
    entry["empowers_next_auto"] = True

    shred = extract_value(ability, "Armor Reduction", rank)
    if ctx.option("q_armor_reduction") and shred > 0:
        entry["target_debuff"] = {"armor_reduction_percent": shred, "duration": Q_SHRED_DURATION}
    entry["detail"] = "bonus damage is attached to the empowered basic attack"
    return entry

_crushing_blow.phase = DEBUFF

@ranked_slot
def _cyclone(ctx: SlotCtx, ability: dict[str, Any], rank: int) -> dict[str, Any] | None:
    per_tick = extract_named(ability, "Physical Damage Per Tick", rank, ctx.stats, ctx.target)
    casts = min(max(int(ctx.option("r_casts")), 1), 2)
    ticks = 8 * casts
    total = per_tick * ticks
    entry = damage_entry(ability_name(ability), rank, extract_cooldown(ability, rank), total, "physical",)
    entry["parts"] = (DamagePart("physical", per_tick, count=ticks, time_offset=0.0, hit_interval=_R_TICK_INTERVAL,),)
    entry["detail"] = (f"{casts} Cyclone cast(s), eight sourced {_R_TICK_INTERVAL:g}-second ticks each")
    return entry

SLOTS = {
    "P": _stone_skin,
    "Q": _crushing_blow,
    "E": with_attack_speed_window(
        simple_damage(attr="Magic Damage", dmg_type="magic", event_order_certified="single_hit"),
        duration=_E_ATTACK_SPEED_SECONDS,
        aside="granted on arrival, placed at the cast.",
    ),
    "R": _cyclone,
}

MODULE_CC = {"Q": "none", "E": "none", "R": "knockup", "P": "none"}

parse_abilities = build_parser(SLOTS, "Wukong", cc_kinds=MODULE_CC)
