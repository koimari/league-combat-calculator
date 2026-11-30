from __future__ import annotations

from collections.abc import Mapping
from typing import Any, NamedTuple

from ..ability_spec import DamagePart
from ..binary_roots import data_value, spell_object
from ..stack_rules import StackRule
from ..state_timeline import SourceReceipt
from ..timed_stacks import TimedStackState
from .contract_vocabulary import REQUIRED_CHAMPION_SLOTS
from .engine import DEBUFF, SlotCtx
from .module_helpers import ability_slot, no_damage, ranked_slot
from .packet_module import build_packet_module
from .shared_option_keys import RENGAR_FEROCITY
from .slot_cc import CC_PER_PART
from .slot_entries import STEROID_ZERO, damage_entry
from .slot_extract import (ability_name, extract_cooldown, extract_named, extract_value, find_named_leveling, sum_modifiers,)

PACKET_SHA256 = "bc9f962c63c4eaabd3333b892d9f7d876578e1d3ae0f9fe1fb0256afb3232d50"

_RENGAR_P_SPELL = spell_object("Rengar", "RengarPassive")
_FEROCITY_MAX = int(data_value(_RENGAR_P_SPELL, "MaxFerocity"))

_R_SHRED_SECONDS = data_value(spell_object("Rengar", "RengarR"), "ArmorShredDuration")

@ranked_slot
def _thrill_of_the_hunt(ctx: SlotCtx, ability: dict[str, Any], rank: int) -> dict[str, Any] | None:

    landed = bool(ctx.option("r_thrill_attack"))
    shred = extract_value(ability, "Armor Reduction", rank)
    movement = extract_value(ability, "Bonus Movement Speed", rank)
    entry = damage_entry(ability_name(ability), rank, extract_cooldown(ability, rank), 0.0, "physical", zero_policy=STEROID_ZERO,)
    if landed and shred > 0.0:
        entry["target_debuff"] = {"armor_reduction_flat": shred, "duration": _R_SHRED_SECONDS}
    entry["detail"] = (
        f"the empowered attack shreds {shred:g} armour for "
        f"{_R_SHRED_SECONDS:g}s (the engine weights it by the share of "
        "the fight the window covers, timed from the cast rather than "
        "from the attack that lands it 2s later); the row's "
        f"+{movement:g}% movement speed, the camouflage and the 100% AD "
        "rider on that attack have no channel here"
        if landed
        else ("not armed: r_thrill_attack is off, so no empowered attack " f"lands and the {shred:g} armour shred is not applied")
    )
    return entry

_thrill_of_the_hunt.phase = DEBUFF

RENGAR_FEROCITY_STACK_RULE = StackRule(
    name="Rengar — Unseen Predator (Ferocity stacks)",
    max_stacks=4,
    gain_per_application=1,
    duration_seconds=1.0,
    refresh="none",
    expiry="all_at_once",
    cap_behavior="noop",
    combat_extension_seconds=10.0,
    source=SourceReceipt(
        label="Local League Wiki cache — Rengar P effect prose",
        url="https://wiki.leagueoflegends.com/en-us/Template:Data_Rengar/I",
        revision_id=2864152,
        revision_timestamp="2019-11-03T20:06:28Z",
    ),
)

def _ferocity_bonus(ctx: SlotCtx, ability: Mapping[str, Any], attribute: str) -> float | None:
    for effect in ability.get("effects", []):
        if "Ferocity Bonus" not in effect.get("description", ""):
            continue
        leveling = find_named_leveling({"effects": [effect]}, attribute)
        if leveling is None:
            return None
        return sum_modifiers(leveling, ctx.level, ctx.stats, ctx.target)
    return None

def _ferocity_state(ctx: SlotCtx) -> TimedStackState:
    return TimedStackState(RENGAR_FEROCITY_STACK_RULE, starting_stacks=max(0, min(int(ctx.option(RENGAR_FEROCITY)), _FEROCITY_MAX)),)

def _ferocity(ctx: SlotCtx) -> int:
    return _ferocity_state(ctx).stacks

@ability_slot()
def _unseen_predator(ctx: SlotCtx, ability: dict[str, Any]) -> dict[str, Any] | None:
    stacks = _ferocity(ctx)
    state = (
        "next basic ability is EMPOWERED (consumes all 4 stacks)"
        if stacks >= _FEROCITY_MAX
        else f"{stacks}/4 Ferocity stacks; at 4 the next basic ability is empowered"
    )
    return no_damage(
        ctx,
        name=ability_name(ability),
        reason=(f"Ferocity: {state}.  Bonetooth Necklace trophies (up to 5, " "1-36% bonus AD) are state; brush leap is mobility state."),
    )

class _FerocityBranch(NamedTuple):
    dmg_type: str
    base_row: str
    ferocity_row: str
    base_detail: str
    empowered_detail: str
    base_cc: str | None = None
    ferocity_cc: str | None = None

