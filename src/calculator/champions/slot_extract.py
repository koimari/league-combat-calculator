import re
from collections.abc import Callable, Mapping
from typing import Any

from .attribute_classifier import (classify_damage_type, is_damage_attribute, is_primary_damage_attribute,)
from .inputs import target_stat
from .scaling import is_flat_unit, resolve_scaling

ModifierOverride = Callable[[str, float], float | None]

PER_LEVEL_SCALING = "Per-Level Scaling"

_MODIFIER_PAIRS_MEMO: dict[tuple[int, int, int | None], tuple[dict, tuple]] = {}

_NAMED_LEVELING_MEMO: dict[tuple[int, str, int], tuple[dict, Any]] = {}

_PRIMARY_LEVELING_MEMO: dict[int, tuple[dict, Any]] = {}

_PER_LEVEL_VALUES = 18

def _axis_index(values: list[Any], rank: int, level: int | None) -> int:
    axis = level if level is not None and len(values) >= _PER_LEVEL_VALUES else rank
    return min(axis - 1, len(values) - 1)

def sum_modifiers(
    leveling: dict[str, Any],
    rank: int,
    stats: dict[str, float] | None = None,
    target: dict[str, float] | None = None,
    modifier_override: ModifierOverride | None = None,
    *,
    level: int | None = None,
) -> float:
    memo_key = (id(leveling), rank, level)
    memo = _MODIFIER_PAIRS_MEMO.get(memo_key)
    if memo is not None and memo[0] is leveling:
        pairs = memo[1]
    else:
        pairs = []
        for modifier in leveling.get("modifiers", []):
            values = modifier.get("values", [])
            units = modifier.get("units", [])
            if not values:
                continue
            idx = _axis_index(values, rank, level)
            pairs.append((float(values[idx]), units[idx] if idx < len(units) else ""))
        pairs = tuple(pairs)
        _MODIFIER_PAIRS_MEMO[memo_key] = (leveling, pairs)

    total = 0.0
    for value, unit in pairs:
        overridden = modifier_override(unit, value) if modifier_override else None
        if overridden is not None:
            total += overridden
        elif is_flat_unit(unit):
            total += value
        else:
            total += resolve_scaling(unit, value, stats, target)
    return total

def extract_named(
    ability: dict[str, Any],
    attribute: str,
    rank: int,
    stats: dict[str, float] | None = None,
    target: dict[str, float] | None = None,
    *,
    level: int | None = None,
) -> float:
    leveling = find_named_leveling(ability, attribute)
    if leveling is None:
        return 0.0
    return sum_modifiers(leveling, rank, stats, target, level=level)

def _find_primary_damage_leveling(ability: dict[str, Any],) -> dict[str, Any] | None:
    memo = _PRIMARY_LEVELING_MEMO.get(id(ability))
    if memo is not None and memo[0] is ability:
        return memo[1]
    found: dict[str, Any] | None = None
    fallback: dict[str, Any] | None = None
    for effect in ability.get("effects", []):
        for leveling in effect.get("leveling", []):
            attribute = leveling.get("attribute", "")
            if is_primary_damage_attribute(attribute):
                found = leveling
                break
            if fallback is None and is_damage_attribute(attribute):
                fallback = leveling
        if found is not None:
            break
    result = found if found is not None else fallback
    _PRIMARY_LEVELING_MEMO[id(ability)] = (ability, result)
    return result

def extract_auto(
    ability: dict[str, Any],
    rank: int,
    stats: dict[str, float] | None = None,
    target: dict[str, float] | None = None,
    *,
    level: int | None = None,
) -> tuple[float, str]:
    damage_type = classify_damage_type(ability)
    leveling = _find_primary_damage_leveling(ability)
    if leveling is None:
        return 0.0, damage_type
    return sum_modifiers(leveling, rank, stats, target, level=level), damage_type

