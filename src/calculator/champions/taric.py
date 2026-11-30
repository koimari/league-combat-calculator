import re
from collections.abc import Mapping
from functools import partial
from typing import Any

from ..ability_prose import CachedSentence
from ..cast_event_row import cast_time as _row_cast_time
from ..healing_helpers import ability_json, parsed_rank
from .charge_cadence import ChargeRule
from .engine import ONHIT, SlotCtx
from .healing_contract import SelfHealCtx, self_healing_rule
from .inputs import champion_stat
from .module_helpers import ability_slot
from .packet_module import build_packet_module
from .slot_control import with_control
from .slot_entries import on_hit_entry
from .slot_extract import (PER_LEVEL_SCALING, ability_name, extract_named, find_named_leveling, sum_modifiers,)
from .slotlib import simple_damage

PACKET_SHA256 = "c4661e1dfa5a63e1d512d64efc3bbb6cfb5e5d22f3c5d3e08c363f4d5c672cb4"

_BRAVADO_WINDOW = CachedSentence(
    re.compile(r"empowers his next (?P<attacks>[a-z]+) basic attacks within " r"(?P<seconds>\d+(?:\.\d+)?) seconds"),
    missing=("Taric P (Bravado): no cached description declares the 'empowers " "his next <N> basic attacks within <T> seconds' window"),
)
_BRAVADO_BONUS_ARMOR = CachedSentence(
    re.compile(r"\+\s*(?P<value>\d+(?:\.\d+)?)%\s*bonus armor"),
    missing=("Taric P (Bravado): the cached description carries no " "'+ N% bonus armor' ratio for the on-attack damage"),
)
_BRAVADO_ATTACK_WORDS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5}
_BRAVADO_ARMED_BY = ("Q", "W", "E", "R")
_BRAVADO_REFRESH_ON_CONSUME = True

def _bravado_window_terms(ability: Mapping[str, Any]) -> tuple[int, float, float]:
    window = _BRAVADO_WINDOW.match(ability)
    word = window.group("attacks")
    if word not in _BRAVADO_ATTACK_WORDS:
        raise ValueError("Taric P (Bravado): the cached description empowers " f"'{word}' basic attacks, which is not a known count")
    return (_BRAVADO_ATTACK_WORDS[word], float(window.group("seconds")), _BRAVADO_BONUS_ARMOR.value(ability) / 100.0,)

@ability_slot("P")
def _bravado(ctx: SlotCtx, ability: dict[str, Any]) -> dict[str, Any] | None:
    leveling = find_named_leveling(ability, PER_LEVEL_SCALING)
    if leveling is None:
        raise ValueError(
            "Taric P (Bravado): the cached P entry has no "
            f"'{PER_LEVEL_SCALING}' leveling row for its "
            "on-attack bonus magic damage"
        )
    charges, duration, armor_ratio = _bravado_window_terms(ability)
    base = sum_modifiers(leveling, ctx.level, ctx.stats, ctx.target)
    per_hit = base + armor_ratio * ctx.stat("bonus_armor")
    entry = on_hit_entry(ability_name(ability), per_hit, "magic")
    entry["on_hit"]["empower_window"] = {
        "armed_by": _BRAVADO_ARMED_BY,
        "duration": duration,
        "charges_per_arm": charges,
        "max_charges": charges,
        "consumed_by": ("auto",),
        "refresh_on_consume": _BRAVADO_REFRESH_ON_CONSUME,
    }
    entry["detail"] = (
        f"Bravado: {base:g} (level {ctx.level}) + {armor_ratio * 100:g}% bonus "
        f"armor per empowered attack; a cast arms up to {charges} charges for "
        f"{duration:g}s and re-arming refreshes rather than stacks"
    )
    return entry

_bravado.phase = ONHIT

MODULE_CC = {"E": "stun", "P": "none", "Q": "none", "W": "none", "R": "none"}

