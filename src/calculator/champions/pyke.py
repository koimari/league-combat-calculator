from typing import Any

from ..binary_roots import calculation_coefficient, data_value, spell_object
from ..stat_conversion import BonusHealthConversion
from .contract_vocabulary import coverage
from .engine import SlotCtx
from .module_helpers import ability_slot
from .packet_module import build_packet_module
from .slot_entries import damage_entry
from .slot_extract import (ability_name, extract_cooldown, find_named_leveling, sum_modifiers,)

PACKET_SHA256 = "0c59f6680d5be1482e65394566e4bc1e8e758efcd4d424c85135bf2553a009ea"

MODULE_STAT_CONVERSION = BonusHealthConversion(source="Gift of the Drowned Ones", attack_damage_ratio=1.0 / 14.0,)

_PYKE_R_SPELL = spell_object("Pyke", "PykeR")
_R_REDUCED_DAMAGE = data_value(_PYKE_R_SPELL, "ReducedDamage")
_R_THRESHOLD_BONUS_AD_RATIO = calculation_coefficient(_PYKE_R_SPELL, "RADDamage")
_R_THRESHOLD_PER_LETHALITY = calculation_coefficient(_PYKE_R_SPELL, "RLethalityDamage")
_R_DAMAGE_BONUS_AD_RATIO = _R_THRESHOLD_BONUS_AD_RATIO * _R_REDUCED_DAMAGE
_R_DAMAGE_PER_LETHALITY = _R_THRESHOLD_PER_LETHALITY * _R_REDUCED_DAMAGE

@ability_slot("R")
def _death_from_below(ctx: SlotCtx, ability: dict[str, Any]) -> dict[str, Any] | None:
    level = ctx.level
    if level < 1:
        return None
    damage_leveling = find_named_leveling(ability, "Per-Level Scaling", occurrence=1)
    if damage_leveling is None:
        return None
    damage = sum_modifiers(damage_leveling, level, ctx.stats, ctx.target)
    damage += _R_DAMAGE_BONUS_AD_RATIO * float(ctx.stat("bonus_attack_damage") or 0.0)
    damage += _R_DAMAGE_PER_LETHALITY * float(ctx.stat("lethality") or 0.0)
    entry = damage_entry(
        ability_name(ability),
        level,
        extract_cooldown(ability, ctx.rank_for()),
        damage,
        "physical",
        event_order_certified="single_hit",
    )
    entry["detail"] = (
        "Non-execute damage (50% of the 250 : 550 + "
        f"{_R_THRESHOLD_BONUS_AD_RATIO:.0%} bonus AD + "
        f"{_R_THRESHOLD_PER_LETHALITY:g} per Lethality execute threshold); "
        "champions below the threshold are executed, not damaged."
    )
    return entry

MODULE_CC = {"Q": "pull", "E": "stun", "R": "none", "P": "none", "W": "none"}

parse_abilities, SLOTS, ASSUMPTIONS, SOURCES, OPTIONS = build_packet_module(
    "Pyke",
    PACKET_SHA256,
    single_hit_slots=frozenset({"Q", "E"}),
    slot_parsers={"R": _death_from_below},
    cc_kinds=MODULE_CC,
)

MODULE_COVERAGE = coverage(no_damage="PW")
