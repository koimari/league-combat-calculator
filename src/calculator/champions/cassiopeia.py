from collections.abc import Mapping
from dataclasses import replace
from typing import Any

from ..ability_atoms import (AbilityAtomQuery, ranked_ability_atom_value, required_ability_atom,)
from ..binary_roots import data_value_at_rank, spell_object
from .contract_vocabulary import coverage
from .engine import SlotCtx, build_parser
from .module_helpers import named_damage, no_damage, ranked_slot
from .slot_cc import CC_PER_PART
from .slot_entries import damage_entry
from .slot_extract import ability_name, extract_cooldown, sum_modifiers
from .slotlib import simple_damage

def _bonus_magic_damage_levelings(ability: Mapping[str, Any],) -> tuple[dict[str, Any], dict[str, Any]]:
    matches = [
        leveling
        for effect in ability.get("effects", [])
        for leveling in effect.get("leveling", [])
        if leveling.get("attribute") == "Bonus Magic Damage"
    ]
    return matches[0], matches[1]

@ranked_slot
def _twin_fang(ctx: SlotCtx, ability: dict[str, Any], rank: int) -> dict[str, Any] | None:

    base_leveling, poison_leveling = _bonus_magic_damage_levelings(ability)
    total = sum_modifiers(base_leveling, ctx.level, ctx.stats, ctx.target)
    if ctx.option("target_poisoned"):
        total += sum_modifiers(poison_leveling, rank, ctx.stats, ctx.target)

    return damage_entry(ability_name(ability), rank, extract_cooldown(ability, rank), total, "magic", event_order_certified="single_hit",)

_CASSIOPEIA_Q_SPELL = spell_object("Cassiopeia", "CassiopeiaQ")
_CASSIOPEIA_W_SPELL = spell_object("Cassiopeia", "CassiopeiaW")
_Q_TICKS = int(data_value_at_rank(_CASSIOPEIA_Q_SPELL, "NumDamageTicks", 1))
_Q_FIRST_TICK = 0.429
_Q_TICK_INTERVAL = 0.429
_Q_DURATION = data_value_at_rank(_CASSIOPEIA_Q_SPELL, "PoisonDuration", 1)
_W_TICKS = 5
_W_DURATION = data_value_at_rank(_CASSIOPEIA_W_SPELL, "CloudDuration", 1)
_W_TICK_INTERVAL = _W_DURATION / _W_TICKS

_noxious_blast = named_damage(
    "Total Magic Damage",
    "magic",
    ticks=_Q_TICKS,
    time_offset=_Q_FIRST_TICK,
    hit_interval=_Q_TICK_INTERVAL,
    dot_duration=_Q_DURATION,
    detail="7 poison ticks at 0.429s intervals",
)

_miasma = named_damage(
    "Total Magic Damage",
    "magic",
    ticks=_W_TICKS,
    time_offset=_W_TICK_INTERVAL,
    hit_interval=_W_TICK_INTERVAL,
    dot_duration=_W_DURATION,
    detail="5 per-second zone ticks over the 5s duration",
)

def _petrifying_gaze(ctx: SlotCtx) -> dict[str, Any] | None:
    parser = simple_damage(attr="Magic Damage", dmg_type="magic", event_order_certified="single_hit")
    entry = parser(ctx)
    if entry is None:
        return None
    source = "Cassiopeia.R[0].effects[0].description"
    atom = required_ability_atom(
        ctx.champion_name,
        {"name": ctx.champion_name, "abilities": ctx.abilities},
        "R",
        query=AbilityAtomQuery(source=source, behavior="timing", evidence_prefix="control duration@",),
    )
    duration = ranked_ability_atom_value(atom, 1, source=source)
    if atom.get("units") != ["s"]:
        raise ValueError("Cassiopeia R control duration atom must use seconds")
    kind = "stun" if bool(ctx.option("r_target_facing")) else "slow"
    part = entry["parts"][0]
    entry["parts"] = (
        replace(
            part,
            cc_kind=kind,
            cc_duration=duration,
            control_source_atoms=(
                *part.control_source_atoms,
                {key: atom[key] for key in ("atom_id", "behavior", "source", "values", "units", "evidence", "hash",)},
            ),
        ),
    )
    entry["detail"] = f"Petrifying Gaze facing branch: {kind} for {duration:g}s"
    return entry

SLOTS = {
    "P": lambda ctx: no_damage(
        ctx,
        name="Serpentine Grace",
        reason=(
            "Movement-speed-bonus effectiveness (6-40% by level) is "
            "stat-effectiveness state; no positioning/MS-to-damage kernel "
            "exists in this calculator."
        ),
    ),
    "Q": _noxious_blast,
    "W": _miasma,
    "E": _twin_fang,
    "R": _petrifying_gaze,
}

MODULE_CC = {"P": "none", "Q": "none", "W": "slow", "E": "none", "R": CC_PER_PART}

parse_abilities = build_parser(SLOTS, "Cassiopeia", cc_kinds=MODULE_CC)

MODULE_COVERAGE = coverage(no_damage="P")
