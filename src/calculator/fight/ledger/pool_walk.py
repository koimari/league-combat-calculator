from dataclasses import dataclass
from typing import Any, NamedTuple

from ... import shield_ledger, shield_pools
from ...interpreters import delta_amp, threshold_defense
from ...item_behavior import Probe
from ..cast_slots import DEFAULT_CAST_ORDER
from .event_ledger import _ordered_damage_events

@dataclass
class _ThresholdHealDrip:
    duration: float = 0.0
    tick_interval: float = 0.0
    tick_amount: float = 0.0
    ticks: int = 0
    ticks_delivered: int = 0
    triggered: bool = False
    trigger_time: float = -1.0
    healing_received: float = 0.0

    def start(self, pools: shield_pools.ShieldPools, event_time: float, armed: shield_pools.Absorption,) -> None:
        self.triggered = True
        self.trigger_time = event_time
        self.duration = pools.threshold_health.duration
        self.tick_interval = threshold_defense.threshold_health_tick_interval()
        remainder = max(0.0, armed.threshold_health_heal - armed.threshold_health_healed)
        self.ticks = (round(self.duration / self.tick_interval) if self.tick_interval > 0.0 and self.duration > 0.0 else 0)
        self.tick_amount = remainder / self.ticks if self.ticks else 0.0
        self.healing_received += armed.threshold_health_healed

    def advance_to(self, pools: shield_pools.ShieldPools, event_time: float) -> None:
        if not self.triggered:
            return
        while self.ticks_delivered < self.ticks:
            due = self.ticks_delivered + 1
            tick_time = self.trigger_time + due * self.tick_interval
            if tick_time > event_time + 1e-9:
                break
            self.ticks_delivered += 1
            received = min(self.tick_amount, max(0.0, pools.max_health - pools.health))
            if received > 0.0 and pools.health > 0.0:
                pools.health += received
                self.healing_received += received
        shield_pools.expire_threshold_health(pools, event_time)

    def cadence_certified(self) -> bool:
        return not self.triggered or self.ticks > 0

_LIANDRY_BURN_KEY = "burn_Liandry's Torment"

def _liandry_max_health_reprice(
    source_key: str,
    damage: float,
    event_time: float,
    *,
    pools: Any,
    opening_max_health: float,
    heal_drip: "_ThresholdHealDrip",
) -> tuple[float, float]:
    if source_key != _LIANDRY_BURN_KEY:
        return damage, 0.0
    if not heal_drip.triggered or event_time <= heal_drip.trigger_time + 1e-9:
        return damage, 0.0
    adjusted = damage * pools.max_health / opening_max_health
    return adjusted, adjusted - damage

class PoolAdjustments(NamedTuple):
    liandry_delta: float
    liandry_events: list[dict[str, Any]]
    threshold_health_triggered: bool
    threshold_health_trigger_time: float

class PoolWalk(NamedTuple):
    bonus_total: float
    bonus_by_type: dict[str, float]
    bonus_events: list[dict[str, Any]]
    adjustments: PoolAdjustments

def _simulate_ordered_damage(
    cinderbloom: "delta_amp.AmpSlot | None",
    breakdown: dict[str, Any],
    ability_damages: dict[str, dict[str, Any]],
    target_health: float,
    cast_order: list[str] | None = None,
    *,
    cast_events: list[dict[str, Any]] | None = None,
    target_magic_shield: float = 0.0,
    target_physical_shield: float = 0.0,
    target_general_shield: float = 0.0,
    target_threshold_shield_amount: float = 0.0,
    target_threshold_shield_health_ratio: float = 0.0,
    target_threshold_shield_duration: float = 0.0,
    target_threshold_shield_damage_type: str = "all",
    target_threshold_health_bonus: float = 0.0,
    target_threshold_health_heal: float = 0.0,
    target_threshold_health_ratio: float = 0.0,
    target_threshold_health_duration: float = 0.0,
    roster_target_index: int | None = None,
) -> PoolWalk:
    if cast_order is None:
        cast_order = list(DEFAULT_CAST_ORDER)
    crit_bonus = cinderbloom.bonus_fraction if cinderbloom is not None else 0.0
    pools = shield_pools.build_pools(
        target_health,
        magic_shield=target_magic_shield,
        physical_shield=target_physical_shield,
        general_shield=target_general_shield,
        threshold_shield_amount=target_threshold_shield_amount,
        threshold_shield_health_ratio=target_threshold_shield_health_ratio,
        threshold_shield_duration=target_threshold_shield_duration,
        threshold_shield_damage_type=target_threshold_shield_damage_type,
        threshold_health_bonus=target_threshold_health_bonus,
        threshold_health_heal=target_threshold_health_heal,
        threshold_health_ratio=target_threshold_health_ratio,
        threshold_health_duration=target_threshold_health_duration,
    )
    heal_drip = _ThresholdHealDrip()
    total_bonus = 0.0
    bonus_by_type: dict[str, float] = {}
    bonus_events: list[dict[str, Any]] = []
    liandry_delta = 0.0
    liandry_events: list[dict[str, Any]] = []

    events = _ordered_damage_events(
        breakdown,
        ability_damages,
        cast_order,
        cast_events=cast_events,
        roster_target_index=roster_target_index,
    )

    for event in events:
        damage = event["damage"]
        dtype = event["damage_type"]
        event_time = float(event["time"])
        heal_drip.advance_to(pools, event_time)
        source_key = str(event["source_key"])
        damage, reprice_delta = _liandry_max_health_reprice(
            source_key,
            damage,
            event_time,
            pools=pools,
            opening_max_health=target_health,
            heal_drip=heal_drip,
        )
        liandry_delta += reprice_delta
        if source_key == _LIANDRY_BURN_KEY:
            liandry_events.append(
                {
                    "time": event_time,
                    "damage_type": dtype,
                    "damage": damage,
                    **({"resistance_met": event["resistance_met"]} if "resistance_met" in event else {}),
                }
            )
        event_damage = damage
        if (
            cinderbloom is not None
            and cinderbloom.prices_damage_type(dtype)
            and cinderbloom.live_predicate_holds(Probe.TARGET_HEALTH_FRACTION, pools.health, pools.max_health)
        ):
            bonus = damage * crit_bonus
            total_bonus += bonus
            bonus_by_type[dtype] = bonus_by_type.get(dtype, 0.0) + bonus
            bonus_events.append(
                {
                    "time": event_time,
                    "damage": bonus,
                    "damage_type": dtype,
                    "source_key": f"shadowflame_{cinderbloom.owner}",
                    "trigger_source": event["source_key"],
                }
            )
            event_damage += bonus

        outcome = shield_ledger.absorb(pools, event_damage, dtype, event_time)
        if outcome.threshold_health_triggered:
            heal_drip.start(pools, event_time, outcome)

    return PoolWalk(
        total_bonus,
        bonus_by_type,
        bonus_events,
        PoolAdjustments(liandry_delta, liandry_events, heal_drip.triggered, heal_drip.trigger_time,),
    )
