from __future__ import annotations

import math
import re
from collections.abc import Mapping
from typing import Any

from .data_registry import data_version, store_for_generation


def _ability(data: Mapping[str, Any], slot: str) -> dict[str, Any]:
    entries = data.get("abilities", {}).get(slot, [])
    return entries[0] if entries and isinstance(entries[0], dict) else {}


def _first_attribute(ability: Mapping[str, Any], names: tuple[str, ...]) -> str | None:
    available = {leveling.get("attribute", "") for effect in ability.get("effects", []) for leveling in effect.get("leveling", [])}
    return next((name for name in names if name in available), None)


_ALLY_PROSE = re.compile(r"\ball(?:y|ies)\b|\bteammates?\b|\ballied\s+(?:champion|unit|turret|target)")

_CASTER_PROSE = re.compile(r"\b(?:he|him|his|she|her|hers|himself|herself|themselves|itself)\b")

_HEAL_PROSE = re.compile(r"\bheal(?:s|ed|ing)?\b|\brestor(?:e|es|ing)\b|\bregenerat")


def _row_prose(ability: Mapping[str, Any]) -> dict[str, str]:
    prose: dict[str, str] = {}
    for effect in ability.get("effects", []):
        description = str(effect.get("description", "")).lower()
        for leveling in effect.get("leveling", []):
            prose.setdefault(str(leveling.get("attribute", "")), description)
    return prose


def _row_target(prose: str, *, champion: str, scope: str, target_self: bool, override: str | None) -> tuple[str, bool] | None:
    if override is not None:
        return override, target_self or override == "self"
    if _ALLY_PROSE.search(prose):
        return scope, target_self
    if champion.lower() in prose or _CASTER_PROSE.search(prose):
        return "self", True
    return None


def _declares_a_heal(prose: str) -> bool:
    return bool(_HEAL_PROSE.search(prose))


_SHIELD_ATTRIBUTES = ("Shield Strength", "Shield", "Magic Shield Strength", "Minimum Shield Strength", "Maximum Shield Strength")

_HEAL_ATTRIBUTES = ("Total Heal", "Heal", "Heal Per Tick", "Minimum Heal", "Maximum Heal")

_SUPPORT_ATTRIBUTES = frozenset(_SHIELD_ATTRIBUTES + _HEAL_ATTRIBUTES)

_SUPPORT_SLOTS = ("Q", "W", "E", "R")

_SUPPORT_ATTRS_MEMO: dict[tuple[int, int], tuple[dict[str, Any], bool]] = {}

_CHAMPION_HEAL_ATTR: dict[tuple[str, str], str] = {("Bard", "W"): "Maximum Heal"}

_CHAMPION_SHIELD_ATTR: dict[tuple[str, str], str] = {("Lux", "W"): "Maximum Shield"}

_SCOPE_OVERRIDES: dict[tuple[str, str], str] = {
    ("Ekko", "W"): "self",
    ("K'Sante", "E"): "one_teammate",
    ("Kassadin", "Q"): "self",
    ("Lee Sin", "W"): "self_and_one_teammate",
    ("Yuumi", "E"): "one_teammate",
    ("Rumble", "W"): "self",
    ("Lux", "W"): "self",
    ("Rakan", "Q"): "all_teammates",
    ("Kindred", "R"): "all_teammates",
    ("Taric", "R"): "self_and_all_teammates",
    ("Renata Glasc", "E"): "all_teammates",
}

_SUPPORT_STATE_SLOTS = frozenset({("Taric", "R")})

_SUPPORT_BUFF_SLOTS = frozenset({("Renata Glasc", "W")})

_MODULE_AUTHORED_SHIELD_SLOTS = frozenset({("Ambessa", "W"), ("Vex", "W"), ("Shyvana", "W")})

