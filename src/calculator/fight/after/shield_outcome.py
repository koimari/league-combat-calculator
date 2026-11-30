from collections.abc import Iterable
from typing import Any

from ... import shield_ledger, shield_pools
from ...damage_event_row import event_execute_threshold_ratio, event_raw_damage
from ...survival.pricing import restate_declaration
from ...survival.transitions import evaluate_live_raw_formula
from ..config import FightConfig
from ..ledger.breakdown import source_total_damage
from ..ledger.pool_walk import _ThresholdHealDrip
from ..state import FightState

def _walk_end_time(config: FightConfig, damage_events: Iterable[dict[str, Any]]) -> float:
    latest = max((float(event["time"]) for event in damage_events), default=0.0,)
    return max(float(config.fight_duration_seconds), latest)

def _resolve_starting_shield_outcome(state: FightState, config: FightConfig, damage_events: list[dict[str, Any]]) -> dict[str, float]:
    repriced = False
    pools = shield_pools.build_pools(
        state.target_health,
        magic_shield=config.target_magic_shield,
        physical_shield=config.target_physical_shield,
        general_shield=config.target_general_shield,
        threshold_shield_amount=config.target_threshold_shield_amount,
        threshold_shield_health_ratio=config.target_threshold_shield_health_ratio,
        threshold_shield_duration=config.target_threshold_shield_duration,
        threshold_shield_damage_type=config.target_threshold_shield_damage_type,
        threshold_health_bonus=config.target_threshold_health_bonus,
        threshold_health_heal=config.target_threshold_health_heal,
        threshold_health_ratio=config.target_threshold_health_ratio,
        threshold_health_duration=config.target_threshold_health_duration,
    )
    heal_drip = _ThresholdHealDrip()
    threshold_health = pools.threshold_health
    if shield_pools.is_inert(pools):
        current_health = pools.health
        for event in damage_events:
            current_health = max(0.0, current_health - event["damage"])
            ratio = event_execute_threshold_ratio(event)
            if (ratio is not None and ratio > 0.0 and current_health > 0.0 and current_health <= pools.max_health * ratio):
                current_health = 0.0
        pools.health = current_health
    else:
        for event in damage_events:
            event_time = float(event["time"])
            heal_drip.advance_to(pools, event_time)
            remaining = float(event["damage"])
            raw_formula = event.get("raw_formula")
            raw_damage = event_raw_damage(event)
            if callable(raw_formula) and raw_damage is not None and raw_damage > 0.0:
                missing_ratio = max(0.0, min(1.0, 1.0 - pools.health / max(pools.max_health, 1e-12),),)
                live_raw = evaluate_live_raw_formula(raw_formula, missing_ratio, pools.max_health)
                live_damage = remaining * live_raw / raw_damage
                if abs(live_damage - remaining) > 1e-9:
                    repriced = True
                    restate_declaration(event, scale=live_damage / remaining)
                    remaining = live_damage
                    event["damage"] = live_damage
            outcome = shield_ledger.absorb(pools, remaining, event["damage_type"], event_time)
            if outcome.threshold_health_triggered:
                heal_drip.start(pools, event_time, outcome)
        heal_drip.advance_to(pools, _walk_end_time(config, damage_events))

    if repriced:
        repriced_by_source: dict[str, list[tuple[float, Any]]] = {}
        for event in damage_events:
            repriced_by_source.setdefault(str(event["source_key"]), []).append((float(event["damage"]), event.get("declared")))
        for source_key, entry in state.breakdown.items():
            values = repriced_by_source.get(source_key)
            if not values:
                continue
            entry["total_damage"] = sum(damage for damage, _ in values)
            declared = entry.get("damage_events")
            if isinstance(declared, list):
                for index, nested in enumerate(declared):
                    if isinstance(nested, dict) and index < len(values):
                        nested["damage"], declaration = values[index]
                        if declaration is not None:
                            nested["declared"] = declaration
        state.total_damage = sum(
            total
            for entry in state.breakdown.values()
            if isinstance(entry, dict)
            and not entry.get("informational")
            and (total := source_total_damage(entry)) is not None
        )

    absorbed = pools.shield_absorbed
    return {
        "shield_absorbed": absorbed,
        "magic_shield_absorbed": pools.magic_absorbed,
        "physical_shield_absorbed": pools.physical_absorbed,
        "general_shield_absorbed": pools.general_absorbed,
        "threshold_shield_absorbed": pools.threshold_absorbed,
        "health_damage": max(0.0, state.total_damage - absorbed),
        "threshold_health_triggered": heal_drip.triggered,
        "threshold_health_cadence_certified": heal_drip.cadence_certified(),
        "threshold_health_heal_ticks": heal_drip.ticks_delivered,
        "threshold_health_expired": (threshold_health is not None and threshold_health.expired),
        "threshold_health_bonus_gained": (threshold_health.bonus if threshold_health is not None and threshold_health.triggered else 0.0),
        "target_healing_received": heal_drip.healing_received,
        "target_ending_health": pools.health,
        "target_effective_max_health": pools.max_health,
    }
