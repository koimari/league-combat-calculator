from functools import partial
from typing import Any

from ..ability_spec import DamagePart
from ..binary_roots import data_value, spell_object
from ..damage_event_row import event_damage as _row_damage
from ..healing_helpers import HealAnchor, heal_from_damage
from .engine import SlotCtx
from .healing_contract import SelfHealCtx, self_healing_rule
from .module_helpers import ranked_slot
from .packet_module import build_packet_module
from .shared_mechanics import innate_zero_row
from .slot_cc import CC_PER_PART
from .slot_control import with_control
from .slot_entries import damage_entry
from .slot_extract import ability_name, extract_cooldown, extract_named, extract_value

_MORGANA_W_SPELL = spell_object("Morgana", "MorganaW")
_W_TICK_INTERVAL = data_value(_MORGANA_W_SPELL, "TickRate")
_W_DURATION = data_value(_MORGANA_W_SPELL, "WDuration")
_W_TICKS = int(_W_DURATION / _W_TICK_INTERVAL)
_R_TETHER_SECONDS = data_value(spell_object("Morgana", "MorganaR"), "ChainDuration")

@ranked_slot
def _tormented_shadow(ctx: SlotCtx, ability: dict[str, Any], rank: int) -> dict[str, Any] | None:

    per_tick = extract_named(ability, "Maximum Damage Per Tick", rank, ctx.stats, ctx.target)
    entry = damage_entry(ability_name(ability), rank, extract_cooldown(ability, rank), per_tick * _W_TICKS, "magic",)
    entry["parts"] = (DamagePart("magic", per_tick, count=_W_TICKS, time_offset=0.0, hit_interval=_W_TICK_INTERVAL,),)
    entry["dot_duration"] = _W_DURATION
    entry["detail"] = (
        f"{_W_TICKS} sourced {_W_TICK_INTERVAL:g}s-interval ticks "
        f"(Maximum Damage Per Tick x{_W_TICKS} == Maximum Total Damage)"
    )
    return entry

@ranked_slot
def _soul_shackles(ctx: SlotCtx, ability: dict[str, Any], rank: int) -> dict[str, Any] | None:

    initial = extract_named(ability, "Magic Damage", rank, ctx.stats, ctx.target)
    entry = damage_entry(ability_name(ability), rank, extract_cooldown(ability, rank), initial * 2, "magic",)
    entry["parts"] = (
        DamagePart("magic", initial, time_offset=0.0, cc_kind="slow",),
        DamagePart(
            "magic",
            initial,
            time_offset=_R_TETHER_SECONDS,
            cc_kind="stun",
            cc_duration=extract_value(ability, "Stun Duration", rank),
        ),
    )
    entry["cc_reviewed"] = True
    entry["dot_duration"] = _R_TETHER_SECONDS
    entry["detail"] = (
        f"initial hit + the same {initial:.6g} magic damage at the "
        f"{_R_TETHER_SECONDS:g}s tether break (Magic Damage x2 == "
        "Total Magic Damage)"
    )
    return entry

def _soul_siphon(ctx: SlotCtx) -> dict[str, Any] | None:
    return innate_zero_row(
        ctx,
        detail=(
            "Soul Siphon heals Morgana for 18% of the post-mitigation "
            "damage dealt by her abilities (authored by this module's "
            "derive_self_healing rule); the passive "
            "itself deals no enemy damage."
        ),
    )

PACKET_SHA256 = "5cc8fcb312de2d1d31c8b63157dac32a85424fa0decca7a8f1ac4ac94d689a9d"

MODULE_CC = {"Q": "root", "W": "none", "R": CC_PER_PART, "P": "none", "E": "none"}

parse_abilities, SLOTS, ASSUMPTIONS, SOURCES, OPTIONS = build_packet_module(
    "Morgana",
    PACKET_SHA256,
    single_hit_slots=frozenset({"Q"}),
    slot_parsers={"W": _tormented_shadow, "R": _soul_shackles, "P": _soul_siphon},
    slot_wrappers={"Q": partial(with_control, duration_attr="Root Duration")},
    cc_kinds=MODULE_CC,
)

COVERAGE_CHANNELS = {"P": ("self_healing_rule",)}

def derive_self_healing(ctx: SelfHealCtx) -> list[dict[str, Any]]:
    healing: list[dict] = []
    for payment in ctx.payments(HealAnchor.DAMAGING_HIT, lambda source: source in {"Q", "W", "R"}):
        heal_from_damage(healing, payment.event, 0.18 * max(0.0, _row_damage(payment.event)), "Soul Siphon",)
    return healing

SELF_HEALING_RULE = self_healing_rule("Morgana")(derive_self_healing)
