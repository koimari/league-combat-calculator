from typing import Any

from ..binary_roots import data_value, spell_object
from .engine import BUFF, DEBUFF, ONHIT, SlotCtx, build_parser
from .module_helpers import at_level, ranked_slot
from .slot_entries import damage_entry, support_cast
from .slot_extract import ability_name, extract_cooldown, extract_named, extract_value
from .slotlib import simple_damage

_JARVAN_PASSIVE_SPELL = spell_object("Jarvan IV", "JarvanIVMartialCadence")
PASSIVE_CURRENT_HP_PERCENT = (data_value(_JARVAN_PASSIVE_SPELL, "TooltipCurrentHealthDamage") * 100.0)
PASSIVE_MIN_DAMAGE = data_value(_JARVAN_PASSIVE_SPELL, "MinimumCadenceDamage")
PASSIVE_COOLDOWN_BREAKPOINTS = ((16, 3.0), (11, 4.0), (6, 5.0), (1, 6.0))

Q_SHRED_DURATION = 3.0

def _martial_cadence(ctx: SlotCtx) -> dict[str, Any]:
    ability = ctx.ability()
    name = ability_name(ability) if ability else "Martial Cadence"
    return {
        "name": name,
        "on_hit": {
            "name": name,
            "damage_type": "physical",
            "current_health_percent": PASSIVE_CURRENT_HP_PERCENT,
            "min_damage": PASSIVE_MIN_DAMAGE,
            "proc_cooldown": at_level(PASSIVE_COOLDOWN_BREAKPOINTS, ctx.level),
        },
    }

_martial_cadence.phase = ONHIT

@ranked_slot
def _dragon_strike(ctx: SlotCtx, ability: dict[str, Any], rank: int) -> dict[str, Any] | None:

    damage = extract_named(ability, "Physical Damage", rank, ctx.stats, ctx.target)
    entry = damage_entry(
        ability_name(ability),
        rank,
        extract_cooldown(ability, rank),
        damage,
        "physical",
        event_order_certified="single_hit",
    )

    shred = extract_value(ability, "Armor Reduction", rank)
    if ctx.option("q_armor_shred") and shred > 0:
        entry["target_debuff"] = {"armor_reduction_percent": shred, "duration": Q_SHRED_DURATION}
    return entry

_dragon_strike.phase = DEBUFF

@ranked_slot
def _demacian_standard(ctx: SlotCtx, ability: dict[str, Any], rank: int) -> dict[str, Any] | None:

    damage = extract_named(ability, "Magic Damage", rank, ctx.stats, ctx.target)
    entry = damage_entry(ability_name(ability), rank, extract_cooldown(ability, rank), damage, "magic", event_order_certified="single_hit",)

    bonus_as = extract_value(ability, "Bonus Attack Speed", rank)
    if ctx.option("near_flag"):
        bonus_as *= 2.0
    if bonus_as > 0:
        entry["stat_buff"] = {"bonus_attack_speed": bonus_as}
    return entry

_demacian_standard.phase = BUFF

SLOTS = {
    "P": _martial_cadence,
    "Q": _dragon_strike,
    "W": support_cast(
        default_name="Golden Aegis",
        detail="Self shield (sourced by the support scanner); the "
        "per-champion-hit maximum-health increase is not priced.",
    ),
    "E": _demacian_standard,
    "R": simple_damage(attr="Physical Damage", dmg_type="physical", event_order_certified="single_hit",),
}

MODULE_CC = {"Q": "none", "E": "none", "R": "knockback", "P": "none", "W": "slow"}

parse_abilities = build_parser(SLOTS, "Jarvan IV", cc_kinds=MODULE_CC)
