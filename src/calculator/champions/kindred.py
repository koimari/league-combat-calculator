from __future__ import annotations

import re
from typing import Any

from .. import healing_helpers as _healing
from ..ability_prose import CachedSentence
from ..ability_spec import DamagePart
from ..binary_roots import data_value, spell_object
from ..damage_event_row import event_time as _row_time
from .contract_vocabulary import coverage
from .engine import SlotCtx, build_parser
from .healing_contract import SelfHealCtx, self_healing_rule
from .inputs import champion_stat
from .module_helpers import ability_slot, no_damage, ranked_slot, typed_damage
from .shared_mechanics import capped_option
from .slot_control import park_control_interval
from .slot_entries import damage_entry
from .slot_extract import (ability_name, extract_cooldown, extract_named, find_named_leveling, sum_modifiers,)

def _dance_of_arrows(ctx: SlotCtx) -> dict[str, Any] | None:
    result = typed_damage(ctx, "Physical Damage", "physical")
    if result:
        result["event_order_certified"] = "single_hit"
        result["detail"] = (
            f"Dance of Arrows; {int(ctx.option('marks'))} Mark of "
            "the Kindred stacks grant the sourced attack-speed state."
        )
    return result

_BASE_SLOTS = {
    "Q": _dance_of_arrows,
    "R": lambda ctx: no_damage(
        ctx,
        name="Lamb's Respite",
        reason=("The minimum-health zone and end heal are defensive/utility " "state, not enemy damage."),
    ),
}
_MARK_MAX = 25
_E_STACK_MAX = 3

_E_MARK_SECONDS = data_value(spell_object("Kindred", "KindredEWrapper"), "TotalDuration")
_E_SLOW_SECONDS = data_value(spell_object("Kindred", "KindredEWrapper"), "SlowDuration")
_E_SLOW_PERCENT = data_value(spell_object("Kindred", "KindredEWrapper"), "SlowAmount")

_VIGOR = CachedSentence(
    re.compile(r"(?P<per_attack>\d+) stacks on-attack, up to a maximum of " r"(?P<maximum>\d+) stacks"),
    missing=(
        "Kindred W: the cached passive no longer states Hunter's Vigor's "
        "on-attack gain and cap ('N stacks on-attack, up to a maximum of N "
        "stacks')"
    ),
)

def _vigor_stack_terms(ability: dict[str, Any]) -> tuple[int, int]:
    per_attack, maximum = _VIGOR.match(ability).group("per_attack", "maximum")
    return int(per_attack), int(maximum)

