from collections.abc import Mapping
from typing import Any

from .. import healing_helpers as _healing
from ..ability_spec import DamagePart
from ..binary_roots import calculation_coefficient, data_value, spell_object
from ..damage_event_row import event_time as _row_time
from .engine import BUFF, SlotCtx, build_parser
from .healing_contract import SelfHealCtx, self_healing_rule
from .module_helpers import ability_slot, ranked_slot
from .slot_cc import CC_PER_PART
from .slot_control import with_control_event
from .slot_entries import damage_entry
from .slot_extract import (ability_name, extract_cooldown, extract_named, extract_value, sum_modifiers,)
from .slotlib import stat_buff

_DARIUS_HEMO_SPELL = spell_object("Darius", "DariusHemoMarker")
P_BLEED_BONUS_AD_RATIO = calculation_coefficient(_DARIUS_HEMO_SPELL, "BleedDamagePerStack")
P_BLEED_DURATION = data_value(_DARIUS_HEMO_SPELL, "BleedDuration")
P_BLEED_TICK_INTERVAL = 1.25
P_BLEED_MAX_STACKS = int(data_value(_DARIUS_HEMO_SPELL, "MaxStacks"))
P_BLEED_EXTRA_STACK_EFFECTIVENESS = 1.0
NOXIAN_MIGHT_DURATION = 5.0
NOXIAN_MIGHT_TRIGGER_STACKS = 5

Q_CAST_TIME = 0.75
E_CAST_TIME = 0.65
R_CAST_TIME = 0.6167

_P_BLEED_EFFECT = 1
_P_PER_STACK_TOTAL = 0
_P_MIGHT_EFFECT = 3
_P_MIGHT_BONUS_AD = 0

W_KILL_COOLDOWN_FACTOR = 0.5
W_KILL_REFUND_FLAT = 40.0

def _per_level(ability: Mapping[str, Any], effect_index: int, leveling_index: int, level: int,) -> float:
    effects = ability.get("effects", [])
    if effect_index >= len(effects):
        return 0.0
    leveling = effects[effect_index].get("leveling", [])
    if leveling_index >= len(leveling):
        return 0.0
    return sum_modifiers(leveling[leveling_index], level)

def _ad_ratio(ability: dict[str, Any], attribute: str, rank: int, modifier_index: int = 1,) -> float:
    return extract_value(ability, attribute, rank, modifier_index) / 100.0

def _starting_stacks(ctx: SlotCtx) -> int:
    stacks = int(ctx.option("starting_hemorrhage_stacks"))
    return min(max(stacks, 0), P_BLEED_MAX_STACKS)

@ability_slot()
def _hemorrhage(ctx: SlotCtx, ability: dict[str, Any]) -> dict[str, Any] | None:
    bonus_ad = ctx.stat("bonus_attack_damage")
    single_stack = (_per_level(ability, _P_BLEED_EFFECT, _P_PER_STACK_TOTAL, ctx.level) + P_BLEED_BONUS_AD_RATIO * bonus_ad)
    name = ability_name(ability)
    return {
        "name": name,
        "damage_type": "physical",
        "total_raw": single_stack,
        "parts": (),
        "dot_duration": P_BLEED_DURATION,
        "stacking_dot": {
            "name": f"{name} (bleed)",
            "damage_type": "physical",
            "single_stack_raw": single_stack,
            "single_stack_bonus_ad_ratio": P_BLEED_BONUS_AD_RATIO,
            "duration": P_BLEED_DURATION,
            "tick_interval": P_BLEED_TICK_INTERVAL,
            "max_stacks": P_BLEED_MAX_STACKS,
            "extra_stack_effectiveness": P_BLEED_EXTRA_STACK_EFFECTIVENESS,
            "applied_by_autos": True,
            "starting_stacks": _starting_stacks(ctx),
        },
        "stack_triggered_buff": {
            "name": "Noxian Might",
            "trigger_stacks": NOXIAN_MIGHT_TRIGGER_STACKS,
            "duration": NOXIAN_MIGHT_DURATION,
            "bonus_attack_damage": _per_level(ability, _P_MIGHT_EFFECT, _P_MIGHT_BONUS_AD, ctx.level),
        },
    }

@ranked_slot
def _decimate(ctx: SlotCtx, ability: dict[str, Any], rank: int) -> dict[str, Any] | None:

    attribute = "Physical Damage (Blade)"
    total = extract_named(ability, attribute, rank, ctx.stats, ctx.target)
    entry = damage_entry(ability_name(ability), rank, extract_cooldown(ability, rank), total, "physical",)
    entry["parts"] = (DamagePart("physical", total, bonus_ad_ratio=_ad_ratio(ability, attribute, rank)),)
    entry["applies_dot_stack"] = True
    entry["cast_time"] = Q_CAST_TIME
    entry["event_order_certified"] = "single_hit"
    return entry

