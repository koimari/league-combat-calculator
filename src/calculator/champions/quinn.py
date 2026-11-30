from typing import Any

from .engine import BUFF, SlotCtx
from .module_helpers import innate_on_hit, ranked_slot, steroid_entry
from .packet_module import build_packet_module
from .slot_extract import extract_value

PACKET_SHA256 = "a88925854e27a0548631207e5f283df6a0a369c6249f4ded272801230c801852"

_harrier = innate_on_hit("Bonus Physical Damage", "physical")


@ranked_slot
def _heightened_senses(_ctx: SlotCtx, ability: dict[str, Any], rank: int) -> dict[str, Any] | None:

    bonus_as = extract_value(ability, "Bonus Attack Speed", rank)
    movement = extract_value(ability, "Bonus Movement Speed", rank)
    return steroid_entry(
        ability,
        rank,
        {"bonus_attack_speed": bonus_as},
        (
            f"+{bonus_as:g}% bonus attack speed for 2s per Harrier auto — the "
            "same auto stream P prices keeps it refreshed; the row's "
            f"+{movement:g}% bonus movement speed has no stat_buff key"
        ),
        innate_grant=True,
    )


_heightened_senses.phase = BUFF

MODULE_CC = {"Q": "none", "E": "knockback", "R": "none", "P": "none", "W": "none"}

parse_abilities, SLOTS, ASSUMPTIONS, SOURCES, OPTIONS = build_packet_module(
    "Quinn",
    PACKET_SHA256,
    single_hit_slots=frozenset({"Q", "E", "R"}),
    slot_parsers={"P": _harrier, "W": _heightened_senses},
    cc_kinds=MODULE_CC,
)
