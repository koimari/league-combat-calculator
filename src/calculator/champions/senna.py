from collections.abc import Mapping
from functools import partial
from types import MappingProxyType
from typing import Any, NamedTuple

from .. import healing_helpers as _healing
from ..binary_roots import calculation_coefficient, data_value, spell_object
from .contract_vocabulary import coverage
from .engine import BUFF, SlotCtx
from .healing_contract import self_healing_rule
from .module_helpers import ability_slot
from .packet_module import build_packet_module
from .shared_option_keys import SENNA_MIST_STACKS
from .slot_control import with_control
from .slot_entries import attach_self_shield
from .slot_extract import ability_name, extract_named, extract_value
from .slotlib import with_item_on_hits
from .source_receipts import state_receipt

PACKET_SHA256 = "97538cf620050743705205ae884ef53611e35fbad8ed2808fd3617fb3bc3b7d5"

_SENNA_P_SPELL = spell_object("Senna", "SennaPassive")
_MIST_AD_PER_STACK = data_value(_SENNA_P_SPELL, "ADPerStack")
_MIST_STACKS_PER_THRESHOLD = int(data_value(_SENNA_P_SPELL, "StacksForBonus"))
_MIST_RANGE_PER_THRESHOLD = data_value(_SENNA_P_SPELL, "BonusRange")
_MIST_CRIT_PER_THRESHOLD = 10.0
_MARK_STACKS = 2

class _MistRule(NamedTuple):
    per_stack_bonus_ad: float
    stacks_per_threshold: int
    range_per_threshold: float
    crit_per_threshold: float
    permanent: bool
    source: Mapping[str, Any]

    def public_receipt(self) -> dict[str, Any]:
        return state_receipt("Senna — Absolution (Mist souls)", self)

SENNA_MIST_RULE = _MistRule(
    per_stack_bonus_ad=_MIST_AD_PER_STACK,
    stacks_per_threshold=_MIST_STACKS_PER_THRESHOLD,
    range_per_threshold=_MIST_RANGE_PER_THRESHOLD,
    crit_per_threshold=_MIST_CRIT_PER_THRESHOLD,
    permanent=True,
    source=MappingProxyType(
        {
            "label": "Local League Wiki cache — Senna P (Absolution) Mist prose",
            "url": "https://wiki.leagueoflegends.com/en-us/Template:Data_Senna/I",
            "revision_id": 2864157,
            "revision_timestamp": "2019-11-03T20:06:33Z",
        }
    ),
)

_RELIC_CANNON_AD_RATIO = 0.2
_RELIC_CANNON_DAMAGE_TYPE = "physical"

_SENNA_R_SPELL = spell_object("Senna", "SennaR")
_DAWNING_SHADOW_SHIELD_DURATION_SECONDS = data_value(_SENNA_R_SPELL, "ShieldDuration")
_DAWNING_SHADOW_MIST_RATIO = calculation_coefficient(_SENNA_R_SPELL, "TotalShield")

@ability_slot()
def _absolution(ctx: SlotCtx, ability: dict[str, Any]) -> dict[str, Any] | None:
    stacks = int(ctx.option(SENNA_MIST_STACKS))
    stacks = min(max(stacks, 0), 300)
    bonus_ad = _MIST_AD_PER_STACK * stacks
    thresholds = stacks // _MIST_STACKS_PER_THRESHOLD
    bonus_crit = _MIST_CRIT_PER_THRESHOLD * thresholds
    bonus_range = _MIST_RANGE_PER_THRESHOLD * thresholds

    ctx.stats["bonus_attack_damage"] = ctx.stat("bonus_attack_damage") + bonus_ad
    ctx.stats["attack_damage"] = ctx.stat("base_attack_damage") + ctx.stat("bonus_attack_damage")
    ctx.stats["critical_strike_chance"] = (ctx.stat("critical_strike_chance") + bonus_crit)

    percent = extract_value(ability, "Current Health Damage", ctx.level)
    max_health = ctx.target_stat("target_max_health")
    per_proc = percent / 100.0 * max_health

    return {
        "name": ability_name(ability),
        "rank": ctx.level,
        "damage_type": "physical",
        "total_raw": 0.0,
        "parts": (),
        "stat_buff": {"bonus_attack_damage": bonus_ad, "critical_strike_chance": bonus_crit},
        "on_hit": {
            "name": "Weakened Soul (mark consume)",
            "damage_per_hit": per_proc / _MARK_STACKS,
            "damage_type": "physical",
            "stacks_required": _MARK_STACKS,
            "count_ability_hits": True,
        },
        "detail": (
            f"{stacks} Mist stack(s): +{bonus_ad:g} bonus AD, "
            f"+{bonus_crit:g}% crit, +{bonus_range:g} range; "
            f"mark consume {percent:g}% of target max health per 2 hits"
        ),
    }