_SAVAGERY = _FerocityBranch(
    dmg_type="physical",
    base_row="Additional Physical Damage",
    ferocity_row="Bonus Physical Damage",
    base_detail=(
        "Base Savagery: 20 : 160 by rank + 5% AD on the first "
        "empowered basic attack; the attack can crit at "
        "(100% + 30%) AD effectiveness."
    ),
    empowered_detail=("Ferocity-empowered: 35 : 260 by level + 20% AD (the wiki " "Ferocity Bonus), consuming all 4 stacks."),
)
_BATTLE_ROAR = _FerocityBranch(
    dmg_type="magic",
    base_row="Magic Damage",
    ferocity_row="Bonus Magic Damage",
    base_detail=("Base Battle Roar: 50 : 170 by rank + 80% AP; the grey-health " "heal is state."),
    empowered_detail=("Ferocity-empowered: 50 : 240 by level + 80% AP (the wiki " "Ferocity Bonus), consuming all 4 stacks."),
)
_BOLA_STRIKE = _FerocityBranch(
    dmg_type="physical",
    base_row="Physical Damage",
    ferocity_row="Bonus Physical Damage",
    base_detail=("Base Bola Strike: 55 : 235 by rank + 80% bonus AD; the bola " "slows the first enemy hit for 1.75 seconds."),
    empowered_detail=(
        "Ferocity-empowered: 50 : 335 by level + 80% bonus AD (the "
        "wiki Ferocity Bonus), consuming all 4 stacks; the target "
        "is rooted instead of slowed."
    ),
    base_cc="slow",
    ferocity_cc="root",
)

def _ferocity_entry(ctx: SlotCtx, ability: Mapping[str, Any], rank: int, branch: _FerocityBranch) -> dict[str, Any]:
    dmg_type = branch.dmg_type
    base = extract_named(ability, branch.base_row, rank, ctx.stats, ctx.target)
    ferocity = _ferocity_bonus(ctx, ability, branch.ferocity_row) or 0.0
    empowered = _ferocity(ctx) >= _FEROCITY_MAX
    entry = damage_entry(
        ability_name(ability),
        rank,
        extract_cooldown(ability, rank),
        ferocity if empowered else base,
        dmg_type,
        event_order_certified="single_hit",
    )
    entry["parts"] = (DamagePart(dmg_type, base, cc_kind=branch.base_cc),)
    entry["ferocity_parts"] = (DamagePart(dmg_type, ferocity, cc_kind=branch.ferocity_cc),)
    entry["detail"] = branch.empowered_detail if empowered else branch.base_detail
    return entry

@ranked_slot
def _savagery(ctx: SlotCtx, ability: dict[str, Any], rank: int) -> dict[str, Any] | None:
    return _ferocity_entry(ctx, ability, rank, _SAVAGERY)

@ranked_slot
def _battle_roar(ctx: SlotCtx, ability: dict[str, Any], rank: int) -> dict[str, Any] | None:
    return _ferocity_entry(ctx, ability, rank, _BATTLE_ROAR)

@ranked_slot
def _bola_strike(ctx: SlotCtx, ability: dict[str, Any], rank: int) -> dict[str, Any] | None:
    return _ferocity_entry(ctx, ability, rank, _BOLA_STRIKE)

MODULE_CC = {"Q": "none", "W": "none", "E": CC_PER_PART, "P": "none", "R": "none"}

parse_abilities, SLOTS, ASSUMPTIONS, SOURCES, OPTIONS = build_packet_module(
    "Rengar",
    PACKET_SHA256,
    assumption_overrides=(
        "W (Battle Roar) stores 50% of post-mitigation damage taken in the last 1.5s "
        "as grey health.",
        "The active heals the stored pool; the grey-health primitive authors it at "
        "each W cast.",
        "Ferocity is a typed kernel stack state: cap 4, each stack lasting 1 second.",
        "A later trigger does not refresh the timer; expiry is held off for 10s after "
        "damage dealt or taken.",
        "That exclusion covers damage-over-time and proc damage.",
        "At 4 stacks the next Q, W or E cast is empowered and prices the wiki "
        "Ferocity Bonus, spending all.",
        "The 1-second value is prose in the reviewed P template, rev 2864152.",
        "Live in-fight gains are not wired: the resolver feeds no per-cast stack "
        "events into champion parses.",
        "The fight starts from the seeded state and the kernel receipt documents the "
        "rule.",
        "p_ferocity is the explicit pre-stack state; 0 prices base Q/W/E",
        "Q's base damage is the rank array, 20 to 160 + 5% AD.",
        "Q's empower is the per-level Ferocity Bonus array, 35 to 260 + 20% AD.",
        "R (Thrill of the Hunt) prices its armour reduction as a target_debuff: "
        "15/20/25 for the sourced 4s.",
        "R applies it when r_thrill_attack is on (the default).",
        "The engine weights the shred by the fight share its window covers, timed "
        "from the cast.",
        "That is 2 seconds before the empowered attack lands.",
        "The 100% AD rider on that attack, the camouflage and the movement speed are "
        "not priced.",
        "rengar.bin.json RengarR carries BonusDamage at bonus-AD coefficient 1.0 "
        "against the wiki's '100% AD'.",
        "It also carries a 7-value ArmorShred array against the wiki's 3-value "
        "leveling row.",
        "No marked-target or Unseen-Predator proc kernel exists to gate the ambush "
        "attack.",
    ),
    slot_parsers={"P": _unseen_predator, "Q": _savagery, "W": _battle_roar, "E": _bola_strike, "R": _thrill_of_the_hunt},
    slot_order=REQUIRED_CHAMPION_SLOTS,
    cc_kinds=MODULE_CC,
)