_MODULE_AUTHORED_HEAL_SLOTS = frozenset(
    {
        ("Shyvana", "W"),
        ("Naafiri", "Q"),
        ("Taric", "Q"),
        ("Sona", "W"),
        ("Janna", "R"),
        ("Milio", "R"),
        ("Irelia", "Q"),
        ("Vladimir", "Q"),
        ("Volibear", "W"),
        ("Ekko", "R"),
        ("Gangplank", "W"),
        ("Kha'Zix", "W"),
        ("Tahm Kench", "Q"),
        ("Sylas", "W"),
        ("Tryndamere", "Q"),
        ("Talon", "Q"),
        ("Yorick", "Q"),
        ("Kindred", "W"),
        ("Soraka", "Q"),
        ("Vladimir", "R"),
        ("Locke", "W"),
        ("Zilean", "R"),
    }
)

_STATE_AUTHORED_HEAL_SLOTS = frozenset({("Sivir", "E"), ("Zilean", "R")})


def _has_support_attributes(champion_data: dict[str, Any]) -> bool:
    memo_key = (data_version(), id(champion_data))
    memo = _SUPPORT_ATTRS_MEMO.get(memo_key)
    if memo is not None and memo[0] is champion_data:
        return memo[1]
    found = any(
        leveling.get("attribute") in _SUPPORT_ATTRIBUTES
        for slot in _SUPPORT_SLOTS
        for effect in _ability(champion_data, slot).get("effects", [])
        for leveling in effect.get("leveling", [])
    )
    store_for_generation(_SUPPORT_ATTRS_MEMO, memo_key, (champion_data, found))
    return found


_SUPPORT_PROFILE_MEMO: dict[tuple[int, int], tuple[dict, tuple]] = {}


def _sourced_cast_time(cast: Mapping[str, Any], *, slot: str) -> float:
    if "time" not in cast:
        raise ValueError(f"Support cast {slot} is missing its sourced time")
    value = cast["time"]
    if isinstance(value, bool):
        raise ValueError(f"Support cast {slot} time must be numeric")
    try:
        parsed = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"Support cast {slot} time must be numeric") from exc
    if not math.isfinite(parsed):
        raise ValueError(f"Support cast {slot} time must be finite")
    return parsed


def _support_profile(ability: dict[str, Any]) -> tuple[str | None, str | None, bool, str, dict[str, str]]:
    memo_key = (data_version(), id(ability))
    memo = _SUPPORT_PROFILE_MEMO.get(memo_key)
    if memo is not None and memo[0] is ability:
        return memo[1]
    shield_attr = _first_attribute(ability, _SHIELD_ATTRIBUTES)
    heal_attr = _first_attribute(ability, _HEAL_ATTRIBUTES)
    description = " ".join(str(effect.get("description", "")) for effect in ability.get("effects", [])).lower()
    target_self = any(
        marker in description
        for marker in (
            "shields herself",
            "shields himself",
            "shields themselves",
            "shield themselves",
            "grants herself",
            "granting herself",
            "grants himself",
            "granting himself",
            "grants themselves",
            "granting themselves",
            "or herself",
            "or himself",
            "or themselves",
            "herself or",
            "himself or",
            "themselves or",
            "around herself",
            "around himself",
            "around themselves",
            "heals herself",
            "heals himself",
            "heals themselves",
            "healing herself",
            "healing himself",
            "healing themselves",
            "healing and cleansing herself",
            "healing and cleansing himself",
            "healing and cleansing themselves",
            "to herself",
            "to himself",
            "to themselves",
        )
    )
    all_teammates = any(
        marker in description
        for marker in (
            "all allied champions",
            "all allied units",
            "nearby allied champions",
            "nearby allied units",
            "nearby allies",
            "all allies",
        )
    )
    if target_self and all_teammates:
        target_scope = "self_and_all_teammates"
    elif target_self and any(f"{pronoun} and" in description for pronoun in ("herself", "himself", "themselves")):
        target_scope = "self_and_one_teammate"
    elif target_self and any(
        f"{pronoun} or" in description or f"or {pronoun}" in description for pronoun in ("herself", "himself", "themselves")
    ):
        target_scope = "one_teammate"
    elif target_self:
        target_scope = "self"
    elif all_teammates:
        target_scope = "all_teammates"
    else:
        target_scope = "one_teammate"
    profile = (shield_attr, heal_attr, target_self, target_scope, _row_prose(ability))
    store_for_generation(_SUPPORT_PROFILE_MEMO, memo_key, (ability, profile))
    return profile
