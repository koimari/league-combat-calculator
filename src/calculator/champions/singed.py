from typing import Any

from ..binary_roots import data_value, spell_object
from .contract_vocabulary import coverage
from .engine import BUFF, SlotCtx
from .module_helpers import buff_window_share, ranked_slot, steroid_entry
from .packet_module import build_packet_module
from .slot_extract import extract_value

PACKET_SHA256 = "d6e04f1cd92d4f7ddd569c7ba4bb306cdd06c18e230c7ed2a57ef89ba45b3c9c"

_R_DURATION_SECONDS = data_value(spell_object("Singed", "InsanityPotion"), "Duration")

_INSANITY_POTION_STATS = ("ability_power", "armor", "magic_resistance", "move_speed_flat",)

@ranked_slot
def _insanity_potion(ctx: SlotCtx, ability: dict[str, Any], rank: int) -> dict[str, Any] | None:

    granted = extract_value(ability, "Bonus Stats", rank)
    bonus = granted * buff_window_share(ctx, _R_DURATION_SECONDS)
    ctx.stats["ability_power"] = ctx.stat("ability_power") + bonus
    return steroid_entry(
        ability,
        rank,
        dict.fromkeys(_INSANITY_POTION_STATS, bonus),
        (
            f"+{granted:g} ability power, armour, magic resistance and movement "
            f"speed for {_R_DURATION_SECONDS:g}s ({bonus:g} over the fight "
            "window); the same row's health/mana regeneration has no stat_buff "
            "key, and its Grievous Wounds is an enemy-healing effect the "
            "one-pair fight cannot apply"
        ),
        dmg_type="magic",
    )

_insanity_potion.phase = BUFF

MODULE_CC = {"Q": "none", "E": "airborne", "P": "none", "W": "slow", "R": "none"}

parse_abilities, SLOTS, ASSUMPTIONS, SOURCES, OPTIONS = build_packet_module(
    "Singed",
    PACKET_SHA256,
    single_hit_slots=frozenset({"Q", "E"}),
    slot_parsers={"R": _insanity_potion},
    cc_kinds=MODULE_CC,
)

MODULE_COVERAGE = coverage(no_damage="PW")
