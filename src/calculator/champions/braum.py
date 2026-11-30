from typing import Any

from ..ability_spec import DamagePart
from ..binary_roots import data_value, spell_object
from ..stat_formulas import effective_cooldown
from .engine import BUFF, SlotCtx, build_parser
from .module_helpers import ability_slot, at_level, ranked_slot
from .shared_option_keys import E_BLOCKED_EVENT_IDS, E_BLOCKED_SKILLSHOTS, E_WINDOW
from .slot_cc import CC_PER_PART
from .slot_control import with_control
from .slot_entries import damage_entry
from .slot_extract import (ability_name, extract_cooldown, extract_value, find_named_leveling, sum_modifiers,)
from .slotlib import simple_damage

_BRAUM_P_SPELL = spell_object("Braum", "BraumPassive")
_STACKS_TO_PROC = int(data_value(_BRAUM_P_SPELL, "StackCap"))
_STACK_DURATION = data_value(_BRAUM_P_SPELL, "StackDuration")
_TRIGGER_BASE = 16.0
_TRIGGER_PER_LEVEL = 10.0
_BONUS_AUTO_RATIO = data_value(_BRAUM_P_SPELL, "AlreadyStunnedDamageAmp")
_IMMUNITY_BREAKPOINTS = ((11, 4.0), (6, 6.0), (1, 8.0))
_Q_HIT = 0
_AUTO = 1

def _trigger_damage(level: int) -> float:
    return _TRIGGER_BASE + _TRIGGER_PER_LEVEL * level

def _hit_timeline(ctx: SlotCtx, duration: float) -> list[tuple[float, int]]:
    events = [(time, _AUTO) for time in ctx.ambient_swings(duration)]

    q_ability = ctx.ability("Q")
    q_rank = ctx.rank_for("Q")
    if q_ability is not None and q_rank >= 1 and not ctx.option("auto_attacks_only"):
        haste = ctx.stat("ability_haste") + ctx.stat("basic_ability_haste")
        cd = effective_cooldown(extract_cooldown(q_ability, q_rank), haste)
        casts = 1 + int(duration / cd) if cd > 0 else 1
        events.extend((i * cd, _Q_HIT) for i in range(casts))

    events.sort()
    return events

@ability_slot()
def _concussive_blows(ctx: SlotCtx, ability: dict[str, Any]) -> dict[str, Any] | None:
    duration = ctx.options.get("fight_duration_seconds")
    if duration is None:
        return None

    trigger = _trigger_damage(ctx.level)
    bonus_per_auto = _BONUS_AUTO_RATIO * trigger
    window = at_level(_IMMUNITY_BREAKPOINTS, ctx.level)

    stacks = 0
    procs = 0
    bonus_autos = 0
    immune_until = 0.0
    last_application: float | None = None
    damage_events: list[dict[str, Any]] = []
    for time, kind in _hit_timeline(ctx, float(duration)):
        if time < immune_until:
            if kind == _AUTO:
                bonus_autos += 1
                damage_events.append({"time": time, "damage_type": "magic", "damage": bonus_per_auto, "event_precision": "exact"})
            continue
        if last_application is not None and time - last_application > _STACK_DURATION:
            stacks = 0
        stacks += 1
        last_application = time
        if stacks >= _STACKS_TO_PROC:
            procs += 1
            stacks = 0
            last_application = None
            immune_until = time + window
            damage_events.append(
                {
                    "time": time,
                    "damage_type": "magic",
                    "damage": trigger,
                    "event_precision": "exact",
                    "cc_kind": "stun",
                    "cc_duration": 1.25 + 0.5 * (ctx.level - 1) / 17.0,
                    "cc_reviewed": True,
                }
            )

    if procs == 0:
        return None

    total = procs * trigger + bonus_autos * bonus_per_auto
    return {
        "name": ability_name(ability),
        "damage_type": "magic",
        "total_raw": total,
        "parts": (DamagePart("magic", trigger, count=procs), DamagePart("magic", bonus_per_auto, count=bonus_autos),),
        "proc_count": 1,
        "timeline_event_model": "module_walk",
        "damage_events": damage_events,
        "event_phase": "effect",
        "detail": (f"{procs} proc(s) + {bonus_autos} empowered auto(s) " f"over {float(duration):g}s"),
    }

