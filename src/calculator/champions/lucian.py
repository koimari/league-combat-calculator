from typing import Any

from .contract_vocabulary import coverage
from .engine import SlotCtx
from .module_helpers import ability_slot, at_level, no_damage_slot
from .packet_module import build_packet_module

_LIGHTSLINGER_RATIO_BANDS: tuple[tuple[int, float], ...] = ((13, 0.60), (7, 0.55), (1, 0.50))


@ability_slot("P")
def _lightslinger(ctx: SlotCtx, _passive: dict[str, Any]) -> dict[str, Any] | None:
    return {
        "name": "Lightslinger",
        "damage_type": "physical",
        "total_raw": 0.0,
        "parts": (),
        "double_shot": {"name": "Lightslinger", "ad_ratio": at_level(_LIGHTSLINGER_RATIO_BANDS, ctx.level)},
    }


_relentless_pursuit = no_damage_slot(
    "Active: Lucian dashes in the target direction, resetting his "
    "basic attack timer. Passive: Relentless Pursuit's current "
    "cooldown is reduced by 1s per Lightslinger shot hit (2s "
    "against champions). Pure movement/cooldown-refund state -- "
    "no leveling row and no combat-damage interaction; "
    "corroborated by the game binary's LucianE spell record, "
    "which carries no mSpellCalculations table.",
    name="Relentless Pursuit",
)

PACKET_SHA256 = "3fe0c536a453a203c13c7bb713274cbc217785ea29e4723c090c474b7607b9e6"

MODULE_CC = {"Q": "none", "W": "none", "R": "none", "P": "none", "E": "none"}

parse_abilities, SLOTS, ASSUMPTIONS, SOURCES, OPTIONS = build_packet_module(
    "Lucian",
    PACKET_SHA256,
    packet_tick_fixes={"The Culling": {"count": 22, "first_tick": 0.0, "tick_interval": 0.1364, "dot_duration": 3.0}},
    single_hit_slots=frozenset({"Q", "W"}),
    slot_parsers={"P": _lightslinger, "E": _relentless_pursuit},
    cc_kinds=MODULE_CC,
)

MODULE_COVERAGE = coverage(no_damage="E")
