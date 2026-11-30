from typing import Any

from ..binary_roots import data_value, spell_object
from .contract_vocabulary import coverage
from .engine import SlotCtx
from .packet_module import build_packet_module, first_plus_repeats_parser
from .shared_mechanics import per_level_row
from .slot_control import with_control_event
from .slot_entries import attach_self_shield
from .slot_extract import extract_named

_Q_SHIELD_DURATION_SECONDS = data_value(spell_object("Viktor", "ViktorQ"), "BuffDuration")

PACKET_SHA256 = "542116107f7a930a0dbae3ed0dfb602d84d0b90cb6bf86f2b4832bae1c8ad13f"

def _siphon_shield(ctx: SlotCtx) -> float:
    return per_level_row(ctx, "Bonus Damage", champion="Viktor", stop="Viktor Q shield leveling row is unavailable",)

def _siphon_power(packet_q):
    def parse(ctx: SlotCtx) -> dict[str, Any] | None:
        entry = packet_q(ctx)
        rank = int(entry.get("rank", 0) or 0) if entry is not None else 0
        if entry is None or rank < 1:
            return entry
        shield = _siphon_shield(ctx)
        entry = attach_self_shield(
            entry,
            amount=shield,
            duration=_Q_SHIELD_DURATION_SECONDS,
            source=entry.get("name", "Siphon Power"),
            detail=(
                f"Q also shields Viktor for {shield:g} for "
                f"{_Q_SHIELD_DURATION_SECONDS:g}s (self); the Discharge "
                "empowered next basic attack is priced as a one-application "
                "on-hit"
            ),
        )
        if bool(ctx.option("q_discharge")):
            ability = ctx.ability()
            discharge = extract_named(ability, "Modified Magic Damage", rank, ctx.stats, ctx.target)
            entry["on_hit"] = {
                "name": "Siphon Power (Discharge)",
                "damage_per_hit": discharge,
                "damage_type": "magic",
                "max_procs": 1,
                "detail": (
                    "Discharge empowered next basic attack within the 4-second "
                    "window (Modified Magic Damage 20 : 120 by rank + 100% AD "
                    "+ 50% AP)"
                ),
            }
        return entry

    return parse

MODULE_CC = {"Q": "none", "W": "slow", "E": "none", "R": "none", "P": "none"}

parse_abilities, SLOTS, ASSUMPTIONS, SOURCES, OPTIONS = build_packet_module(
    "Viktor",
    PACKET_SHA256,
    assumption_overrides=(
        "Arcane Storm prices the impact plus the full 6.5-second storm.",
        "That is Magic Damage + 6 x Magic Damage Per Tick == Total Magic Damage.",
    ),
    single_hit_slots=frozenset({"E", "Q"}),
    slot_parsers={
        "R": first_plus_repeats_parser(
            first_attr="Magic Damage",
            repeat_attr="Magic Damage Per Tick",
            repeats=6,
            time_offset=1.0,
            hit_interval=1.0,
            dot_duration=6.5,
        )
    },
    slot_wrappers={"Q": _siphon_power, "W": lambda parser: with_control_event(parser, duration_source="prose", magnitude_attr="Slow",)},
    cc_kinds=MODULE_CC,
)

OPTIONS.append(
    {
        "key": "q_discharge",
        "type": "bool",
        "default": True,
        "label": "Q Discharge empowered next basic attack",
        "rotation": {"role": "self_state", "slot": "Q"},
    }
)
MODULE_COVERAGE = coverage(out_of_scope="P", no_damage="W")
