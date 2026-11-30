import math
from collections.abc import Mapping
from typing import Any

from ..ability_spec import DamagePart
from ..binary_roots import data_value, spell_object
from .engine import BUFF, ONHIT, SlotCtx, build_parser
from .module_helpers import ability_slot, missing_hp_fraction, ranked_slot
from .ranked_slots import ranked_at
from .shared_option_keys import TARGET_MISSING_HP_OPTION
from .slot_control import with_control
from .slot_entries import ability_on_hit_entry, damage_entry
from .slot_extract import (ability_name, extract_cooldown, extract_named, extract_value, find_named_leveling, sum_modifiers,)
from .slotlib import simple_damage

_BELVETH_P_SPELL = spell_object("Bel'Veth", "BelvethPassive")
PASSIVE_BASIC_ATTACK_RATIO = data_value(_BELVETH_P_SPELL, "AttackADRatio")
PASSIVE_ON_HIT_RATIO = data_value(_BELVETH_P_SPELL, "OnHitRatio")
PASSIVE_TEMP_BONUS_AS = 20.0
Q_DIRECTION_COOLDOWNS = (16.0, 15.0, 14.0, 13.0, 12.0)
Q_ON_HIT_EFFECTIVENESS = 1.0
E_BASE_SLASHES = int(data_value(spell_object("Bel'Veth", "BelvethE"), "NumberOfStrikes"))
E_BONUS_AS_PER_EXTRA_SLASH = 40.0
E_DURATION_SECONDS = 1.5
E_ON_HIT_MIN_EFFECTIVENESS = 0.12
E_ON_HIT_MAX_EFFECTIVENESS = 0.24
R_ONHIT_CADENCE = 1

def _per_level_scaling(ability: Mapping[str, Any], occurrence: int, level: int) -> float:
    seen = 0
    for effect in ability.get("effects", []):
        for leveling in effect.get("leveling", []):
            if leveling.get("attribute", "") == "Per-Level Scaling":
                if seen == occurrence:
                    return sum_modifiers(leveling, level)
                seen += 1
    return 0.0

@ability_slot()
def _death_in_lavender(ctx: SlotCtx, ability: dict[str, Any]) -> dict[str, Any] | None:
    temp_as = PASSIVE_TEMP_BONUS_AS
    per_stack = _per_level_scaling(ability, 0, ctx.level)
    stacks = max(0, int(ctx.option("lavender_stacks")))
    bonus_as = temp_as + per_stack * stacks

    ctx.stats["bonus_attack_speed"] = ctx.stat("bonus_attack_speed") + bonus_as
    ctx.stats["attack_speed"] = ctx.stat("attack_speed") + ctx.stat("attack_speed_ratio") * (bonus_as / 100.0)

    entry = damage_entry(ability_name(ability), ctx.level, 0.0, 0.0, "physical")
    entry["stat_buff"] = {"bonus_attack_speed": bonus_as}
    entry["auto_attack_override"] = {"damage_ratio": PASSIVE_BASIC_ATTACK_RATIO, "on_hit_effectiveness": PASSIVE_ON_HIT_RATIO}
    entry["detail"] = (
        f"+{bonus_as:.1f}% bonus attack speed; basic attacks deal full "
        f"damage and on-hit riders deal {PASSIVE_ON_HIT_RATIO:.0%}"
    )
    return entry

_death_in_lavender.phase = BUFF

@ranked_slot
def _void_surge(ctx: SlotCtx, ability: dict[str, Any], rank: int) -> dict[str, Any] | None:
    per_dash = extract_named(ability, "Physical Damage", rank, ctx.stats, ctx.target)
    casts = min(max(int(ctx.option("q_casts")), 1), 4)
    cooldown = Q_DIRECTION_COOLDOWNS[min(rank - 1, len(Q_DIRECTION_COOLDOWNS) - 1)]

    return {
        "name": ability_name(ability),
        "rank": rank,
        "cooldown": cooldown,
        "damage_type": "physical",
        "total_raw": per_dash * casts,
        "parts": (DamagePart("physical", per_dash, count=casts, crit_effectiveness=1.0,),),
        "cast_instances": casts,
        "applies_item_on_hits": {"effectiveness": Q_ON_HIT_EFFECTIVENESS, "hits": casts, "triggers": ("on_hit",)},
    }