@ranked_slot
def _winters_bite(ctx: SlotCtx, ability: dict[str, Any], rank: int) -> dict[str, Any] | None:

    leveling = find_named_leveling(ability, "Magic Damage")
    if leveling is None:
        raise ValueError("Braum Q: 'Magic Damage' leveling entry missing from the " "ability JSON — cannot compute Winter's Bite damage")

    def own_max_health(unit: str, value: float) -> float | None:
        if "Braum" in unit and "maximum health" in unit:
            return value / 100.0 * ctx.stat("health")
        return None

    total = sum_modifiers(leveling, rank, ctx.stats, ctx.target, modifier_override=own_max_health)
    return damage_entry(ability_name(ability), rank, extract_cooldown(ability, rank), total, "magic", event_order_certified="single_hit",)

@ranked_slot
def _stand_behind_me(ctx: SlotCtx, ability: dict[str, Any], rank: int) -> dict[str, Any] | None:

    entry = damage_entry(ability_name(ability), rank, extract_cooldown(ability, rank), 0.0, "magic",)
    if not ctx.option("w_active"):
        return entry

    def self_buff(attr: str, bonus_stat: str) -> float:
        flat = extract_value(ability, attr, rank)
        percent = extract_value(ability, attr, rank, modifier_index=1)
        return flat + percent / 100.0 * ctx.stat(bonus_stat)

    entry["stat_buff"] = {
        "armor": self_buff("Self Bonus Armor", "bonus_armor"),
        "magic_resistance": self_buff("Self Bonus Magic Resistance", "bonus_magic_resistance"),
    }
    return entry

_stand_behind_me.phase = BUFF

def _unbreakable(ctx: SlotCtx) -> dict[str, Any] | None:
    ability = ctx.ability()
    rank = ctx.rank_for()
    if ability is None or rank < 1:
        return None
    reduction = extract_value(ability, "Damage reduction", rank) / 100.0
    duration = extract_value(ability, "Barrier Duration", rank)
    active = bool(ctx.option(E_WINDOW.active))
    selected_duration = float(ctx.option(E_WINDOW.active_seconds) or 0.0)
    if selected_duration > 0.0:
        duration = min(duration, selected_duration)
    return {
        "name": ability_name(ability),
        "rank": rank,
        "cooldown": extract_cooldown(ability, rank),
        "total_raw": 0.0,
        "damage_type": "magic",
        "parts": (),
        "defensive_interaction": {
            "kind": "braum_unbreakable",
            "active": active,
            "duration": duration if active else 0.0,
            "damage_reduction": reduction,
            "full_block_first": True,
            "blocked_sources": list(ctx.option(E_BLOCKED_SKILLSHOTS)),
        },
        "detail": (
            "Directional barrier: first selected champion hit is fully "
            f"reduced, later selected hits lose {reduction:.0%} damage. "
            f"Source duration at rank: {duration:g}s."
        ),
    }

_unbreakable.phase = BUFF

SLOTS = {
    "Q": _winters_bite,
    "W": _stand_behind_me,
    "E": _unbreakable,
    "R": with_control(
        simple_damage(attr="Magic Damage", dmg_type="magic", event_order_certified="single_hit"),
        duration_attr="Maximum Knock up Duration",
    ),
    "P": _concussive_blows,
}

MODULE_CC = {"Q": "slow", "R": "knockup", "P": CC_PER_PART, "W": "none", "E": "none"}

parse_abilities = build_parser(SLOTS, "Braum", cc_kinds=MODULE_CC)
