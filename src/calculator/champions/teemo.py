from __future__ import annotations

import dataclasses
from typing import Any

from ..binary_roots import data_value, spell_object
from .charge_cadence import ChargeRule
from .contract_vocabulary import coverage
from .engine import SlotCtx
from .module_helpers import ranked_slot, with_detail
from .packet_module import build_packet_module, repeat_damage_parser
from .shared_mechanics import ranked_packet_slot
from .slot_entries import ability_on_hit_entry
from .slot_extract import ability_name, extract_named, extract_value
from .stat_grants import move_speed_grant

_TEEMO_R_SPELL = spell_object("Teemo", "TeemoR")
_R_TICKS = 4
_R_TICK_INTERVAL = 1.0
_R_DOT_SECONDS = data_value(_TEEMO_R_SPELL, "DebuffDuration")

def _shroom_detonations(ctx: SlotCtx) -> int:
    ability = ctx.ability()
    rank = ctx.rank_for()
    cap = 5
    if ability is not None and rank >= 1:
        cap = max(1, int(extract_value(ability, "Maximum Charges", rank) or 5))
    return min(max(int(ctx.option("r_shrooms")), 1), cap)

def _noxious_trap(packet_r):
    def parse(ctx: SlotCtx) -> dict[str, Any] | None:
        entry = packet_r(ctx)
        if entry is None:
            return None
        shrooms = _shroom_detonations(ctx)
        if shrooms > 1:
            entry["parts"] = tuple(dataclasses.replace(part, count=part.count * shrooms) for part in entry["parts"])
            entry["total_raw"] = entry.get("total_raw", 0.0) * shrooms
        slow = 0.0
        ability = ctx.ability()
        rank = ctx.rank_for()
        if ability is not None and rank >= 1:
            slow = extract_value(ability, "Slow", rank)
        inherited = entry.get("detail", "")
        entry["detail"] = (
            f"{shrooms} shroom detonation(s), each poisoning for "
            f"{_R_DOT_SECONDS:g}s ({_R_TICKS} ticks at {_R_TICK_INTERVAL:g}s "
            f"intervals) and slowing {slow:g}% for 4s."
            + (f" {inherited}" if inherited else "")
        )
        return entry

    return parse

PACKET_SHA256 = "82f4b06f86d7d9d576a27f3e9e4e639261e0bb5f50c969cd0592a0ff8459a2f4"

_W_ACTIVE_SECONDS = data_value(spell_object("Teemo", "TeemoW"), "ActiveMoveSpeedBuffDuration")

def _move_quick(packet_w):
    def body(ctx: SlotCtx, entry: dict[str, Any], ability: dict[str, Any], rank: int) -> dict[str, Any]:
        passive_ms = extract_value(ability, "Bonus Movement Speed", rank)
        active_ms = extract_value(ability, "Enhanced Bonus Movement Speed", rank)
        return move_speed_grant(
            ctx,
            entry,
            granted=active_ms,
            duration=_W_ACTIVE_SECONDS,
            detail=lambda published_ms: (
                f"Movement only: {passive_ms:g}% bonus movement speed after 5s "
                f"undamaged, doubled to {active_ms:g}% for "
                f"{_W_ACTIVE_SECONDS:g}s on cast ({published_ms:g}% over the "
                "fight window). The cast's grant is published as a "
                "move_speed_percent stat buff, which is a term in the shared "
                "movement-speed fold."
            ),
        )

    return ranked_packet_slot(packet_w, body)

_TEEMO_E_SPELL = spell_object("Teemo", "TeemoE")
_E_POISON_SECONDS = data_value(_TEEMO_E_SPELL, "PoisonDuration")
_E_POISON_TICK_SECONDS = data_value(_TEEMO_E_SPELL, "TickFrequency")

@ranked_slot
def _toxic_shot(ctx: SlotCtx, ability: dict[str, Any], rank: int) -> dict[str, Any] | None:

    on_hit = extract_named(ability, "Magic Damage On-Hit", rank, ctx.stats, ctx.target)
    poison = extract_named(ability, "Total Poison Damage", rank, ctx.stats, ctx.target)
    entry = ability_on_hit_entry(
        ability_name(ability),
        rank,
        "magic",
        {"name": "Toxic Shot (on-hit)", "damage_per_hit": on_hit, "damage_type": "magic"},
    )
    entry["stacking_dot"] = {
        "name": "Toxic Shot (poison)",
        "damage_type": "magic",
        "single_stack_raw": poison,
        "duration": _E_POISON_SECONDS,
        "max_stacks": 1,
        "extra_stack_effectiveness": 0.0,
        "applied_by_autos": True,
        "tick_interval": _E_POISON_TICK_SECONDS,
    }
    entry["detail"] = (
        f"{on_hit:g} bonus magic damage on-hit on every basic attack, each "
        f"refreshing a {poison:g} poison over {_E_POISON_SECONDS:g}s "
        f"({_E_POISON_TICK_SECONDS:g}s ticks)"
    )
    return entry

