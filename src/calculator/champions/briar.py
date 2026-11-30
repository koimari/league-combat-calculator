import math
from typing import Any

from .. import healing_helpers as _healing
from ..ability_atoms import (AbilityAtomQuery, atom_receipt, ranked_ability_atom_value, required_ability_atom,)
from ..ability_spec import AttackClass, DamageClass, DamagePart
from ..binary_roots import data_value, spell_object
from ..control_spec import ControlEvent
from ..damage_event_row import event_damage as _row_damage
from ..damage_event_row import event_time as _row_time
from ..survival.phases import TransitionRank
from .engine import BUFF, DEBUFF, SlotCtx, build_parser
from .healing_contract import SelfHealCtx, self_healing_rule
from .inputs import champion_stat, target_stat
from .module_helpers import ability_slot, missing_hp_fraction, ranked_slot
from .shared_option_keys import TARGET_MISSING_HP_OPTION
from .slot_entries import damage_entry
from .slot_extract import ability_name, extract_cooldown, extract_named, extract_value

P_BLEED_BASE_MIN = 10.0
P_BLEED_BASE_MAX = 50.0
P_BLEED_LEVEL_CAP = 18
P_BLEED_BONUS_AD_RATIO = 0.5
_BRIAR_P_SPELL = spell_object("Briar", "BriarP")
_BRIAR_Q_SPELL = spell_object("Briar", "BriarQ")
_BRIAR_R_SPELL = spell_object("Briar", "BriarR")
P_BLEED_DURATION = data_value(_BRIAR_P_SPELL, "BleedDuration")
P_BLEED_MAX_STACKS = int(data_value(_BRIAR_P_SPELL, "MaxBleedStacks"))
P_BLEED_EXTRA_STACK_EFFECTIVENESS = data_value(_BRIAR_P_SPELL, "BleedPercentAdd")
R_RESIST_PER_TOTAL_AD = data_value(_BRIAR_R_SPELL, "ResistADRatio")

Q_SHRED_DURATION = data_value(_BRIAR_Q_SPELL, "ShredDuration")

E_FULL_CHARGE_SECONDS = 1.0

@ability_slot()
def _crimson_curse(ctx: SlotCtx, ability: dict[str, Any]) -> dict[str, Any] | None:
    level = min(ctx.level, P_BLEED_LEVEL_CAP)
    single_stack = (
        P_BLEED_BASE_MIN
        + (P_BLEED_BASE_MAX - P_BLEED_BASE_MIN) * (level - 1) / 17.0
        + P_BLEED_BONUS_AD_RATIO * ctx.stat("bonus_attack_damage")
    )
    name = ability_name(ability)
    return {
        "name": name,
        "damage_type": "physical",
        "total_raw": single_stack,
        "parts": (),
        "stacking_dot": {
            "name": f"{name} (bleed)",
            "damage_type": "physical",
            "single_stack_raw": single_stack,
            "duration": P_BLEED_DURATION,
            "max_stacks": P_BLEED_MAX_STACKS,
            "extra_stack_effectiveness": P_BLEED_EXTRA_STACK_EFFECTIVENESS,
            "applied_by_autos": True,
            "tick_interval": 0.5,
        },
    }

@ranked_slot
def _head_rush(ctx: SlotCtx, ability: dict[str, Any], rank: int) -> dict[str, Any] | None:

    damage = extract_named(ability, "Physical Damage", rank, ctx.stats, ctx.target)
    entry = damage_entry(
        ability_name(ability),
        rank,
        extract_cooldown(ability, rank),
        damage,
        "physical",
        event_order_certified="single_hit",
    )
    entry["applies_item_on_hits"] = {"effectiveness": 1.0, "hits": 1, "triggers": ("on_hit", "on_attack")}
    entry["applies_dot_stack"] = True
    shred = extract_value(ability, "Resistances Reduction", rank)
    if shred > 0:
        entry["target_debuff"] = {"armor_reduction_percent": shred, "mr_reduction_percent": shred, "duration": Q_SHRED_DURATION}
    return entry

_head_rush.phase = DEBUFF

def _blood_frenzy(ctx: SlotCtx) -> dict[str, Any] | None:
    if not ctx.option("blood_frenzy_active"):
        return None
    ranked = ctx.ranked("W", 0)
    if ranked is None:
        return None
    ability, rank = ranked

    entry = damage_entry(ability_name(ability), rank, extract_cooldown(ability, rank), 0.0, "physical",)
    entry["stat_buff"] = {
        "bonus_attack_speed": extract_value(ability, "Bonus Attack Speed", rank),
        "movement_speed_percent": extract_value(ability, "Bonus Movement Speed", rank),
    }
    return entry

