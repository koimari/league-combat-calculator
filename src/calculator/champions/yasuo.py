from __future__ import annotations

import re
from typing import Any

from ..ability_prose import CachedSentence, extract_description_duration
from ..ability_spec import DamagePart
from .contract_vocabulary import REQUIRED_CHAMPION_SLOTS, coverage
from .engine import SlotCtx
from .module_helpers import ability_slot, no_damage, ranked_slot
from .packet_module import build_packet_module
from .shared_option_keys import (GATHERING_STORM_OPTION, W_BLOCKED_EVENT_IDS, W_BLOCKED_SKILLSHOTS, W_WINDOW,)
from .slot_cc import CC_PER_PART
from .slot_entries import damage_entry
from .slot_extract import ability_name, extract_cooldown, extract_named
from .yasuo_yone import (crit_conversion_certification, crit_conversion_payload, gathering_storm_thrust,)

PACKET_SHA256 = "94e34c2bf9df12ee71c952261d6c8ca2d69773f4e5eb2fc218cd944bada606ac"

CERTIFIED_CONSTANTS, ATOM_IDS = crit_conversion_certification("f375a24fbf0555e1")
certified_constants, atom_ids = CERTIFIED_CONSTANTS, ATOM_IDS

@ability_slot()
def _way_of_the_wanderer(ctx: SlotCtx, ability: dict[str, Any]) -> dict[str, Any] | None:
    shield = extract_named(ability, "Bonus Damage", ctx.level, ctx.stats, ctx.target)
    entry = no_damage(
        ctx,
        name=ability_name(ability),
        reason=(
            f"Flow reaches 100 stacks (5900/5250/4600 units by level) to "
            f"grant a {shield:.2f} shield for 1s.  Intent: "
            "total crit chance doubled (capped at 100%), crits deal 90% of "
            "the normal crit damage, and excess crit chance converts to "
            "bonus AD (0.5 per 1%) — applied by the fight engine to autos "
            "and Steel Tempest's crit-eligible AD portion."
        ),
    )
    entry["crit_modifier"] = crit_conversion_payload()
    entry["certified_constants"] = dict(CERTIFIED_CONSTANTS)
    entry["atom_ids"] = dict(ATOM_IDS)
    return entry

_steel_tempest = gathering_storm_thrust("Yasuo")

def _wind_wall(ctx: SlotCtx) -> dict[str, Any] | None:
    ability = ctx.ability()
    rank = ctx.rank_for()
    if ability is None or rank < 1:
        return None
    active = bool(ctx.option(W_WINDOW.active))
    duration = extract_description_duration(ability)
    if duration is None:
        return None
    selected_duration = float(ctx.option(W_WINDOW.active_seconds) or 0.0)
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
            "kind": "yasuo_wind_wall",
            "active": active,
            "duration": duration if active else 0.0,
            "blocked_sources": list(ctx.option(W_BLOCKED_SKILLSHOTS)),
        },
        "detail": ("Wind Wall destroys selected marked projectiles during the " f"active window. Source duration: {duration:g}s."),
    }

def _per_target_lockout(ability: dict[str, Any], rank: int) -> float:
    raw = str(ability.get("onTargetCdStatic") or "")
    parts = [p.strip() for p in raw.split("/") if p.strip()]
    if parts:
        return float(parts[min(max(rank - 1, 0), len(parts) - 1)])
    return float(extract_cooldown(ability, rank) or 0.5)

_RIDE_THE_WIND = CachedSentence(
    re.compile(r"generates a stack of Ride the Wind for (?P<seconds>\d+(?:\.\d+)?) seconds" r"[^.]*?stacks up to (?P<stacks>\d+) times"),
    missing=("Yasuo E: the cached entry no longer states Ride the Wind's stack " "life and cap ('for N seconds ... stacks up to N times')"),
)

