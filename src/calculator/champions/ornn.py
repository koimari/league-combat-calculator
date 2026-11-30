import re
from typing import Any

from ..ability_prose import CachedSentence
from ..ability_spec import DamagePart
from ..stat_formulas import MAX_LEVEL
from .contract_vocabulary import coverage
from .engine import SlotCtx, build_parser
from .module_helpers import ranked_slot
from .slot_cc import CC_PER_PART
from .slot_entries import damage_entry, post_hit_proc_row
from .slot_extract import ability_name, extract_cooldown, extract_named
from .slotlib import simple_damage

@ranked_slot
def _bellows_breath(ctx: SlotCtx, ability: dict[str, Any], rank: int) -> dict[str, Any] | None:
    per_tick = extract_named(ability, "Magic Damage Per Tick", rank, ctx.stats, ctx.target)
    total = per_tick * 5
    entry = damage_entry(ability_name(ability), rank, extract_cooldown(ability, rank), total, "magic",)
    entry["parts"] = (DamagePart("magic", per_tick, count=5, time_offset=0.0, hit_interval=0.15),)
    entry["detail"] = "five sourced 0.15-second fire ticks; final gout applies Brittle"
    entry["target_max_health_sensitive"] = True
    return entry

_TEMPER_CONSUME = CachedSentence(
    re.compile(
        r"Innate - Temper.*?bonus magic damage equal to\s+"
        r"(?P<low>\d+(?:\.\d+)?)\s*%\s*:\s*(?P<high>\d+(?:\.\d+)?)\s*%\s*"
        r"\(based on Ornn's level\)\s*of the target's\s+maximum health",
        re.IGNORECASE | re.DOTALL,
    ),
    missing=(
        "Ornn P (Temper): the cached passive description no longer states "
        "the Brittle consume's '<low>% : <high>% (based on Ornn's level) "
        "of the target's maximum health' — the rider cannot be sourced"
    ),
)
_TEMPER_GAME_FILE_PERCENT_AT_1 = 9.0
_TEMPER_GAME_FILE_PERCENT_AT_18 = 17.0
_TEMPER_GAME_FILE_TOP_LEVEL = 18
_TEMPER_PERCENT_TOLERANCE = 0.01

def _temper_consume_percent(passive: dict[str, Any] | None, level: int) -> float:
    match = _TEMPER_CONSUME.match(passive or {})
    low, high = float(match.group("low")), float(match.group("high"))
    span = (high - low) / (MAX_LEVEL - 1)
    at_18 = low + span * (_TEMPER_GAME_FILE_TOP_LEVEL - 1)
    if (
        abs(low - _TEMPER_GAME_FILE_PERCENT_AT_1) > _TEMPER_PERCENT_TOLERANCE
        or abs(at_18 - _TEMPER_GAME_FILE_PERCENT_AT_18) > _TEMPER_PERCENT_TOLERANCE
    ):
        raise ValueError(
            f"Ornn P (Temper) drifted: the cached prose ramp {low:g}% -> "
            f"{high:g}% gives {at_18:.4g}% at level 18, and the game file's "
            f"BrittlePercentMaxHPCalc interpolates "
            f"{_TEMPER_GAME_FILE_PERCENT_AT_1:g}% -> "
            f"{_TEMPER_GAME_FILE_PERCENT_AT_18:g}%"
        )
    return low + span * (min(max(level, 1), MAX_LEVEL) - 1)

def _temper_consume(ctx: SlotCtx, consume_time: float) -> dict[str, Any]:
    passive = ctx.ability("P")
    percent = _temper_consume_percent(passive, ctx.level)
    damage = percent / 100.0 * ctx.target_stat("target_max_health")
    return post_hit_proc_row(
        name=f"{passive['name']} (Temper)",
        breakdown_key="passive_temper_brittle",
        parts=(DamagePart("magic", damage, time_offset=consume_time),),
        detail=(f"the recast pass immobilises a Brittle target and consumes the " f"debuff for {percent:.2f}% of maximum health"),
    )

_R_RECAST_DELAY = 1.25
_R_PASS_CC_KINDS = ("slow", "immobilize")

@ranked_slot
def _call_of_the_forge_god(ctx: SlotCtx, ability: dict[str, Any], rank: int) -> dict[str, Any] | None:
    passes = min(max(int(ctx.option("r_passes")), 1), 2)
    attr = "Total Magic Damage" if passes == 2 else "Magic Damage"
    total = extract_named(ability, attr, rank, ctx.stats, ctx.target)
    per_pass = total / passes
    entry = damage_entry(ability_name(ability), rank, extract_cooldown(ability, rank), total, "magic",)
    entry["parts"] = tuple(
        DamagePart("magic", per_pass, time_offset=index * _R_RECAST_DELAY, cc_kind=_R_PASS_CC_KINDS[index],)
        for index in range(passes)
    )
    entry["detail"] = f"{passes} elemental pass(es); each pass applies Brittle"
    if passes == 2:
        entry["post_hit_proc"] = _temper_consume(ctx, _R_RECAST_DELAY)
        entry["target_max_health_sensitive"] = True
    return entry

SLOTS = {
    "Q": simple_damage(attr="Physical Damage", dmg_type="physical", event_order_certified="single_hit",),
    "W": _bellows_breath,
    "E": simple_damage(attr="Physical Damage", dmg_type="physical", event_order_certified="single_hit",),
    "R": _call_of_the_forge_god,
}

MODULE_CC = {"Q": "slow", "W": "none", "E": "none", "R": CC_PER_PART}

parse_abilities = build_parser(SLOTS, "Ornn", cc_kinds=MODULE_CC)

MODULE_COVERAGE = coverage()
COVERAGE_CHANNELS = {"P": ("post_hit_proc",)}