@ranked_slot
def _royal_maelstrom(ctx: SlotCtx, ability: dict[str, Any], rank: int) -> dict[str, Any] | None:
    missing = missing_hp_fraction(ctx)
    min_hit = extract_named(ability, "Minimum Physical Damage per hit", rank, ctx.stats, ctx.target)
    max_hit = extract_named(ability, "Maximum Physical Damage per hit", rank, ctx.stats, ctx.target)
    per_slash = min_hit + (max_hit - min_hit) * missing

    bonus_as = ctx.stat("bonus_attack_speed")
    slashes = E_BASE_SLASHES + math.floor(bonus_as / E_BONUS_AS_PER_EXTRA_SLASH + 1e-9)

    return {
        "name": ability_name(ability),
        "rank": rank,
        "cooldown": extract_cooldown(ability, rank),
        "damage_type": "physical",
        "total_raw": per_slash * slashes,
        "parts": (
            DamagePart(
                "physical",
                per_slash,
                count=slashes,
                crit_effectiveness=1.0,
                time_offset=0.0,
                hit_interval=E_DURATION_SECONDS / slashes,
            ),
        ),
        "applies_item_on_hits": {
            "effectiveness": E_ON_HIT_MIN_EFFECTIVENESS
            + (E_ON_HIT_MAX_EFFECTIVENESS - E_ON_HIT_MIN_EFFECTIVENESS) * missing,
            "hits": slashes,
            "triggers": ("on_hit", "on_attack"),
        },
        "detail": (f"{slashes} slashes at {per_slash:.0f} each " f"({missing:.0%} target missing health)"),
    }

@ranked_slot
def _endless_banquet(ctx: SlotCtx, ability: dict[str, Any], rank: int) -> dict[str, Any] | None:
    missing = missing_hp_fraction(ctx)
    max_hp = ctx.target_stat("target_max_health")

    def missing_health_override(unit: str, value: float) -> float | None:
        if "missing health" in unit:
            return value / 100.0 * max_hp * missing
        return None

    leveling = find_named_leveling(ability, "True Damage")
    total = (sum_modifiers(leveling, rank, ctx.stats, ctx.target, missing_health_override) if leveling else 0.0)

    entry = damage_entry(ability_name(ability), rank, extract_cooldown(ability, rank), total, "true", event_order_certified="single_hit",)
    if bool(ctx.option("true_form")):
        bonus_health = extract_named(ability, "Bonus Health", rank, ctx.stats)
        total_as = extract_value(ability, "Increased Total Attack Speed", rank)
        entry["stat_buff"] = {"health": bonus_health, "total_attack_speed_percent": total_as}
        entry["detail"] = (f"True Form: +{bonus_health:.0f} health, " f"+{total_as:.0f}% total attack speed")
    return entry

@ranked_at("R")
def _endless_banquet_onhit(ctx: SlotCtx, ability: dict[str, Any], rank: int) -> dict[str, Any] | None:
    per_stack = extract_named(ability, "Bonus True Damage", rank, ctx.stats, ctx.target)
    name = "Endless Banquet (ramping on-hit)"
    return ability_on_hit_entry(
        name,
        rank,
        "true",
        {
            "name": name,
            "damage_per_hit": per_stack,
            "damage_type": "true",
            "stacks_required": R_ONHIT_CADENCE,
            "ramping": True,
            "applies_on_ability_on_hits": True,
        },
    )

_endless_banquet_onhit.phase = ONHIT

SLOTS = {
    "P": _death_in_lavender,
    "Q": _void_surge,
    "W": with_control(
        simple_damage(attr="Magic Damage", dmg_type="magic", event_order_certified="single_hit"),
        duration_attr="Knock Up Duration",
    ),
    "E": _royal_maelstrom,
    "R": _endless_banquet,
    "R_onhit": _endless_banquet_onhit,
}

MODULE_CC = {"W": "knockup", "E": "none", "R": "slow", "P": "none", "Q": "none"}

parse_abilities = build_parser(SLOTS, "Bel'Veth", cc_kinds=MODULE_CC)
