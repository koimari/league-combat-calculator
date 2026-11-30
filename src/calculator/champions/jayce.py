from typing import Any

from ..ability_atoms import required_ranked_attribute_atom
from ..ability_spec import DamagePart
from ..binary_roots import (calculation_breakpoints, calculation_coefficient, data_value, spell_object,)
from ..stat_formulas import ATTACK_SPEED_CAP, calculate_attack_speed
from .contract_vocabulary import coverage
from .engine import SlotCtx, build_parser
from .module_helpers import no_damage_slot
from .ranked_slots import ranked_at
from .slot_cc import CC_PER_PART
from .slot_entries import damage_entry
from .slot_extract import ability_name, extract_cooldown, extract_named, extract_value
from .slotlib import by_option, simple_damage

_JAYCE_STANCE_SPELL = spell_object("Jayce", "JayceStanceHtG")
TRANSFORM_BREAKPOINTS = (6, 11, 16)
HAMMER_BONUS_RESISTS = calculation_breakpoints(_JAYCE_STANCE_SPELL, "Resists")
HAMMER_RESISTS_BONUS_AD_RATIO = calculation_coefficient(_JAYCE_STANCE_SPELL, "Resists")
HAMMER_EMPOWERED_AUTO_DAMAGE = calculation_breakpoints(_JAYCE_STANCE_SPELL, "Damage")
HAMMER_EMPOWERED_AUTO_BONUS_AD_RATIO = data_value(_JAYCE_STANCE_SPELL, "ADRatio")
CANNON_SHRED_PERCENT = tuple(value * 100.0 for value in calculation_breakpoints(_JAYCE_STANCE_SPELL, "RangedFormShred"))
CANNON_SHRED_DURATION = data_value(_JAYCE_STANCE_SPELL, "ShredDuration")

_JAYCE_HC_SPELL = spell_object("Jayce", "JayceHyperCharge")
HYPER_CHARGE_BONUS_ATTACK_SPEED = (data_value(_JAYCE_HC_SPELL, "PercentIncreasedAS") * 100.0)
HYPER_CHARGE_ATTACKS = int(data_value(_JAYCE_HC_SPELL, "NumAttacks"))

_JAYCE_STATIC_FIELD_SPELL = spell_object("Jayce", "JayceStaticField")
LIGHTNING_FIELD_DURATION = data_value(_JAYCE_STATIC_FIELD_SPELL, "Duration")

_TRANSFORM_RANK = 1

_HAMMER, _CANNON = 0, 1

_TRANSFORM_NAMES = {"hammer": "Mercury Hammer", "cannon": "Mercury Cannon"}

def _is_hammer(ctx: SlotCtx) -> bool:
    return bool(ctx.option("hammer_stance"))

def _level_tier(level: int) -> int:
    return sum(1 for threshold in TRANSFORM_BREAKPOINTS if level >= threshold)

_q_hammer = simple_damage(
    attr="Physical Damage",
    dmg_type="physical",
    source=("Q", _HAMMER),
    cc_kind="slow",
    event_order_certified="single_hit",
)

_q_cannon = by_option(
    "accelerated_q",
    {
        True: simple_damage(
            attr="Increased Damage",
            dmg_type="physical",
            source=("Q", _CANNON),
            cc_kind="none",
            event_order_certified="single_hit",
        ),
        False: simple_damage(
            attr="Physical Damage",
            dmg_type="physical",
            source=("Q", _CANNON),
            cc_kind="none",
            event_order_certified="single_hit",
        ),
    },
    default=True,
)

def _q(ctx: SlotCtx) -> dict[str, Any] | None:
    return _q_hammer(ctx) if _is_hammer(ctx) else _q_cannon(ctx)

@ranked_at("W", _HAMMER)
def _w_hammer(ctx: SlotCtx, ability: dict[str, Any], rank: int) -> dict[str, Any] | None:
    total = extract_named(ability, "Total Magic Damage", rank, ctx.stats, ctx.target)
    entry = damage_entry(ability_name(ability), rank, extract_cooldown(ability, rank), total, "magic",)
    ticks = int(LIGHTNING_FIELD_DURATION)
    entry["parts"] = (DamagePart("magic", total / ticks, count=ticks, time_offset=1.0, hit_interval=1.0,),)
    entry["dot_duration"] = LIGHTNING_FIELD_DURATION
    return entry

def _burst_attack_speed(ctx: SlotCtx) -> float:
    burst = calculate_attack_speed(ctx.stat("attack_speed"), ctx.stat("attack_speed_ratio"), HYPER_CHARGE_BONUS_ATTACK_SPEED,)
    return min(burst, ATTACK_SPEED_CAP)

