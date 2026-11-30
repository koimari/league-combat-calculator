import math
from typing import Any

from ..ability_prose import extract_description_duration
from ..ability_spec import DamagePart
from ..binary_roots import data_value, spell_object
from .engine import ONHIT, SlotCtx
from .module_helpers import ability_slot
from .packet_module import build_packet_module
from .slot_entries import attach_self_shield, on_hit_entry
from .slot_extract import extract_named, find_named_leveling, sum_modifiers

PACKET_SHA256 = "02fdfcd1fd65f629f446626879f993ab3308ec7eefb4e974ab8f4a026f43dd15"

_PERSONAL_SPACE_SHIELD_DURATION_SECONDS = data_value(spell_object("Vex", "VexW"), "ShieldDuration")

def _personal_space(packet_w):
    def parse(ctx: SlotCtx) -> dict[str, Any] | None:
        entry = packet_w(ctx)
        rank = int(entry.get("rank", 0) or 0) if entry is not None else 0
        if entry is None or rank < 1:
            return entry
        shield = extract_named(ctx.ability(), "Shield Strength", rank, ctx.stats, ctx.target)
        return attach_self_shield(
            entry,
            amount=shield,
            duration=_PERSONAL_SPACE_SHIELD_DURATION_SECONDS,
            source=entry.get("name", "Personal Space"),
            detail=(f"W also shields Vex for {shield:g} for " f"{_PERSONAL_SPACE_SHIELD_DURATION_SECONDS:g}s (self)"),
        )

    return parse

_R_MARK_EFFECT_INDEX = 1

_R_RECAST_DELAY_SECONDS = 0.5

def _shadow_surge(packet_r):
    def parse(ctx: SlotCtx) -> dict[str, Any] | None:
        entry = packet_r(ctx)
        ranked = ctx.ranked("R", 0)
        if entry is None or ranked is None:
            return entry
        ability, rank = ranked
        window = extract_description_duration(ability, _R_MARK_EFFECT_INDEX)
        if window is None or window < _R_RECAST_DELAY_SECONDS:
            raise ValueError(
                "Vex R: the cached Shadow Surge effect "
                f"{_R_MARK_EFFECT_INDEX} states no mark window holding the "
                f"{_R_RECAST_DELAY_SECONDS:g}s recast, so the consume has no "
                "sourced instant"
            )
        surge = extract_named(ability, "Magic Damage", rank, ctx.stats, ctx.target)
        recast_row = find_named_leveling(ability, "Magic Damage", 1)
        recast = (sum_modifiers(recast_row, rank, ctx.stats, ctx.target) if recast_row is not None else 0.0)
        total = extract_named(ability, "Total Magic Damage", rank, ctx.stats, ctx.target)
        if not math.isclose(surge + recast, total, rel_tol=1e-9, abs_tol=1e-6):
            raise ValueError(
                f"Vex R: the Shadow's {surge:g} and the recast's {recast:g} "
                f"do not compose the cached Total Magic Damage {total:g}"
            )
        entry["parts"] = (DamagePart("magic", surge, time_offset=0.0), DamagePart("magic", recast, time_offset=_R_RECAST_DELAY_SECONDS),)
        entry["detail"] = (
            f"Shadow's hit {surge:g}, then the recast consume {recast:g} "
            f"{_R_RECAST_DELAY_SECONDS:g}s later, inside the cached "
            f"{window:g}s mark"
        )
        return entry

    return parse

@ability_slot()
def _gloom_detonation(ctx: SlotCtx, ability: dict[str, Any]) -> dict[str, Any] | None:
    detonations = max(0, int(ctx.option("p_gloom_detonations")))
    if detonations <= 0:
        return None
    per_hit = extract_named(ability, "Bonus Magic Damage", ctx.level, ctx.stats, ctx.target)
    if per_hit <= 0:
        return None
    entry = on_hit_entry("Doom 'n Gloom (Gloom Detonation)", per_hit, "magic",)
    entry["on_hit"]["max_procs"] = detonations
    entry["detail"] = (
        f"{detonations} Gloom detonation(s) of {per_hit:g} bonus magic "
        "damage (40:162.94 by level + 25% AP), each riding one basic "
        "attack against the marked enemy"
    )
    return entry

_gloom_detonation.phase = ONHIT

MODULE_CC = {"P": "none", "Q": "none", "W": "none", "E": "slow", "R": "none"}

parse_abilities, SLOTS, ASSUMPTIONS, SOURCES, OPTIONS = build_packet_module(
    "Vex",
    PACKET_SHA256,
    single_hit_slots=frozenset({"E", "Q", "W"}),
    slot_parsers={"P": _gloom_detonation},
    slot_wrappers={"R": _shadow_surge, "W": _personal_space},
    cc_kinds=MODULE_CC,
)
