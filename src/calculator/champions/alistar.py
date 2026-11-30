import re
from collections.abc import Mapping
from typing import Any

from ..ability_atoms import ability_field, ability_payload
from ..ability_prose import CachedSentence
from ..ability_spec import DamageClass, DamagePart
from ..damage_event_row import event_time as _row_time
from ..healing_helpers import HealAnchor, ability_json, trigger_fields
from .engine import SlotCtx, build_parser
from .healing_contract import SelfHealCtx, self_healing_rule
from .inputs import champion_stat
from .module_helpers import ability_slot, ranked_slot
from .shared_mechanics import damage_reduction_window
from .slot_cc import CC_PER_PART
from .slot_entries import damage_entry
from .slot_extract import ability_name, extract_cooldown, extract_named
from .slotlib import simple_damage

def _extract_e_on_hit_damage(ability: Mapping[str, Any], level: int,) -> float:
    for effect in ability.get("effects", []):
        for leveling in effect.get("leveling", []):
            if leveling.get("attribute", "") != "Bonus Magic Damage":
                continue

            modifiers = leveling.get("modifiers", [])
            if not modifiers:
                continue

            values = modifiers[0].get("values", [])
            if not values:
                continue

            if len(values) >= level:
                return float(values[level - 1])

            scaling_level = min(level, 18)
            if len(values) >= scaling_level:
                return float(values[scaling_level - 1])

            num_values = len(values)
            if num_values == 1:
                return float(values[0])

            fraction = (scaling_level - 1) / 17.0
            index_float = fraction * (num_values - 1)
            low_idx = int(index_float)
            high_idx = min(low_idx + 1, num_values - 1)
            weight = index_float - low_idx
            return (float(values[low_idx]) * (1 - weight) + float(values[high_idx]) * weight)

    return 0.0

_E_TICKS = 10
_E_DURATION = 5.0
_E_TICK_INTERVAL = _E_DURATION / _E_TICKS

@ranked_slot
def _trample(ctx: SlotCtx, ability: dict[str, Any], rank: int) -> dict[str, Any] | None:
    per_tick = extract_named(ability, "Magic Damage Per Tick", rank, ctx.stats, ctx.target)
    empowered = _extract_e_on_hit_damage(ability, ctx.level)

    name = ability_name(ability)
    entry = damage_entry(name, rank, extract_cooldown(ability, rank), per_tick * _E_TICKS + empowered, "magic",)
    entry["parts"] = (
        DamagePart("magic", per_tick, count=_E_TICKS, time_offset=_E_TICK_INTERVAL, hit_interval=_E_TICK_INTERVAL, cc_kind="none",),
        DamagePart("magic", empowered, time_offset=_E_DURATION, cc_kind="stun"),
    )
    entry["dot_duration"] = _E_DURATION
    entry["detail"] = (f"{_E_TICKS} sourced trample ticks; empowered auto lands after the channel.")
    return entry

_TRIUMPH_CARRY_MAX = 6

@ability_slot("P")
def _triumphant_roar(ctx: SlotCtx, ability: dict[str, Any]) -> dict[str, Any] | None:
    stacks = max(0, min(int(ctx.option("p_triumph_stacks")), _TRIUMPH_CARRY_MAX))
    if stacks <= 0:
        return None
    return {
        "name": ability_name(ability),
        "rank": ctx.level,
        "cooldown": 0.0,
        "damage_type": "magic",
        "total_raw": 0.0,
        "parts": (),
        "self_heal_state": {"stacks": stacks},
        "detail": f"{stacks} Triumph stack(s) carried into the fight",
    }

_R_DURATION_SOURCE = "Alistar.R[0].effects[0].description"

_TRIUMPHANT_ROAR_STACKS = CachedSentence(
    re.compile(r"At\s+(?P<value>\d+)\s+stacks", re.IGNORECASE),
    missing=("Alistar P (Triumphant Roar): the cached innate no longer states the " "stack cost of a heal ('At N stacks')"),
)
_TRIUMPHANT_ROAR_SELF_HEAL = CachedSentence(
    re.compile(r"heal(?:s|ing)? himself for\s+(?P<value>\d+(?:\.\d+)?)%\s+" r"of his maximum health", re.IGNORECASE,),
    missing=(
        "Alistar P (Triumphant Roar): the cached innate no longer states the "
        "self-heal share ('heals himself for N% of his maximum health')"
    ),
)

@ranked_slot
def _unbreakable_will(ctx: SlotCtx, ability: dict[str, Any], rank: int) -> dict[str, Any] | None:

    return damage_reduction_window(
        ctx,
        ability,
        rank,
        duration_source=_R_DURATION_SOURCE,
        damage_classes=frozenset({DamageClass.PHYSICAL, DamageClass.MAGIC}),
        detail=lambda percent, duration: (
            f"Unbreakable Will reduces incoming physical/magic damage by "
            f"{percent:g}% for {duration:g}s (true damage is not "
            "reduced)."
        ),
    )

SLOTS = {
    "P": _triumphant_roar,
    "Q": simple_damage(event_order_certified="single_hit"),
    "W": simple_damage(event_order_certified="single_hit"),
    "E": _trample,
    "R": _unbreakable_will,
}

MODULE_CC = {"Q": "immobilize", "W": "immobilize", "E": CC_PER_PART, "P": "none", "R": "none"}

parse_abilities = build_parser(SLOTS, "Alistar", cc_kinds=MODULE_CC)

def derive_self_healing(ctx: SelfHealCtx) -> list[dict[str, Any]]:
    healing: list[dict[str, Any]] = []
    passive = ability_json(ctx.champion_data, "P")
    stack_cap = int(_TRIUMPHANT_ROAR_STACKS.value(passive))
    if stack_cap <= 0:
        return healing
    self_ratio = _TRIUMPHANT_ROAR_SELF_HEAL.value(passive) / 100.0
    casts = sorted(ctx.payments(HealAnchor.CAST, "Q") + ctx.payments(HealAnchor.CAST, "W"), key=lambda payment: _row_time(payment.event),)
    carried = ability_payload(ctx.ability_damages, "passive").get("self_heal_state")
    qw_seen = (int(ability_field(carried, "stacks", form="self_heal_state")) if isinstance(carried, dict) else 0)
    for payment in casts:
        event = payment.event
        qw_seen += 1
        if qw_seen % stack_cap == 0:
            healing.append(
                {
                    "time": _row_time(event),
                    "amount": self_ratio * champion_stat(ctx.champion_stats, "health"),
                    "source": "Triumphant Roar",
                    "kind": "champion_passive",
                    **trigger_fields(event),
                }
            )
    return healing

SELF_HEALING_RULE = self_healing_rule("Alistar")(derive_self_healing)
