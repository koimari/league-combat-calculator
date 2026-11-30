from __future__ import annotations

from collections.abc import Mapping
from types import MappingProxyType
from typing import Any, NamedTuple

from ..ability_spec import DamagePart
from ..binary_roots import data_value, spell_object
from .engine import ONHIT, SlotCtx, build_parser
from .module_helpers import ability_slot, no_damage, ranked_slot, require_named_leveling
from .shared_option_keys import KSANTE_ALL_OUT, KSANTE_PATH_MAKER_CHARGE
from .slot_cc import CC_PER_PART
from .slot_entries import damage_entry
from .slot_extract import ability_name, extract_cooldown, extract_named, extract_value
from .slotlib import simple_damage
from .source_receipts import state_receipt

_ALLOUT_OMNIVAMP_PERCENT = (data_value(spell_object("K'Sante", "KSanteR"), "Omnivamp") * 100.0)

def _marked_attack(ctx: SlotCtx, ability: dict[str, Any]) -> float:
    base = extract_value(ability, "Bonus Damage", ctx.level)
    ratio = extract_value(ability, "Max Health Damage", ctx.level) / 100.0
    all_out = bool(ctx.option(KSANTE_ALL_OUT))
    extra = (0.01 + 0.01 * ctx.stat("bonus_armor") / 100.0 + 0.01 * ctx.stat("bonus_magic_resistance") / 100.0 if all_out else 0.0)
    return base + (ratio + extra) * float(ctx.target_stat("target_max_health") or 0.0)

@ability_slot()
def _dauntless(ctx: SlotCtx, ability: dict[str, Any]) -> dict[str, Any] | None:
    count = min(max(int(ctx.option("p_marks")), 0), 8)
    if count <= 0:
        return None
    value = _marked_attack(ctx, ability)
    return {
        "name": ability_name(ability),
        "damage_type": "physical",
        "total_raw": value * count,
        "parts": (DamagePart("physical", value, count=count, basic_damage=True, time_offset=0.0, hit_interval=0.5,),),
        "proc_count": count,
        "event_phase": "effect",
        "damage_events": [
            {"time": i * 0.5, "damage_type": "physical", "damage": value, "event_precision": "phase_order"}
            for i in range(count)
        ],
        "detail": (f"{count} marked attack consumption(s); All Out bonus is " f"{bool(ctx.option('all_out'))}."),
    }

_dauntless.phase = ONHIT

def _ntofo(ctx: SlotCtx) -> dict[str, Any] | None:
    return simple_damage(attr="Physical Damage", dmg_type="physical", event_order_certified="single_hit",)(ctx)

_W_PHYS_RESIST_PCT_PER_100 = 2.0
_W_TRUE_MIN_RESIST_PCT_PER_100 = 0.2
_W_TRUE_MAX_RESIST_PCT_PER_100 = 1.6

class _PathMakerRule(NamedTuple):
    physical_row_attribute: str
    min_true_row_attribute: str
    max_true_row_attribute: str
    base_max_health_percent: float
    resist_percent_per_100: float
    true_min_resist_percent_per_100: float
    true_max_resist_percent_per_100: float
    default: float
    min: float
    max: float
    step: float
    source: Mapping[str, Any]

    def public_receipt(self) -> dict[str, Any]:
        return state_receipt("K'Sante — Path Maker (W)", self)

KSANTE_PATH_MAKER_RULE = _PathMakerRule(
    physical_row_attribute="Physical Damage",
    min_true_row_attribute="Minimum Bonus True Damage",
    max_true_row_attribute="Maximum Bonus True Damage",
    base_max_health_percent=8.0,
    resist_percent_per_100=_W_PHYS_RESIST_PCT_PER_100,
    true_min_resist_percent_per_100=_W_TRUE_MIN_RESIST_PCT_PER_100,
    true_max_resist_percent_per_100=_W_TRUE_MAX_RESIST_PCT_PER_100,
    default=1.0,
    min=0.0,
    max=1.0,
    step=0.25,
    source=MappingProxyType(
        {
            "label": "Local League Wiki cache — K'Sante W template + game file",
            "url": "https://wiki.leagueoflegends.com/en-us/Template:Data_K%27Sante/W",
            "revision_id": 3471720,
            "revision_timestamp": "2022-10-16T16:25:10Z",
            "parent_revision_id": 4011715,
            "game_file": "data/bin/characters/ksante.bin.json "
            "(MaxHealthDamage 0.08, MaxHealthDamageResistRatio 0.0002, "
            "RDamageIncreaseMin 0.1 / Max 0.8)",
            "note": "the resist ratios survive ONLY in the degraded units "
            "text; the bonus attribution is game-verified (mStat 1/6 = "
            "bonus armor / bonus magic resistance).",
        }
    ),
)

