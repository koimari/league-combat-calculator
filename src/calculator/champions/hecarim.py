from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any

from .. import healing_helpers as _healing
from ..ability_prose import CachedSentence
from ..ability_spec import DamagePart
from ..binary_roots import data_value, spell_object
from ..cast_event_row import cast_time as _row_cast_time
from ..damage_event_row import event_damage as _row_damage
from ..damage_event_row import event_time as _row_time
from .engine import BUFF, SlotCtx, build_parser
from .healing_contract import SelfHealCtx, self_healing_rule
from .module_helpers import ability_slot, between_rows, ranked_slot
from .slot_entries import damage_entry
from .slot_extract import ability_name, extract_cooldown, extract_named, extract_value

_RAMPAGE = CachedSentence(
    re.compile(
        r"a stack of Rampage for (?P<seconds>\d+(?:\.\d+)?) seconds[^.]*?stacking up "
        r"to (?P<stacks>\d+) times\. Each stack increases Rampage's damage by "
        r"(?P<per_stack>\d+(?:\.\d+)?)% \(\+ (?P<per_ad>\d+(?:\.\d+)?)% per 100 "
        r"bonus AD\) and reduces its base cooldown by \d+(?:\.\d+)? seconds"
    ),
    missing=(
        "Hecarim Q: the cached active no longer states Rampage's stack rule "
        "('a stack of Rampage for N seconds ... stacking up to N times. Each "
        "stack increases Rampage's damage by N% (+ N% per 100 bonus AD) and "
        "reduces its base cooldown by N seconds')"
    ),
)

def _rampage_cooldown_row(ability: Mapping[str, Any]) -> tuple[float, ...]:
    row = ability.get("cooldown")
    modifiers = None if row is None else row.get("modifiers")
    for modifier in modifiers if modifiers is not None else ():
        units = modifier.get("units")
        if units is None or not all("Rampage stacks" in str(unit) for unit in units):
            continue
        values = modifier.get("values")
        if values is None:
            continue
        return tuple(float(value) for value in values)
    raise ValueError(
        "Hecarim Q: the cached cooldown row is no longer the per-stack one "
        "(its units no longer say 'based on Rampage stacks')"
    )

def _rampage_stack_terms(ability: Mapping[str, Any]) -> dict[str, float]:
    match = _RAMPAGE.match(ability)
    return {
        "stack_seconds": float(match.group("seconds")),
        "max_stacks": int(match.group("stacks")),
        "per_stack": float(match.group("per_stack")) / 100.0,
        "per_100_bonus_ad": float(match.group("per_ad")) / 100.0,
    }

@ability_slot()
def _warpath(ctx: SlotCtx, ability: dict[str, Any]) -> dict[str, Any] | None:
    percent = extract_value(ability, "Per-Level Scaling", ctx.level)
    bonus_ms = float(ctx.option("bonus_movement_speed"))
    if bonus_ms <= 0.0:
        bonus_ms = max(0.0, float(ctx.stat("move_speed")) - 325.0)
    bonus_ad = percent * bonus_ms / 100.0
    ctx.stats["bonus_attack_damage"] = ctx.stat("bonus_attack_damage") + bonus_ad
    ctx.stats["attack_damage"] = ctx.stat("attack_damage") + bonus_ad
    entry = damage_entry(ability_name(ability), ctx.level, 0.0, 0.0, "physical")
    entry["stat_buff"] = {"bonus_attack_damage": bonus_ad}
    entry["detail"] = (f"{percent:g}% of {bonus_ms:g} bonus movement speed grants {bonus_ad:g} bonus AD.")
    return entry

_warpath.phase = BUFF

@ranked_slot
def _rampage(ctx: SlotCtx, ability: dict[str, Any], rank: int) -> dict[str, Any] | None:
    terms = _rampage_stack_terms(ability)
    maximum = int(terms["max_stacks"])
    by_stacks = _rampage_cooldown_row(ability)
    base = extract_named(ability, "Physical Damage", rank, ctx.stats, ctx.target)
    per_stack = terms["per_stack"] + terms["per_100_bonus_ad"] * (ctx.stat("bonus_attack_damage") / 100.0)
    requested = ctx.options.get("q_stacks")
    if requested is None:
        entry = damage_entry(ability_name(ability), rank, by_stacks[0], base, "physical")
        entry["parts"] = (
            DamagePart("physical", base, time_offset=0.1, stack_scaled_damage=lambda level: base * (1.0 + per_stack * level),),
        )
        entry["stack_window"] = {
            "arming_slots": ("Q",),
            "max_stacks": maximum,
            "hits_required": maximum,
            "stack_seconds": terms["stack_seconds"],
            "stacks_from_ability_hits": True,
            "armed_at_start": False,
            "requested": False,
        }
        entry["stack_scaled_cooldown"] = {"by_stacks": by_stacks, "stack_seconds": terms["stack_seconds"]}
        entry["detail"] = (
            f"Each Rampage stack adds {per_stack * 100:g}% damage and takes "
            f"the cooldown from {by_stacks[0]:g}s to {by_stacks[-1]:g}s, up "
            f"to {maximum} held for {terms['stack_seconds']:g}s; the fight "
            "walks the casts that stack them."
        )
        return entry
    stacks = min(max(int(requested), 0), maximum)
    multiplier = 1.0 + stacks * per_stack
    value = base * multiplier
    return damage_entry(
        ability_name(ability),
        rank,
        by_stacks[min(stacks, len(by_stacks) - 1)],
        value,
        "physical",
        parts=(DamagePart("physical", value, time_offset=0.1),),
        detail=f"{stacks} Rampage stack(s); damage multiplier {multiplier:.3f}.",
    )

