from __future__ import annotations

import re
from typing import Any

from .. import healing_helpers as _healing
from ..ability_prose import CachedSentence
from ..ability_spec import DamagePart
from ..binary_roots import calculation_coefficient, data_value, spell_object
from .contract_vocabulary import REQUIRED_CHAMPION_SLOTS
from .engine import SlotCtx
from .healing_contract import SelfHealCtx, self_healing_rule
from .inputs import champion_stat
from .module_helpers import ability_slot, at_level, no_damage, ranked_slot
from .packet_module import build_packet_module
from .slot_entries import attach_self_shield, damage_entry
from .slot_extract import (ability_name, extract_cooldown, extract_named, find_named_leveling, sum_modifiers,)

_W_SHIELD_DURATION_SECONDS = data_value(spell_object("Sett", "SettW"), "ShieldMaxDuration")
_W_GRIT_OPTION = "w_grit"
_Q_TOTAL_ATTR = "Total Bonus Physical Damage"

PACKET_SHA256 = "122d6d40606b4b120f4fd94cc1ba7fa968cbda67af830338296f41fe94ca3820"

_SETT_P_SPELL = spell_object("Sett", "SettPassive")
_RIGHT_PUNCH_BONUS_AD_RATIO = calculation_coefficient(_SETT_P_SPELL, "RightPunchBonus")

_PIT_GRIT_PER_TICK = CachedSentence(
    re.compile(
        r"regenerates[\s\[]+an additional\s+(?P<values>[\d.\s/]+?)\s*"
        r"\(based on level\)\s*health every 0\.5 seconds per 5% of his "
        r"missing health",
        re.IGNORECASE,
    ),
    missing=(
        "Sett P (Heart of the Half-Beast): the cached innate no longer states "
        "the per-tick regeneration ('regenerates an additional N (based on "
        "level) health every 0.5 seconds per 5% of his missing health')"
    ),
)
_PIT_GRIT_CEILING = CachedSentence(
    re.compile(r"up-to an additional\s+(?P<values>[\d.\s/]+?)\s*\(based on level\)" r"\s*health per 0\.5 seconds", re.IGNORECASE,),
    missing=(
        "Sett P (Heart of the Half-Beast): the cached innate no longer states "
        "the regeneration ceiling ('up-to an additional N (based on level) "
        "health per 0.5 seconds')"
    ),
)

@ability_slot()
def _pit_grit(ctx: SlotCtx, ability: dict[str, Any]) -> dict[str, Any] | None:
    punches = min(max(int(ctx.option("p_right_punches")), 0), 30)
    if punches <= 0:
        return no_damage(
            ctx,
            name=ability_name(ability),
            reason=(
                "Heavy Hands alternates Left and Right punches; the Right "
                "Punch deals the sourced bonus physical damage — set "
                "p_right_punches to price it (0 = no Right Punches)."
            ),
        )
    flat = extract_named(ability, "Per-Level Scaling", ctx.level)
    bonus_ad = float(ctx.stat("bonus_attack_damage"))
    per_punch = flat + _RIGHT_PUNCH_BONUS_AD_RATIO * bonus_ad
    total = per_punch * punches
    return {
        "name": ability_name(ability),
        "damage_type": "physical",
        "total_raw": total,
        "parts": (DamagePart("physical", per_punch, basic_damage=True),),
        "proc_count": punches,
        "detail": (
            f"{punches} Right Punch(es) x {per_punch:.2f} bonus physical "
            f"damage (5 : 100 by level + 55% bonus AD); the 8x Right "
            "Punch attack speed is state."
        ),
    }

@ranked_slot
def _knuckle_down(ctx: SlotCtx, ability: dict[str, Any], rank: int) -> dict[str, Any] | None:
    leveling = find_named_leveling(ability, _Q_TOTAL_ATTR)
    if leveling is None:
        raise ValueError("Sett Q Total Bonus Physical Damage row is unavailable")

    def target_max_health_term(unit: str, value: float) -> float | None:
        if not str(unit).strip():
            return None
        per_100_ad = 0.0
        if "per 100 AD" in str(unit):
            in_unit = re.findall(r"\d+(?:\.\d+)?", str(unit))
            if len(in_unit) >= 5:
                per_100_ad = float(in_unit[min(max(rank - 1, 0), len(in_unit) - 1)])
        return (value / 100.0 + per_100_ad / 100.0 * ctx.stat("attack_damage") / 100.0) * float(ctx.target_stat("target_max_health"))

    total = sum_modifiers(leveling, rank, ctx.stats, ctx.target, target_max_health_term)
    entry = damage_entry(ability_name(ability), rank, extract_cooldown(ability, rank), total, "physical",)
    entry["parts"] = (DamagePart("physical", total),)
    entry["detail"] = (
        "both empowered attacks priced from the Total Bonus Physical "
        "Damage row (20-100 by rank + %max-HP + % per 100 AD of target "
        "max health)"
    )
    return entry