@ranked_at("W", _CANNON)
def _hyper_charge(ctx: SlotCtx, ability: dict[str, Any], rank: int) -> dict[str, Any] | None:
    ratio = extract_value(ability, "Physical Damage", rank) / 100.0
    total_ad = ctx.stat("attack_damage")
    delta_ratio = ratio - 1.0
    return {
        "name": ability_name(ability),
        "rank": rank,
        "cooldown": extract_cooldown(ability, rank),
        "damage_type": "physical",
        "total_raw": ratio * total_ad * HYPER_CHARGE_ATTACKS,
        "parts": (
            DamagePart(
                "physical",
                delta_ratio * total_ad,
                count=HYPER_CHARGE_ATTACKS,
                crit_effectiveness=1.0,
                basic_damage=True,
                bonus_ad_ratio=delta_ratio,
            ),
        ),
        "empowers_next_auto": {"hits": HYPER_CHARGE_ATTACKS, "attack_speed": _burst_attack_speed(ctx), "cooldown_starts_after_hits": True},
    }

def _w_mana_restore(ctx: SlotCtx) -> dict[str, Any] | None:
    rank = ctx.rank_for("W")
    if rank < 1:
        return None
    amount, atom = required_ranked_attribute_atom(
        "Jayce",
        {"name": ctx.champion_name, "abilities": ctx.abilities},
        "W",
        "Mana Restored",
        rank,
        entry_index=0,
        occurrence=0,
        modifier_index=0,
    )
    return {"amount": amount, "source": "Jayce W passive (Mana Restored)", "atoms": ((atom["atom_id"], atom["hash"]),)}

def _w(ctx: SlotCtx) -> dict[str, Any] | None:
    entry = _w_hammer(ctx) if _is_hammer(ctx) else _hyper_charge(ctx)
    if entry is not None:
        restore = _w_mana_restore(ctx)
        if restore is not None:
            entry["resource_restore_per_auto"] = restore
    return entry

_e_hammer = simple_damage(attr="Magic Damage", dmg_type="magic", source=("E", _HAMMER), event_order_certified="single_hit",)

def _e(ctx: SlotCtx) -> dict[str, Any] | None:
    return _e_hammer(ctx) if _is_hammer(ctx) else None

def _transform_ability(ctx: SlotCtx, stance: str) -> dict[str, Any] | None:
    needle = _TRANSFORM_NAMES[stance]
    for index in range(len(ctx.abilities.get("R", []))):
        ability = ctx.ability("R", index)
        if ability is not None and needle in ability_name(ability):
            return ability
    return None

def _transform_hammer(ctx: SlotCtx, ability: dict[str, Any]) -> dict[str, Any]:
    tier = _level_tier(ctx.level)
    bonus_ad = ctx.stat("bonus_attack_damage")
    resists = HAMMER_BONUS_RESISTS[tier] + HAMMER_RESISTS_BONUS_AD_RATIO * bonus_ad
    bonus_damage = (HAMMER_EMPOWERED_AUTO_DAMAGE[tier] + HAMMER_EMPOWERED_AUTO_BONUS_AD_RATIO * bonus_ad)
    entry = damage_entry(ability_name(ability), _TRANSFORM_RANK, extract_cooldown(ability, _TRANSFORM_RANK), bonus_damage, "magic",)
    entry["stat_buff"] = {"armor": resists, "magic_resistance": resists}
    entry["empowers_next_auto"] = {"rides_scheduled_auto": True}
    return entry

def _transform_cannon(ctx: SlotCtx, ability: dict[str, Any]) -> dict[str, Any]:
    shred = CANNON_SHRED_PERCENT[_level_tier(ctx.level)]
    entry = damage_entry(ability_name(ability), _TRANSFORM_RANK, extract_cooldown(ability, _TRANSFORM_RANK), 0.0, "physical",)
    entry["target_debuff"] = {"armor_reduction_percent": shred, "mr_reduction_percent": shred, "duration": CANNON_SHRED_DURATION}
    entry["empowers_next_auto"] = {"rides_scheduled_auto": True}
    entry["detail"] = (f"No bonus damage — the next basic attack reduces the target's " f"armor and magic resist by {shred:g}% for 5s")
    return entry

def _transform(ctx: SlotCtx) -> dict[str, Any] | None:
    stance = "hammer" if _is_hammer(ctx) else "cannon"
    ability = _transform_ability(ctx, stance)
    if ability is None:
        return None
    if stance == "hammer":
        return _transform_hammer(ctx, ability)
    return _transform_cannon(ctx, ability)

CAST_ORDER = ["R", "Q", "Q2", "W", "E", "P"]

_hextech_capacitor = no_damage_slot(
    "Innate: gains ghosting and 30 bonus movement speed for 0.75s "
    "whenever Jayce switches stances. Pure utility state — no "
    "leveling row and no combat-damage interaction",
    name="Hextech Capacitor",
)

SLOTS = {"P": _hextech_capacitor, "Q": _q, "W": _w, "E": _e, "R": _transform}

MODULE_CC = {"P": "none", "Q": CC_PER_PART, "W": "none", "E": "knockback", "R": "none"}

parse_abilities = build_parser(SLOTS, "Jayce", cc_kinds=MODULE_CC)

MODULE_COVERAGE = coverage(no_damage="P")
