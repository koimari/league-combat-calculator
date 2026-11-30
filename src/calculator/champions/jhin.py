from __future__ import annotations

from typing import Any

from ..ability_spec import DamagePart
from .charge_cadence import ChargeRule
from .engine import BUFF, SlotCtx, build_parser
from .module_helpers import ability_slot, at_level, no_damage, ranked_slot
from .slot_control import with_control
from .slot_entries import damage_entry
from .slot_extract import ability_name, extract_cooldown, extract_named, extract_value
from .slotlib import simple_damage

_FOURTH_SHOT_MISSING_RATIOS = ((11, 0.25), (6, 0.20), (1, 0.15))

def _final_round_active(ctx: SlotCtx) -> bool:
    if bool(ctx.option("p_final_shot")):
        return True
    return int(ctx.option("p_shot_number")) >= 4

def _final_round_count(ctx: SlotCtx) -> int:
    duration = ctx.options.get("fight_duration_seconds")
    if duration is not None:
        num_autos = len(ctx.ambient_swings(float(duration)))
        if num_autos > 0:
            pre = min(max(int(ctx.option("p_shot_number")), 1), 4) - 1
            return (pre + num_autos) // 4 - pre // 4
    return 1

@ability_slot()
def _whisper(ctx: SlotCtx, ability: dict[str, Any]) -> dict[str, Any] | None:
    base_percent = extract_value(ability, "Per-Level Scaling", ctx.level)
    crit = float(ctx.stat("critical_strike_chance"))
    bonus_as = float(ctx.stat("bonus_attack_speed"))
    percent = base_percent + 0.35 * crit + 0.30 * bonus_as
    bonus_ad = ctx.stat("attack_damage") * percent / 100.0
    entry = no_damage(
        ctx,
        name=ability_name(ability),
        reason=(f"Every Moment Matters adds {percent:.2f}% AD; the fourth-shot " "missing-health branch is priced by the final_round row."),
    )
    if entry is not None:
        entry["stat_buff"] = {"bonus_attack_damage": bonus_ad}
        if _final_round_active(ctx):
            missing = at_level(_FOURTH_SHOT_MISSING_RATIOS, ctx.level)
            entry["parts"] = (
                DamagePart(
                    "physical",
                    0.0,
                    hp_scaled_damage=lambda ratio: missing
                    * float(ctx.target_stat("target_max_health") or 0.0)
                    * ratio,
                    crit_effectiveness=1.0,
                ),
            )
            entry["total_raw"] = 0.0
            entry["detail"] += (f" Final round (always crits) adds {missing:.0%} of target " "missing health per 4th shot.")
    return entry

_whisper.phase = BUFF

def _final_round(ctx: SlotCtx) -> dict[str, Any] | None:
    if not _final_round_active(ctx):
        return None
    ability = ctx.ability("P")
    if ability is None:
        return None
    target_max = float(ctx.target_stat("target_max_health") or 0.0)
    missing_ratio = min(max(float(ctx.option("p_missing_health")), 0.0), 1.0)
    per_round = (at_level(_FOURTH_SHOT_MISSING_RATIOS, ctx.level) * target_max * missing_ratio)
    if per_round <= 0.0:
        return None
    count = _final_round_count(ctx)
    if count <= 0:
        return None
    return {
        "name": "Whisper (Final Round)",
        "damage_type": "physical",
        "total_raw": per_round * count,
        "parts": (DamagePart("physical", per_round),),
        "proc_count": count,
        "detail": (
            f"{count} final round(s) x {per_round:.2f} bonus physical damage "
            f"({at_level(_FOURTH_SHOT_MISSING_RATIOS, ctx.level):.0%} of target missing "
            "health at the declared missing-health ratio)."
        ),
    }