@ranked_slot
def _sweeping_blade(ctx: SlotCtx, ability: dict[str, Any], rank: int) -> dict[str, Any] | None:
    requested = ctx.options.get("e_stacks")
    stack_seconds, max_stacks = _RIDE_THE_WIND.stack_terms(ability)
    stacks = min(max(int(requested), 0), max_stacks) if requested is not None else 0
    base = extract_named(ability, "Magic Damage", rank, ctx.stats, ctx.target)
    per_stack = extract_named(ability, "Bonus Damage per Stack", rank, ctx.stats, ctx.target)
    total = base + stacks * per_stack
    lockout = _per_target_lockout(ability, rank)
    entry = damage_entry(ability_name(ability), rank, lockout, total, "magic",)
    if requested is None:
        entry["parts"] = (DamagePart("magic", total, stack_scaled_damage=lambda level: base + level * per_stack,),)
        entry["stack_window"] = {
            "arming_slots": ("E",),
            "max_stacks": max_stacks,
            "hits_required": max_stacks,
            "stacks_from_ability_hits": True,
            "stack_seconds": stack_seconds,
            "armed_at_start": False,
            "requested": False,
        }
    else:
        entry["parts"] = (DamagePart("magic", total),)
    entry["event_order_certified"] = "single_hit"
    entry["detail"] = (
        (
            f"Ride the Wind: base {base:.2f} + {per_stack:.2f} per stack, up "
            f"to {max_stacks}; each dash that lands stacks the next one, and "
            "the fight counts them. Single-target cast rate: one dash per "
            f"{lockout:g}s per-target lockout."
        )
        if requested is None
        else (
            f"Ride the Wind {stacks}/{max_stacks} stacks: base {base:.2f} + "
            f"{stacks} x per-stack bonus {per_stack:.2f} = {total:.2f}; at "
            f"{max_stacks} stacks this equals the wiki Total Combined Damage. "
            f"Single-target cast rate: one dash per {lockout:g}s per-target "
            "lockout."
        )
    )
    return entry

MODULE_CC = {"Q": CC_PER_PART, "E": "none", "R": "knockup", "P": "none", "W": "none"}

parse_abilities, SLOTS, ASSUMPTIONS, SOURCES, OPTIONS = build_packet_module(
    "Yasuo",
    PACKET_SHA256,
    assumption_overrides=(
        "Q3 (Gathering Storm at 2 stacks) deals the same sourced damage as a normal "
        "Q.",
        "Its 0.9s knock-up is an authored control interval on the cast's parts.",
        "E (Sweeping Blade) prices Ride the Wind stacks: base + N x per-stack bonus, "
        "capped at 4 stacks.",
        "That equals the wiki Total Combined Damage row.",
        "P (Way of the Wanderer) Intent doubles total crit chance, capped at 100%.",
        "Crits deal 90% of normal crit damage, and excess crit chance converts to 0.5 "
        "bonus AD per 1%.",
        "The fight engine applies it to autos and Steel Tempest's crit-eligible AD "
        "part.",
        "The Flow shield stays state, with no enemy damage.",
        "Q (Steel Tempest) splits the flat 20-120 base, which never crits, from the "
        "105% AD portion.",
        "That portion crits at the converted crit stats: cached 'damage based on its "
        "AD ratio can crit'.",
        "W (Wind Wall) uses the cached active-duration value as a selected "
        "projectile-defense window.",
        "The scenario can name source slots or specific event ids "
        "(w_blocked_event_ids).",
        "Empty lists mean every marked projectile.",
        "Event ids are positional per scenario ('attacker:defender:index').",
        "Build, rank or roster changes renumber them.",
        "An id that never matches is reported on the survival receipt as "
        "blocked_event_ids_unmatched.",
        "R (Last Breath) keeps the reviewed packet pricing.",
    ),
    single_hit_slots=frozenset({"R"}),
    slot_parsers={"P": _way_of_the_wanderer, "Q": _steel_tempest, "W": _wind_wall, "E": _sweeping_blade},
    slot_order=REQUIRED_CHAMPION_SLOTS,
    cc_kinds=MODULE_CC,
)

MODULE_COVERAGE = coverage(no_damage="PW")