_W_TICKS = 5

@ranked_slot
def _spirit_of_dread(ctx: SlotCtx, ability: dict[str, Any], rank: int) -> dict[str, Any] | None:
    ticks = min(max(int(ctx.options.get("w_ticks", _W_TICKS)), 1), _W_TICKS)
    per_tick = extract_named(ability, "Magic Damage Per Tick", rank, ctx.stats, ctx.target)
    entry = damage_entry(ability_name(ability), rank, extract_cooldown(ability, rank), per_tick * ticks, "magic",)
    entry["parts"] = (DamagePart("magic", per_tick, count=ticks, time_offset=0.0, hit_interval=1.0),)
    entry["detail"] = ("One sourced area tick per second; healing and bonus resistances remain state " "in the ledger.")
    return entry

@ranked_slot
def _devastating_charge(ctx: SlotCtx, ability: dict[str, Any], rank: int) -> dict[str, Any] | None:
    distance = min(max(float(ctx.option("e_charge")), 0.0), 1.0)
    value = between_rows(ctx, ability, rank, "Minimum Physical Damage", high="Maximum Physical Damage", fraction=distance,)
    entry = damage_entry(ability_name(ability), rank, extract_cooldown(ability, rank), value, "physical",)
    entry["parts"] = (DamagePart("physical", value, basic_damage=True, time_offset=0.25),)
    entry["empowers_next_auto"] = True
    entry["applies_item_on_hits"] = {"effectiveness": 1.0, "hits": 1, "triggers": ("on_hit",)}
    entry["detail"] = (f"Distance fraction {distance:.2f}; the next basic attack is empowered and knocks back.")
    return entry

@ranked_slot
def _r(ctx: SlotCtx, ability: dict[str, Any], rank: int) -> dict[str, Any] | None:
    return damage_entry(
        ability_name(ability),
        rank,
        extract_cooldown(ability, rank),
        extract_named(ability, "Magic damage", rank, ctx.stats, ctx.target),
        "magic",
        event_order_certified="single_hit",
    )

SLOTS = {"P": _warpath, "Q": _rampage, "W": _spirit_of_dread, "E": _devastating_charge, "R": _r}

MODULE_CC = {"Q": "none", "W": "none", "E": "knockback", "R": "fear", "P": "none"}

parse_abilities = build_parser(SLOTS, "Hecarim", cc_kinds=MODULE_CC)

_HECARIM_W_SPELL = spell_object("Hecarim", "HecarimW")
_SPIRIT_OF_DREAD_SHARE = data_value(_HECARIM_W_SPELL, "DamageLeechPerc") / 100.0
_SPIRIT_OF_DREAD_WINDOW_SECONDS = data_value(_HECARIM_W_SPELL, "BuffDuration")

def derive_self_healing(ctx: SelfHealCtx) -> list[dict[str, Any]]:
    healing: list[dict[str, Any]] = []
    w_casts = [_row_cast_time(cast) for cast in (ctx.cast_timeline or []) if cast.get("slot") == "W"]
    if w_casts:
        for payment in ctx.payments(_healing.HealAnchor.DAMAGING_HIT, lambda _source: True):
            event = payment.event
            event_time = _row_time(event)
            if not any(cast_time <= event_time <= cast_time + _SPIRIT_OF_DREAD_WINDOW_SECONDS for cast_time in w_casts):
                continue
            amount = _SPIRIT_OF_DREAD_SHARE * max(0.0, _row_damage(event))
            _healing.heal_from_damage(healing, event, amount, "Spirit of Dread")
    return healing

SELF_HEALING_RULE = self_healing_rule("Hecarim")(derive_self_healing)
