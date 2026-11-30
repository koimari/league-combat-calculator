import re
from collections.abc import Mapping
from typing import Any

from ..ability_prose import CachedSentence
from ..ability_spec import DamagePart
from ..binary_roots import data_value, spell_object
from .armed_procs import cached_stack_terms
from .contract_vocabulary import coverage
from .engine import SlotCtx, build_parser
from .inputs import champion_stat
from .module_helpers import ability_slot, at_level, no_damage_slot, ranked_slot
from .shared_option_keys import PASSIVE_PROCS_OPTION
from .slot_entries import attach_self_shield, damage_entry
from .slot_extract import (ability_name, extract_cooldown, extract_named, extract_value, find_named_leveling, sum_modifiers,)
from .slotlib import proc_damage, simple_damage

_R_CRIT_EFFECTIVENESS = data_value(spell_object("Akshan", "AkshanR"), "CritDamageMod")
_R_MISSING_HP_MAX_BONUS = (data_value(spell_object("Akshan", "AkshanR"), "MaxIncrease") - 1.0)

_E_SHOT_INTERVAL_S = 0.231

_E_ATTACK_SPEED_FACTOR = re.compile(r"(\d+(?:\.\d+)?)\s*per\s*100%\s*bonus attack speed")

_DIRTY_FIGHTING_PROC = CachedSentence(
    re.compile(r"deal them (?P<values>[\d\s/]+?)\s*\(based on level\)"),
    missing=(
        "Akshan P (Dirty Fighting): the cached innate no longer states the "
        "three-stack proc's level row ('deal them A / B / C / D (based on "
        "level)')"
    ),
)
_DIRTY_FIGHTING_AP_RATIO = CachedSentence(
    re.compile(r"\+\s*(?P<value>\d+)%\s*AP"),
    missing=("Akshan P (Dirty Fighting): the cached innate no longer states the " "three-stack proc's AP ratio ('(+ N% AP)')"),
)
_DOUBLE_SHOT_AD_RATIO = CachedSentence(
    re.compile(r"deals?\s+(?P<value>\d+)%\s*AD\s+physical damage"),
    missing=("Akshan P: the cached innate no longer states the additional shot's " "AD ratio ('deals N% AD physical damage')"),
)

def _extract_e_per_shot(ability: dict[str, Any], rank: int, stats_context: dict[str, float] | None = None,) -> float:
    leveling = find_named_leveling(ability, "Physical Damage per Shot")
    if leveling is None:
        return 0.0
    bonus_as = champion_stat(stats_context or {}, "bonus_attack_speed")
    attack_speed_factor = 1.0

    def unusual_unit(unit: str, value: float) -> float | None:
        nonlocal attack_speed_factor
        unit_stripped = unit.strip()
        if not unit_stripped or unit_stripped in ("×", "x"):
            return value
        if "bonus attack speed" not in unit:
            return None
        match = _E_ATTACK_SPEED_FACTOR.search(unit)
        if match is None:
            raise ValueError(f"Akshan E attack-speed factor is unreadable: {unit!r}")
        attack_speed_factor = value + float(match.group(1)) * bonus_as / 100.0
        return 0.0

    summed = sum_modifiers(leveling, rank, stats_context, modifier_override=unusual_unit,)
    return attack_speed_factor * summed

def _parse_passive_proc_damage(passive: Mapping[str, Any], level: int, stats_context: dict[str, float] | None = None,) -> float:
    breakpoints = _DIRTY_FIGHTING_PROC.level_values(passive)
    base = at_level(tuple(zip((16, 11, 6, 1), reversed(breakpoints), strict=True)), level)
    ap_ratio = _DIRTY_FIGHTING_AP_RATIO.value(passive) / 100.0
    return base + ap_ratio * champion_stat(stats_context or {}, "ability_power")

def _extract_double_shot_ratio(passive: Mapping[str, Any]) -> float:
    return _DOUBLE_SHOT_AD_RATIO.value(passive) / 100.0

@ability_slot()
def _heroic_swing(ctx: SlotCtx, ability: dict[str, Any]) -> dict[str, Any] | None:
    rank = ctx.rank_for()
    shots = int(ctx.option("e_shots"))
    if rank < 1 or shots <= 0:
        return None

    per_shot = _extract_e_per_shot(ability, rank, ctx.stats)
    if per_shot <= 0:
        return None

    name = ability_name(ability)
    cooldown = extract_cooldown(ability, rank)
    entry = damage_entry(name, rank, cooldown, per_shot * shots, "physical")
    entry["parts"] = (DamagePart("physical", per_shot, count=shots, time_offset=0.0, hit_interval=_E_SHOT_INTERVAL_S,),)
    entry["applies_item_on_hits"] = {"effectiveness": 0.25, "hits": shots, "triggers": ("on_hit",)}
    return entry

