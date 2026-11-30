from __future__ import annotations

import math
from collections.abc import Iterable, Mapping
from functools import partial
from typing import Any

from ..delivery_facts import CombatantFacts
from ..event_row_field import build_stat_field, optional_field, required_field
from ..item_effects import ThornsEffect
from ..resistance import apply_magic_penetration
from .pricing import mitigate_declared
from .typed_action import ActionKind, SurvivalAction

_wound_field = partial(required_field, kind="champion wound packet", stamper="healing_reduction.champion_grievous_wound_sources")


class UncompilableActionError(ValueError):
    def __init__(self, *, receipt: str, source: str, invariant: bool = False) -> None:
        super().__init__(f"uncompilable action {receipt!r} from {source!r}")
        self.receipt = receipt
        self.source = source
        self.invariant = invariant


def unrepresentable_heal_receipt(event: Mapping[str, Any]) -> str | None:
    if event.get("overheal_to_shield"):
        return "overheal_to_shield"
    if event.get("requires_damage_free_seconds"):
        return "requires_damage_free_seconds"
    if event.get("_deferred"):
        return "deferred_transition"
    return None


def unrepresentable_damage_receipt(event: Mapping[str, Any]) -> str | None:
    if event.get("execute_threshold_ratio") is not None:
        source = optional_field(event, "execute_source", str)
        return f"execute_threshold={source or ''}"
    if event.get("redirect_fraction"):
        return "redirect_fraction"
    if event.get("_deferred"):
        return "deferred_transition"
    if event.get("self_shield"):
        return "self_shield_payload"
    return None


_STAGED_SUPPORT_KINDS = frozenset({"shield", "heal", "damage_modifier", "cleanse"})


def unrepresentable_modifier_receipt(template: Mapping[str, Any]) -> str | None:
    if template.get("amount_formula") is not None:
        return "modifier_amount_formula"
    if template.get("_deferred"):
        return "deferred_transition"
    if not template.get("persistent") and _template_duration(template) <= 0.0:
        return "support_duration=0"
    if template.get("damage_reduction"):
        amount = _finite_or_none(template.get("amount"), floor=0.0)
        if amount is None:
            return "support_damage_modifier_amount=nonfinite"
    else:
        declared = template.get("multiplier")
        multiplier = _finite_or_none(declared or 1.0, floor=0.0)
        if multiplier is None:
            return "support_damage_modifier_multiplier=nonfinite"
    for field in ("armor_reduction_percent", "mr_reduction_percent", "armor_reduction_flat", "mr_reduction_flat"):
        if _finite_or_none(template.get(field)) is None:
            return f"support_damage_modifier_{field}=nonfinite"
    return None


def _finite_or_none(value: Any, *, floor: float | None = None) -> float | None:
    try:
        number = float(value or 0.0)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(number):
        return None
    if floor is not None and number < floor:
        return None
    return number


def _template_duration(template: Mapping[str, Any]) -> float:
    number = _finite_or_none(template.get("duration"))
    return max(0.0, number) if number is not None else 0.0


_STAGED_STATE_KINDS = frozenset({"spell_shield", "stasis", "invulnerability", "untargetable"})


def unrepresentable_template_receipt(template: Mapping[str, Any]) -> str | None:
    if template.get("_guardian_reactive"):
        return "guardian_reactive_shield"
    kind = optional_field(template, "kind", str) or ""
    if kind == "crowd_control_resist":
        return None
    if kind in _STAGED_STATE_KINDS:
        if kind == "spell_shield" and template.get("on_block_heal_amount"):
            return "support_spell_shield_on_block_heal"
        if _template_duration(template) <= 0.0:
            return "support_duration=0"
        return None
    if kind not in _STAGED_SUPPORT_KINDS:
        return f"support_kind={kind}"
    if kind == "damage_modifier":
        return unrepresentable_modifier_receipt(template)
    if template.get("amount_formula") is not None:
        return "support_amount_formula"
    if kind == "shield":
        return unrepresentable_heal_receipt(template)
    return unrepresentable_heal_receipt(template)


TRIGGER_TIME_KEY_DIGITS = 9


def trigger_time_key(value: float) -> float:
    return round(float(value), TRIGGER_TIME_KEY_DIGITS)


def heal_trigger_key(event: Mapping[str, Any]) -> tuple[str, float, int]:
    return (
        optional_field(event, "_trigger_source", str) or "",
        trigger_time_key(optional_field(event, "_trigger_time", float) or 0.0),
        int(optional_field(event, "_trigger_sequence", int) or 0),
    )


def champion_wound_tuple(champion_wounds: Mapping[str, Any] | None, source_key: str, damage: float) -> tuple[float, str] | None:
    if not champion_wounds:
        return None
    packet = champion_wounds.get(str(source_key))
    if packet is None or float(damage or 0.0) <= 0.0:
        return None
    return (float(_wound_field(packet, "duration")), str(_wound_field(packet, "source")))


def thorns_return_damage(profile: ThornsEffect, holder: CombatantFacts, striker: CombatantFacts) -> float:
    if profile.damage_type != "magic":
        raise ValueError(f"{profile.item_name} thorns damage type " f"{profile.damage_type!r} is not supported")
    bonus_armor_ratio = max(0.0, float(profile.bonus_armor_ratio))
    bonus_armor = max(0.0, float(build_stat_field(holder.stats, "bonus_armor")))
    raw_damage = float(profile.damage) + bonus_armor_ratio * bonus_armor
    resistance = apply_magic_penetration(
        float(build_stat_field(striker.stats, "magic_resistance")),
        float(build_stat_field(holder.stats, "magic_penetration_flat")),
        float(build_stat_field(holder.stats, "magic_penetration_percent")) / 100.0,
    )
    return mitigate_declared(raw_damage, profile.damage_type, resistance)


def coalesce_darius_q_heals(actions: Iterable[SurvivalAction]) -> list[SurvivalAction]:
    if isinstance(actions, list) and not any(action.kind is ActionKind.HEAL and action.source == "Decimate" for action in actions):
        return actions
    groups: dict[tuple[int, float, int, str], tuple[int, int]] = {}
    kept: list[SurvivalAction] = []
    for action in actions:
        if action.kind != ActionKind.HEAL or action.source != "Decimate":
            kept.append(action)
            continue
        key = (int(action.attacker), float(action.time), int(action.sort_key[2]), str(action.source))
        first = groups.get(key)
        if first is None:
            groups[key] = (len(kept), 1)
            kept.append(action)
            continue
        first_index, count = first
        groups[key] = (first_index, count + 1)
    for first_index, count in groups.values():
        action = kept[first_index]
        formula = action.amount_formula
        if not callable(formula):
            continue

        def coalesced(current_health, maximum_health, formula=formula, count=count):
            return max(0.0, float(formula(current_health, maximum_health))) * min(3, count)

        kept[first_index] = action._replace(amount_formula=coalesced)
    return kept


__all__ = [
    "TRIGGER_TIME_KEY_DIGITS",
    "UncompilableActionError",
    "champion_wound_tuple",
    "coalesce_darius_q_heals",
    "heal_trigger_key",
    "thorns_return_damage",
    "trigger_time_key",
    "unrepresentable_damage_receipt",
    "unrepresentable_heal_receipt",
    "unrepresentable_modifier_receipt",
    "unrepresentable_template_receipt",
]
