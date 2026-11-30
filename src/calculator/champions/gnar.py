from typing import Any

from ..binary_roots import character_record_root, record_value
from ..control_spec import ControlEvent
from ..stat_formulas import growth_stat
from .engine import BUFF, SlotCtx, build_parser
from .ranked_slots import ranked_at
from .shared_mechanics import reduced_secondary_hits
from .slot_entries import ability_on_hit_entry, damage_entry
from .slot_extract import (ability_name, extract_cooldown, extract_named, extract_value, find_named_leveling, sum_modifiers,)
from .slotlib import by_option, simple_damage

_MINI_ROOT = character_record_root("Gnar")
_MEGA_ROOT = character_record_root("GnarBig")

def _mega_delta(base_field: str, growth_field: str) -> tuple[float, float]:
    base = float(f"{record_value(_MEGA_ROOT, base_field) - record_value(_MINI_ROOT, base_field):.6g}")
    growth = float(f"{record_value(_MEGA_ROOT, growth_field) - record_value(_MINI_ROOT, growth_field):.6g}")
    return (base, growth)

MEGA_BONUS_HEALTH = _mega_delta("baseHPModifiable", "hpPerLevelModifiable")
MEGA_BONUS_AD = _mega_delta("baseDamageModifiable", "damagePerLevelModifiable")
MEGA_BONUS_ARMOR = _mega_delta("baseArmorModifiable", "armorPerLevelModifiable")
MEGA_BONUS_MR = _mega_delta("baseMR", "mrPerLevel")
_ATTACK_SPEED_PER_LEVEL_DELTA = record_value(
    _MINI_ROOT, "attackSpeedPerLevelModifiable"
) - record_value(_MEGA_ROOT, "attackSpeedPerLevelModifiable")
MEGA_ATTACK_SPEED_LOSS = (0.0, float(f"{_ATTACK_SPEED_PER_LEVEL_DELTA:.6g}"))

_Q_PICKUP_CD_MULT = (0.6, 0.3)

_HYPER_STACKS = 3

_CRUNCH_OWN_HP_UNIT = "% of his maximum health"

def _form_index(ctx: SlotCtx) -> int:
    return 1 if ctx.option("mega") else 0

def _form_leveling(ctx: SlotCtx, slot: str, index: int, attribute: str) -> tuple[dict[str, Any], dict[str, Any], int] | None:
    ranked = ctx.ranked(slot, index)
    if ranked is None:
        return None
    ability, rank = ranked
    leveling = find_named_leveling(ability, attribute)
    return None if leveling is None else (ability, leveling, rank)

def _rage_gene(ctx: SlotCtx) -> dict[str, Any] | None:
    if _form_index(ctx) == 0:
        return None
    ability = ctx.ability()
    if ability is None:
        return None

    hp = growth_stat(*MEGA_BONUS_HEALTH, ctx.level)
    ad = growth_stat(*MEGA_BONUS_AD, ctx.level)
    armor = growth_stat(*MEGA_BONUS_ARMOR, ctx.level)
    mr = growth_stat(*MEGA_BONUS_MR, ctx.level)
    as_loss = growth_stat(*MEGA_ATTACK_SPEED_LOSS, ctx.level)

    for key, value in (
        ("health", hp),
        ("base_health", hp),
        ("attack_damage", ad),
        ("base_attack_damage", ad),
        ("armor", armor),
        ("magic_resistance", mr),
    ):
        ctx.stats[key] = ctx.stat(key) + value

    entry = damage_entry(ability_name(ability), 0, 0.0, 0.0, "physical")
    entry["stat_buff"] = {
        "base_health": hp,
        "base_attack_damage": ad,
        "armor": armor,
        "magic_resistance": mr,
        "bonus_attack_speed": -as_loss,
    }
    return entry

_rage_gene.phase = BUFF

