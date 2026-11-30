from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from .. import healing_helpers as _healing
from ..ability_spec import DamagePart
from ..binary_roots import (calculation_interpolation, data_value, data_value_at_rank, spell_object,)
from ..damage_event_row import event_time as _row_time
from ..stat_formulas import growth_multiplier
from .contract_vocabulary import REQUIRED_CHAMPION_SLOTS, coverage
from .engine import SlotCtx
from .healing_contract import SelfHealCtx, self_healing_rule
from .inputs import champion_stat
from .module_helpers import ability_slot, no_damage, ranked_slot
from .packet_module import build_packet_module
from .pet_window import derived_attack_count
from .slot_cc import CC_PER_PART
from .slot_entries import damage_entry
from .slot_extract import ability_name, extract_cooldown

PACKET_SHA256 = "906b7a57f67c65c1729d75e139e3608eaf8532c564638f0f008b2b1f7348c8f5"

_MIST_WALKER_AS_START = 0.5
_MIST_WALKER_AS_END = 1.18
_MAIDEN_AS = 1.0
_MIST_WALKER_MAX_ATTACKS = 12
_MAIDEN_MAX_ATTACKS = 10
_PET_FALLBACK_WINDOW = 5.0

_YORICK_PASSIVE_SPELL = spell_object("Yorick", "YorickPassive")

def _mist_walker_attack_speed(level: int) -> float:
    span = _MIST_WALKER_AS_END - _MIST_WALKER_AS_START
    return _MIST_WALKER_AS_START + span * (level - 1) / 17.0

_MIST_WALKER_DAMAGE_START, _MIST_WALKER_DAMAGE_END = calculation_interpolation(_YORICK_PASSIVE_SPELL, "YorickPassiveGhoulDamage")
_MIST_WALKER_AD_RATIO = data_value(_YORICK_PASSIVE_SPELL, "GhoulADRatio")
_MIST_WALKER_MAX = int(data_value(_YORICK_PASSIVE_SPELL, "YorickPassiveGhoulMax"))
_YORICK_R_SPELL = spell_object("Yorick", "YorickR")
_MAIDEN_BASE_BY_RANK = tuple(data_value_at_rank(_YORICK_R_SPELL, "RBigGhoulBonusAD", rank) for rank in range(1, 4))
_MAIDEN_AD_RATIO = data_value(_YORICK_R_SPELL, "MaidenADRatio")

def _mist_walker_attack_damage(ctx: SlotCtx) -> float:
    span = _MIST_WALKER_DAMAGE_END - _MIST_WALKER_DAMAGE_START
    interpolated = _MIST_WALKER_DAMAGE_START + span * (ctx.level - 1) / 17.0
    base = interpolated * growth_multiplier(ctx.level)
    return base + _MIST_WALKER_AD_RATIO * ctx.stat("bonus_attack_damage")

@ability_slot()
def _mist_walkers(ctx: SlotCtx, _ability: dict[str, Any]) -> dict[str, Any] | None:
    walkers = min(max(int(ctx.options.get("mist_walkers", _MIST_WALKER_MAX)), 0), 4)
    attacks = derived_attack_count(
        ctx,
        "mist_walker_attacks",
        attack_speed=_mist_walker_attack_speed(ctx.level),
        fallback_window=_PET_FALLBACK_WINDOW,
        maximum=_MIST_WALKER_MAX_ATTACKS,
    )
    count = walkers * attacks
    if count <= 0:
        return no_damage(
            ctx,
            name="Mist Walkers",
            reason=(
                f"{walkers} Mist Walker(s) x {attacks} attacks per walker in the "
                "window — set mist_walkers / mist_walker_attacks to price them."
            ),
        )
    per = _mist_walker_attack_damage(ctx)
    entry: dict[str, Any] = {
        "name": "Mist Walkers",
        "damage_type": "physical",
        "total_raw": per * count,
        "parts": (DamagePart("physical", per),),
        "proc_count": count,
        "event_phase": "effect",
        "damage_events": [{"time": 0.0, "damage_type": "physical", "damage": per, "event_precision": "phase_order"} for _ in range(count)],
        "detail": (
            f"{walkers} Mist Walker(s) x {attacks} attacks = {count} attacks of "
            f"{per:.2f} physical (15 : 100 based on level x stat progression + "
            "20% bonus AD); attacks spread over the fight window, pet pathing "
            "not modeled"
        ),
    }
    return entry

