from functools import partial
from typing import Any

from ..binary_roots import data_value, spell_object
from ..control_spec import ControlScope
from .engine import BUFF, SlotCtx
from .module_helpers import buff_window_share, ranked_slot, steroid_entry
from .packet_module import build_packet_module
from .slot_control import with_control_event
from .slot_extract import extract_value
from .slotlib import with_item_on_hits

PACKET_SHA256 = "0ce5c515d925ee81726b3430bfa9068b01a64a9901b67361a7f8da766fd561b8"

_W_ENHANCED_SECONDS = data_value(spell_object("Nocturne", "NocturneShroudofDarkness"), "DoubleASDuration")

_E_TETHER_SECONDS = 2.0


def _tether_fear(compiled):
    armed = with_control_event(compiled, duration_attr="Disable Duration", time_offset=_E_TETHER_SECONDS, scope=ControlScope.ONE_TARGET)

    def parse(ctx):
        return armed(ctx) if ctx.option("e_tether_holds") else compiled(ctx)

    parse.phase = getattr(compiled, "phase", None) or armed.phase
    return parse


@ranked_slot
def _shroud_of_darkness(ctx: SlotCtx, ability: dict[str, Any], rank: int) -> dict[str, Any] | None:

    passive_as = extract_value(ability, "Bonus Attack Speed", rank)
    enhanced_as = extract_value(ability, "Enhanced Bonus Attack Speed", rank)
    blocked = bool(ctx.option("w_spellshield_block"))
    share = buff_window_share(ctx, _W_ENHANCED_SECONDS) if blocked else 0.0
    bonus_as = passive_as + (enhanced_as - passive_as) * share
    return steroid_entry(
        ability,
        rank,
        {"bonus_attack_speed": bonus_as},
        (
            f"+{passive_as:g}% bonus attack speed (the passive half, no "
            f"duration); a successful spell-shield block doubles it to "
            f"+{enhanced_as:g}% for {_W_ENHANCED_SECONDS:g}s "
            f"({'armed' if blocked else 'not armed'}: {bonus_as:g}% applied)"
        ),
        innate_grant=True,
    )


_shroud_of_darkness.phase = BUFF

MODULE_CC = {"Q": "none", "E": "fear", "R": "none", "P": "none", "W": "none"}

parse_abilities, SLOTS, ASSUMPTIONS, SOURCES, OPTIONS = build_packet_module(
    "Nocturne",
    PACKET_SHA256,
    packet_tick_fixes={"Unspeakable Horror": {"count": 4, "first_tick": 0.5, "tick_interval": 0.5, "dot_duration": 2.0}},
    single_hit_slots=frozenset({"Q", "R"}),
    slot_parsers={"W": _shroud_of_darkness},
    slot_wrappers={"P": partial(with_item_on_hits, effectiveness=1.0, hits=1, triggers=("on_hit",)), "E": _tether_fear},
    cc_kinds=MODULE_CC,
)
