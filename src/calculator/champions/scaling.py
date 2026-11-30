import re

from .inputs import scaling_input

_SIMPLE_UNITS: dict[str, tuple[str, float]] = {
    "% AP": ("ability_power", 100.0),
    "% AD": ("attack_damage", 100.0),
    "% bonus AD": ("bonus_attack_damage", 100.0),
    "% total AD": ("attack_damage", 100.0),
    "% bonus health": ("bonus_health", 100.0),
    "% maximum health": ("health", 100.0),
    "% of maximum health": ("health", 100.0),
    "% bonus armor": ("bonus_armor", 100.0),
    "% total armor": ("armor", 100.0),
    "% armor": ("armor", 100.0),
    "% bonus magic resistance": ("bonus_magic_resistance", 100.0),
    "% total magic resistance": ("magic_resistance", 100.0),
    "% magic resistance": ("magic_resistance", 100.0),
    "% maximum mana": ("max_mana", 100.0),
    "% bonus mana": ("bonus_mana", 100.0),
    "% base AD": ("base_attack_damage", 100.0),
    "% base health": ("base_health", 100.0),
    "% of target's maximum health": ("target_max_health", 100.0),
    "% of target's current health": ("target_current_health", 100.0),
    "% of target's missing health": ("target_missing_health", 100.0),
    "% target's maximum health": ("target_max_health", 100.0),
}

_PER_100_UNITS: dict[str, str] = {
    "% per 100 AP": "ability_power",
    "% per 100 bonus AD": "bonus_attack_damage",
    "% per 100 bonus armor": "armor",
    "% per 100 bonus magic resistance": "magic_resistance",
    "% per 100 bonus health": "bonus_health",
    "% per 100 AD": "attack_damage",
}

def resolve_scaling(
    unit: str,
    value: float,
    champion_stats: dict[str, float] | None = None,
    target_stats: dict[str, float] | None = None,
) -> float:
    if not unit or unit.strip() == "":
        return value

    unit_clean = unit.strip()
    if champion_stats is None:
        champion_stats = {}
    if target_stats is None:
        target_stats = {}

    simple = _SIMPLE_UNITS.get(unit_clean)
    if simple is not None:
        stat_key, divisor = simple
        if stat_key in target_stats:
            stat_value = target_stats[stat_key]
        else:
            stat_value = scaling_input(champion_stats, stat_key)
        return (value / divisor) * stat_value

    per_100_key = _PER_100_UNITS.get(unit_clean)
    if per_100_key is not None:
        if per_100_key in target_stats:
            stat_value = target_stats[per_100_key]
        else:
            stat_value = scaling_input(champion_stats, per_100_key)
        return (value / 100.0) * (stat_value / 100.0) * 100.0

    if unit_clean == "%":
        return value

    compound = _parse_compound_unit(unit_clean, value, {**champion_stats, **target_stats})
    if compound is not None:
        return compound

    return 0.0

_TARGET_HEALTH_SUFFIX = re.compile(r"of\s+(?:the\s+)?target's\s+(maximum|current|missing)\s+health", re.IGNORECASE)
_PER_100_BONUS = re.compile(
    r"\+\s*(\d+(?:\.\d+)?)%\s+per\s+100\s+((?:bonus\s+)?(?:AP|AD|armor|"
    r"magic\s+resistance|health|mana))",
    re.IGNORECASE,
)

def _parse_compound_unit(unit: str, value: float, stats: dict[str, float],) -> float | None:
    target_hp_match = _TARGET_HEALTH_SUFFIX.search(unit)
    if not target_hp_match:
        return None

    hp_type = target_hp_match.group(1).lower()
    hp_type_key = {"maximum": "max", "current": "current", "missing": "missing"}
    hp_key = f"target_{hp_type_key.get(hp_type, hp_type)}_health"
    target_hp = scaling_input(stats, hp_key)

    total_percent = value

    for bonus_pct, stat_name in _PER_100_BONUS.findall(unit):
        bonus = float(bonus_pct)
        stat_key = _normalize_per_100_stat(stat_name)
        stat_val = scaling_input(stats, stat_key)
        total_percent += bonus * (stat_val / 100.0)

    return (total_percent / 100.0) * target_hp

def _normalize_per_100_stat(stat_name: str) -> str:
    name = stat_name.strip().lower()
    mapping = {
        "ap": "ability_power",
        "ad": "attack_damage",
        "bonus ad": "bonus_attack_damage",
        "armor": "armor",
        "bonus armor": "armor",
        "magic resistance": "magic_resistance",
        "bonus magic resistance": "magic_resistance",
        "health": "health",
        "bonus health": "bonus_health",
        "mana": "max_mana",
    }
    return mapping.get(name, name)

def is_flat_unit(unit: str) -> bool:
    return not unit or unit.strip() == ""