@ranked_at("Q", 0)
def _boomerang_throw(ctx: SlotCtx, ability: dict[str, Any], rank: int) -> dict[str, Any] | None:
    return reduced_secondary_hits(
        ctx,
        ability,
        rank,
        dmg_type="physical",
        primary_row="Physical Damage",
        reduced_row="Reduced Damage",
        option="q_secondary_targets",
        lead="primary hit",
        noun="return-pass target(s)",
    )

_q_forms = (
    _boomerang_throw,
    simple_damage(attr="Physical Damage", dmg_type="physical", source=("Q", 1), event_order_certified="single_hit",),
)

def _q(ctx: SlotCtx) -> dict[str, Any] | None:
    form = _form_index(ctx)
    entry = _q_forms[form](ctx)
    if entry is not None and ctx.option("q_pickup"):
        entry["cooldown"] *= _Q_PICKUP_CD_MULT[form]
    return entry

_wallop = simple_damage(attr="Physical Damage", dmg_type="physical", source=("W", 1), event_order_certified="single_hit",)

def _hyper(ctx: SlotCtx) -> dict[str, Any] | None:
    found = _form_leveling(ctx, "W", 0, "Bonus Magic Damage")
    if found is None:
        return None
    ability, leveling, rank = found
    per_proc = sum_modifiers(leveling, rank, ctx.stats, ctx.target)
    name = ability_name(ability)
    return ability_on_hit_entry(
        name,
        rank,
        "magic",
        {"name": name, "damage_per_hit": per_proc / _HYPER_STACKS, "damage_type": "magic", "stacks_required": _HYPER_STACKS},
    )

def _w(ctx: SlotCtx) -> dict[str, Any] | None:
    return _wallop(ctx) if _form_index(ctx) else _hyper(ctx)

@ranked_at("E", 0)
def _hop(ctx: SlotCtx, ability: dict[str, Any], rank: int) -> dict[str, Any] | None:
    total = extract_named(ability, "Physical Damage", rank, ctx.stats, ctx.target)
    entry = damage_entry(ability_name(ability), rank, extract_cooldown(ability, rank), total, "physical",)
    entry["stat_buff"] = {"bonus_attack_speed": extract_value(ability, "Bonus Attack Speed", rank)}
    entry["event_order_certified"] = "single_hit"
    return entry

def _crunch(ctx: SlotCtx) -> dict[str, Any] | None:
    found = _form_leveling(ctx, "E", 1, "Physical Damage")
    if found is None:
        return None
    ability, leveling, rank = found

    def _own_max_hp(unit: str, value: float) -> float | None:
        if unit.strip() == _CRUNCH_OWN_HP_UNIT:
            return value / 100.0 * ctx.stat("health")
        return None

    total = sum_modifiers(leveling, rank, ctx.stats, ctx.target, modifier_override=_own_max_hp)
    return damage_entry(
        ability_name(ability),
        rank,
        extract_cooldown(ability, rank),
        total,
        "physical",
        event_order_certified="single_hit",
    )

def _e(ctx: SlotCtx) -> dict[str, Any] | None:
    return _crunch(ctx) if _form_index(ctx) else _hop(ctx)

_r_cast = by_option(
    "r_wall",
    {
        True: simple_damage(attr="Increased Damage", dmg_type="physical", event_order_certified="single_hit",),
        False: simple_damage(attr="Physical Damage", dmg_type="physical", event_order_certified="single_hit",),
    },
    default=True,
)

def _r(ctx: SlotCtx) -> dict[str, Any] | None:
    entry = _r_cast(ctx) if _form_index(ctx) else None
    if entry is None or not bool(ctx.option("r_wall")):
        return entry
    duration = extract_value(ctx.ability(), "Disable Duration", ctx.rank_for())
    entry["control_events"] = (ControlEvent("stun", duration),)
    return entry

SLOTS = {"P": _rage_gene, "Q": _q, "W": _w, "E": _e, "R": _r}

MODULE_CC = {"Q": "slow", "W": "stun", "E": "slow", "R": "knockback", "P": "none"}

parse_abilities = build_parser(SLOTS, "Gnar", cc_kinds=MODULE_CC)
