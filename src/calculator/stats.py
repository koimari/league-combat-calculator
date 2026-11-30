import math
from collections.abc import Mapping
from typing import Any

from .champion_growth import get_champion_base_stats
from .item_effects import (
    grouped_sustain_stat_percent,
    input_option_crit_chance,
    input_option_retribution_bonus_ad,
    input_option_stat_bonuses,
    resolve_stat_effects,
)
from .item_stat_block import champion_stat_conversion, get_item_stats, item_mana_reaches_pool, item_stat_type_count
from .role_quests import MID_QUEST_AP_PERCENT, MID_QUEST_BONUS_AD_PERCENT
from .rune_effects import RunePage, adaptive_force_split, rune_stat_grants
from .stat_formulas import (
    ATTACK_SPEED_CAP,
    MAX_LEVEL,
    apply_movement_speed_soft_caps,
    calculate_attack_speed,
    effective_cooldown,
    growth_stat,
    resolve_move_speed,
)

__all__ = [
    "ATTACK_SPEED_CAP",
    "MAX_LEVEL",
    "apply_movement_speed_soft_caps",
    "calculate_attack_speed",
    "calculate_total_stats",
    "effective_cooldown",
    "growth_stat",
    "resolve_move_speed",
    "resolve_pre_combat_stats",
]


