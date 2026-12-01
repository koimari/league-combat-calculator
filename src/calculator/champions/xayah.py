import re
from collections.abc import Mapping
from typing import Any

from ..ability_atoms import AbilityAtomQuery, ranked_ability_atom_value, required_ability_atom
from ..ability_prose import CachedSentence
from ..ability_spec import DamagePart
from ..binary_roots import data_value, spell_object
from ..control_spec import ControlEvent
from .engine import SlotCtx
from .module_helpers import ability_slot, at_level, ranked_slot, steroid_entry
from .packet_module import build_packet_module, repeat_damage_parser
from .slot_cc import CC_PER_PART
from .slot_entries import damage_entry
from .slot_extract import ability_name, extract_cooldown, extract_value

PACKET_SHA256 = "1aaff9137640dc9212a82420983ce8b4c7734417696e4529f59d8302d5fbc8e6"

_R_LEAP_SECONDS = data_value(spell_object("Xayah", "XayahR"), "RAttackDelay")
_XAYAH_W_SPELL = spell_object("Xayah", "XayahW")
_W_DURATION_SECONDS = data_value(_XAYAH_W_SPELL, "WAttackSpeedDuration")
_W_FEATHER_RATIO = data_value(_XAYAH_W_SPELL, "BonusDamagePercent") / 100.0

_CLEAN_CUTS_MAX_STACKS = int(data_value(spell_object("Xayah", "XayahPassive"), "PStackMax"))
_DEFAULT_FEATHERS = 7
_MAX_FEATHERS = 12
_CLEAN_CUTS_LEVEL_BRACKETS = ((13, 3), (7, 2), (1, 1))

_CLEAN_CUTS_RULE = CachedSentence(
    re.compile(
        r"ability casts generate (?P<per>\d+) stacks of Clean Cuts, lasting for "
        r"(?P<seconds>\d+(?:\.\d+)?) seconds[^.]*?stacking up to (?P<max>\d+) times"
    ),
    missing=(
        "Xayah P: the cached innate no longer states Clean Cuts' banking "
        "rule ('ability casts generate N stacks ... lasting for N seconds "
        "... stacking up to N times')"
    ),
)
_SECONDARY_FEATHER_RATIO = CachedSentence(
    re.compile(r"(?P<values>\d+% / \d+% / \d+%) \(based on level\) AD physical damage", re.IGNORECASE),
    missing=("Xayah P: the 35/45/55% AD secondary-feather damage is missing " "from the cached description"),
)
_SECONDARY_FEATHER_CRIT = CachedSentence(
    re.compile(r"critically strike for \(200% \+ (?P<value>\d+)%\) damage", re.IGNORECASE),
    missing=("Xayah P: the secondary-feather crit bonus is missing from the " "cached description"),
)


def _clean_cuts_rule(ability: Mapping[str, Any]) -> dict[str, Any]:
    match = _CLEAN_CUTS_RULE.match(ability)
    return {
        "arming_slots": ("Q", "W", "E", "R"),
        "max_stacks": int(match.group("max")),
        "per_cast": int(match.group("per")),
        "stack_seconds": float(match.group("seconds")),
        "armed_at_start": False,
        "requested": False,
    }


def _secondary_feather_ratio(ability: Mapping[str, Any], level: int) -> float:
    values = _SECONDARY_FEATHER_RATIO.level_values(ability)
    return values[at_level(_CLEAN_CUTS_LEVEL_BRACKETS, level) - 1] / 100.0


def _secondary_feather_crit_extra(ability: Mapping[str, Any]) -> float:
    return _SECONDARY_FEATHER_CRIT.value(ability) / 100.0


@ability_slot()
def _clean_cuts(ctx: SlotCtx, ability: dict[str, Any]) -> dict[str, Any] | None:
    requested = ctx.options.get("clean_cuts_stacks")
    stacks = min(max(int(requested if requested is not None else _CLEAN_CUTS_MAX_STACKS), 0), _CLEAN_CUTS_MAX_STACKS)
    detail = (
        (
            "Each empowered auto spends a stack and plants one Feather "
            "(primary target takes the triggering attack's damage — no "
            "single-target delta); the casts bank the stacks and the "
            "swings spend them; E detonates planted Feathers"
        )
        if requested is None
        else (
            f"{stacks}/{_CLEAN_CUTS_MAX_STACKS} stack(s); each empowered "
            "auto plants one Feather (primary target takes the triggering "
            "attack's damage — no single-target delta); E detonates "
            "planted Feathers"
        )
    )
    secondary = min(max(int(ctx.option("clean_cuts_secondary_targets")), 0), 5)
    entry: dict[str, Any] = {
        "name": ability_name(ability),
        "rank": ctx.level,
        "damage_type": "physical",
        "total_raw": 0.0,
        "parts": (),
        "detail": detail,
    }
    if secondary:
        ratio = _secondary_feather_ratio(ability, ctx.level)
        crit_extra = _secondary_feather_crit_extra(ability)
        crit_chance = min(max(ctx.stat("critical_strike_chance") / 100.0, 0.0), 1.0)
        per_auto = secondary * ratio * ctx.stat("attack_damage") * (1.0 + crit_extra * crit_chance)
        entry["on_hit"] = {"name": "Clean Cuts (secondary feather)", "damage_per_hit": per_auto, "damage_type": "physical"}
        if requested is None:
            entry["armed_procs"] = _clean_cuts_rule(ability)
        else:
            entry["on_hit"]["max_procs"] = stacks
        entry["detail"] = (
            f"{detail}  {secondary} other enemy(enemies) per feather at "
            f"{ratio * 100:g}% AD each (crit expectation "
            f"{1.0 + crit_extra * crit_chance:.3f}x)"
        )
    return entry


