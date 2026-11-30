from __future__ import annotations

import math
from collections.abc import Mapping

from .interpreters import cast_proc, periodic, spellblade, sustain
from .interpreters.crit_profile import declared_crit_profile
from .interpreters.damage_routing import declared_execution
from .interpreters.sustain import declared_sustain
from .item_behavior import ManaSpentHealRule, OnHitHealRule, SustainStat
from .ledger_inputs import LedgerInputs, ResultProjection, ShieldOutcomeInputs
from .rune_effects import KeystoneConquerorEffect, KeystoneFleetEffect, resolve_rune
from .trigger_stream import pair_outcome_items, tuple_incapable_items


def _positive_stat(stats: Mapping[str, object], field: str) -> bool:
    v = stats.get(field, 0.0)
    return not isinstance(v, bool) and isinstance(v, (int, float)) and math.isfinite(float(v)) and float(v) > 0.0


def _needs_dict_ledger(inputs: LedgerInputs) -> bool:
    if inputs.target_threshold_health_heal > 0 or inputs.self_heal_rule is not None:
        return True
    names = inputs.item_names
    if any(n in tuple_incapable_items() for n in names):
        return True
    if declared_execution(names) is not None or cast_proc.self_shield_owners(names):
        return True
    if _positive_stat(inputs.stats, "lifesteal_percent") or _positive_stat(inputs.stats, "omnivamp_percent"):
        return True
    try:
        total_hr = float(inputs.stats.get("health_regen_per_five") or 0.0)
        base_hr = float(inputs.stats.get("base_health_regen_per_five") or 0.0)
        if not (math.isfinite(total_hr) and math.isfinite(base_hr)) or total_hr > base_hr:
            return True
    except (TypeError, ValueError):
        return True
    first_auto_crit = declared_crit_profile(names).forced_crit
    if (
        spellblade.declares_self_heal(names)
        or periodic.declares_self_heal(names)
        or declared_sustain(names, OnHitHealRule) is not None
        or declared_sustain(names, ManaSpentHealRule) is not None
        or (first_auto_crit is not None and (first_auto_crit.heal_base_ad_ratio > 0.0 or first_auto_crit.heal_missing_health_ratio > 0.0))
    ):
        return True
    if sustain.saturating_stat_percent(
        names, SustainStat.OMNIVAMP_PERCENT, fight_duration_seconds=inputs.fight_duration_seconds, holder_is_melee=inputs.is_melee
    ):
        return True
    keystone = inputs.rune_page.keystone
    if keystone:
        effect = resolve_rune(keystone)
        if isinstance(effect, KeystoneConquerorEffect):
            return True
        if isinstance(effect, KeystoneFleetEffect):
            if int(inputs.rune_page.options.get(keystone, {}).get("starting_charges", 0) or 0) >= effect.charge_cap:
                return True
    for entry in inputs.ability_damages.values():
        if not isinstance(entry, Mapping):
            continue
        if (
            entry.get("control_events")
            or entry.get("empowers_next_auto")
            or entry.get("timeline_event_model") == "brand_blaze"
            or float(entry.get("execute_threshold_ratio", 0.0) or 0.0) > 0
        ):
            return True
        for part in entry.get("parts", ()):
            if getattr(part, "cc_duration", 0.0) > 0.0 or getattr(part, "skillshot", False):
                return True
        for event in entry.get("damage_events", ()):
            if isinstance(event, Mapping) and (event.get("cc_duration", 0.0) or event.get("skillshot")):
                return True
    return False


def ledger_projection(inputs: LedgerInputs) -> ResultProjection:
    return ResultProjection.DICT_ROW_LEDGER if _needs_dict_ledger(inputs) else ResultProjection.LIGHT_TUPLE_LEDGER


def shield_outcome_projection(inputs: ShieldOutcomeInputs) -> ResultProjection:
    if inputs.target_threshold_health_heal > 0 or any(n in pair_outcome_items() for n in inputs.item_names):
        return ResultProjection.RESOLVED_SHIELD_OUTCOME
    return ResultProjection.SKIPPED_SHIELD_OUTCOME


__all__ = ["ledger_projection", "shield_outcome_projection"]
