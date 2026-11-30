from __future__ import annotations

import re
from typing import Any

from ..data_fetcher import get_champion
from ..ability_prose import CachedSentence
from ..ability_spec import DamagePart
from ..binary_roots import calculation_interpolation, data_value, spell_object
from .pet_window import derived_attack_count
from .charge_cadence import ChargeRule
from .contract_vocabulary import REQUIRED_CHAMPION_SLOTS, coverage
from .engine import SlotCtx
from .module_helpers import ability_slot, no_damage
from .packet_module import build_packet_module
from .slot_cc import CC_PER_PART
from .slot_control import with_control

PACKET_SHA256 = "e34a0a227a5432c3c99a6fc6850e3c3ea23f9b2148c3690c93907949b5874b5b"

_Q_SPROUT_SECONDS = 0.625

_ZYRA_P_SPELL = spell_object("Zyra", "ZyraP")
_PLANT_DAMAGE_START, _PLANT_DAMAGE_END = calculation_interpolation(_ZYRA_P_SPELL, "PlantDamage")
_PLANT_AP_RATIO = data_value(_ZYRA_P_SPELL, "APRatio")
_PLANT_AS = 0.8

_PLANT_LIFETIME = CachedSentence(
    re.compile(r"sprouts into a Thorn Spitter that lasts for (?P<value>\d+(?:\.\d+)?) seconds"),
    missing=("Zyra Q: the cached entry no longer states the plant's lifetime " "('sprouts into a Thorn Spitter that lasts for N seconds')"),
)
_PLANT_LIFETIME_SECONDS = _PLANT_LIFETIME.value(get_champion("Zyra")["abilities"]["Q"][0])
_PLANT_FALLBACK_WINDOW = 5.0
_PLANT_MAX_ATTACKS = 20

def _plant_attack_damage(ctx: SlotCtx) -> float:
    span = _PLANT_DAMAGE_END - _PLANT_DAMAGE_START
    base = _PLANT_DAMAGE_START + span * (ctx.level - 1) / 17.0
    return base + _PLANT_AP_RATIO * ctx.stat("ability_power")

@ability_slot()
def _plants(ctx: SlotCtx, _ability: dict[str, Any]) -> dict[str, Any] | None:
    plants = min(max(int(ctx.option("plant_count")), 0), 8)
    attacks = derived_attack_count(
        ctx,
        "plant_attacks",
        attack_speed=_PLANT_AS,
        fallback_window=_PLANT_FALLBACK_WINDOW,
        lifetime=_PLANT_LIFETIME_SECONDS,
        maximum=_PLANT_MAX_ATTACKS,
    )
    count = plants * attacks
    if count <= 0:
        return no_damage(
            ctx,
            name="Garden of Thorns (Plants)",
            reason=(f"{plants} plant(s) x {attacks} attacks per plant in the window — " "set plant_count / plant_attacks to price them."),
        )
    per = _plant_attack_damage(ctx)
    entry: dict[str, Any] = {
        "name": "Garden of Thorns (Plants)",
        "damage_type": "magic",
        "cast_while_disabled": True,
        "cooldown": 0.0,
        "total_raw": per * count,
        "parts": (DamagePart("magic", per, count=count, time_offset=0.0, hit_interval=1.0 / _PLANT_AS,),),
        "detail": (
            f"{plants} plant(s) x {attacks} attacks = {count} attacks of {per:.2f} "
            "magic (15 : 75 based on level + 20% AP) spread over the 5s window; "
            "Thorn Spitter (Q) and Vine Lasher (E) share the formula, 0.8 attack "
            "speed (1.25s interval), 8s duration"
        ),
    }
    return entry

MODULE_CC = {"Q": "none", "E": "root", "R": "knockup", "P": "none", "W": CC_PER_PART}

CHARGE_RULES = {
    "W": ChargeRule(
        why=(
            "W (Rampant Growth) banks seeds on its cached rechargeRate "
            "(10s at rank 5); the cached cooldown is zero because "
            "placing two seeds has no gap at all. The cached stock of 2 "
            "is not spent here: a later cast grows the seed, so placing "
            "one is not damage of its own."
        ),
        charges=1,
    )
}

parse_abilities, SLOTS, ASSUMPTIONS, SOURCES, OPTIONS = build_packet_module(
    "Zyra",
    PACKET_SHA256,
    assumption_overrides=(
        "Plant attack damage is 15 to 75 by level + 20% AP magic, 0.8 attack speed, "
        "8s duration.",
        "It is a game-file constant (ZyraP PlantDamage); verify on patch updates "
        "against Community Dragon.",
        "Thorn Spitters (Q) and Vine Lashers (E) share one formula; the Vine Lasher "
        "slow is not modeled.",
        "The Stranglethorns (R) enrage flurry, 2 shots per attack at 150%, is state, "
        "not modeled.",
        "The 50% falloff for plants that are not first to attack their target is not "
        "modeled.",
        "Neither is the Monster Hunter bonus against non-epic monsters.",
        "P (Garden of Thorns) has no enemy-damage formula: it spawns Seeds, vision "
        "wards enemies destroy.",
        "No term is dealt to an enemy, and the pinned packet declares the slot kind "
        "no_damage.",
        "So P is no_damage rather than an unmodeled gap.",
    ),
    single_hit_slots=frozenset({"E", "R"}),
    packet_part_timings={"Q": {"time_offset": _Q_SPROUT_SECONDS}},
    slot_parsers={"W": _plants},
    slot_wrappers={"E": lambda compiled: with_control(compiled, duration_attr="Root Duration",)},
    slot_order=REQUIRED_CHAMPION_SLOTS,
    cc_kinds=MODULE_CC,
    charge_rules=CHARGE_RULES,
)

MODULE_COVERAGE = coverage(no_damage="P")