def find_named_leveling(ability: dict[str, Any], attribute: str, occurrence: int = 0,) -> dict[str, Any] | None:
    memo_key = (id(ability), attribute, occurrence)
    memo = _NAMED_LEVELING_MEMO.get(memo_key)
    if memo is not None and memo[0] is ability:
        return memo[1]
    found = None
    seen = 0
    for effect in ability.get("effects", []):
        for leveling in effect.get("leveling", []):
            if leveling.get("attribute", "") == attribute:
                if seen == occurrence:
                    found = leveling
                    break
                seen += 1
        if found is not None:
            break
    _NAMED_LEVELING_MEMO[memo_key] = (ability, found)
    return found

def _modifier_value(leveling: Mapping[str, Any], modifier_index: int, rank: int, level: int | None = None,) -> float:
    modifiers = leveling.get("modifiers", [])
    if modifier_index >= len(modifiers):
        return 0.0
    values = modifiers[modifier_index].get("values", [])
    if not values:
        return 0.0
    return float(values[_axis_index(values, rank, level)])

def extract_value(
    ability: dict[str, Any],
    attribute: str,
    rank: int,
    modifier_index: int = 0,
    *,
    level: int | None = None,
    occurrence: int = 0,
) -> float:
    leveling = find_named_leveling(ability, attribute, occurrence=occurrence)
    if leveling is None:
        return 0.0
    return _modifier_value(leveling, modifier_index, rank, level)

def pct_health_per_hit(
    ability: dict[str, Any],
    attr: str,
    rank: int,
    target: dict[str, float] | None,
    *,
    ap: float = 0.0,
    ap_ratio_per_100: bool = False,
    floor_attr: str | None = None,
    stacks_required: int = 1,
) -> float | None:
    leveling = find_named_leveling(ability, attr)
    if leveling is None:
        return None

    percent = _modifier_value(leveling, 0, rank)
    if ap_ratio_per_100:
        percent += ap * _modifier_value(leveling, 1, rank) / 100.0

    max_health = target_stat(target or {}, "target_max_health")
    per_proc = (percent / 100.0) * max_health
    if floor_attr:
        per_proc = max(per_proc, extract_value(ability, floor_attr, rank))
    return per_proc / stacks_required

def ability_name(ability: Mapping[str, Any]) -> str:
    name = ability.get("name")
    if not isinstance(name, str) or not name:
        raise KeyError(f"cached ability row carries no 'name' (data/champions.json, " f"icon {ability.get('icon')!r})")
    return name

def extract_cooldown(ability: Mapping[str, Any], rank: int, *, level: int | None = None) -> float:
    cd_data = ability.get("cooldown")
    if not cd_data or not cd_data.get("modifiers"):
        return 0.0

    values = cd_data["modifiers"][0].get("values", [])
    if not values:
        return 0.0

    return float(values[_axis_index(values, rank, level)])

def extract_resource_cost(ability: Mapping[str, Any], rank: int, level: int) -> float:
    modifiers = (ability.get("cost") or {}).get("modifiers", [])
    values = modifiers[0].get("values", []) if modifiers else []
    if not values:
        return 0.0
    index = level - 1 if len(values) >= 18 else rank - 1
    if index < 0:
        return 0.0
    return float(values[min(index, len(values) - 1)])

_NUMBER = re.compile(r"\d+(?:\.\d+)?")

_PERCENT = re.compile(r"\d+(?:\.\d+)?\s*%")

def extract_cast_time(ability: Mapping[str, Any]) -> float:
    raw = ability.get("castTime")
    if raw is None:
        return 0.0
    if isinstance(raw, (int, float)):
        return float(raw)
    first_cast_segment = str(raw).split("•", 1)[0]
    match = _NUMBER.search(_PERCENT.sub("", first_cast_segment))
    return float(match.group()) if match else 0.0

def build_stats_context(champion_stats: dict[str, float] | None, total_ability_power: float,) -> dict[str, float]:
    ctx = dict(champion_stats) if champion_stats else {}
    ctx["ability_power"] = total_ability_power
    return ctx