def _vigor_attacks_to_fill(ability: dict[str, Any]) -> int:
    per_attack, maximum = _vigor_stack_terms(ability)
    return -(-maximum // per_attack)

_E_POUNCE_CRIT_EFFECTIVENESS = data_value(spell_object("Kindred", "KindredEWrapper"), "CritMod")

def _marks(ctx: SlotCtx) -> int:
    return capped_option(ctx, "marks", _MARK_MAX)

def _mark_scaled_override(ctx: SlotCtx, marks: int, unit_phrase: str, per_mark: float, *, target_stat: str):

    def override(unit: str, value: float) -> float | None:
        if unit_phrase not in unit:
            return None
        percent = value + per_mark * marks
        return percent / 100.0 * float(ctx.target_stat(target_stat) or 0.0)

    return override

@ability_slot()
def _mark_of_the_kindred(ctx: SlotCtx, ability: dict[str, Any]) -> dict[str, Any] | None:
    marks = _marks(ctx)
    return no_damage(
        ctx,
        name=ability_name(ability),
        reason=(
            f"{marks} Mark(s) of the Kindred: 75 : 250 (based on marks) "
            "bonus basic-attack range, +5% attack speed per mark on Q, "
            "and +0.5% per mark on E's missing-health term are state/"
            "scaling; the hunt target selection is state."
        ),
    )

def _pounce_damage(ctx: SlotCtx, ability: dict[str, Any], rank: int) -> float | None:
    leveling = find_named_leveling(ability, "Additional Physical Damage")
    if leveling is None:
        return None
    return sum_modifiers(
        leveling,
        rank,
        ctx.stats,
        ctx.target,
        modifier_override=_mark_scaled_override(ctx, _marks(ctx), "of target's missing health", 0.5, target_stat="target_missing_health",),
    )

def _pounce_part(damage: float) -> DamagePart:
    return DamagePart("physical", damage, crit_effectiveness=_E_POUNCE_CRIT_EFFECTIVENESS,)

@ranked_slot
def _mounting_dread(ctx: SlotCtx, ability: dict[str, Any], rank: int) -> dict[str, Any] | None:
    requested = ctx.options.get("e_stacks")
    if requested is None:
        entry = no_damage(
            ctx,
            name=ability_name(ability),
            reason=(
                f"The shot slows by {_E_SLOW_PERCENT:g}% for "
                f"{_E_SLOW_SECONDS:g}s and marks the target for "
                f"{_E_MARK_SECONDS:g}s; every marked basic attack applies a "
                "stack and refreshes it, and the third directs Wolf to "
                "pounce, which E_pounce prices at the attack that lands it."
            ),
        )
        if entry is not None:
            park_control_interval(entry, _E_SLOW_SECONDS, magnitude=_E_SLOW_PERCENT / 100.0)
        return entry
    stacks = min(max(int(requested), 1), _E_STACK_MAX)
    if stacks < _E_STACK_MAX:
        return no_damage(
            ctx,
            name=ability_name(ability),
            reason=(
                f"{stacks}/3 Mounting Dread stacks on the marked target; "
                "the third stack directs Wolf to pounce (consuming all "
                "stacks) — set e_stacks to 3 to price the pounce."
            ),
        )

    damage = _pounce_damage(ctx, ability, rank)
    if damage is None:
        return None
    entry = damage_entry(ability_name(ability), rank, extract_cooldown(ability, rank), damage, "physical",)
    entry["parts"] = (_pounce_part(damage),)
    entry["target_max_health_sensitive"] = True
    entry["event_order_certified"] = "single_hit"
    entry["detail"] = (
        f"Third-stack Wolf pounce at {stacks}/3 stacks: {damage:.2f} "
        "physical (80 : 200 by rank + 100% bonus AD + 5% (+0.5% per "
        f"Mark) of missing health at {_marks(ctx)} mark(s)); the pounce "
        "consumes all stacks."
    )
    return entry

def _wolf_pounce(ctx: SlotCtx) -> dict[str, Any] | None:
    if ctx.options.get("e_stacks") is not None:
        return None
    ranked = ctx.ranked("E")
    if ranked is None:
        return None
    ability, rank = ranked
    damage = _pounce_damage(ctx, ability, rank)
    if damage is None:
        return None
    entry = damage_entry("Mounting Dread (Wolf pounce)", rank, 0.0, damage, "physical",)
    entry["parts"] = (_pounce_part(damage),)
    entry["target_max_health_sensitive"] = True
    entry["proc_count"] = 1
    entry["armed_procs"] = {
        "arming_slots": ("E",),
        "max_stacks": _E_STACK_MAX,
        "hits_required": _E_STACK_MAX,
        "stacks_from_swings": True,
        "stack_seconds": _E_MARK_SECONDS,
        "armed_at_start": False,
        "requested": False,
    }
    entry["detail"] = (
        f"{damage:.2f} physical on the third marked attack (80 : 200 by rank "
        f"+ 100% bonus AD + 5% (+0.5% per Mark) of missing health at "
        f"{_marks(ctx)} mark(s)), consuming all stacks; the mark stands "
        f"{_E_MARK_SECONDS:g}s and every marked attack refreshes it."
    )
    return entry

@ability_slot("W")
def _hunters_vigor(ctx: SlotCtx, ability: dict[str, Any]) -> dict[str, Any] | None:
    requested = ctx.options.get("w_hunters_vigor_stacks")
    per_attack, maximum = _vigor_stack_terms(ability)
    if requested is None:
        heal = extract_named(ability, "Heal", ctx.level, ctx.stats, ctx.target)
        attacks = _vigor_attacks_to_fill(ability)
        entry = no_damage(
            ctx,
            slot="W",
            name="Hunter's Vigor",
            reason=(
                f"{per_attack} stacks on-attack to a maximum of {maximum}, so "
                f"every {attacks} attacks fill the bar and the next one heals "
                f"Kindred for the missing-health share of {heal:g} (47 : 81 "
                "based on level); the fight walks the attacks that fill it. "
                "Movement fills it too, at one stack per 27 units, which this "
                "engine does not walk, so the count is a floor.  The heal is "
                "not triggered at full health."
            ),
        )
        if entry is not None:
            entry["heal_requires_stacks"] = {"per_hit": per_attack, "max_stacks": maximum, "attacks_to_fill": attacks, "repeats": True}
        return entry
    stacks = min(max(int(requested), 0), maximum)
    if stacks < maximum:
        return no_damage(
            ctx,
            slot="W",
            name="Hunter's Vigor",
            reason=(
                f"{stacks}/{maximum} Hunter's Vigor stacks; at {maximum} the "
                "next basic attack heals Kindred for 0% : 100% (based on "
                "missing health) of 47 : 81 (based on level)."
            ),
        )
    heal = extract_named(ability, "Heal", ctx.level, ctx.stats, ctx.target)
    entry = no_damage(
        ctx,
        slot="W",
        name="Hunter's Vigor",
        reason=(
            f"{stacks}/{maximum} Hunter's Vigor stacks: the next basic attack "
            f"heals Kindred for the missing-health share of {heal:g} "
            "(47 : 81 based on level); the heal is not triggered at full "
            "health."
        ),
    )
    if entry is not None:
        entry["heal_requires_stacks"] = {"per_hit": per_attack, "max_stacks": maximum, "attacks_to_fill": 1, "repeats": False}
    return entry

@ranked_slot
def _wolfs_frenzy(ctx: SlotCtx, ability: dict[str, Any], rank: int) -> dict[str, Any] | None:
    attacks = min(max(int(ctx.option("w_attacks")), 1), 8)
    marks = _marks(ctx)
    leveling = find_named_leveling(ability, "Magic Damage")
    if leveling is None:
        return None

    per = sum_modifiers(
        leveling,
        rank,
        ctx.stats,
        ctx.target,
        modifier_override=_mark_scaled_override(ctx, marks, "of target's current health", 1.0, target_stat="target_current_health",),
    )
    entry = damage_entry(ability_name(ability), rank, 0.0, per * attacks, "magic",)
    entry["parts"] = (DamagePart("magic", per, count=attacks, time_offset=0.5, hit_interval=1.0),)
    entry["target_max_health_sensitive"] = True
    entry["detail"] = (
        f"Wolf attacks {attacks} time(s) for {per:.2f} magic each (25 : 45 by "
        f"rank + 20% bonus AD + 20% AP + 1.5% (+1% per Mark) of current health "
        f"at {marks} mark(s)); Wolf attack speed scales with 25% of Kindred's "
        "bonus attack speed and the 8.5s zone duration are state"
    )
    return entry

SLOTS = {
    "P": _mark_of_the_kindred,
    "Q": _BASE_SLOTS["Q"],
    "W": _wolfs_frenzy,
    "W_vigor": _hunters_vigor,
    "E": _mounting_dread,
    "E_pounce": _wolf_pounce,
    "R": _BASE_SLOTS["R"],
}

MODULE_CC = {"Q": "none", "W": "none", "E": "slow", "P": "none", "R": "none"}

parse_abilities = build_parser(SLOTS, "Kindred", cc_kinds=MODULE_CC)

MODULE_COVERAGE = coverage(no_damage="PR")

def _vigor_heal_events(counter: dict[str, Any] | None, damage_events: list[dict[str, Any]]) -> list[dict[str, Any]]:
    if counter is None:
        return []
    every = int(counter["attacks_to_fill"])
    if every < 1:
        return []
    autos = list(_healing.attributed_events(damage_events, lambda source, _event: source == "auto_attacks"))
    carried = [autos[index] for index in range(every - 1, len(autos), every)]
    return carried if counter["repeats"] else carried[:1]

def derive_self_healing(ctx: SelfHealCtx) -> list[dict[str, Any]]:
    healing = []
    r = _healing.ability_json(ctx.champion_data, "R")
    r_rank = _healing.parsed_rank(ctx.ability_damages, "R")
    r_heal = extract_named(r, "Heal", r_rank, ctx.champion_stats)
    duration = max(0.0, float(ctx.fight_duration_seconds or 0.0))
    for cast_time in _healing.cast_slot_times(ctx.cast_timeline, "R"):
        heal_time = cast_time + 4.0
        if heal_time > duration + 1e-9:
            continue
        healing.append({"time": heal_time, "amount": r_heal, "source": "Lamb's Respite", "kind": "champion_ability", "actor_wide": True})
    if "W_vigor" in ctx.ability_damages:
        level = int(champion_stat(ctx.champion_stats, "level"))
        heal = extract_named(_healing.ability_json(ctx.champion_data, "W"), "Heal", level, ctx.champion_stats, {},)
        counter = ctx.ability_damages["W_vigor"].get("heal_requires_stacks")
        for event in _vigor_heal_events(counter, ctx.damage_events):
            healing.append(
                {
                    "time": _row_time(event),
                    "amount": 0.0,
                    "amount_formula": _healing.missing_health_scaled_heal(0.0, heal),
                    "source": "Hunter's Vigor",
                    "kind": "champion_passive",
                    **_healing.trigger_fields(event),
                }
            )

    return healing

SELF_HEALING_RULE = self_healing_rule("Kindred")(derive_self_healing)
