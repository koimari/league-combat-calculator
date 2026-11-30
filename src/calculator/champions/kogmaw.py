from collections.abc import Callable
from typing import Any

from ..ability_spec import DamagePart
from ..binary_roots import data_value, spell_object
from .engine import DEBUFF, SlotCtx, build_parser
from .module_helpers import ranked_slot
from .shared_mechanics import unreachable_innate
from .slot_entries import ability_on_hit_entry, damage_entry
from .slot_extract import ability_name, extract_cooldown, extract_named, extract_value, pct_health_per_hit
from .slotlib import simple_damage

Q_SHRED_DURATION = data_value(spell_object("Kog'Maw", "KogMawQ"), "ShredDuration")


@ranked_slot
def _caustic_spittle(ctx: SlotCtx, ability: dict[str, Any], rank: int) -> dict[str, Any] | None:

    damage = extract_named(ability, "Magic Damage", rank, ctx.stats, ctx.target)
    entry = damage_entry(
        ability_name(ability),
        rank,
        extract_cooldown(ability, rank),
        damage,
        "magic",
        event_order_certified="single_hit",
        parts=(DamagePart("magic", damage),),
    )

    bonus_as = extract_value(ability, "Bonus Attack Speed", rank)
    if bonus_as > 0:
        entry["stat_buff"] = {"bonus_attack_speed": bonus_as}
        entry["innate_grant"] = True

    shred = extract_value(ability, "Resistances Reduction", rank)
    if ctx.option("q_shred") and shred > 0:
        entry["target_debuff"] = {"armor_reduction_percent": shred, "mr_reduction_percent": shred, "duration": Q_SHRED_DURATION}
    return entry


_caustic_spittle.phase = DEBUFF


def _bio_arcane_barrage(ctx: SlotCtx) -> dict[str, Any] | None:
    if not ctx.option("w_active"):
        return None
    ranked = ctx.ranked()
    if ranked is None:
        return None
    ability, rank = ranked

    per_hit = pct_health_per_hit(ability, "Bonus Magic Damage", rank, ctx.target, ap=ctx.stat("ability_power"), ap_ratio_per_100=True)
    if per_hit is None:
        return None

    name = ability_name(ability)
    return ability_on_hit_entry(
        name,
        rank,
        "magic",
        {"name": f"{name} (on-hit)", "damage_per_hit": per_hit, "damage_type": "magic"},
        cooldown=extract_cooldown(ability, rank),
    )


def _icathian_surprise_detail(ctx: SlotCtx, would_be: float) -> str:
    return (
        "Death-only trigger: after taking fatal damage, Kog'Maw enters a "
        "4-second zombie state then explodes for the sourced "
        f"{would_be:g} true damage (cached 'Bonus True Damage' at champion "
        f"level {ctx.level}) to nearby enemies. The deterministic "
        "alive-state fight cannot enter (the main never dies in the "
        "model); priced at zero damage as a documented boundary."
    )


def _icathian_surprise(ctx: SlotCtx) -> dict[str, Any] | None:
    return unreachable_innate(ctx, row="Bonus True Damage", dmg_type="true", detail=_icathian_surprise_detail)


_living_artillery_base = simple_damage(attr="Minimum Magic Damage", dmg_type="magic")


def _living_artillery_scaled(base: float) -> Callable[[float], float]:
    def scaled(missing_ratio: float) -> float:
        if missing_ratio >= 0.6:
            return base * 2.0
        return base * (1.0 + 0.5 * (missing_ratio / 0.6))

    return scaled


def _living_artillery(ctx: SlotCtx) -> dict[str, Any] | None:
    entry = _living_artillery_base(ctx)
    if entry is not None:
        base = entry["parts"][0].amount
        entry["parts"] = (DamagePart("magic", hp_scaled_damage=_living_artillery_scaled(base)),)
        entry["event_order_certified"] = "single_hit"
    return entry


SLOTS = {
    "P": _icathian_surprise,
    "Q": _caustic_spittle,
    "W": _bio_arcane_barrage,
    "E": simple_damage(attr="Magic Damage", dmg_type="magic", event_order_certified="single_hit"),
    "R": _living_artillery,
}

MODULE_CC = {"Q": "none", "E": "slow", "R": "none", "P": "none", "W": "none"}

parse_abilities = build_parser(SLOTS, "Kog'Maw", cc_kinds=MODULE_CC)