def calculate_total_stats(
    champion_data: dict[str, Any],
    level: int,
    items: list[dict[str, Any]],
    *,
    item_options: Mapping[str, Mapping[str, int]] | None = None,
    role: str = "",
    role_quest_complete: bool = False,
    external_stat_bonuses: Mapping[str, float] | None = None,
    rune_page: RunePage | None = None,
) -> dict[str, float]:
    base_stats = get_champion_base_stats(champion_data, level)

    total_item_stats: dict[str, float] = {
        "health": 0.0,
        "attack_damage": 0.0,
        "ability_power": 0.0,
        "armor": 0.0,
        "magic_resistance": 0.0,
        "attack_speed_percent": 0.0,
        "magic_penetration_flat": 0.0,
        "magic_penetration_percent": 0.0,
        "lethality": 0.0,
        "armor_penetration_percent": 0.0,
        "armor_penetration_bonus_percent": 0.0,
        "critical_strike_chance": 0.0,
        "mana": 0.0,
        "ability_haste": 0.0,
        "mana_regen_percent": 0.0,
        "lifesteal_percent": 0.0,
        "omnivamp_percent": 0.0,
        "heal_and_shield_power_percent": 0.0,
        "health_regen_flat": 0.0,
        "health_regen_percent": 0.0,
        "tenacity_percent": 0.0,
        "gold_per_10": 0.0,
        "critical_strike_damage_percent": 0.0,
        "move_speed_flat": 0.0,
        "move_speed_percent": 0.0,
    }

    _MULT_PERCENT_KEYS = ("armor_penetration_percent", "armor_penetration_bonus_percent", "magic_penetration_percent", "tenacity_percent")
    for item in items:
        item_stats = get_item_stats(item)
        for key, value in item_stats.items():
            if value:
                total = total_item_stats.get(key)
                if total is not None:
                    if key in _MULT_PERCENT_KEYS:
                        total_item_stats[key] = (1.0 - (1.0 - total / 100.0) * (1.0 - value / 100.0)) * 100.0
                    else:
                        total_item_stats[key] = total + value

    input_bonuses = input_option_stat_bonuses(items, item_options)
    total_item_stats["health"] += input_bonuses.bonus_health
    total_item_stats["mana"] += input_bonuses.bonus_mana
    is_melee = champion_data.get("attackType", "MELEE") == "MELEE"
    total_item_stats["critical_strike_chance"] += input_option_crit_chance(items, item_options, is_melee=is_melee)

    external = external_stat_bonuses or {}
    total_item_stats["ability_power"] += float(external.get("ability_power", 0.0))
    total_item_stats["ability_haste"] += float(external.get("ability_haste", 0.0))
    total_item_stats["attack_speed_percent"] += float(external.get("attack_speed_percent", 0.0))

    runes = rune_stat_grants(rune_page, level=level, is_melee=is_melee, item_stat_types=item_stat_type_count(total_item_stats))

    pool_takes_item_mana = item_mana_reaches_pool(champion_data)
    pool_item_mana = total_item_stats["mana"] if pool_takes_item_mana else 0.0
    pool_rune_mana = runes.max_mana if pool_takes_item_mana else 0.0
    pool_bonus_mana = pool_item_mana + pool_rune_mana
    pool_item_mana_regen_percent = total_item_stats["mana_regen_percent"] if pool_takes_item_mana else 0.0
    cdm = champion_data["stats"]
    base_mana = growth_stat(cdm.get("mana", {}).get("flat", 0), cdm.get("mana", {}).get("perLevel", 0), level)
    total_mana = base_mana + pool_bonus_mana
    base_resource_regen_per_five = growth_stat(cdm.get("manaRegen", {}).get("flat", 0), cdm.get("manaRegen", {}).get("perLevel", 0), level)
    resource_regen_per_second = base_resource_regen_per_five * (1.0 + pool_item_mana_regen_percent / 100.0) / 5.0
    if not math.isfinite(resource_regen_per_second):
        raise ValueError(
            "resource_regen_per_second is not finite: cached manaRegen gave " f"{base_resource_regen_per_five!r} per five at level {level}"
        )
    base_health_regen_per_five = growth_stat(
        cdm.get("healthRegen", {}).get("flat", 0), cdm.get("healthRegen", {}).get("perLevel", 0), level
    )
    health_regen_per_five = (base_health_regen_per_five + total_item_stats["health_regen_flat"]) * (
        1.0 + total_item_stats["health_regen_percent"] / 100.0
    )
    health_regen_per_second = health_regen_per_five / 5.0

    move_speed_flat = base_stats["move_speed"] + total_item_stats["move_speed_flat"] + runes.move_speed_flat
    move_speed_percent = total_item_stats["move_speed_percent"] + input_bonuses.move_speed_percent + runes.move_speed_percent
    final_move_speed = resolve_move_speed(move_speed_flat, move_speed_percent)

    bonuses = resolve_stat_effects(
        items,
        bonus_mana=pool_bonus_mana,
        max_mana=total_mana,
        bonus_health=total_item_stats["health"],
        base_attack_damage=base_stats["attack_damage"],
        bonus_attack_damage=total_item_stats["attack_damage"],
        bonus_mana_regen_percent=pool_item_mana_regen_percent,
        is_melee=is_melee,
        level=level,
        item_options=item_options,
        total_move_speed=final_move_speed,
    )

    quest_ap_multiplier = MID_QUEST_AP_PERCENT / 100.0 if role == "mid" and role_quest_complete else 0.0
    quest_bonus_ad_multiplier = 1.0 + MID_QUEST_BONUS_AD_PERCENT / 100.0 if role == "mid" and role_quest_complete else 1.0

    adaptive_ad, adaptive_ap = adaptive_force_split(
        bonuses.adaptive_force + runes.adaptive_force,
        (total_item_stats["attack_damage"] + bonuses.bonus_ad) * quest_bonus_ad_multiplier - bonuses.adaptive_excluded_ad,
        (base_stats["ability_power"] + total_item_stats["ability_power"] + bonuses.bonus_ap) * (bonuses.ap_multiplier + quest_ap_multiplier)
        - bonuses.adaptive_excluded_ap,
        champion_data["adaptiveType"],
    )

    raw_ability_power = base_stats["ability_power"] + total_item_stats["ability_power"] + bonuses.bonus_ap + adaptive_ap
    final_ability_power = raw_ability_power * (bonuses.ap_multiplier + quest_ap_multiplier)

    base_as = champion_data["stats"]["attackSpeed"]["flat"]
    as_ratio = champion_data["stats"].get("attackSpeedRatio", {}).get("flat", base_as)
    level_as_bonus = growth_stat(0, champion_data["stats"]["attackSpeed"]["perLevel"], level)
    total_as_bonus = level_as_bonus + total_item_stats["attack_speed_percent"] + bonuses.attack_speed_percent + runes.attack_speed_percent
    final_attack_speed = calculate_attack_speed(base_as, as_ratio, total_as_bonus)

    lethality = total_item_stats["lethality"] + runes.lethality
    flat_armor_pen = lethality

    effective_bonus_health = (total_item_stats["health"] + bonuses.bonus_health) * bonuses.item_bonus_health_multiplier + runes.bonus_health

    conversion = champion_stat_conversion(champion_data)
    converted_bonus_ad = 0.0
    if conversion is not None:
        converted_bonus_ad = effective_bonus_health * conversion.attack_damage_ratio
        effective_bonus_health = 0.0
    total_health = base_stats["health"] + effective_bonus_health

    raw_bonus_ad = total_item_stats["attack_damage"] + bonuses.bonus_ad + adaptive_ad + converted_bonus_ad
    final_bonus_ad = raw_bonus_ad * quest_bonus_ad_multiplier
    total_ad = base_stats["attack_damage"] + final_bonus_ad
    retribution_bonus_ad = input_option_retribution_bonus_ad(items, item_options, total_attack_damage=total_ad)
    final_bonus_ad += retribution_bonus_ad
    total_ad += retribution_bonus_ad
    level_attack_damage_growth = base_stats["attack_damage"] - champion_data["stats"]["attackDamage"]["flat"]
    evolution_attack_damage = level_attack_damage_growth + total_item_stats["attack_damage"] + bonuses.permanent_bonus_ad
    external_ability_power = float(external.get("ability_power", 0.0))
    item_flat_ability_power = total_item_stats["ability_power"] - external_ability_power
    evolution_ability_power = (item_flat_ability_power + bonuses.permanent_bonus_ap) * bonuses.permanent_ap_multiplier
    evolution_attack_speed_percent = level_as_bonus + total_item_stats["attack_speed_percent"]
    final_armor = round(base_stats["armor"] + total_item_stats["armor"] + bonuses.bonus_resists + runes.armor)
    final_mr = round(base_stats["magic_resistance"] + total_item_stats["magic_resistance"] + bonuses.bonus_resists + runes.magic_resist)

    final_armor_pen_percent = (
        1.0 - (1.0 - total_item_stats["armor_penetration_percent"] / 100.0) * (1.0 - bonuses.bonus_pen_percent / 100.0)
    ) * 100.0
    final_magic_pen_percent = (
        1.0 - (1.0 - total_item_stats["magic_penetration_percent"] / 100.0) * (1.0 - bonuses.bonus_pen_percent / 100.0)
    ) * 100.0
    result = {
        "health": round(total_health),
        "attack_damage": round(total_ad),
        "ability_power": round(final_ability_power),
        "armor": final_armor,
        "magic_resistance": final_mr,
        "attack_speed": final_attack_speed,
        "attack_speed_ratio": as_ratio,
        "bonus_attack_speed": total_as_bonus,
        "magic_penetration_flat": (total_item_stats["magic_penetration_flat"] + runes.magic_penetration_flat),
        "magic_penetration_percent": final_magic_pen_percent,
        "base_attack_damage": round(base_stats["attack_damage"]),
        "bonus_attack_damage": round(final_bonus_ad),
        "bonus_health": round(effective_bonus_health),
        "base_health": round(total_health) - round(effective_bonus_health),
        "bonus_armor": round(total_item_stats["armor"] + bonuses.bonus_resists + runes.armor),
        "bonus_magic_resistance": round(total_item_stats["magic_resistance"] + bonuses.bonus_resists + runes.magic_resist),
        "lethality": lethality,
        "flat_armor_penetration": flat_armor_pen,
        "armor_penetration_percent": final_armor_pen_percent,
        "armor_penetration_bonus_percent": total_item_stats["armor_penetration_bonus_percent"],
        "critical_strike_chance": total_item_stats["critical_strike_chance"],
        "max_mana": round(total_mana),
        "bonus_mana": round(pool_bonus_mana),
        "resource_regen_per_second": resource_regen_per_second,
        "base_health_regen_per_five": base_health_regen_per_five,
        "health_regen_per_five": health_regen_per_five,
        "health_regen_per_second": health_regen_per_second,
        "lifesteal_percent": grouped_sustain_stat_percent(items, "lifesteal_percent") + runes.lifesteal_percent,
        "omnivamp_percent": total_item_stats["omnivamp_percent"] + bonuses.bonus_omnivamp,
        "heal_and_shield_power_percent": total_item_stats["heal_and_shield_power_percent"]
        + bonuses.bonus_heal_shield_power * 100.0
        + runes.heal_and_shield_power_percent,
        "health_regen_percent": total_item_stats["health_regen_percent"],
        "tenacity_percent": total_item_stats["tenacity_percent"],
        "gold_per_10": total_item_stats["gold_per_10"],
        "critical_strike_damage_percent": total_item_stats["critical_strike_damage_percent"],
        "ability_haste": (total_item_stats["ability_haste"] + bonuses.ability_haste + runes.ability_haste),
        "basic_ability_haste": bonuses.basic_ability_haste + runes.basic_ability_haste,
        "ultimate_haste": bonuses.ultimate_haste + runes.ultimate_haste,
        "item_haste": runes.item_haste,
        "level": level,
        "is_melee": is_melee,
        "move_speed": final_move_speed,
        "move_speed_flat": move_speed_flat,
        "move_speed_percent": move_speed_percent,
    }
    if champion_data.get("name") == "Kai'Sa":
        result.update(
            {
                "evolution_attack_damage": evolution_attack_damage,
                "evolution_ability_power": evolution_ability_power,
                "evolution_attack_speed_percent": evolution_attack_speed_percent,
            }
        )
    return result


def resolve_pre_combat_stats(
    champion_data: dict[str, Any],
    level: int,
    items: list[dict[str, Any]],
    *,
    item_options: Mapping[str, Mapping[str, int]] | None,
    role: str,
    role_quest_complete: bool,
    rune_page: RunePage | None,
    external_stat_bonuses: Mapping[str, float] | None,
) -> dict[str, float]:
    return calculate_total_stats(
        champion_data,
        level,
        items,
        item_options=item_options,
        role=role,
        role_quest_complete=role_quest_complete,
        external_stat_bonuses=external_stat_bonuses,
        rune_page=rune_page,
    )