@ranked_slot
def _dancing_grenade(ctx: SlotCtx, ability: dict[str, Any], rank: int) -> dict[str, Any] | None:
    bounces = min(max(int(ctx.option("q_bounces")), 1), 4)
    deaths = min(max(int(ctx.option("q_target_deaths")), 0), 3)
    value = extract_named(
        ability, "Physical Damage", rank, ctx.stats, ctx.target
    ) + deaths * extract_named(
        ability, "Bonus Damage per Target Death", rank, ctx.stats, ctx.target
    )
    entry = damage_entry(ability_name(ability), rank, extract_cooldown(ability, rank), value * bounces, "physical",)
    entry["parts"] = (DamagePart("physical", value, count=bounces, time_offset=0.2, hit_interval=0.4),)
    entry["detail"] = (f"{bounces} bounce(s), {deaths} authored target death(s) before the next bounce.")
    return entry

@ranked_slot
def _captive_audience(ctx: SlotCtx, ability: dict[str, Any], rank: int) -> dict[str, Any] | None:
    traps = min(max(int(ctx.option("e_traps")), 1), 2)
    full = extract_named(ability, "Magic Damage", rank, ctx.stats, ctx.target)
    reduced = extract_named(ability, "Reduced Damage", rank, ctx.stats, ctx.target)
    parts = [DamagePart("magic", full, time_offset=0.0)]
    if traps > 1:
        parts.append(DamagePart("magic", reduced, count=traps - 1, time_offset=1.0, hit_interval=0.0))
    entry = damage_entry(ability_name(ability), rank, extract_cooldown(ability, rank), full + reduced * (traps - 1), "magic",)
    entry["parts"] = tuple(parts)
    entry["detail"] = (
        f"{traps} Lotus Trap detonation(s): the first full, each further "
        f"trap at the 65% reduced row (struck by another trap within 1s); "
        "the 35% 2s slow is utility."
    )
    return entry

@ranked_slot
def _curtain_call(ctx: SlotCtx, ability: dict[str, Any], rank: int) -> dict[str, Any] | None:
    shots = min(max(int(ctx.option("r_shots")), 1), 4)
    minimum = extract_named(ability, "Minimum Physical Damage per Bullet", rank, ctx.stats, ctx.target)
    maximum = extract_named(ability, "Maximum Physical Damage per Bullet", rank, ctx.stats, ctx.target)
    normal = min(shots, 3)
    parts = [
        DamagePart(
            "physical",
            minimum,
            count=normal,
            hp_scaled_damage=lambda ratio: minimum + (maximum - minimum) * ratio,
            time_offset=0.2,
            hit_interval=1.0,
        )
    ]
    total = maximum * normal
    if shots == 4:
        fourth_min = extract_named(ability, "Minimum Fourth Shot Damage", rank, ctx.stats, ctx.target)
        fourth_max = extract_named(ability, "Maximum Fourth Shot Damage", rank, ctx.stats, ctx.target)
        parts.append(
            DamagePart(
                "physical",
                fourth_min,
                hp_scaled_damage=lambda ratio: fourth_min
                + (fourth_max - fourth_min) * ratio,
                crit_effectiveness=1.0,
                time_offset=3.2,
            )
        )
        total += fourth_max
    entry = damage_entry(ability_name(ability), rank, extract_cooldown(ability, rank), total, "physical",)
    entry["parts"] = tuple(parts)
    entry["event_order_certified"] = "up to four authored bullets"
    return entry

SLOTS = {
    "P": _whisper,
    "final_round": _final_round,
    "Q": _dancing_grenade,
    "W": with_control(
        simple_damage(attr="Physical Damage", dmg_type="physical", event_order_certified="single_hit",),
        duration_attr="Root Duration",
    ),
    "E": _captive_audience,
    "R": _curtain_call,
}

MODULE_CC = {"Q": "none", "W": "root", "E": "slow", "R": "slow", "P": "none"}

CHARGE_RULES = {
    "E": ChargeRule(
        why=(
            "E (Captive Audience) banks traps on its cached "
            "rechargeRate (14s at rank 5), not on the 2s gap between "
            "placing two. The cached stock of 2 is not spent here: a "
            "trap waits to be triggered, so a cast is not a hit."
        ),
        charges=1,
    )
}
parse_abilities = build_parser(SLOTS, "Jhin", cc_kinds=MODULE_CC, charge_rules=CHARGE_RULES)
