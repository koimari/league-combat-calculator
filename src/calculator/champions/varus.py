import re
from typing import Any

from ..ability_prose import CachedSentence
from ..ability_spec import DamagePart
from ..binary_roots import data_value, spell_object
from .engine import BUFF, SlotCtx, build_parser
from .module_helpers import ability_slot, missing_hp_fraction, ranked_slot
from .shared_option_keys import TARGET_MISSING_HP_OPTION
from .slot_control import with_control
from .slot_entries import STEROID_ZERO, ability_on_hit_entry, damage_entry
from .slot_extract import (ability_name, extract_cooldown, extract_named, extract_value, find_named_leveling, sum_modifiers,)
from .slotlib import simple_damage

_BLIGHT_MAX_STACKS = int(data_value(spell_object("Varus", "VarusW"), "MaxStacks"))
_BLIGHT_DETONATION_ATTR = "Bonus Magic Damage per Stack"

def _w_active_empower(ctx: SlotCtx, rank: int) -> float:
    if not ctx.option("w_active_empower"):
        return 0.0
    ability = ctx.ability("W", 0)
    if ability is None:
        return 0.0
    percent = extract_value(ability, "Active Maximum Magic Damage", rank)
    missing_health = float(ctx.target_stat("target_max_health") or 0.0) * (missing_hp_fraction(ctx))
    return percent / 100.0 * missing_health

def _blight_detonation(ctx: SlotCtx, rank: int) -> float:
    ability = ctx.ability("W", 0)
    if ability is None:
        return 0.0
    leveling = find_named_leveling(ability, _BLIGHT_DETONATION_ATTR)
    if leveling is None:
        raise ValueError(
            "Varus W: 'Bonus Magic Damage per Stack' is missing from the "
            "ability JSON — cannot compute the Blight detonation"
        )
    stacks = min(_BLIGHT_MAX_STACKS, max(0, int(ctx.options.get("blight_stacks", _BLIGHT_MAX_STACKS))),)
    per_stack = sum_modifiers(leveling, rank, ctx.stats, ctx.target)
    return per_stack * stacks

def _blight_per_stack(ctx: SlotCtx, rank: int) -> float:
    ability = ctx.ability("W", 0)
    if ability is None:
        return 0.0
    leveling = find_named_leveling(ability, _BLIGHT_DETONATION_ATTR)
    if leveling is None:
        return 0.0
    return sum_modifiers(leveling, rank, ctx.stats, ctx.target)

def _blight_stack_window(ctx: SlotCtx) -> dict[str, Any] | None:
    ability = ctx.ability("W", 0)
    if ability is None:
        return None
    seconds, stacks = _BLIGHT_WINDOW.stack_terms(ability)
    return {
        "arming_slots": (),
        "max_stacks": stacks,
        "hits_required": stacks,
        "stacks_from_swings": True,
        "stack_seconds": seconds,
        "armed_at_start": False,
        "requested": False,
    }

_BLIGHT_WINDOW = CachedSentence(
    re.compile(r"apply a stack of Blight on-hit for (?P<seconds>\d+(?:\.\d+)?) seconds" r"[^.]*?stacking up to (?P<stacks>\d+) times"),
    missing=("Varus W: the cached entry no longer states Blight's stack life and " "cap ('for N seconds ... stacking up to N times')"),
)

def _charge_fraction(ctx: SlotCtx) -> float:
    fraction = float(ctx.option("q_charge_fraction"))
    return min(max(fraction, 0.0), 1.0)

@ranked_slot
def _piercing_arrow(ctx: SlotCtx, ability: dict[str, Any], rank: int) -> dict[str, Any] | None:

    fraction = _charge_fraction(ctx)
    minimum = extract_named(ability, "Minimum Physical Damage", rank, ctx.stats, ctx.target)
    maximum = extract_named(ability, "Maximum Physical Damage", rank, ctx.stats, ctx.target)
    arrow = minimum + (maximum - minimum) * fraction
    entry = damage_entry(ability_name(ability), rank, extract_cooldown(ability, rank), arrow, "physical",)
    entry["parts"] = (DamagePart("physical", arrow),)
    entry["event_order_certified"] = "single_hit"
    if fraction < 1.0:
        entry["detail"] = (
            f"{fraction * 100:g}% charge: {arrow:g} physical "
            f"(between the sourced Minimum {minimum:g} and Maximum "
            f"{maximum:g} rows)"
        )

    detonation = _blight_detonation(ctx, rank)
    empower = _w_active_empower(ctx, rank)
    if detonation > 0 or empower > 0:
        stacks = min(_BLIGHT_MAX_STACKS, max(0, int(ctx.option("blight_stacks"))),)
        parts = []
        detail = []
        if detonation > 0:
            requested = ctx.options.get("blight_stacks")
            window = _blight_stack_window(ctx) if requested is None else None
            if window is not None:
                per_stack = _blight_per_stack(ctx, rank)
                parts.append(DamagePart("magic", detonation, time_offset=0.0, stack_scaled_damage=lambda level: per_stack * level,))
                entry["stack_window"] = window
                detail.append(
                    "Blight stacks consumed: the swings that applied them "
                    f"inside their {window['stack_seconds']:g}s window, at "
                    f"{rank} points in W"
                )
            else:
                parts.append(DamagePart("magic", detonation, time_offset=0.0))
                detail.append(f"{stacks} Blight stack(s) consumed at {rank} points in W")
        if empower > 0:
            parts.append(DamagePart("magic", empower, time_offset=0.0))
            empower_detail = (
                f"W-active empower: {empower:g} magic "
                f"({missing_hp_fraction(ctx) * 100:g}% missing health "
                f"x Active Maximum Magic Damage {rank} points in W)"
            )
            detail.append(empower_detail)
        entry["post_hit_proc"] = {
            "name": "Blight Detonation",
            "breakdown_key": "blight_detonation",
            "parts": tuple(parts),
            "detail": "; ".join(detail),
        }
        entry["total_raw"] = arrow + detonation + empower
    return entry