@ranked_slot
def _haymaker(ctx: SlotCtx, ability: dict[str, Any], rank: int) -> dict[str, Any] | None:
    leveling = find_named_leveling(ability, "Damage")
    if leveling is None:
        raise ValueError("Sett W Damage leveling row is unavailable")
    grit_ratio = 0.0

    def expended_grit_term(unit: str, value: float) -> float | None:
        nonlocal grit_ratio
        if not str(unit).strip():
            return None
        if "of expended Grit" not in str(unit):
            return 0.0
        grit_ratio = (value / 100.0 + 0.25 * float(ctx.stat("bonus_attack_damage")) / 100.0)
        return 0.0

    flat = sum_modifiers(leveling, rank, ctx.stats, ctx.target, expended_grit_term)
    grit = max(0.0, float(ctx.option(_W_GRIT_OPTION) or 0))
    entry = damage_entry(ability_name(ability), rank, extract_cooldown(ability, rank), flat + grit_ratio * grit, "true",)
    entry["parts"] = (DamagePart("true", flat + grit_ratio * grit),)
    entry["event_order_certified"] = "single_hit"
    if grit > 0.0:
        return attach_self_shield(
            entry,
            amount=grit,
            duration=_W_SHIELD_DURATION_SECONDS,
            source="Haymaker",
            detail=(
                f"center-line true damage {flat:g} + "
                f"{grit_ratio * 100:g}% of expended Grit ({grit:g}) = "
                f"{flat + grit_ratio * grit:g}; the expended Grit also "
                f"shields Sett for {grit:g} for "
                f"{_W_SHIELD_DURATION_SECONDS:g}s"
            ),
        )
    entry["detail"] = (
        f"center-line true damage {flat:g} (flat only); the grit term "
        "(25% + 25% per 100 bonus AD of expended Grit) and the equal-"
        "grit shield are priced via the w_grit option (0 = no Grit)"
    )
    return entry

MODULE_CC = {"W": "none", "E": "pull", "R": "suppression", "P": "none", "Q": "none"}

parse_abilities, SLOTS, ASSUMPTIONS, SOURCES, OPTIONS = build_packet_module(
    "Sett",
    PACKET_SHA256,
    assumption_overrides=(
        "Pit Grit's combo alternates Left and Right punches on-attack.",
        "The Right Punch deals the sourced 5 to 100 by level + 55% bonus AD, priced "
        "per p_right_punches.",
        "The model does not derive the Right Punch count from the auto stream, since "
        "each attack alternates.",
        "p_right_punches is the explicit pre-stack state.",
        "The Right Punch's 8x attack speed and 50 bonus range are state",
        "Q (Knuckle Down) prices both empowered attacks from the cached Total Bonus "
        "Physical Damage row.",
        "That is 20 to 100 by rank.",
        "The %max-health term uses the cached base percentage plus the rank-scaled "
        "per-100-AD percentage.",
        "W (Haymaker) prices the center-line true damage: the cached Damage row flat, "
        "80 to 160 by rank.",
        "It adds 25% + 25% per 100 bonus AD of the expended Grit (w_grit, 0 = flat "
        "only).",
        "The expended Grit also shields Sett for an equal amount for 3s; the outer "
        "physical ring is state.",
        "E/R damage keep the reviewed packet pricing",
        "P (Pit Grit)'s always-on missing-health regeneration is authored by "
        "derive_self_healing.",
        "The cached row is 0.075/0.25/0.5/1/1.025/1.05 by level health per 0.5s per "
        "5% missing health.",
        "It caps at the sourced 19x maximum at 95% missing health: "
        "1.425/4.75/9.5/19/19.475/19.95.",
        "The 6-value rows use the standard 1/6/11/16/17/18 breakpoints.",
        "The survival walk re-prices each tick from the fighter's live health.",
    ),
    single_hit_slots=frozenset({"E", "R"}),
    slot_parsers={"P": _pit_grit, "Q": _knuckle_down, "W": _haymaker},
    slot_order=REQUIRED_CHAMPION_SLOTS,
    cc_kinds=MODULE_CC,
)

def _level_breakpoint_value(values: tuple[float, ...], level: int) -> float:
    if not values:
        return 0.0
    if len(values) == 6:
        brackets = tuple(zip((18, 17, 16, 11, 6, 1), reversed(values), strict=True))
        return float(at_level(brackets, level))
    return float(values[min(max(level, 1) - 1, len(values) - 1)])

def derive_self_healing(ctx: SelfHealCtx) -> list[dict[str, Any]]:
    passive = _healing.ability_json(ctx.champion_data, "P")
    base_values = _PIT_GRIT_PER_TICK.level_values(passive)
    max_values = _PIT_GRIT_CEILING.level_values(passive)
    level = max(1, int(champion_stat(ctx.champion_stats, "level")))
    base = _level_breakpoint_value(base_values, level)
    maximum = _level_breakpoint_value(max_values, level)
    segments_cap = round(maximum / base) if base > 0.0 else 0
    duration = max(0.0, float(ctx.fight_duration_seconds or 0.0))
    if duration <= 0.0 or base <= 0.0:
        return []

    def pit_grit_heal(current_health: float, maximum_health: float) -> float:
        if maximum_health <= 0.0:
            return 0.0
        missing_pct = max(0.0, maximum_health - current_health) / maximum_health * 100.0
        return min(segments_cap, int(missing_pct // 5.0)) * base

    healing = []
    tick = 0.5
    sequence = 0
    while tick <= duration + 1e-9:
        healing.append(
            {
                "time": tick,
                "amount": 0.0,
                "amount_formula": pit_grit_heal,
                "source": "Pit Grit",
                "kind": "regen",
                "actor_wide": True,
                "sequence": sequence,
            }
        )
        sequence += 1
        tick += 0.5
    return healing

SELF_HEALING_RULE = self_healing_rule("Sett")(derive_self_healing)
