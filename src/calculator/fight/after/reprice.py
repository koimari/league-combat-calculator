from typing import Any

from ...item_behavior import AmpChainSlot
from ...program.capability import dropped_preview_mechanics
from ...survival.pricing import restate_declaration
from ..config import FightConfig
from ..ledger.event_rows import _damage_type_fields
from ..ledger.pool_walk import (_LIANDRY_BURN_KEY, PoolAdjustments, _simulate_ordered_damage,)
from ..results import RotationResult
from ..state import FightState
from .amp_chain import _amp_slot

def _apply_liandry_reprice(state: FightState, adjustments: PoolAdjustments) -> None:
    liandry_delta = float(adjustments.liandry_delta)
    if abs(liandry_delta) <= 1e-9:
        return
    liandry_row = state.breakdown.get(_LIANDRY_BURN_KEY)
    if liandry_row is None:
        raise RuntimeError("Liandry adjustment has no breakdown row")
    repriced = _carry_declarations_onto_repriced_ticks(liandry_row.get("damage_events"), adjustments.liandry_events)
    liandry_row["total_damage"] = float(liandry_row["total_damage"]) + liandry_delta
    liandry_row["damage_events"] = repriced
    state.total_damage += liandry_delta

def _carry_declarations_onto_repriced_ticks(authored: Any, repriced: list[dict[str, Any]]) -> list[dict[str, Any]]:
    if not isinstance(authored, list):
        return repriced
    carrying = [event for event in authored if isinstance(event, dict) and event.get("declared") is not None]
    if not carrying:
        return repriced
    if len(authored) != len(repriced):
        raise RuntimeError(
            f"Liandry reprice replaced {len(authored)} authored tick(s) with "
            f"{len(repriced)}; {len(carrying)} of them carry a declaration the "
            "walk prices, and a positional carry cannot say which"
        )
    for authored_tick, repriced_tick in zip(authored, repriced, strict=False):
        if not isinstance(authored_tick, dict):
            continue
        authored_damage = float(authored_tick["damage"])
        restate_declaration(
            authored_tick,
            scale=(float(repriced_tick["damage"]) / authored_damage if authored_damage else 1.0),
            onto=repriced_tick,
        )
    return repriced

def _add_shadowflame_cinderbloom(state: FightState, config: FightConfig, rotation: RotationResult) -> None:
    cinderbloom = _amp_slot(state, AmpChainSlot.CINDERBLOOM)
    if (cinderbloom is not None and config.roster_composed and cinderbloom.rules[0].mechanic_id in dropped_preview_mechanics()):
        cinderbloom = None
    has_threshold_health = config.target_threshold_health_bonus > 0
    if cinderbloom is None and not has_threshold_health:
        return
    walk = _simulate_ordered_damage(
        cinderbloom,
        state.breakdown,
        state.ability_damages,
        state.target_health,
        state.cast_order,
        cast_events=rotation.cast_events,
        target_magic_shield=config.target_magic_shield,
        target_physical_shield=config.target_physical_shield,
        target_general_shield=config.target_general_shield,
        target_threshold_shield_amount=config.target_threshold_shield_amount,
        target_threshold_shield_health_ratio=(config.target_threshold_shield_health_ratio),
        target_threshold_shield_duration=config.target_threshold_shield_duration,
        target_threshold_shield_damage_type=(config.target_threshold_shield_damage_type),
        target_threshold_health_bonus=config.target_threshold_health_bonus,
        target_threshold_health_heal=config.target_threshold_health_heal,
        target_threshold_health_ratio=config.target_threshold_health_ratio,
        target_threshold_health_duration=config.target_threshold_health_duration,
        roster_target_index=state.roster_target_index,
    )
    _apply_liandry_reprice(state, walk.adjustments)
    if walk.bonus_total > 0:
        state.breakdown[f"shadowflame_{cinderbloom.owner}"] = {
            "name": f"{cinderbloom.owner} (Cinderbloom)",
            "total_damage": walk.bonus_total,
            "damage_events": walk.bonus_events,
            "pair_preview_of": cinderbloom.rules[0].mechanic_id,
            **_damage_type_fields(walk.bonus_by_type),
        }
        state.total_damage += walk.bonus_total
