import re
from typing import Any

from .. import healing_helpers as _healing
from ..ability_atoms import ability_field, ability_payload
from ..ability_spec import DamagePart
from ..damage_event_row import event_time as _row_time
from .engine import BUFF, SlotCtx, build_parser
from .healing_contract import SelfHealCtx, self_healing_rule
from .module_helpers import ability_slot, delayed_damage, ranked_slot
from .slot_control import with_control
from .slot_entries import damage_entry
from .slot_extract import (
    ability_name,
    extract_cast_time,
    extract_cooldown,
    extract_named,
    extract_value,
    find_named_leveling,
    sum_modifiers,
)
from .slotlib import simple_damage

SPIKES_ATTACKS_PER_CAST = 3

_MAX_HEALTH_UNIT = "maximum health"
_FEAST_STACK_RIDER = re.compile(r"\+\s*(\d+(?:\.\d+)?)%\s+per\s+Feast\s+stack", re.IGNORECASE)

_DEFAULT_FEAST_STACKS = 6

_Q_RUPTURE_DELAY_S = 0.627


@ability_slot()
def _rupture(ctx: SlotCtx, ability: dict[str, Any]) -> dict[str, Any] | None:
    delay = extract_cast_time(ability) + _Q_RUPTURE_DELAY_S
    return delayed_damage(delay=delay, attr="Magic damage", dmg_type="magic")(ctx)


def _feast_stacks(ctx: SlotCtx) -> int:
    if ctx.rank_for("R") < 1:
        return 0
    return int(ctx.options.get("feast_stacks", _DEFAULT_FEAST_STACKS))


@ranked_slot
def _vorpal_spikes(ctx: SlotCtx, ability: dict[str, Any], rank: int) -> dict[str, Any] | None:
    leveling = find_named_leveling(ability, "Magic Damage")
    if leveling is None:
        return None

    stacks = _feast_stacks(ctx)

    def _stack_rider(unit: str, value: float) -> float | None:
        if _MAX_HEALTH_UNIT not in unit:
            return None
        match = _FEAST_STACK_RIDER.search(unit)
        if match is None:
            raise ValueError("Cho'Gath E (Vorpal Spikes): the cached %maxHP unit no longer " f"states its per-Feast-stack rider ({unit!r})")
        percent = value + float(match.group(1)) * stacks
        return percent / 100.0 * ctx.target_stat("target_max_health")

    per_hit = sum_modifiers(leveling, rank, ctx.stats, ctx.target, modifier_override=_stack_rider)
    return {
        "name": ability_name(ability),
        "rank": rank,
        "cooldown": extract_cooldown(ability, rank),
        "damage_type": "magic",
        "total_raw": per_hit * SPIKES_ATTACKS_PER_CAST,
        "parts": (DamagePart("magic", per_hit, count=SPIKES_ATTACKS_PER_CAST),),
        "empowers_next_auto": {"hits": SPIKES_ATTACKS_PER_CAST},
    }


@ability_slot("P")
def _carnivore(ctx: SlotCtx, ability: dict[str, Any]) -> dict[str, Any] | None:
    kills = max(0, int(ctx.option("p_carnivore_kills")))
    if kills <= 0:
        return None
    heal = extract_value(ability, "Heal", ctx.level, level=ctx.level)
    if heal <= 0.0:
        return None
    return {
        "name": ability_name(ability),
        "rank": ctx.level,
        "cooldown": 0.0,
        "damage_type": "magic",
        "total_raw": 0.0,
        "parts": (),
        "self_heal_state": {"kills": kills, "amount": heal},
        "detail": (f"{kills} kill(s): {heal:g} health each (18 : 52 based on " "level); the mana restore has no champion-authored channel"),
    }


@ranked_slot
def _feast(ctx: SlotCtx, ability: dict[str, Any], rank: int) -> dict[str, Any] | None:
    stack_health = _feast_stacks(ctx) * extract_value(ability, "Bonus Health Per Stack", rank)
    ctx.stats["bonus_health"] = ctx.stat("bonus_health") + stack_health
    ctx.stats["health"] = ctx.stat("health") + stack_health

    total = extract_named(ability, "Champion True Damage", rank, ctx.stats, ctx.target)
    entry = damage_entry(ability_name(ability), rank, extract_cooldown(ability, rank), total, "true", event_order_certified="single_hit")
    entry["stat_buff"] = {"bonus_health": stack_health}
    return entry


_feast.phase = BUFF

SLOTS = {
    "P": _carnivore,
    "R": _feast,
    "Q": _rupture,
    "W": with_control(
        simple_damage(attr="Magic damage", dmg_type="magic", event_order_certified="single_hit"), duration_attr="Silence Duration"
    ),
    "E": _vorpal_spikes,
}

MODULE_CC = {"P": "none", "Q": "knockup", "W": "silence", "E": "slow", "R": "none"}

parse_abilities = build_parser(SLOTS, "Cho'Gath", cc_kinds=MODULE_CC)


def derive_self_healing(ctx: SelfHealCtx) -> list[dict[str, Any]]:
    healing: list[dict[str, Any]] = []
    carnivore = ability_payload(ctx.ability_damages, "passive").get("self_heal_state")
    if isinstance(carnivore, dict):
        amount = float(ability_field(carnivore, "amount", form="self_heal_state"))
        healing.extend(
            {
                "time": _row_time(payment.event),
                "amount": amount,
                "source": "Carnivore",
                "kind": "champion_passive",
                "actor_wide": True,
                **_healing.trigger_fields(payment.event),
            }
            for payment in _healing.takedown_payments(int(ability_field(carnivore, "kills", form="self_heal_state")), ctx.damage_events)
        )
    return healing


SELF_HEALING_RULE = self_healing_rule("Cho'Gath")(derive_self_healing)