CHARGE_RULES = {
    "Q": ChargeRule(
        why=(
            "Q (Starlight's Touch) banks charges on its cached 15s "
            "rechargeRate; the 3s cached cooldown is the gap between "
            "two banked heals. The cached Maximum Charges row "
            "(1/2/3/4/5) is NOT a pool of casts: one cast spends the "
            "whole stock and heals per charge, which is what this "
            "module already prices, so the slot banks one cast."
        ),
        charges=1,
    )
}

parse_abilities, SLOTS, ASSUMPTIONS, SOURCES, OPTIONS = build_packet_module(
    "Taric",
    PACKET_SHA256,
    slot_parsers={
        "E": simple_damage(attr="Magic Damage", dmg_type="magic", ranks="rank", source=("E", 0), event_order_certified="single_hit",),
        "P": _bravado,
    },
    slot_wrappers={"E": partial(with_control, duration_attr="Stun Duration")},
    cc_kinds=MODULE_CC,
    charge_rules=CHARGE_RULES,
)

COVERAGE_CHANNELS = {"Q": ("self_healing_rule",)}

_STARLIGHT_PER_CHARGE = CachedSentence(
    re.compile(
        r"for\s+(?P<flat>\d+(?:\.\d+)?)\s*\(\+\s*(?P<ap>\d+(?:\.\d+)?)%\s*AP\)"
        r"\s*\(\+\s*(?P<health>\d+(?:\.\d+)?)%\s*of (?:his|Taric's) maximum "
        r"health\)\s*per charge",
        re.IGNORECASE,
    ),
    missing=(
        "Taric Q (Starlight's Touch): the cached active no longer states the "
        "per-charge heal ('for N (+ N% AP) (+ N% of his maximum health) per "
        "charge')"
    ),
)
_STARLIGHT_CEILING = CachedSentence(
    re.compile(
        r"maximum of\s+(?P<flat>\d+(?:\.\d+)?)\s*\(\+\s*(?P<ap>\d+(?:\.\d+)?)%"
        r"\s*AP\)\s*\(\+\s*(?P<health>\d+(?:\.\d+)?)%\s*of (?:his|Taric's) "
        r"maximum health\)",
        re.IGNORECASE,
    ),
    missing=(
        "Taric Q (Starlight's Touch): the cached active no longer states the "
        "heal ceiling ('maximum of N (+ N% AP) (+ N% of Taric's maximum "
        "health)')"
    ),
)

def _starlights_touch(q_ability: dict[str, Any], q_rank: int, champion_stats: dict[str, float],) -> tuple[float, int]:
    charges = extract_named(q_ability, "Maximum Charges", q_rank, champion_stats, {})
    per_charge_terms = _STARLIGHT_PER_CHARGE.match(q_ability)
    ceiling_terms = _STARLIGHT_CEILING.match(q_ability)
    if charges <= 0.0:
        return 0.0, max(0, round(charges))
    maximum_health = champion_stat(champion_stats, "health", champion="Taric")
    ability_power = champion_stat(champion_stats, "ability_power", champion="Taric")

    def _charge_heal(terms: re.Match[str]) -> float:
        return (
            float(terms.group("flat"))
            + ability_power * float(terms.group("ap")) / 100.0
            + maximum_health * float(terms.group("health")) / 100.0
        )

    heal = min(charges * _charge_heal(per_charge_terms), _charge_heal(ceiling_terms))
    return max(0.0, heal), max(0, round(charges))

def derive_self_healing(ctx: SelfHealCtx) -> list[dict[str, Any]]:
    healing: list[dict] = []
    heal, charges = _starlights_touch(ability_json(ctx.champion_data, "Q"), parsed_rank(ctx.ability_damages, "Q"), ctx.champion_stats,)
    if heal > 0.0:
        for cast_index, cast in enumerate(ctx.cast_timeline or []):
            if cast.get("slot") != "Q":
                continue
            healing.append(
                {
                    "time": _row_cast_time(cast),
                    "amount": heal,
                    "source": "Starlight's Touch",
                    "kind": "champion_ability",
                    "actor_wide": True,
                    "target_scope": "self_and_all_teammates",
                    "charges": charges,
                    "_event_id": f"taric:q:{cast_index}",
                }
            )
    return healing

SELF_HEALING_RULE = self_healing_rule("Taric")(derive_self_healing)
