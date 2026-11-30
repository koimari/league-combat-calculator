import re
from typing import Any

from ..ability_atoms import (AbilityAtomQuery, ranked_ability_atom_value, required_ability_atom, required_ranked_attribute_atom,)
from ..ability_prose import CachedSentence
from ..ability_spec import DamagePart
from ..binary_roots import data_value, spell_object
from .contract_vocabulary import coverage
from .engine import BUFF, SlotCtx, build_parser
from .module_helpers import ability_slot, ranked_slot
from .slot_control import with_control
from .slot_entries import STEROID_ZERO, damage_entry
from .slot_extract import ability_name, extract_cooldown, extract_named
from .slotlib import simple_damage

_E_MAX_STACKS = int(data_value(spell_object("Tristana", "TristanaE"), "ActiveMaxStacks"))

_Q_DURATION_SOURCE = "Tristana.Q[0].effects[0].description"

_CHARGE_SECONDS = CachedSentence(
    re.compile(r"attaches to them for (?P<value>\d+(?:\.\d+)?) seconds"),
    missing=("Tristana E: the cached entry no longer states how long the charge " "holds ('attaches to them for N seconds')"),
)

@ranked_slot
def _explosive_charge(ctx: SlotCtx, ability: dict[str, Any], rank: int) -> dict[str, Any] | None:

    requested = ctx.options.get("e_stacks")
    stacks = (min(_E_MAX_STACKS, max(0, int(requested))) if requested is not None else _E_MAX_STACKS)
    base = extract_named(ability, "Minimum Physical Damage", rank, ctx.stats, ctx.target)
    per_stack = extract_named(ability, "Bonus Damage Per Stack", rank, ctx.stats, ctx.target)
    total = base + per_stack * stacks
    entry = damage_entry(ability_name(ability), rank, extract_cooldown(ability, rank), total, "physical",)
    if requested is None:
        entry["parts"] = (DamagePart("physical", total, stack_scaled_damage=lambda level: base + per_stack * level,),)
        entry["stack_window"] = {
            "arming_slots": (),
            "max_stacks": _E_MAX_STACKS,
            "hits_required": _E_MAX_STACKS,
            "stacks_from_swings": True,
            "stacks_from_ability_hits": True,
            "stack_seconds": _CHARGE_SECONDS.value(ability),
            "collects_after_cast": True,
            "armed_at_start": False,
            "requested": False,
        }
    else:
        entry["parts"] = (DamagePart("physical", total),)
    entry["event_order_certified"] = "single_hit"
    entry["detail"] = (
        (
            f"base {base:.2f} + {per_stack:.2f} per stack, up to "
            f"{_E_MAX_STACKS}: the fight counts the attacks and ability hits "
            "that land while the charge holds"
        )
        if requested is None
        else (f"{stacks}/{_E_MAX_STACKS} stack(s); base {base:.2f} + " f"{stacks} x {per_stack:.2f} per-stack bonus")
    )
    return entry

@ranked_slot
def _rapid_fire(ctx: SlotCtx, ability: dict[str, Any], rank: int) -> dict[str, Any] | None:

    champion_data = {"name": ctx.champion_name, "abilities": ctx.abilities}
    bonus_as_pct, _as_atom = required_ranked_attribute_atom("Tristana", champion_data, "Q", "Bonus Attack Speed", rank)
    duration_atom = required_ability_atom(
        "Tristana",
        champion_data,
        "Q",
        query=AbilityAtomQuery(source=_Q_DURATION_SOURCE, behavior="timing", evidence_prefix="active duration@",),
    )
    if duration_atom.get("units") != ["s"]:
        raise ValueError("Tristana Q active-duration atom must use seconds")
    window = ranked_ability_atom_value(duration_atom, 1, source=_Q_DURATION_SOURCE)

    entry = damage_entry(ability_name(ability), rank, extract_cooldown(ability, rank), 0.0, "physical", zero_policy=STEROID_ZERO,)
    entry["stat_buff"] = {"bonus_attack_speed": bonus_as_pct}
    entry["auto_attack_override"] = {"active_duration": window}
    entry["detail"] = (
        f"Self buff, no enemy damage: +{bonus_as_pct:g}% bonus attack "
        f"speed for {window:g}s from the Q cast. The autos ride the base "
        "rate before the cast, the buffed rate inside the window, and the "
        "base rate again after it."
    )
    return entry

_rapid_fire.phase = BUFF

@ability_slot()
def _draw_a_bead(ctx: SlotCtx, ability: dict[str, Any]) -> dict[str, Any] | None:
    champion_data = {"name": ctx.champion_name, "abilities": ctx.abilities}
    bonus_range, _range_atom = required_ranked_attribute_atom("Tristana", champion_data, "P", "Per-Level Scaling", ctx.level)
    return damage_entry(
        ability_name(ability),
        ctx.level,
        0.0,
        0.0,
        "physical",
        parts=(),
        detail=(
            f"Innate: +{bonus_range:g} bonus attack range at level "
            f"{ctx.level} (0 : 167.65 by level) on basic attacks, Explosive "
            "Charge and Buster Shot. Range is positioning state with no "
            "damage instance and no damage channel in this model."
        ),
    )

SLOTS = {
    "Q": _rapid_fire,
    "W": simple_damage(attr="Magic Damage", dmg_type="magic", event_order_certified="single_hit"),
    "E": _explosive_charge,
    "R": with_control(
        simple_damage(attr="Magic Damage", dmg_type="magic", event_order_certified="single_hit"),
        duration_attr="Stun Duration",
    ),
    "P": _draw_a_bead,
}

MODULE_CC = {"W": "slow", "E": "none", "R": "immobilize", "P": "none", "Q": "none"}

parse_abilities = build_parser(SLOTS, "Tristana", cc_kinds=MODULE_CC)

MODULE_COVERAGE = coverage(no_damage="P")