@ranked_slot
def _blighted_quiver(ctx: SlotCtx, ability: dict[str, Any], rank: int) -> dict[str, Any] | None:

    leveling = find_named_leveling(ability, "Bonus Magic Damage")
    if leveling is None:
        raise ValueError("Varus W: 'Bonus Magic Damage' leveling entry missing from the " "ability JSON — cannot compute the on-hit damage")
    per_hit = sum_modifiers(leveling, rank, ctx.stats, ctx.target)
    name = ability_name(ability)
    entry = ability_on_hit_entry(name, rank, "magic", {"name": name, "damage_per_hit": per_hit, "damage_type": "magic"},)
    entry["event_order_certified"] = "auto_stack_proc"
    return entry

_VARUS_P_SPELL = spell_object("Varus", "VarusPassive")
_P_TAKEDOWN_ATTACK_SPEED = data_value(_VARUS_P_SPELL, "PassiveAS") * 100.0
_P_TAKEDOWN_DERIVED_RATIO = data_value(_VARUS_P_SPELL, "AStoADChampion") / 100.0

@ability_slot()
def _living_vengeance(ctx: SlotCtx, ability: dict[str, Any]) -> dict[str, Any] | None:
    armed = bool(ctx.option("p_champion_takedown"))
    bonus_as = _P_TAKEDOWN_ATTACK_SPEED if armed else 0.0
    total_bonus_as = ctx.stat("bonus_attack_speed") + bonus_as
    derived = _P_TAKEDOWN_DERIVED_RATIO * total_bonus_as if armed else 0.0
    if armed:
        ctx.stats["bonus_attack_speed"] = total_bonus_as
        ctx.stats["bonus_attack_damage"] = ctx.stat("bonus_attack_damage") + derived
        ctx.stats["attack_damage"] = ctx.stat("attack_damage") + derived
        ctx.stats["ability_power"] = ctx.stat("ability_power") + derived
    entry = damage_entry(ability_name(ability), ctx.level, 0.0, 0.0, "physical", zero_policy=STEROID_ZERO,)
    entry["stat_buff"] = {"bonus_attack_speed": bonus_as, "bonus_attack_damage": derived, "ability_power": derived}
    entry["detail"] = (
        f"champion takedown: +{bonus_as:g}% bonus attack speed, and "
        f"+{derived:.2f} attack damage and ability power "
        f"({_P_TAKEDOWN_DERIVED_RATIO * 100:g}% of the resulting "
        f"{total_bonus_as:g}% total bonus attack speed)"
        if armed
        else (
            "not armed: Living Vengeance needs a kill or takedown, which "
            "a damage package does not imply.  The unit-kill branch "
            "(10%/15%/20% by level) is unpriced either way — the cache "
            "states no level breakpoints for it"
        )
    )
    return entry

_living_vengeance.phase = BUFF

GRIEVOUS_WOUNDS_SOURCES = frozenset({"E"})

SLOTS = {
    "Q": _piercing_arrow,
    "W": _blighted_quiver,
    "E": simple_damage(attr="Physical Damage", dmg_type="physical", event_order_certified="single_hit"),
    "R": with_control(
        simple_damage(attr="Magic Damage", dmg_type="magic", event_order_certified="single_hit"),
        duration_attr="Root Duration",
    ),
    "P": _living_vengeance,
}

MODULE_CC = {"Q": "none", "E": "slow", "R": "root", "P": "none", "W": "none"}

parse_abilities = build_parser(SLOTS, "Varus", cc_kinds=MODULE_CC)