@ranked_slot
def _deadly_plumage(_ctx: SlotCtx, ability: dict[str, Any], rank: int) -> dict[str, Any] | None:

    bonus_as = extract_value(ability, "Bonus Attack Speed", rank)
    return steroid_entry(
        ability,
        rank,
        {"bonus_attack_speed": bonus_as},
        f"Deadly Plumage: +{bonus_as:g}% bonus attack speed for "
        f"{_W_DURATION_SECONDS:g}s from the W cast, and every attack inside "
        f"the window fires an extra feather for {_W_FEATHER_RATIO * 100:g}% of "
        "its damage (the swings are priced at "
        f"{(1 + _W_FEATHER_RATIO) * 100:g}% AD)",
        auto_attack_override={"ad_ratio": 1.0 + _W_FEATHER_RATIO, "active_duration": _W_DURATION_SECONDS},
    )


@ranked_slot
def _bladecaller(ctx: SlotCtx, ability: dict[str, Any], rank: int) -> dict[str, Any] | None:

    base_source = "Xayah.E[0].effects[0].leveling[0].modifiers[0]"
    ratio_source = "Xayah.E[0].effects[0].leveling[0].modifiers[1]"
    base_atom = required_ability_atom(
        ctx.champion_name,
        {"name": ctx.champion_name, "abilities": ctx.abilities},
        "E",
        query=AbilityAtomQuery(source=base_source, behavior="ability", evidence_prefix="Physical Damage Per Feather@"),
    )
    ratio_atom = required_ability_atom(
        ctx.champion_name,
        {"name": ctx.champion_name, "abilities": ctx.abilities},
        "E",
        query=AbilityAtomQuery(source=ratio_source, behavior="ability", evidence_prefix="Physical Damage Per Feather@"),
    )
    base = ranked_ability_atom_value(base_atom, rank, source=base_source)
    ratio = ranked_ability_atom_value(ratio_atom, rank, source=ratio_source)
    if base_atom.get("units") != [""] * len(base_atom.get("values", [])):
        raise ValueError("Xayah E base damage atom must use flat units")
    if ratio_atom.get("units") != ["% bonus AD"] * len(ratio_atom.get("values", [])):
        raise ValueError("Xayah E ratio atom must use bonus-AD units")
    per_feather = base + ratio * ctx.stat("bonus_attack_damage") / 100.0
    feathers = int(ctx.options.get("bladecaller_feathers", _DEFAULT_FEATHERS))
    feathers = min(max(feathers, 0), _MAX_FEATHERS)

    entry = damage_entry(ability_name(ability), rank, extract_cooldown(ability, rank), per_feather * feathers, "physical")
    entry["parts"] = (
        DamagePart("physical", per_feather, count=feathers, time_offset=0.0, hit_interval=0.0, cc_kind="root" if feathers >= 3 else "none"),
    )
    if feathers >= 3:
        root_source = "Xayah.E[0].effects[2].description"
        root_atom = required_ability_atom(
            ctx.champion_name,
            {"name": ctx.champion_name, "abilities": ctx.abilities},
            "E",
            query=AbilityAtomQuery(source=root_source, behavior="timing", evidence_prefix="control duration@"),
        )
        root_duration = ranked_ability_atom_value(root_atom, 1, source=root_source)
        if root_atom.get("units") != ["s"]:
            raise ValueError("Xayah E root duration atom must use seconds")
        entry["control_events"] = (ControlEvent("root", root_duration),)
        entry["control_source_atoms"] = [root_atom]
    entry["detail"] = f"{feathers} recalled Feather(s) x {per_feather:g} per-Feather damage"
    return entry


MODULE_CC = {"Q": "none", "W": "none", "R": "none", "P": "none", "E": CC_PER_PART}

parse_abilities, SLOTS, ASSUMPTIONS, SOURCES, OPTIONS = build_packet_module(
    "Xayah",
    PACKET_SHA256,
    assumption_overrides=("Double Daggers prices both daggers (Physical Damage Per Hit x 2 " "== Total Physical Damage).",),
    packet_part_timings={"R": {"time_offset": _R_LEAP_SECONDS}},
    slot_parsers={
        "Q": repeat_damage_parser(attr="Physical Damage Per Hit", dmg_type="physical", count=2, time_offset=0.0, hit_interval=0.1),
        "P": _clean_cuts,
        "W": _deadly_plumage,
        "E": _bladecaller,
    },
    cc_kinds=MODULE_CC,
)
