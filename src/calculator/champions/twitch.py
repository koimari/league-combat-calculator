from collections.abc import Mapping
from typing import Any

from ..ability_atoms import required_ranked_attribute_atom
from ..ability_spec import DamagePart
from ..binary_roots import data_value, spell_object
from .contract_vocabulary import coverage
from .engine import BUFF, SlotCtx, build_parser
from .module_helpers import ability_slot, ranked_slot
from .slot_entries import STEROID_ZERO, damage_entry
from .slot_extract import ability_name, extract_cooldown, extract_named
from .slotlib import stat_buff

_POISON_MAX_STACKS = int(data_value(spell_object("Twitch", "TwitchDeadlyVenomMarker"), "MaxStacks"))
_TWITCH_POISON_MARKER = spell_object("Twitch", "TwitchDeadlyVenomMarker")
_POISON_DURATION = data_value(_TWITCH_POISON_MARKER, "Duration")
_POISON_TOTAL_BREAKPOINTS = (6.0, 12.0, 18.0, 24.0, 30.0)
_POISON_BREAKPOINT_LEVELS = (1, 6, 11, 16, 18)
_POISON_AP_RATIO = data_value(_TWITCH_POISON_MARKER, "APRatio") * _POISON_DURATION
_E_MAGIC_AP_RATIO = data_value(spell_object("Twitch", "TwitchExpunge"), "APRatioPerStack")
_Q_ATTACK_SPEED_WINDOW = data_value(spell_object("Twitch", "TwitchHideInShadows"), "AttackSpeedDuration")

def _poison_stacks(options: Mapping[str, Any]) -> int:
    return min(_POISON_MAX_STACKS, max(0, int(options.get("poison_stacks", _POISON_MAX_STACKS))),)

def _poison_total_per_stack(level: int, ap: float) -> float:
    base = _POISON_TOTAL_BREAKPOINTS[-1]
    for min_level, value in zip(_POISON_BREAKPOINT_LEVELS, _POISON_TOTAL_BREAKPOINTS, strict=False):
        if level >= min_level:
            base = value
    return base + _POISON_AP_RATIO * ap

@ability_slot()
def _deadly_venom(ctx: SlotCtx, ability: dict[str, Any]) -> dict[str, Any] | None:
    stacks = _poison_stacks(ctx.options)
    if stacks <= 0:
        return None
    per_stack = _poison_total_per_stack(ctx.level, ctx.stat("ability_power"))
    total = per_stack * stacks
    return {
        "name": ability_name(ability),
        "rank": ctx.level,
        "cooldown": 0.0,
        "damage_type": "true",
        "total_raw": total,
        "parts": (DamagePart("true", per_stack, count=stacks),),
        "proc_count": 1,
        "dot_duration": _POISON_DURATION,
        "dot_tick_interval": 1.0,
        "event_phase": "effect",
        "damage_events": [
            {
                "time": float(ctx.option("fight_duration_seconds") or 0.0),
                "damage_type": "true",
                "damage": total,
                "event_precision": "phase_order",
            }
        ],
        "detail": (f"{stacks} Deadly Venom stack(s) x {per_stack:.2f} total true " "damage per stack over 6s"),
    }

@ranked_slot
def _contaminate(ctx: SlotCtx, ability: dict[str, Any], rank: int) -> dict[str, Any] | None:

    base = extract_named(ability, "Base Physical Damage", rank, ctx.stats, ctx.target)
    per_stack = extract_named(ability, "Physical Damage Per Stack", rank, ctx.stats, ctx.target)
    stacks = _poison_stacks(ctx.options)
    physical = base + per_stack * stacks
    magic = _E_MAGIC_AP_RATIO * ctx.stat("ability_power") * stacks

    entry = damage_entry(ability_name(ability), rank, extract_cooldown(ability, rank), physical + magic, "mixed",)
    entry["parts"] = (DamagePart("physical", physical, time_offset=0.0), DamagePart("magic", magic, time_offset=0.0),)
    entry["event_order_certified"] = "single_hit"
    entry["detail"] = f"{stacks} Deadly Venom stack(s) consumed"
    return entry

@ability_slot()
def _ambush(ctx: SlotCtx, ability: dict[str, Any]) -> dict[str, Any] | None:
    rank = ctx.rank_for()
    entry = damage_entry(ability_name(ability), rank, extract_cooldown(ability, rank), 0.0, "physical", zero_policy=STEROID_ZERO,)
    if rank < 1 or not ctx.option("q_ambush_break"):
        entry["detail"] = (
            "Camouflage and post-stealth attack speed: self buffs only, no "
            "enemy damage. Element of Surprise (+40/45/50/55/60% bonus "
            f"attack speed for {_Q_ATTACK_SPEED_WINDOW:g}s) is NOT applied: "
            "it needs Twitch to break an existing Ambush, which the fight "
            "model does not otherwise enter. Enable the 'opens the fight by "
            "breaking Ambush' option to assert that state."
        )
        return entry

    champion_data = {"name": ctx.champion_name, "abilities": ctx.abilities}
    bonus_as_pct, _as_atom = required_ranked_attribute_atom("Twitch", champion_data, "Q", "Bonus Attack Speed", rank)
    entry["stat_buff"] = {"bonus_attack_speed": bonus_as_pct}
    entry["auto_attack_override"] = {"active_duration": _Q_ATTACK_SPEED_WINDOW}
    entry["detail"] = (
        f"Element of Surprise: +{bonus_as_pct:g}% bonus attack speed for "
        f"{_Q_ATTACK_SPEED_WINDOW:g}s from the stealth break, asserted at the "
        "fight open. Self buff, no enemy damage: the autos ride the buffed "
        "rate inside the window and the base rate after it."
    )
    return entry

_ambush.phase = BUFF

@ability_slot()
def _venom_cask(ctx: SlotCtx, ability: dict[str, Any]) -> dict[str, Any] | None:
    rank = ctx.rank_for()
    entry = damage_entry(ability_name(ability), rank, extract_cooldown(ability, rank), 0.0, "magic", parts=(),)
    if rank < 1:
        entry["detail"] = (
            "Contaminated zone applies Deadly Venom stacks and slows; "
            "stack applications are covered by the poison_stacks option."
        )
        return entry
    champion_data = {"name": ctx.champion_name, "abilities": ctx.abilities}
    slow_pct, _slow_atom = required_ranked_attribute_atom("Twitch", champion_data, "W", "Slow", rank)
    slow_ap, _slow_ap_atom = required_ranked_attribute_atom("Twitch", champion_data, "W", "Slow", rank, modifier_index=1)
    entry["detail"] = (
        f"Movement slow only: {slow_pct:g}% (+{slow_ap:g}% per 100 AP) in the "
        "contaminated zone, which also applies a Deadly Venom stack each "
        "second. No enemy-damage clause exists in the slot; the stack "
        "applications are already priced by the poison_stacks option, and "
        "the slow carries no sourced duration to publish as a control event."
    )
    return entry

SLOTS = {
    "R": stat_buff("Bonus Attack Damage", "bonus_attack_damage", apply_to=("attack_damage", "bonus_attack_damage"),),
    "Q": _ambush,
    "W": _venom_cask,
    "E": _contaminate,
    "P": _deadly_venom,
}

MODULE_CC = {"E": "none", "P": "none", "Q": "none", "W": "slow", "R": "none"}

parse_abilities = build_parser(SLOTS, "Twitch", cc_kinds=MODULE_CC)

MODULE_COVERAGE = coverage(no_damage="W")
