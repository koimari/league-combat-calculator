import re
from typing import Any

from ..ability_prose import CachedSentence
from ..ability_spec import DamagePart
from .contract_vocabulary import coverage
from .engine import BUFF, SlotCtx, build_parser
from .module_helpers import no_damage_parser, ranked_slot, steroid_entry
from .slot_cc import CC_PER_PART
from .slot_control import with_control
from .slot_entries import damage_entry
from .slot_extract import (extract_cooldown, extract_named, extract_value, find_named_leveling, sum_modifiers,)
from .slotlib import simple_damage

_E_STACK_CAP = CachedSentence(
    re.compile(r"stacking up to (?P<value>\d+) times", re.IGNORECASE),
    missing="Twisted Fate E: the Stacked Deck stack cap is missing",
)

@ranked_slot
def _stacked_deck(ctx: SlotCtx, ability: dict[str, Any], rank: int) -> dict[str, Any] | None:
    period = int(_E_STACK_CAP.value(ability)) + 1
    bonus_as = extract_value(ability, "Bonus Attack Speed", rank)
    per_proc = extract_named(ability, "Bonus Magic Damage", rank, ctx.stats, ctx.target)
    return steroid_entry(
        ability,
        rank,
        {"bonus_attack_speed": bonus_as},
        f"+{bonus_as:g}% bonus attack speed (passive, no duration); every "
        f"{period}th basic attack deals {per_proc:g} bonus magic damage on-hit",
        dmg_type="magic",
        innate_grant=True,
        on_hit={"name": "Stacked Deck (on-hit)", "damage_per_hit": per_proc / period, "damage_type": "magic", "stacks_required": period},
    )

_stacked_deck.phase = BUFF

_CARD_OCCURRENCES = (2, 1, 0)
_CARD_NAMES = ("Gold Card", "Red Card", "Blue Card")
_CARD_CC = ("stun", "slow", "none")

def _card_parser(occurrence: int, name: str, cc_kind: str):
    @ranked_slot
    def parse(ctx: SlotCtx, ability: dict[str, Any], rank: int) -> dict[str, Any] | None:
        leveling = find_named_leveling(ability, "Magic Damage", occurrence)
        if leveling is None:
            return None
        value = sum_modifiers(leveling, rank, ctx.stats, ctx.target)
        entry = damage_entry(name, rank, extract_cooldown(ability, rank), value, "magic")
        entry["parts"] = (DamagePart("magic", value, cc_kind=cc_kind),)
        entry["event_order_certified"] = "single_hit"
        return entry

    parse.phase = "damage"
    return parse

_CARDS = (
    with_control(_card_parser(_CARD_OCCURRENCES[0], _CARD_NAMES[0], _CARD_CC[0]), kind="stun", duration_attr="Stun Duration",),
    _card_parser(_CARD_OCCURRENCES[1], _CARD_NAMES[1], _CARD_CC[1]),
    _card_parser(_CARD_OCCURRENCES[2], _CARD_NAMES[2], _CARD_CC[2]),
)

def _pick_a_card(ctx: SlotCtx) -> dict[str, Any] | None:
    try:
        index = int(ctx.option("w_card"))
    except (TypeError, ValueError):
        index = 0
    index = max(0, min(index, len(_CARDS) - 1))
    return _CARDS[index](ctx)

SLOTS = {
    "P": no_damage_parser("P", "Loaded Dice is a gold/utility passive; no enemy damage.",),
    "Q": simple_damage(attr="Magic Damage", dmg_type="magic", event_order_certified="single_hit"),
    "W": _pick_a_card,
    "E": _stacked_deck,
    "R": no_damage_parser("R", "Destiny reveals and teleports; no enemy damage.",),
}

MODULE_COVERAGE = coverage(no_damage="PR")

MODULE_CC = {"Q": "none", "W": CC_PER_PART, "E": "none", "P": "none", "R": "none"}

parse_abilities = build_parser(SLOTS, "Twisted Fate", cc_kinds=MODULE_CC)
