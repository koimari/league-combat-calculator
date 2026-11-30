from typing import Any

from ..binary_roots import calculation_coefficients, spell_object
from .engine import ONHIT, SlotCtx
from .module_helpers import ability_slot
from .packet_module import build_packet_module
from .slot_entries import on_hit_entry
from .slot_extract import ability_name

_RELL_P_SPELL = spell_object("Rell", "RellP")
(_BREAK_THE_MOLD_ARMOR_RATIO, _BREAK_THE_MOLD_MR_RATIO,) = calculation_coefficients(_RELL_P_SPELL, "OnHitDamage")

PACKET_SHA256 = "c88088e022b4afb695def1471bb4068ad40512c06c50d5a43cd479eebd11445a"

@ability_slot("P")
def _break_the_mold(ctx: SlotCtx, ability: dict[str, Any]) -> dict[str, Any] | None:
    armor = float(ctx.stat("armor"))
    magic_resistance = float(ctx.stat("magic_resistance"))
    per_hit = (_BREAK_THE_MOLD_ARMOR_RATIO * armor + _BREAK_THE_MOLD_MR_RATIO * magic_resistance)
    return on_hit_entry(ability_name(ability), per_hit, "magic")

_break_the_mold.phase = ONHIT

MODULE_CC = {"Q": "stun", "W": "immobilize", "E": "none", "R": "pull", "P": "none"}

parse_abilities, SLOTS, ASSUMPTIONS, SOURCES, OPTIONS = build_packet_module(
    "Rell",
    PACKET_SHA256,
    packet_tick_fixes={"Magnet Storm": {"count": 8, "first_tick": 0.25, "tick_interval": 0.25, "dot_duration": 2.0}},
    single_hit_slots=frozenset({"Q", "W", "E"}),
    slot_parsers={"P": _break_the_mold},
    cc_kinds=MODULE_CC,
)