@ranked_slot
def _crippling_strike(ctx: SlotCtx, ability: dict[str, Any], rank: int) -> dict[str, Any] | None:

    attribute = "Bonus Physical Damage"
    bonus = extract_named(ability, attribute, rank, ctx.stats, ctx.target)
    entry = damage_entry(ability_name(ability), rank, extract_cooldown(ability, rank), bonus, "physical",)
    entry["parts"] = (
        DamagePart("physical", bonus, crit_effectiveness=1.0, bonus_ad_ratio=_ad_ratio(ability, attribute, rank, modifier_index=0),),
    )
    entry["empowers_next_auto"] = True
    entry["applies_dot_stack"] = True
    entry["event_order_certified"] = "single_hit"
    if ctx.option("w_kill_assertion"):
        entry["cooldown"] *= W_KILL_COOLDOWN_FACTOR
        entry["kill_refund"] = {"flat": W_KILL_REFUND_FLAT, "source": "Darius W (Crippling Strike) kill refund", "atoms": ()}
    return entry

_armor_pen_buff = stat_buff("Armor Penetration", "armor_penetration_percent")

def _apprehend(ctx: SlotCtx) -> dict[str, Any] | None:
    entry = _armor_pen_buff(ctx)
    if entry is not None:
        entry["cast_time"] = E_CAST_TIME
        entry["innate_grant"] = True
    return entry

_apprehend.phase = BUFF

@ranked_slot
def _noxian_guillotine(ctx: SlotCtx, ability: dict[str, Any], rank: int) -> dict[str, Any] | None:

    base = extract_named(ability, "True Damage", rank, ctx.stats, ctx.target)
    per_stack = extract_named(ability, "Bonus Damage Per Stack", rank, ctx.stats, ctx.target)
    base_ratio = _ad_ratio(ability, "True Damage", rank)
    per_stack_ratio = _ad_ratio(ability, "Bonus Damage Per Stack", rank)

    stacks = _starting_stacks(ctx)

    parts = [
        DamagePart("true", base, bonus_ad_ratio=base_ratio),
        DamagePart("true", per_stack, count=stacks, bonus_ad_ratio=per_stack_ratio, dot_stack_scaled=True,),
    ]
    total = base + per_stack * stacks
    execute_recast = bool(ctx.option("r_execute_recast"))
    if execute_recast:
        recast_offset = R_CAST_TIME + 0.15 + R_CAST_TIME
        parts.extend(
            (
                DamagePart("true", base, bonus_ad_ratio=base_ratio, time_offset=recast_offset,),
                DamagePart(
                    "true",
                    per_stack,
                    count=stacks,
                    bonus_ad_ratio=per_stack_ratio,
                    dot_stack_scaled=True,
                    time_offset=recast_offset,
                ),
            )
        )
        total *= 2.0

    entry = damage_entry(ability_name(ability), rank, extract_cooldown(ability, rank), total, "true",)
    entry["parts"] = tuple(parts)
    if execute_recast:
        entry["detail"] = (f"execute recast: both casts at {stacks} Hemorrhage stack(s) " f"({base:g} + {stacks} x {per_stack:g} per cast)")
    entry["applies_dot_stack"] = True
    entry["cast_time"] = R_CAST_TIME
    return entry

SLOTS = {"E": _apprehend, "P": _hemorrhage, "Q": _decimate, "W": _crippling_strike, "R": _noxian_guillotine}
SLOTS["E"] = with_control_event(SLOTS["E"], kind="airborne", duration_attr="Airborne Duration", effect_index=1,)

MODULE_CC = {"Q": "none", "W": "slow", "P": "none", "E": CC_PER_PART, "R": "none"}

parse_abilities = build_parser(SLOTS, "Darius", cc_kinds=MODULE_CC)

def derive_self_healing(ctx: SelfHealCtx) -> list[dict[str, Any]]:
    healing = []
    for payment in ctx.payments(_healing.HealAnchor.CAST, "Q"):
        event = payment.event
        trigger_time = _row_time(event)
        trigger_sequence = _healing.ledger_sequence(event)

        def missing_health_heal(current_health: float, maximum_health: float, ratio: float = 0.17,) -> float:
            return max(0.0, maximum_health - current_health) * ratio

        healing.append(
            {
                "time": trigger_time,
                "amount": 0.0,
                "amount_formula": missing_health_heal,
                "source": "Decimate",
                "kind": "champion_ability",
                "_darius_q_group": (trigger_time, trigger_sequence),
                **_healing.trigger_fields(event),
            }
        )
    return healing

SELF_HEALING_RULE = self_healing_rule("Darius")(derive_self_healing)
