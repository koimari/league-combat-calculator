from collections.abc import Mapping
from typing import Any

from ..binary_roots import data_value, spell_object
from ..stack_rules import StackRule
from ..stat_formulas import calculate_attack_speed
from ..state_timeline import SourceReceipt
from ..timed_stacks import TimedStackState
from .charge_cadence import ChargeRule
from .contract_vocabulary import coverage
from .engine import BUFF, SlotCtx, build_parser
from .module_helpers import ability_slot, no_damage_slot
from .shared_option_keys import ASHE_FOCUS_ACTIVE, ASHE_FOCUS_STACKS
from .slot_extract import ability_name, extract_cooldown, extract_value
from .slotlib import simple_damage

ASHE_Q_ACTIVE_DURATION_SECONDS = data_value(spell_object("Ashe", "AsheQ"), "BuffDuration")

ASHE_FOCUS_STACK_RULE = StackRule(
    name="Ashe — Ranger's Focus (Focus stacks)",
    max_stacks=int(data_value(spell_object("Ashe", "AsheQ"), "MaxStacks")),
    gain_per_application=1,
    duration_seconds=data_value(spell_object("Ashe", "AsheQ"), "StackDuration"),
    refresh="refresh",
    expiry="step_down",
    expiry_step_seconds=data_value(spell_object("Ashe", "AsheQ"), "StackFalloffDuration"),
    decay_stacks_per_step=1,
    cap_behavior="noop",
    source=SourceReceipt(
        label="Local League Wiki cache — Ashe Q effect prose",
        url="https://wiki.leagueoflegends.com/en-us/Ashe",
        revision_id=4015971,
        revision_timestamp="2026-05-08T04:11:38Z",
    ),
)


def _require_q_rows(ability: Mapping[str, Any]) -> None:
    for attribute in ("Bonus Attack Speed", "Total Damage Per Flurry"):
        for effect in ability.get("effects", []):
            for leveling in effect.get("leveling", []):
                if leveling.get("attribute") == attribute:
                    break
            else:
                continue
            break
        else:
            raise KeyError(f"Ashe Ranger's Focus has no {attribute!r} leveling row")


def _rangers_focus(ctx: SlotCtx) -> dict[str, Any] | None:
    if not bool(ctx.option(ASHE_FOCUS_ACTIVE)):
        return None
    requested = ctx.options.get(ASHE_FOCUS_STACKS)
    rule = ASHE_FOCUS_STACK_RULE
    if requested is not None:
        focus = TimedStackState(rule, starting_stacks=max(0, min(int(requested), rule.max_stacks)))
        if focus.stacks < rule.max_stacks:
            return None
    ranked = ctx.ranked()
    if ranked is None:
        return None
    ability, rank = ranked
    _require_q_rows(ability)

    bonus_as_pct = extract_value(ability, "Bonus Attack Speed", rank)
    flurry_ratio = extract_value(ability, "Total Damage Per Flurry", rank) / 100.0

    if requested is not None:
        ctx.stats["attack_speed"] = calculate_attack_speed(ctx.stat("attack_speed"), ctx.stats["attack_speed_ratio"], bonus_as_pct)

    entry: dict[str, Any] = {
        "name": ability_name(ability),
        "rank": rank,
        "cooldown": extract_cooldown(ability, rank),
        "damage_type": "physical",
        "total_raw": 0.0,
        "parts": (),
        "stat_buff": {"bonus_attack_speed": bonus_as_pct},
        "auto_attack_override": {"ad_ratio": flurry_ratio, "crit_as_bonus": True, "active_duration": ASHE_Q_ACTIVE_DURATION_SECONDS},
    }
    if requested is None:
        entry["cast_requires_stacks"] = {
            "stacks_required": rule.max_stacks,
            "stack_seconds": rule.duration_seconds,
            "max_stacks": rule.max_stacks,
        }
    return entry


_rangers_focus.phase = BUFF


@ability_slot()
def _frost_shot(ctx: SlotCtx, ability: dict[str, Any]) -> dict[str, Any] | None:
    entry: dict[str, Any] = {"name": ability_name(ability), "total_raw": 0.0, "parts": (), "damage_type": "physical"}
    if "Q" not in ctx.results:
        entry["auto_attack_override"] = {"ad_ratio": 1.0, "crit_as_bonus": True}
    return entry


_hawkshot = no_damage_slot(
    "Hawkshot is pure vision utility with no enemy-damage "
    "attribute of its own (data/champions.json Ashe E carries "
    "damageType: None and no effect row has a leveling entry)."
)

SLOTS = {
    "Q": _rangers_focus,
    "P": _frost_shot,
    "W": simple_damage(attr="Physical Damage", dmg_type="physical", event_order_certified="single_hit"),
    "R": simple_damage(attr="Magic Damage", dmg_type="magic", event_order_certified="single_hit"),
    "E": _hawkshot,
}

MODULE_CC = {"W": "slow", "R": "stun", "E": "none", "P": "slow", "Q": "none"}

CHARGE_RULES = {
    "E": ChargeRule(
        why=(
            "E (Hawkshot) banks shots on its cached rechargeRate (50s "
            "at rank 5), not on the 5s gap between two banked casts, "
            "and its cached stock is 2."
        )
    )
}
parse_abilities = build_parser(SLOTS, "Ashe", cc_kinds=MODULE_CC, charge_rules=CHARGE_RULES)

MODULE_COVERAGE = coverage(no_damage="E")