@ranked_slot
def _comeuppance(ctx: SlotCtx, ability: dict[str, Any], rank: int) -> dict[str, Any] | None:

    per_bullet = extract_named(ability, "Minimum Physical Damage per Bullet", rank, ctx.stats, ctx.target)
    bullets = int(extract_value(ability, "Maximum Bullets Stored", rank))

    name = ability_name(ability)
    total = per_bullet * bullets
    entry = damage_entry(name, rank, extract_cooldown(ability, rank), total, "physical")
    entry["parts"] = (
        DamagePart(
            "physical",
            hp_scaled_damage=lambda missing: total
            * (1.0 + _R_MISSING_HP_MAX_BONUS * missing),
            crit_effectiveness=_R_CRIT_EFFECTIVENESS,
        ),
    )
    entry["event_order_certified"] = "single_hit"
    return entry

@ability_slot("P")
def _double_shot(_ctx: SlotCtx, passive: dict[str, Any]) -> dict[str, Any] | None:
    return {
        "name": "Dirty Fighting (Double Shot)",
        "double_shot": {"name": "Dirty Fighting (Double Shot)", "ad_ratio": _extract_double_shot_ratio(passive)},
    }

def _dirty_fighting_damage(ctx: SlotCtx, passive: dict[str, Any]) -> float:
    return _parse_passive_proc_damage(passive, ctx.level, ctx.stats)

_dirty_fighting_packet = proc_damage(
    _dirty_fighting_damage,
    "magic",
    default_count=3,
    name="Dirty Fighting (3-Stack Proc)",
    phase_order_events=True,
)

_DIRTY_FIGHTING_SHIELD_DURATION_SECONDS = data_value(spell_object("Akshan", "AkshanPassive"), "ShieldDuration")

def _dirty_fighting(ctx: SlotCtx) -> dict[str, Any] | None:
    entry = _dirty_fighting_packet(ctx)
    if entry is None:
        return None
    entry["event_order_certified"] = "auto_stack_proc"
    entry["auto_stack_every"] = 3
    passive = ctx.ability("P")
    if passive is not None:
        stack_seconds, max_stacks = cached_stack_terms(passive, owner="Akshan P")
        entry["armed_procs"] = {
            "arming_slots": (),
            "max_stacks": max_stacks,
            "hits_required": max_stacks,
            "stacks_from_swings": True,
            "stacks_from_ability_hits": True,
            "stack_seconds": stack_seconds,
            "armed_at_start": False,
            "requested": ctx.options.get(PASSIVE_PROCS_OPTION) is not None,
        }
    if passive is not None:
        attach_self_shield(
            entry,
            amount=extract_named(passive, "Bonus Damage", ctx.level, ctx.stats, ctx.target),
            duration=_DIRTY_FIGHTING_SHIELD_DURATION_SECONDS,
            source="Dirty Fighting (3-Stack Shield)",
            detail=(
                "Each completed 3-stack detonation grants Akshan the proc "
                "shield (40:280 by level + 35% bonus AD) for 2s; one shield "
                "per proc burst (the internal cooldown of 16/12/8/4s by "
                "level cannot elapse between the fight's cast-boundary "
                "procs)"
            ),
        )
    return entry

_going_rogue = no_damage_slot(
    "Going Rogue is stealth/Scoundrel-mark/resurrection utility "
    "with no enemy-damage attribute of its own (data/champions.json "
    "Akshan W carries damageType: None); its conditional bonus "
    "movement speed (80-120 by rank, only while facing a marked "
    "Scoundrel in camouflage) has no default-on consumer for a "
    "one-rotation combat calc and stays a documented rider."
)

SLOTS = {
    "Q": simple_damage(attr="Total Physical Damage", dmg_type="physical"),
    "E": _heroic_swing,
    "R": _comeuppance,
    "passive_double_shot": _double_shot,
    "P": _dirty_fighting,
    "W": _going_rogue,
}

MODULE_CC = {"R": "none", "P": "none", "E": "none", "Q": "none", "W": "none"}

parse_abilities = build_parser(SLOTS, "Akshan", cc_kinds=MODULE_CC)

MODULE_COVERAGE = coverage(no_damage="W")