@ranked_slot
def _maiden(ctx: SlotCtx, ability: dict[str, Any], rank: int) -> dict[str, Any] | None:
    attacks = derived_attack_count(
        ctx,
        "maiden_attacks",
        attack_speed=_MAIDEN_AS,
        fallback_window=_PET_FALLBACK_WINDOW,
        maximum=_MAIDEN_MAX_ATTACKS,
    )
    if attacks <= 0:
        return no_damage(ctx, name="Maiden of the Mist", reason="maiden_attacks is 0 — set it to price Maiden basic attacks.",)
    base = _MAIDEN_BASE_BY_RANK[min(rank - 1, len(_MAIDEN_BASE_BY_RANK) - 1)]
    per = base + _MAIDEN_AD_RATIO * ctx.stat("bonus_attack_damage")
    entry = damage_entry(ability_name(ability), rank, extract_cooldown(ability, rank), per * attacks, "magic",)
    entry["parts"] = (DamagePart("magic", per, count=attacks, time_offset=0.0, hit_interval=1.0),)
    entry["detail"] = (
        f"Maiden of the Mist: {attacks} basic attacks of {per:.2f} magic "
        f"({base:.0f} at R rank {rank} + 30% bonus AD) at 1.0 attack speed; the "
        "Touch of the Maiden mark is not modeled"
    )
    return entry

MODULE_CC = {"Q": "none", "E": "slow", "R": "none", "P": "none", "W": CC_PER_PART}

parse_abilities, SLOTS, ASSUMPTIONS, SOURCES, OPTIONS = build_packet_module(
    "Yorick",
    PACKET_SHA256,
    assumption_overrides=(
        "Mist Walker attack damage is 15 to 100 by level x stat progression + 20% "
        "bonus AD physical.",
        "Maiden attack damage is 50/75/100 by R rank + 30% bonus AD magic, at 13.21 "
        "rank bases.",
        "Both are game-file constants, the wiki pet infobox being unreliable.",
        "Verify on patch updates against Community Dragon.",
        "Mist Walkers attack at 0.5 to 1.18 attack speed by level.",
        "The default 5 attacks per walker fills the 5-second one-rotation window.",
        "Pet pathing, health and leash range are not modeled.",
        "Maiden attacks at 1.0 attack speed, default 5 attacks per window.",
        "The Touch of the Maiden %max-health mark and the recast lane push are state, "
        "not modeled.",
        "The 30% bonus damage Mist Walkers deal against Mourning Mist-marked enemies for 8 attacks "
        "is not modeled (mark state)",
        "W (Dark Procession) has no enemy-damage formula: the cached Wall Health row "
        "is the wall's own HP.",
        "It is not a term dealt to an enemy, and the pinned packet declares the slot "
        "kind no_damage.",
        "So W is no_damage rather than an unmodeled gap.",
    ),
    single_hit_slots=frozenset({"Q", "E"}),
    slot_parsers={"P": _mist_walkers, "R": _maiden},
    slot_order=REQUIRED_CHAMPION_SLOTS,
    cc_kinds=MODULE_CC,
)

MODULE_COVERAGE = coverage(no_damage="W")

def _leveling_flat_at_level(ability: Mapping[str, Any], attribute: str, level: int) -> float:
    for effect in ability.get("effects", []):
        for leveling in effect.get("leveling", []):
            if leveling.get("attribute") != attribute:
                continue
            for modifier in leveling.get("modifiers", []):
                values = modifier.get("values", [])
                units = modifier.get("units", [])
                if not values:
                    continue
                if units and str(units[0]).strip():
                    continue
                return float(values[min(max(level, 1) - 1, len(values) - 1)])
    return 0.0

def derive_self_healing(ctx: SelfHealCtx) -> list[dict[str, Any]]:
    healing = []
    q = _healing.ability_json(ctx.champion_data, "Q")
    q_rank = _healing.parsed_rank(ctx.ability_damages, "Q")
    q_level = int(champion_stat(ctx.champion_stats, "level"))
    q_flat = _leveling_flat_at_level(q, "Heal", q_level)
    last_rites_heal = _healing.flat_plus_missing_heal(q_flat, _healing.leveling_ratio(q, "Heal", "missing health", q_rank))
    for payment in ctx.payments(_healing.HealAnchor.CAST, "Q"):
        event = payment.event
        healing.append(
            {
                "time": _row_time(event),
                "amount": 0.0,
                "amount_formula": last_rites_heal,
                "source": "Last Rites",
                "kind": "champion_ability",
                **_healing.trigger_fields(event),
            }
        )
    return healing

SELF_HEALING_RULE = self_healing_rule("Yorick")(derive_self_healing)
