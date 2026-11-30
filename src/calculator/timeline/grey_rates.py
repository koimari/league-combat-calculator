from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from ..binary_roots import data_value, data_value_at_rank, spell_object
from ..champions.inputs import declared_option_defaults
from ..champions.skill_orders import get_ability_rank
from ..champions.slot_extract import extract_cooldown
from ..composed_event_row import row_damage, row_raw_damage
from .records import GreyShield


def _ranked_row(spell: dict[str, Any], name: str) -> tuple[float, ...]:
    return tuple(data_value_at_rank(spell, name, rank) for rank in range(1, 6))


_PYKE_P_STORE_RATIO = 0.09

_PYKE_P_STORE_PER_LETHALITY = 0.002

_PYKE_P_STORE_MULTI_RATIO = 0.40

_PYKE_P_STORE_MULTI_PER_LETHALITY = 0.004

_PYKE_P_STORE_FLAT_CAP = 80.0

_PYKE_P_STORE_BONUS_AD_CAP_RATIO = 8.0

_PYKE_P_STORE_MAX_HEALTH_CAP_RATIO = 0.55

_RENGAR_W_STORE_RATIO = 0.50

_RENGAR_W_STORE_WINDOW_SECONDS = 1.5

_RENGAR_W_CONSUME_HEAL_RATIO = 1.0

_TAHM_E_SPELL = spell_object("Tahm Kench", "TahmKenchE")
_TAHM_E_STORE_RANK = _ranked_row(_TAHM_E_SPELL, "GreyHealthRatio")

_TAHM_E_STORE_MULTI_RANK = _ranked_row(_TAHM_E_SPELL, "GreyHealthRatioEnhanced")

_TAHM_E_STORE_CAP_RATIO = 3.0

_TAHM_E_OUT_OF_COMBAT_SECONDS = 4.0

_TAHM_E_SHIELD_DURATION_SECONDS = 2.5

_MORDE_W_SPELL = spell_object("Mordekaiser", "MordekaiserW")
_MORDE_W_STORE_DEALT_RATIO = data_value(_MORDE_W_SPELL, "DamageConversion")

_MORDE_W_STORE_TAKEN_PRE_RATIO = data_value(_MORDE_W_SPELL, "DamageTakenConversion")

_MORDE_W_STORE_CAP_RATIO = data_value(_MORDE_W_SPELL, "MaxHealthCap")

_MORDE_W_SHIELD_TO_HEALING_RANK = _ranked_row(_MORDE_W_SPELL, "HealingPercent")

_MORDE_W_RECAST_AVAILABLE_SECONDS = 0.5

_LOCKE_W_STORE_RATIO = 1.0

_LOCKE_W_STORE_WINDOW_SECONDS = 6.0

_LOCKE_W_AUTO_RECAST_SECONDS = 6.0

_LOCKE_W_CONSUME_HEAL_RATIO = 1.0


def _grey_leveling_values(ability: Mapping[str, Any], attribute: str) -> list[float]:
    for effect in ability.get("effects", []):
        for leveling in effect.get("leveling", []):
            if leveling.get("attribute") != attribute:
                continue
            modifiers = leveling.get("modifiers", [])
            if not modifiers:
                continue
            values = modifiers[0].get("values", [])
            if values:
                return [float(value) for value in values]
    return []


def _pyke_store_ratio(stats: Mapping[str, float], enemy_count: int) -> float:
    lethality = float(stats.get("lethality", 0.0) or 0.0)
    if enemy_count >= 2:
        return _PYKE_P_STORE_MULTI_RATIO + (_PYKE_P_STORE_MULTI_PER_LETHALITY * lethality)
    return _PYKE_P_STORE_RATIO + (_PYKE_P_STORE_PER_LETHALITY * lethality)


def _grey_level_ratio(ability: Mapping[str, Any], attribute: str, level: int) -> float:
    values = _grey_leveling_values(ability, attribute)
    if not values:
        return 0.0
    index = min(max(int(level), 1) - 1, len(values) - 1)
    return float(values[index]) / 100.0


def _declared_option(champion: str, options: Mapping[str, Any] | None, key: str) -> bool:
    if options is not None and key in options:
        return bool(options[key])
    return bool(declared_option_defaults(champion)[key])


def _grey_cooldown(ability: Mapping[str, Any], rank: int, stats: Mapping[str, float]) -> float:
    base = extract_cooldown(dict(ability), rank)
    if base <= 0.0:
        raise ValueError("grey-health press cadence needs a cached cooldown row; " f"ability {ability.get('name')!r} declares none")
    haste = max(0.0, float(stats.get("ability_haste", 0.0) or 0.0))
    return base * 100.0 / (100.0 + haste)


def _press_thick_skin(shields: list[GreyShield], press_time: float, banked: float, duration: float) -> float:
    if banked <= 0.0 or press_time > duration:
        return banked
    shields.append(GreyShield(press_time, "Thick Skin (grey health)", banked, _TAHM_E_SHIELD_DURATION_SECONDS))
    return 0.0


def _grey_ability(champion_data: Mapping[str, Any], slot: str) -> dict[str, Any]:
    abilities = champion_data.get("abilities")
    if not isinstance(abilities, Mapping):
        return {}
    entry = abilities.get(slot)
    if isinstance(entry, list):
        entry = entry[0] if entry else None
    return dict(entry) if isinstance(entry, Mapping) else {}


def _grey_health_event_receipt(
    name: str,
    level: int,
    stats: Mapping[str, float],
    enemy_count: int,
    event: Mapping[str, Any],
    *,
    incoming: bool,
    ability_ranks: Mapping[str, int] | None = None,
) -> float | None:
    if name == "Pyke":
        if not incoming:
            return None
        ratio = _pyke_store_ratio(stats, enemy_count)
        return ratio * max(0.0, row_damage(event))
    if name == "Rengar":
        if not incoming:
            return None
        return _RENGAR_W_STORE_RATIO * max(0.0, row_damage(event))
    if name == "Tahm Kench":
        if not incoming:
            return None
        ability_rank = int(ability_ranks.get("E", 0) or 0) if ability_ranks else 0
        if ability_rank == 0:
            ability_rank = max(1, int(get_ability_rank("E", level, name)))
        rank_row = _TAHM_E_STORE_MULTI_RANK if enemy_count >= 2 else _TAHM_E_STORE_RANK
        ratio = rank_row[min(ability_rank, len(rank_row)) - 1]
        return ratio * max(0.0, row_damage(event))
    if name == "Mordekaiser":
        damage = max(0.0, row_damage(event))
        if incoming:
            raw = row_raw_damage(event)
            return _MORDE_W_STORE_TAKEN_PRE_RATIO * max(0.0, damage if raw is None else raw)
        return _MORDE_W_STORE_DEALT_RATIO * damage
    if name == "Locke":
        if not incoming:
            return None
        return _LOCKE_W_STORE_RATIO * max(0.0, row_damage(event))
    return None