_guerrilla_warfare = with_detail(
    "Stealth (utility) plus Element of Surprise: 20% / 40% / 60% / "
    "80% (based on level) bonus attack speed for 5s on breaking "
    "stealth. Not modeled and not called no_damage. (1) The trigger "
    "is unreachable: the cached innate grants the stealth only "
    "'after 1.5 seconds without moving, taking non-over-time "
    "damage, performing actions that break stealth' — a state a "
    "modeled fight never enters, which is what separates this from "
    "Twitch Q, an active cast the rotation does break. (2) The "
    "magnitude has no cached ability atom: both P effect rows carry "
    "an empty leveling array, so the ladder exists only as wiki "
    "prose plus the binary's TeemoPassive BonusAttackSpeed level "
    "breakpoints (0.20 at level 1, +0.20 at 5/10/15) and would have "
    "to be republished as a module constant with no cached "
    "accessor behind it."
)

MODULE_CC = {"Q": "blind", "E": "none", "R": "slow", "P": "none", "W": "none"}

CHARGE_RULES = {
    "R": ChargeRule(
        why=(
            "R (Noxious Trap) banks mushrooms on its cached "
            "rechargeRate (25s at rank 3); the 0.25s cached cooldown "
            "only spaces two throws. The cached Maximum Charges row "
            "(3/4/5) is not spent here: a mushroom waits to be "
            "triggered, so a cast is not a hit."
        ),
        charges=1,
    )
}

parse_abilities, SLOTS, ASSUMPTIONS, SOURCES, OPTIONS = build_packet_module(
    "Teemo",
    PACKET_SHA256,
    single_hit_slots=frozenset({"Q"}),
    assumption_overrides=("Noxious Trap prices the full 4-second poison: 4 ticks of Magic Damage per " "Tick at 1s intervals.",),
    slot_parsers={
        "E": _toxic_shot,
        "R": repeat_damage_parser(
            attr="Magic Damage per Tick",
            dmg_type="magic",
            count=4,
            time_offset=1.0,
            hit_interval=1.0,
            dot_duration=4.0,
        ),
    },
    slot_wrappers={"R": _noxious_trap, "W": _move_quick, "P": _guerrilla_warfare},
    cc_kinds=MODULE_CC,
    charge_rules=CHARGE_RULES,
)
ASSUMPTIONS.extend(
    [
        "R (Noxious Trap) is a summoned trap: one detonation prices the "
        "full 4-second poison DoT (E2-3 ticks).",
        "r_shrooms prices sequential R detonations: several shrooms "
        "refresh the poison duration and never stack.",
        "E (Toxic Shot) is an on-hit on every basic attack, plus the poison.",
        "Rageblade phantom hits and spellblade re-application apply E's "
        "on-hit again.",
        "E's one-stack poison DoT refreshes on every attack rather than "
        "stacking (wiki note).",
        "It integrates over the fight's swing timeline, so the last "
        "attack's full 4 seconds of ticks count.",
        "Only basic attacks poison; Blinding Dart does not.",
        "The shroom slow, 30/40/50% by R rank for 4 seconds, is "
        "crowd-control utility the fight model does not price.",
        "The shroom reveal is vision utility the fight model does not price.",
        "Trap placement, arm time, trigger radius and the shroom's 6-HP "
        "trap health bar are state outside the damage model.",
    ]
)
OPTIONS.append(
    {
        "key": "r_shrooms",
        "type": "int",
        "default": 1,
        "min": 1,
        "max": 5,
        "label": "Shroom detonations (Noxious Trap)",
        "rotation": {"role": "self_state", "slot": "R"},
    }
)
ASSUMPTIONS.extend(
    [
        "W (Move Quick) deals no damage; its ACTIVE grant is "
        "24/32/40/48/56% move speed for 3s.",
        "W's grant is published as a move_speed_percent stat buff, "
        "time-weighted by buff_window_share over that window.",
        "A stat_buff is one scalar for the whole fight, so an unweighted "
        "term would read the same at 5s and at 30s.",
        "The 3-second window is cached PROSE, not an atom: the slot's one "
        "timing.active_duration atom reads 5.0.",
        "That atom is the PASSIVE's idle condition, not the cast's window.",
        "The window is a HARDCODED module constant, the Udyr-E / "
        "Singed-R cached-prose boundary.",
        "W's passive branch is withheld: its 5s-undamaged condition is a "
        "state a fight never enters.",
        "Move-speed-reading item passives (Swiftmarch's adaptive force) "
        "resolve from the build's stats before any cast.",
        "They do not grow with the buff, the same fight-start boundary "
        "every stat_buff has.",
        "P (Guerrilla Warfare) stays out_of_scope, NOT no_damage: the Olaf-R rule.",
        "Element of Surprise grants 20/40/60/80% (based on level) bonus "
        "attack speed for 5s on breaking stealth.",
        "That is a real sourced steroid that would change damage.",
        "It is withheld because the stealth's 1.5s-idle entry condition "
        "is a state the fight model never enters.",
        "The cache carries no leveling row for the magnitude: wiki prose "
        "and the game binary only.",
    ]
)
MODULE_COVERAGE = coverage(no_damage="W", out_of_scope="P")