_blood_frenzy.phase = BUFF

def _snack_attack(ctx: SlotCtx) -> dict[str, Any] | None:
    if not ctx.option("blood_frenzy_active"):
        return None
    ranked = ctx.ranked_sub("W")
    if ranked is None:
        return None
    frenzy, ability, rank = ranked
    target = dict(ctx.target or {})
    target["target_missing_health"] = target_stat(target, "target_max_health") * missing_hp_fraction(ctx)
    bonus = extract_named(ability, "Bonus Physical Damage", rank, ctx.stats, target)

    entry = damage_entry(
        ability_name(ability),
        rank,
        extract_cooldown(frenzy, rank),
        bonus,
        "physical",
        event_order_certified="single_hit",
    )
    entry["empowers_next_auto"] = True
    entry["applies_dot_stack"] = True
    return entry

_E_REDUCTION_SOURCE = "Briar.E[0].effects[0].description"
_E_CONTROL_SOURCE = "Briar.E[0].effects[3].description"

@ranked_slot
def _chilling_scream(ctx: SlotCtx, ability: dict[str, Any], rank: int) -> dict[str, Any] | None:

    total = extract_named(ability, "Maximum Magic Damage", rank, ctx.stats, ctx.target)
    if ctx.option("e_wall_collision"):
        total += extract_named(ability, "Bonus Magic Damage", rank, ctx.stats, ctx.target)
    entry = damage_entry(ability_name(ability), rank, extract_cooldown(ability, rank), total, "magic",)
    entry["parts"] = (DamagePart("magic", total, time_offset=E_FULL_CHARGE_SECONDS,),)
    entry["event_order_certified"] = "single_hit"
    entry["applies_dot_stack"] = True

    champion_data = {"name": ctx.champion_name, "abilities": ctx.abilities}
    reduction_atom = required_ability_atom(
        ctx.champion_name,
        champion_data,
        "E",
        query=AbilityAtomQuery(source=_E_REDUCTION_SOURCE, behavior="ability", evidence_prefix="damage reduction@",),
    )
    if [str(unit).strip().lower() for unit in reduction_atom["units"]] != ["%"]:
        raise ValueError("Briar E damage-reduction atom must use percent")
    reduction_percent = ranked_ability_atom_value(reduction_atom, 1, source=_E_REDUCTION_SOURCE)
    duration_atom = required_ability_atom(
        ctx.champion_name,
        champion_data,
        "E",
        query=AbilityAtomQuery(source=_E_REDUCTION_SOURCE, behavior="timing", evidence_prefix="active duration@",),
    )
    if [str(unit).strip().lower() for unit in duration_atom["units"]] != ["s"]:
        raise ValueError("Briar E active-duration atom must use seconds")
    sourced_duration = ranked_ability_atom_value(duration_atom, 1, source=_E_REDUCTION_SOURCE)
    charge_seconds = min(max(float(ctx.option("e_charge_seconds")), 0.0), sourced_duration,)
    if charge_seconds > 0.0:
        entry["self_state_events"] = [
            {
                "kind": "damage_modifier",
                "multiplier": 1.0 - reduction_percent / 100.0,
                "duration": charge_seconds,
                "source": f"{ability_name(ability)} · damage reduction",
                "source_atoms": [atom_receipt(reduction_atom), atom_receipt(duration_atom)],
                "all_sources": True,
                "damage_classes": frozenset(DamageClass),
                "attack_classes": frozenset(AttackClass),
                "_rank": TransitionRank.AURA_ARM,
            }
        ]

    if ctx.option("e_wall_collision"):
        control_atom = required_ability_atom(
            ctx.champion_name,
            champion_data,
            "E",
            query=AbilityAtomQuery(source=_E_CONTROL_SOURCE, behavior="timing", evidence_prefix="control duration sequence@",),
        )
        values = control_atom["values"]
        units = [str(unit).strip().lower() for unit in control_atom["units"]]
        if len(values) != 2 or units != ["s", "s"]:
            raise ValueError("Briar E control duration sequence atom must carry knockup " "and stun seconds")
        if any(isinstance(value, bool) or not isinstance(value, (int, float)) for value in values):
            raise TypeError("Briar E control duration sequence atom must be numeric")
        knockup_seconds, stun_seconds = (float(values[0]), float(values[1]))
        if knockup_seconds <= 0.0 or stun_seconds <= 0.0:
            raise ValueError("Briar E control durations must be positive")
        entry["control_events"] = (
            ControlEvent("knockup", knockup_seconds, time_offset=E_FULL_CHARGE_SECONDS),
            ControlEvent("stun", stun_seconds, time_offset=E_FULL_CHARGE_SECONDS + knockup_seconds,),
        )
        entry["control_source_atoms"] = [atom_receipt(control_atom)]
    return entry

