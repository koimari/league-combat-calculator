from typing import Any

from ..ability_atoms import (AbilityAtomQuery, ranked_ability_atom_value, required_ability_atom,)
from ..ability_spec import DamagePart
from ..binary_roots import data_value, spell_object
from .cast_echo import CastEcho
from .engine import ONHIT, SlotCtx
from .module_helpers import ability_slot, buff_window_share, ranked_slot
from .packet_module import build_packet_module
from .shared_option_keys import SERAPHINE_ALREADY_SHIELDED
from .slot_control import with_control
from .slot_entries import damage_entry, on_hit_entry
from .slot_extract import ability_name, extract_cooldown, extract_named

PACKET_SHA256 = "f0a371bec307e04499165e0b091f2917ee8127cd28815549bb69cb57cbfc7b43"

_MAX_NOTES = 4

_SERAPHINE_Q_SPELL = spell_object("Seraphine", "SeraphineQ")
_SERAPHINE_W_SPELL = spell_object("Seraphine", "SeraphineW")
_Q_MISSING_HEALTH_MAX_BONUS = data_value(_SERAPHINE_Q_SPELL, "DamageAmp") / 100.0
_W_MOVE_SPEED_PERCENT = data_value(_SERAPHINE_W_SPELL, "WMSBonus") * 100.0
_W_MOVE_SPEED_PER_100_AP = data_value(_SERAPHINE_W_SPELL, "WMSBonusAPRatio") * 10000.0

_NOTE_CAP = 4

_W_WINDOW_SOURCE = "Seraphine.W[0].effects[0].description"

@ability_slot()
def _stage_presence(ctx: SlotCtx, ability: dict[str, Any]) -> dict[str, Any] | None:
    per_note = extract_named(ability, "Bonus Magic Damage", ctx.level, ctx.stats, ctx.target, level=ctx.level)
    if per_note <= 0:
        return None
    notes = min(max(0, int(ctx.option("p_notes"))), _NOTE_CAP)
    entry = on_hit_entry(ability_name(ability), per_note * notes, "magic")
    entry["on_hit"]["max_procs"] = 1 if notes else 0
    entry["detail"] = (
        f"{notes} Note(s) of {per_note:.2f} bonus magic damage each "
        "(4 : 27.47 based on level + 4% AP) on one empowered attack; Notes "
        "from allies (reduced by 75%) are unpriced"
    )
    return entry

_stage_presence.phase = ONHIT

def _w_window_seconds(ctx: SlotCtx) -> float:
    champion_data = {"name": ctx.champion_name, "abilities": ctx.abilities}
    atom = required_ability_atom(
        ctx.champion_name,
        champion_data,
        "W",
        query=AbilityAtomQuery(source=_W_WINDOW_SOURCE, behavior="timing", evidence_prefix="active duration@",),
    )
    if [str(unit).strip().lower() for unit in atom["units"]] != ["s"]:
        raise ValueError("Seraphine W active-duration atom must use seconds")
    return ranked_ability_atom_value(atom, 1, source=_W_WINDOW_SOURCE)

def _surround_sound(packet_w):
    def parse(ctx: SlotCtx) -> dict[str, Any] | None:
        entry = packet_w(ctx)
        if entry is None:
            return None
        granted = _W_MOVE_SPEED_PERCENT + _W_MOVE_SPEED_PER_100_AP * (ctx.stat("ability_power") / 100.0)
        window = _w_window_seconds(ctx)
        published = granted * buff_window_share(ctx, window)
        entry["stat_buff"] = {"move_speed_percent": published}
        entry["detail"] = (
            f"Shield only, priced by the ally-support scanner. The cast's "
            f"own {_W_MOVE_SPEED_PERCENT:g}% "
            f"(+ {_W_MOVE_SPEED_PER_100_AP:g}% per 100 AP) grant "
            f"({granted:g}% at this build, {published:g}% over the fight "
            f"window at the sourced {window:g}s) is published as a "
            "move_speed_percent stat buff, a term in the shared "
            "movement-speed fold; its decay, its 2-stack rule and the "
            "ally half of the grant are state."
        )
        return entry

    return parse

@ranked_slot
def _high_note(ctx: SlotCtx, ability: dict[str, Any], rank: int) -> dict[str, Any] | None:
    base = extract_named(ability, "Magic Damage", rank, ctx.stats, ctx.target)
    maximum = extract_named(ability, "Maximum Enhanced Damage", rank, ctx.stats, ctx.target)
    entry = damage_entry(ability_name(ability), rank, extract_cooldown(ability, rank), base, "magic",)
    entry["parts"] = (
        DamagePart("magic", base, time_offset=0.0),
        DamagePart(
            "magic",
            hp_scaled_damage=lambda missing, *, base=base: base
            * _Q_MISSING_HEALTH_MAX_BONUS
            * max(0.0, min(1.0, missing)),
            time_offset=0.0,
        ),
    )
    entry["detail"] = (
        f"flat {base:g} + up to {_Q_MISSING_HEALTH_MAX_BONUS * 100:g}% of "
        f"base ({maximum:g} at full missing health, the cached Maximum "
        "Enhanced Damage row) scaled by the target's live missing-health "
        "ratio"
    )
    entry["event_order_certified"] = "single_hit"
    return entry

MODULE_CC = {"Q": "none", "E": "slow", "R": "charm", "P": "none", "W": "none"}

parse_abilities, SLOTS, ASSUMPTIONS, SOURCES, OPTIONS = build_packet_module(
    "Seraphine",
    PACKET_SHA256,
    single_hit_slots=frozenset({"E", "R"}),
    slot_parsers={"Q": _high_note, "P": _stage_presence},
    slot_wrappers={
        "E": lambda parser: with_control(parser, duration_attr="Disable Duration"),
        "R": lambda parser: with_control(parser, duration_attr="Disable Duration"),
        "W": _surround_sound,
    },
    cc_kinds=MODULE_CC,
)

CAST_ORDER = ("R", "E", "Q", "W")

CAST_ECHO = CastEcho(
    slots=("Q", "W", "E"),
    stacks_to_echo=2,
    starts_full=True,
    delay_seconds=0.033,
    regrades=(("E", "slow", "root"),),
    immobilized_regrades=(("E", "slow", "stun"),),
)
