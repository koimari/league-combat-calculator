from typing import Any

from ..ability_spec import DamagePart
from ..binary_roots import (calculation_coefficient, data_value, data_value_at_rank, spell_object,)
from .contract_vocabulary import coverage
from .engine import SlotCtx
from .module_helpers import named_damage, ranked_slot
from .packet_module import build_packet_module
from .shared_mechanics import with_self_shield
from .slot_control import with_control
from .slot_entries import damage_entry
from .slot_extract import ability_name, extract_cooldown, extract_named

PACKET_SHA256 = "ff30f30c58b8eda283a6c9556bf529b98ad0e3b00ae545f8019356d6b7c75acb"

_NEEKO_Q_SPELL = spell_object("Neeko", "NeekoQ")
_Q_BLOOM_DELAY = data_value(_NEEKO_Q_SPELL, "RepeatDelay")

_NEEKO_R_SPELL = spell_object("Neeko", "NeekoR")
_R_SHIELD_AMOUNT = tuple(data_value_at_rank(_NEEKO_R_SPELL, "ShieldAmount", index) for index in (1, 3, 5))
_R_SHIELD_PER_CHAMPION = tuple(data_value_at_rank(_NEEKO_R_SPELL, "ShieldPerChampion", rank) for rank in range(1, 4))
_R_SHIELD_AP_RATIO = calculation_coefficient(_NEEKO_R_SPELL, "BaseShield")
_R_SHIELD_PER_CHAMPION_AP_RATIO = calculation_coefficient(_NEEKO_R_SPELL, "ShieldMultiplier")
_R_SHIELD_DURATION = data_value_at_rank(_NEEKO_R_SPELL, "ShieldDuration", 1)

@ranked_slot
def _blooming_burst(ctx: SlotCtx, ability: dict[str, Any], rank: int) -> dict[str, Any] | None:
    initial = extract_named(ability, "Initial Magic Damage", rank, ctx.stats, ctx.target)
    subsequent = extract_named(ability, "Subsequent Magic Damage", rank, ctx.stats, ctx.target)
    total = initial + 2 * subsequent
    entry = damage_entry(ability_name(ability), rank, extract_cooldown(ability, rank), total, "magic",)
    entry["parts"] = (
        DamagePart("magic", amount=initial, time_offset=0.0),
        DamagePart("magic", amount=subsequent, count=2, time_offset=_Q_BLOOM_DELAY, hit_interval=_Q_BLOOM_DELAY,),
    )
    entry["dot_duration"] = 2 * _Q_BLOOM_DELAY
    entry["detail"] = (
        f"initial {initial:g} + 2 re-blooms of {subsequent:g} "
        f"({_Q_BLOOM_DELAY:g}s apart; the burst hits a champion, so both re-blooms fire)"
    )
    return entry

def _r_shield_rows(ctx: SlotCtx) -> tuple[float, float]:
    index = min(max(ctx.rank_for("R"), 1), 3) - 1
    return _R_SHIELD_AMOUNT[index], _R_SHIELD_PER_CHAMPION[index]

def _r_shield(ctx: SlotCtx) -> float:
    flat, per_champion = _r_shield_rows(ctx)
    ap = float(ctx.stat("ability_power") or 0.0)
    ratio = _R_SHIELD_AP_RATIO + _R_SHIELD_PER_CHAMPION_AP_RATIO
    return flat + per_champion + ap * ratio

def _r_shield_detail(ctx: SlotCtx, _shield: float) -> str:
    flat, per_champion = _r_shield_rows(ctx)
    return (f"game-file R shield: {flat:g} + " f"{per_champion:g} (1 nearby enemy " "champion) + 115% AP for 2s")

_pop_blossom = with_self_shield(
    named_damage("Magic Damage", "magic"),
    shield=_r_shield,
    window=_R_SHIELD_DURATION,
    source="Pop Blossom",
    detail=_r_shield_detail,
)

MODULE_CC = {"Q": "none", "W": "none", "E": "root", "R": "stun", "P": "none"}

parse_abilities, SLOTS, ASSUMPTIONS, SOURCES, OPTIONS = build_packet_module(
    "Neeko",
    PACKET_SHA256,
    single_hit_slots=frozenset({"W", "E"}),
    slot_parsers={"Q": _blooming_burst, "R": _pop_blossom},
    slot_wrappers={"E": lambda parser: with_control(parser, duration_attr="Root Duration")},
    cc_kinds=MODULE_CC,
)

MODULE_COVERAGE = coverage(no_damage="P")