@ranked_slot
def _certain_death(ctx: SlotCtx, ability: dict[str, Any], rank: int) -> dict[str, Any] | None:

    total = extract_named(ability, "Magic Damage", rank, ctx.stats, ctx.target)
    entry = damage_entry(ability_name(ability), rank, extract_cooldown(ability, rank), total, "magic", event_order_certified="single_hit",)
    entry["applies_dot_stack"] = True
    resist_bonus = R_RESIST_PER_TOTAL_AD * ctx.stat("attack_damage")
    entry["stat_buff"] = {
        "armor": resist_bonus,
        "magic_resistance": resist_bonus,
        "life_steal": extract_value(ability, "Life Steal", rank),
        "movement_speed_percent": extract_value(ability, "Additional Bonus Movement Speed", rank),
    }
    return entry

_certain_death.phase = BUFF

SLOTS = {"W_frenzy": _blood_frenzy, "R": _certain_death, "Q": _head_rush, "W": _snack_attack, "E": _chilling_scream, "P": _crimson_curse}

MODULE_CC = {"Q": "stun", "W": "none", "E": "knockback", "R": "none", "P": "none"}

parse_abilities = build_parser(SLOTS, "Briar", cc_kinds=MODULE_CC)

def derive_self_healing(ctx: SelfHealCtx) -> list[dict[str, Any]]:
    healing = []
    per_tick, maximum = ctx.ranked_rows("E", "Heal Per Tick", "Maximum Heal")
    if per_tick > 0.0 and maximum > 0.0:
        for payment in ctx.payments(_healing.HealAnchor.CAST_SCHEDULE, "E"):
            ticks = max(1, min(4, math.ceil(maximum / per_tick)))
            healing.extend(
                {
                    "time": payment.cast_time + index * 0.25,
                    "amount": min(float(per_tick), max(0.0, maximum - per_tick * (index - 1)),),
                    "source": "Chilling Scream",
                    "kind": "champion_ability",
                }
                for index in range(1, ticks + 1)
            )
    for payment in ctx.payments(_healing.HealAnchor.DAMAGING_HIT, lambda source: source.startswith("stacking_dot_"),):
        event = payment.event
        dealt = _healing.ledger_pre_mitigation_damage(event)
        amount = 0.25 * dealt
        if amount > 0.0:
            healing.append(
                {
                    "time": _row_time(event),
                    "amount": amount,
                    "source": "Crimson Curse",
                    "kind": "champion_passive",
                    **_healing.trigger_fields(event),
                }
            )
    w_rank = _healing.parsed_rank(ctx.ability_damages, "W")
    heal_percent = extract_named(_healing.ability_json(ctx.champion_data, "W", 1), "Heal Percentage", w_rank, ctx.champion_stats, {},)
    max_health = champion_stat(ctx.champion_stats, "health")
    for payment in ctx.payments(_healing.HealAnchor.CAST, "W"):
        event = payment.event
        snack_heal = 0.05 * max_health + _row_damage(event) * heal_percent / 100.0
        _healing.heal_from_damage(healing, event, snack_heal, "Snack Attack")
    r_rank = _healing.parsed_rank(ctx.ability_damages, "R")
    life_steal = extract_named(_healing.ability_json(ctx.champion_data, "R"), "Life Steal", r_rank, ctx.champion_stats, {},)
    if life_steal > 0.0:
        for payment in ctx.payments(_healing.HealAnchor.DAMAGING_HIT, "auto_attacks"):
            event = payment.event
            _healing.heal_from_damage(healing, event, _row_damage(event) * life_steal / 100.0, "Certain Death",)
    return healing

SELF_HEALING_RULE = self_healing_rule("Briar")(derive_self_healing)