@ranked_slot
def _path_maker(ctx: SlotCtx, ability: dict[str, Any], rank: int) -> dict[str, Any] | None:
    charge = min(max(float(ctx.option(KSANTE_PATH_MAKER_CHARGE)), 0.0), 1.0)
    for attribute in ("Physical Damage", "Minimum Bonus True Damage", "Maximum Bonus True Damage",):
        require_named_leveling("K'Sante", ability, attribute)
    flat = extract_value(ability, "Physical Damage", rank, 0)
    base_pct = extract_value(ability, "Physical Damage", rank, 1)
    bonus_armor = ctx.stat("bonus_armor")
    bonus_mr = ctx.stat("bonus_magic_resistance")
    max_health = float(ctx.target_stat("target_max_health") or 0.0)
    resist_pct = _W_PHYS_RESIST_PCT_PER_100 * (bonus_armor / 100.0) + (_W_PHYS_RESIST_PCT_PER_100 * (bonus_mr / 100.0))
    physical = flat + (base_pct + resist_pct) / 100.0 * max_health
    if bool(ctx.option(KSANTE_ALL_OUT)):
        min_flat = extract_value(ability, "Minimum Bonus True Damage", rank, 0)
        min_pct = extract_value(ability, "Minimum Bonus True Damage", rank, 1)
        max_flat = extract_value(ability, "Maximum Bonus True Damage", rank, 0)
        max_pct = extract_value(ability, "Maximum Bonus True Damage", rank, 1)
        min_resist_pct = _W_TRUE_MIN_RESIST_PCT_PER_100 * (bonus_armor / 100.0) + (_W_TRUE_MIN_RESIST_PCT_PER_100 * (bonus_mr / 100.0))
        max_resist_pct = _W_TRUE_MAX_RESIST_PCT_PER_100 * (bonus_armor / 100.0) + (_W_TRUE_MAX_RESIST_PCT_PER_100 * (bonus_mr / 100.0))
        low = min_flat + (min_pct + min_resist_pct) / 100.0 * max_health
        high = max_flat + (max_pct + max_resist_pct) / 100.0 * max_health
        true_value = low + (high - low) * charge
        parts = (
            DamagePart("physical", physical, time_offset=charge, cc_kind="none"),
            DamagePart("true", true_value, time_offset=charge, cc_kind="none"),
        )
        total = physical + true_value
    else:
        parts = (DamagePart("physical", physical, time_offset=charge, cc_kind="stun"),)
        total = physical
    entry = damage_entry(ability_name(ability), rank, extract_cooldown(ability, rank), total, "physical",)
    entry["parts"] = parts
    entry["detail"] = (f"{charge:.2f} charge; All Out true damage is {bool(ctx.option('all_out'))}.")
    return entry

@ranked_slot
def _all_out(ctx: SlotCtx, ability: dict[str, Any], rank: int) -> dict[str, Any] | None:
    value = extract_named(ability, "Physical Damage", rank, ctx.stats, ctx.target)
    if bool(ctx.option("r_terrain")):
        strike = extract_named(ability, "Strike Physical Damage", rank, ctx.stats, ctx.target)
        parts = (DamagePart("physical", value, time_offset=0.3), DamagePart("physical", strike, time_offset=0.432),)
        total = value + strike
    else:
        parts = (DamagePart("physical", value, time_offset=0.3),)
        total = value
    entry = damage_entry(ability_name(ability), rank, extract_cooldown(ability, rank), total, "physical",)
    entry["parts"] = parts
    entry["detail"] = (
        "Terrain strike is explicit; the 65% health threshold and resist "
        "conversion are state; All Out's 20% omnivamp is priced on the "
        "fight's explicitly single-target attack/on-hit packets."
    )
    if bool(ctx.option(KSANTE_ALL_OUT)):
        entry["stat_buff"] = {
            "bonus_attack_speed": extract_value(ability, "Bonus Attack Speed", rank),
            "armor_penetration_bonus_percent": 50.0,
            "omnivamp_percent": _ALLOUT_OMNIVAMP_PERCENT,
        }
    return entry

SLOTS = {
    "P": _dauntless,
    "Q": _ntofo,
    "W": _path_maker,
    "E": lambda ctx: no_damage(ctx, name="Footwork", reason="Dash and self/ally shield are defensive/ally utility.",),
    "R": _all_out,
}
MODULE_CC = {"Q": "slow", "W": CC_PER_PART, "R": "stun", "P": "none", "E": "none"}

parse_abilities = build_parser(SLOTS, "K'Sante", cc_kinds=MODULE_CC)
