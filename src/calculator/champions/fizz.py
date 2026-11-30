from __future__ import annotations

from typing import Any

from ..ability_spec import DamagePart
from ..binary_roots import data_value, spell_object
from .engine import SlotCtx, build_parser
from .module_helpers import no_damage_slot, ranked_slot
from .slot_cc import CC_PER_PART
from .slot_entries import damage_entry
from .slot_extract import ability_name, extract_cooldown, extract_named

_nimble_fighter = no_damage_slot(
    "Ghosting and incoming pre-mitigation damage reduction are defensive "
    "state, not outgoing TDD.",
    name="Nimble Fighter",
)

@ranked_slot
def _urchin_strike(ctx: SlotCtx, ability: dict[str, Any], rank: int) -> dict[str, Any] | None:
    magic = extract_named(ability, "Magic Damage", rank, ctx.stats, ctx.target)
    attack_damage = ctx.stat("attack_damage")
    entry = damage_entry(ability_name(ability), rank, extract_cooldown(ability, rank), magic + attack_damage, "mixed",)
    entry["parts"] = (
        DamagePart("magic", magic, time_offset=0.0),
        DamagePart("physical", attack_damage, basic_damage=True, time_offset=0.0),
    )
    entry["applies_item_on_hits"] = {"effectiveness": 1.0, "hits": 1, "triggers": ("on_hit",)}
    entry["applies_dot_stack"] = True
    entry["detail"] = ("Fixed-distance dash: magic spell damage plus one 100% AD attack component.")
    return entry

_FIZZ_W_SPELL = spell_object("Fizz", "FizzW")
_W_PASSIVE_DURATION = data_value(_FIZZ_W_SPELL, "PassiveDoTDuration")
_W_PASSIVE_TICK_INTERVAL = 1.0 / data_value(_FIZZ_W_SPELL, "DoTTicksPerSecond")
_W_ON_HIT_WINDOW = data_value(_FIZZ_W_SPELL, "OnHitBuffDuration")

@ranked_slot
def _seastone_trident(ctx: SlotCtx, ability: dict[str, Any], rank: int) -> dict[str, Any] | None:
    active = extract_named(ability, "Active Magic Damage", rank, ctx.stats, ctx.target)
    rend = extract_named(ability, "Total Passive Magic Damage", rank, ctx.stats, ctx.target)
    on_hit = extract_named(ability, "Active On-Hit Magic Damage", rank, ctx.stats, ctx.target)
    entry = damage_entry(ability_name(ability), rank, extract_cooldown(ability, rank), active, "magic",)
    entry["parts"] = (DamagePart("magic", active, time_offset=0.0),)
    entry["stacking_dot"] = {
        "name": "Seastone Trident (rend)",
        "damage_type": "magic",
        "single_stack_raw": rend,
        "duration": _W_PASSIVE_DURATION,
        "max_stacks": 1,
        "extra_stack_effectiveness": 0.0,
        "applied_by_autos": True,
        "tick_interval": _W_PASSIVE_TICK_INTERVAL,
    }
    entry["on_hit"] = {
        "name": "Seastone Trident (on-hit)",
        "damage_per_hit": on_hit,
        "damage_type": "magic",
        "proc_window": _W_ON_HIT_WINDOW,
    }
    if not ctx.ambient_swings(float(ctx.option("fight_duration_seconds"))):
        entry["empowers_next_auto"] = {"hits": 1, "authored_timing": {"first_attack_delay": 0.0, "attack_interval": 0.0}}
    entry["detail"] = (
        f"Active trident damage ({active:g}) rides the next basic attack; every "
        f"basic attack refreshes the {rend:g} rend over {_W_PASSIVE_DURATION:g}s "
        f"({_W_PASSIVE_TICK_INTERVAL:g}s ticks), and each swing inside the "
        f"{_W_ON_HIT_WINDOW:g}s after the cast carries {on_hit:g} more on-hit "
        "(the post-kill refund remains explicit state)."
    )
    return entry

def _playful(ctx: SlotCtx) -> dict[str, Any] | None:
    variant = min(max(int(ctx.option("e_variant")), 0), 1)
    ranked = ctx.ranked("E", variant)
    if ranked is None:
        return None
    ability, rank = ranked
    value = extract_named(ability, "Magic Damage", rank, ctx.stats, ctx.target)
    entry = damage_entry(
        ability.get("name", "Playful" if variant == 0 else "Trickster"),
        rank,
        extract_cooldown(ctx.ability("E"), rank),
        value,
        "magic",
    )
    entry["parts"] = (DamagePart("magic", value, cc_kind="slow" if variant == 0 else "none"),)
    entry["event_order_certified"] = "single_hit"
    entry["detail"] = ("Playful applies the sourced slow; Trickster is the early, smaller-radius recast.")
    return entry

def _chum_the_waters(ctx: SlotCtx) -> dict[str, Any] | None:
    size = min(max(int(ctx.option("r_size")), 0), 2)
    ranked = ctx.ranked()
    if ranked is None:
        return None
    ability, rank = ranked
    attributes = ("Guppy Damage", "Chomper Damage", "Gigalodon Damage")
    value = extract_named(ability, attributes[size], rank, ctx.stats, ctx.target)
    entry = damage_entry(ability_name(ability), rank, extract_cooldown(ability, rank), value, "magic",)
    entry["parts"] = (DamagePart("magic", value, time_offset=2.0),)
    entry["detail"] = ("Guppy", "Chomper", "Gigalodon")[size] + " lure size selected; slow/radius/knockback remain sourced utility."
    return entry

SLOTS = {"P": _nimble_fighter, "Q": _urchin_strike, "W": _seastone_trident, "E": _playful, "R": _chum_the_waters}
MODULE_CC = {"Q": "none", "W": "none", "E": CC_PER_PART, "R": "knockback", "P": "none"}

parse_abilities = build_parser(SLOTS, "Fizz", cc_kinds=MODULE_CC)
