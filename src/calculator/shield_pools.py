from __future__ import annotations

from dataclasses import dataclass, field
from typing import NamedTuple

PHYSICAL = "physical"

MAGIC = "magic"

GENERAL = "general"

LIFELINE = "Lifeline"


@dataclass(slots=True)
class TimedShield:
    amount: float
    expires_at: float
    pool: str = GENERAL
    source: str = ""


@dataclass(slots=True)
class ThresholdShield:
    amount: float
    health_threshold: float
    duration: float
    damage_type: str = "all"
    triggered: bool = False
    expired_at: float | None = None


@dataclass(slots=True)
class ThresholdHealth:
    bonus: float
    heal: float
    health_ratio: float
    duration: float
    triggered: bool = False
    expires_at: float | None = None
    expired: bool = False


@dataclass(slots=True)
class ShieldPools:
    health: float
    max_health: float
    physical_shield: float = 0.0
    magic_shield: float = 0.0
    general_shield: float = 0.0
    timed: list[TimedShield] = field(default_factory=list)
    threshold_shield: ThresholdShield | None = None
    threshold_health: ThresholdHealth | None = None
    venom_factor: float = 1.0
    damage_taken: float = 0.0
    health_damage: float = 0.0
    overkill: float = 0.0
    shield_absorbed: float = 0.0
    physical_absorbed: float = 0.0
    magic_absorbed: float = 0.0
    general_absorbed: float = 0.0
    threshold_absorbed: float = 0.0
    shield_expired: float = 0.0


class Absorption(NamedTuple):
    absorbed: float
    applied_to_health: float
    overkill: float
    threshold_shield_triggered: bool = False
    threshold_shield_expires_at: float | None = None
    threshold_health_triggered: bool = False
    threshold_health_heal: float = 0.0
    threshold_health_healed: float = 0.0
    threshold_health_reduced: float = 0.0


def build_pools(
    health: float,
    *,
    starting_health: float | None = None,
    magic_shield: float = 0.0,
    physical_shield: float = 0.0,
    general_shield: float = 0.0,
    threshold_shield_amount: float = 0.0,
    threshold_shield_health_ratio: float = 0.0,
    threshold_shield_duration: float = 0.0,
    threshold_shield_damage_type: str = "all",
    threshold_health_bonus: float = 0.0,
    threshold_health_heal: float = 0.0,
    threshold_health_ratio: float = 0.0,
    threshold_health_duration: float = 0.0,
) -> ShieldPools:
    threshold_shield = None
    if threshold_shield_amount > 0.0:
        threshold_shield = ThresholdShield(
            amount=threshold_shield_amount,
            health_threshold=health * max(0.0, threshold_shield_health_ratio),
            duration=max(0.0, threshold_shield_duration),
            damage_type=threshold_shield_damage_type or "all",
        )
    threshold_health = None
    if threshold_health_bonus > 0.0:
        threshold_health = ThresholdHealth(
            bonus=threshold_health_bonus,
            heal=max(0.0, threshold_health_heal),
            health_ratio=max(0.0, threshold_health_ratio),
            duration=max(0.0, threshold_health_duration),
        )
    return ShieldPools(
        health=(health if starting_health is None else max(0.0, min(float(starting_health), health))),
        max_health=health,
        magic_shield=max(0.0, magic_shield),
        physical_shield=max(0.0, physical_shield),
        general_shield=max(0.0, general_shield),
        threshold_shield=threshold_shield,
        threshold_health=threshold_health,
    )


def is_inert(pools: ShieldPools) -> bool:
    threshold_shield = pools.threshold_shield
    threshold_health = pools.threshold_health
    return (
        pools.magic_shield <= 0.0
        and pools.physical_shield <= 0.0
        and pools.general_shield <= 0.0
        and not pools.timed
        and (threshold_shield is None or threshold_shield.amount <= 0.0 or threshold_shield.health_threshold <= 0.0)
        and (
            threshold_health is None
            or threshold_health.bonus <= 0.0
            or threshold_health.health_ratio <= 0.0
            or threshold_health.duration <= 0.0
        )
    )


def grant(pools: ShieldPools, amount: float, *, pool: str = GENERAL, expires_at: float | None = None, source: str = "") -> None:
    remaining, absorbed = _read_pool(pools, pool)
    _write_pool(pools, pool, remaining + amount, absorbed)
    if expires_at is not None:
        pools.timed.append(TimedShield(amount=amount, expires_at=expires_at, pool=pool, source=source))


def expire_timed(pools: ShieldPools, event_time: float) -> float:
    if not pools.timed:
        return 0.0
    surviving: list[TimedShield] = []
    expired_total = 0.0
    for shield in pools.timed:
        if shield.expires_at > event_time + 1e-9:
            surviving.append(shield)
            continue
        amount = max(0.0, shield.amount)
        if amount > 0.0:
            remaining, absorbed = _read_pool(pools, shield.pool)
            _write_pool(pools, shield.pool, max(0.0, remaining - amount), absorbed)
            pools.shield_expired += amount
            expired_total += amount
    pools.timed = surviving
    return expired_total


def expire_temporary_max_health(pools: ShieldPools, amount: float) -> float:
    removed = min(max(0.0, amount), pools.max_health)
    pools.max_health -= removed
    pools.health = min(pools.health, pools.max_health)
    return removed


def expire_threshold_health(pools: ShieldPools, event_time: float) -> float:
    health = pools.threshold_health
    if health is None or not health.triggered or health.expired or health.expires_at is None or event_time < health.expires_at - 1e-9:
        return 0.0
    health.expired = True
    return expire_temporary_max_health(pools, health.bonus)


def _read_pool(pools: ShieldPools, pool: str) -> tuple[float, float]:
    if pool == PHYSICAL:
        return pools.physical_shield, pools.physical_absorbed
    if pool == MAGIC:
        return pools.magic_shield, pools.magic_absorbed
    if pool == GENERAL:
        return pools.general_shield, pools.general_absorbed
    raise ValueError(f"shield_ledger: unknown pool {pool!r}")


def _write_pool(pools: ShieldPools, pool: str, remaining: float, absorbed: float) -> None:
    if pool == PHYSICAL:
        pools.physical_shield, pools.physical_absorbed = remaining, absorbed
    elif pool == MAGIC:
        pools.magic_shield, pools.magic_absorbed = remaining, absorbed
    elif pool == GENERAL:
        pools.general_shield, pools.general_absorbed = remaining, absorbed
    else:
        raise ValueError(f"shield_ledger: unknown pool {pool!r}")
