from typing import Any

from ..ability_spec import DamagePart
from ..binary_roots import data_value, spell_object
from ..cast_dependency import CastDependency
from .engine import SlotCtx, build_parser
from .module_helpers import ability_slot, delayed_damage, ranked_slot
from .slot_cc import CC_PER_PART
from .slot_entries import damage_entry
from .slot_extract import ability_name, extract_cooldown, extract_named, extract_value, pct_health_per_hit
from .slotlib import simple_damage

_ABLAZE_DOT_PCT_MAX_HP = data_value(spell_object("Brand", "BrandPassive"), "PercentHealthDamage") / 100.0

_ABLAZE_DURATION_S = 4.0
_ABLAZE_MAX_STACKS = 3

_W_ERUPTION_FROM_CAST_START_S = 0.891


def _r_bounces(ctx: SlotCtx, ability: dict[str, Any], rank: int) -> int:
    ratio = extract_value(ability, "Total Single-Target Damage", rank) / (extract_value(ability, "Magic Damage", rank))
    cap = round(ratio)
    if cap < 1 or abs(ratio - cap) > 1e-9:
        raise ValueError(f"Brand R: single-target total over per-bounce damage is {ratio}, " "not a whole bounce count")
    return max(1, min(cap, int(ctx.option("r_bounces"))))


@ranked_slot
def _sear(ctx: SlotCtx, ability: dict[str, Any], rank: int) -> dict[str, Any] | None:
    dmg = extract_named(ability, "Magic Damage", rank, ctx.stats, ctx.target)
    return damage_entry(
        ability_name(ability),
        rank,
        extract_cooldown(ability, rank),
        dmg,
        "magic",
        parts=(DamagePart("magic", dmg, time_offset=0.0, cc_kind="none"),),
        event_order_certified="single_hit",
    )


@ranked_slot
def _pyroclasm(ctx: SlotCtx, ability: dict[str, Any], rank: int) -> dict[str, Any] | None:
    bounces = _r_bounces(ctx, ability, rank)
    per_bounce = extract_named(ability, "Magic Damage", rank, ctx.stats, ctx.target)
    total = per_bounce * bounces
    entry = damage_entry(ability_name(ability), rank, extract_cooldown(ability, rank), total, "magic")
    already_ablaze = any(slot in ctx.results for slot in ("Q", "W", "E"))
    if already_ablaze:
        entry["parts"] = (DamagePart("magic", per_bounce, count=bounces, time_offset=0.0, hit_interval=0.15, cc_kind="slow"),)
    elif bounces == 1:
        entry["parts"] = (DamagePart("magic", per_bounce, count=1, time_offset=0.0, hit_interval=0.15, cc_kind="none"),)
    else:
        entry["parts"] = (
            DamagePart("magic", per_bounce, count=1, time_offset=0.0, cc_kind="none"),
            DamagePart("magic", per_bounce, count=bounces - 1, time_offset=0.15, hit_interval=0.15, cc_kind="slow"),
        )
    return entry


@ability_slot()
def _blaze(ctx: SlotCtx, ability: dict[str, Any]) -> dict[str, Any] | None:
    applications = sum(1 for slot in ("Q", "W", "E") if slot in ctx.results)
    ranked_r = ctx.ranked("R") if "R" in ctx.results else None
    if ranked_r is not None:
        applications += _r_bounces(ctx, *ranked_r)
    if applications < 1:
        return None

    max_hp = ctx.target_stat("target_max_health")
    stacks = min(applications, _ABLAZE_MAX_STACKS)
    dot_per_stack = _ABLAZE_DOT_PCT_MAX_HP * max_hp
    parts = [DamagePart("magic", dot_per_stack, count=stacks)]

    if applications >= _ABLAZE_MAX_STACKS:
        detonation = pct_health_per_hit(
            ability, "Max Health Damage", ctx.level, ctx.target, ap=ctx.stat("ability_power"), ap_ratio_per_100=True
        )
        if detonation is None:
            raise ValueError("Brand P: 'Max Health Damage' is missing from the ability " "JSON — cannot compute the Blaze detonation")
        if detonation > 0:
            parts.append(DamagePart("magic", detonation))

    total = sum(part.amount * part.count for part in parts)
    return {
        "name": ability_name(ability),
        "damage_type": "magic",
        "total_raw": total,
        "parts": tuple(parts),
        "proc_count": 1,
        "dot_duration": _ABLAZE_DURATION_S,
        "dot_tick_interval": 0.25,
        "timeline_event_model": "brand_blaze",
        "dot_stack_count": stacks,
    }


MODULE_CC = {"E": "none", "W": "none", "P": "none", "Q": CC_PER_PART, "R": CC_PER_PART}

SLOTS = {
    "Q": _sear,
    "W": delayed_damage(delay=_W_ERUPTION_FROM_CAST_START_S, attr="Increased Damage", dmg_type="magic"),
    "E": simple_damage(attr="Magic Damage", dmg_type="magic", event_order_certified="single_hit"),
    "R": _pyroclasm,
    "P": _blaze,
}

_WIKI_SOURCE = "https://wiki.leagueoflegends.com/en-us/Brand@4023911"

CAST_DEPENDENCIES = (
    CastDependency(
        slot="W",
        requires="Q",
        kind="damage_enabler",
        reason=(
            "W is priced at its Ablaze-empowered row: this module reads "
            "'Increased Damage', which is Blaze's 'Ablaze Bonus: the "
            "target takes 25% increased damage' and exists only against a "
            "target already afflicted. Q is the rotation's opener and "
            "applies the stack ('Brand's abilities apply a stack of "
            "Ablaze to enemies hit'), so an order that casts W first "
            "prices a bonus nothing set up."
        ),
        source=_WIKI_SOURCE,
    ),
)

parse_abilities = build_parser(SLOTS, "Brand", cc_kinds=MODULE_CC)
