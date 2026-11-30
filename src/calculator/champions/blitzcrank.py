from typing import Any

from ..ability_spec import DamagePart
from ..binary_roots import data_value, spell_object
from .contract_vocabulary import coverage
from .engine import BUFF, SlotCtx, build_parser
from .module_helpers import ranked_slot
from .shared_mechanics import with_self_shield
from .slot_entries import damage_entry
from .slot_extract import ability_name, extract_cooldown, extract_value, sum_modifiers
from .slotlib import simple_damage

POWER_FIST_TOTAL_AD_RATIO = 1.0
POWER_FIST_AP_RATIO = 0.25
OVERDRIVE_DURATION_SECONDS = data_value(spell_object("Blitzcrank", "Overdrive"), "Duration")
_MANA_BARRIER_SPELL = spell_object("Blitzcrank", "ManaBarrierIcon")
MANA_BARRIER_SHIELD_RATIO = data_value(_MANA_BARRIER_SPELL, "ManaPercent")
MANA_BARRIER_DURATION_SECONDS = data_value(_MANA_BARRIER_SPELL, "ShieldDuration")


@ranked_slot
def _overdrive(ctx: SlotCtx, ability: dict[str, Any], rank: int) -> dict[str, Any] | None:

    bonus_as = extract_value(ability, "Bonus Attack Speed", rank)
    duration = ctx.options.get("fight_duration_seconds")
    if duration and duration > OVERDRIVE_DURATION_SECONDS:
        bonus_as *= OVERDRIVE_DURATION_SECONDS / duration

    entry = damage_entry(ability_name(ability), rank, extract_cooldown(ability, rank), 0.0, "magic")
    entry["stat_buff"] = {"bonus_attack_speed": bonus_as}
    return entry


_overdrive.phase = BUFF


@ranked_slot
def _power_fist(ctx: SlotCtx, ability: dict[str, Any], rank: int) -> dict[str, Any] | None:

    bonus = POWER_FIST_TOTAL_AD_RATIO * ctx.stat("attack_damage") + POWER_FIST_AP_RATIO * ctx.stat("ability_power")

    return {
        "name": ability_name(ability),
        "rank": rank,
        "cooldown": extract_cooldown(ability, rank),
        "damage_type": "physical",
        "total_raw": bonus,
        "parts": (DamagePart("physical", bonus, crit_effectiveness=1.0),),
        "event_order_certified": "single_hit",
        "empowers_next_auto": True,
    }


@ranked_slot
def _static_field(ctx: SlotCtx, ability: dict[str, Any], rank: int) -> dict[str, Any] | None:

    active = None
    for effect in ability.get("effects", []):
        for leveling in effect.get("leveling", []):
            if leveling.get("attribute", "") != "Magic Damage":
                continue
            units = (unit for modifier in leveling.get("modifiers", []) for unit in modifier.get("units", []))
            if any("maximum mana" in unit for unit in units):
                continue
            active = leveling
            break
        if active is not None:
            break

    total = sum_modifiers(active, rank, ctx.stats, ctx.target) if active is not None else 0.0
    return damage_entry(ability_name(ability), rank, extract_cooldown(ability, rank), total, "magic", event_order_certified="single_hit")


ULTIMATE_RECASTS = True

SLOTS = {
    "W": _overdrive,
    "Q": with_self_shield(
        simple_damage(attr="Magic Damage", dmg_type="magic"),
        shield=lambda ctx: MANA_BARRIER_SHIELD_RATIO * ctx.stat("max_mana"),
        window=MANA_BARRIER_DURATION_SECONDS,
        source="Mana Barrier",
        detail=lambda ctx, shield: (
            f"Q carries Mana Barrier's pre-fight shield: {shield:g} "
            f"({MANA_BARRIER_SHIELD_RATIO * 100:g}% of max mana) for up to "
            f"{MANA_BARRIER_DURATION_SECONDS:g}s; the 30%-health trigger "
            "boundary is documented in ASSUMPTIONS"
        ),
    ),
    "E": _power_fist,
    "R": _static_field,
}

MODULE_CC = {"Q": "immobilize", "E": "knockup", "R": "silence", "W": "none"}

parse_abilities = build_parser(SLOTS, "Blitzcrank", cc_kinds=MODULE_CC)

MODULE_COVERAGE = coverage()
COVERAGE_CHANNELS = {"P": ("self_shield_events",)}