_absolution.phase = BUFF

def _relic_cannon(ctx: SlotCtx) -> dict[str, Any] | None:
    per_hit = _RELIC_CANNON_AD_RATIO * ctx.stat("attack_damage")
    return {
        "name": "Absolution",
        "rank": ctx.level,
        "damage_type": _RELIC_CANNON_DAMAGE_TYPE,
        "total_raw": 0.0,
        "parts": (),
        "on_hit": {"name": "Relic Cannon (on-hit)", "damage_per_hit": per_hit, "damage_type": _RELIC_CANNON_DAMAGE_TYPE},
        "detail": (
            "Relic Cannon: 20% of total AD bonus physical damage per basic "
            "attack on-hit (source receipt: SENNA_RELIC_CANNON_RULE)"
        ),
    }

_relic_cannon.phase = BUFF

def _dawning_shadow(packet_r):
    def parse(ctx: SlotCtx) -> dict[str, Any] | None:
        entry = packet_r(ctx)
        rank = int(entry.get("rank", 0) or 0) if entry is not None else 0
        if entry is None or rank < 1:
            return entry
        ability = ctx.ability()
        shield = extract_named(ability, "Shield Strength", rank, ctx.stats, ctx.target)
        stacks = int(ctx.option(SENNA_MIST_STACKS))
        shield += _DAWNING_SHADOW_MIST_RATIO * stacks
        return attach_self_shield(
            entry,
            amount=shield,
            duration=_DAWNING_SHADOW_SHIELD_DURATION_SECONDS,
            source=entry.get("name", "Dawning Shadow"),
            detail=(
                f"R also shields Senna for {shield:g} for "
                f"{_DAWNING_SHADOW_SHIELD_DURATION_SECONDS:g}s "
                f"(flat + 50% AP + 150% of {stacks} Mist stacks)"
            ),
        )

    return parse

MODULE_CC = {"Q": "slow", "W": "root", "R": "none", "P": "none", "E": "none"}

parse_abilities, SLOTS, ASSUMPTIONS, SOURCES, OPTIONS = build_packet_module(
    "Senna",
    PACKET_SHA256,
    single_hit_slots=frozenset({"Q", "R", "W"}),
    slot_parsers={"P": _absolution, "P2": _relic_cannon},
    slot_wrappers={
        "R": _dawning_shadow,
        "Q": partial(with_item_on_hits, effectiveness=1.0, hits=1, triggers=("on_hit", "on_attack"),),
        "W": partial(with_control, duration_attr="Root Duration"),
    },
    cc_kinds=MODULE_CC,
)

MODULE_COVERAGE = coverage(no_damage="E")

SELF_HEALING_RULE = self_healing_rule("Senna")(
    lambda ctx: _healing.cast_heals(
        "Q",
        "Piercing Darkness",
        ctx.damage_events,
        ctx.cast_timeline,
        amount=ctx.ranked_rows("Q", "Healing")[0],
        link_to_damage=False,
    )
)
