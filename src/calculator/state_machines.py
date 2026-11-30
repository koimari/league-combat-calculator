"""Explicit finite state machines for combat lifecycles.

Every combat mechanic that changes phase over time lives here as a typed FSM
with an explicit ``Enum`` phase, checked transitions, and optional TLA+ trace
observation for ``everystate conform`` verification against ``formal/*.tla``.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Callable

TraceSink = Callable[[str | None, dict[str, Any]], None]

_EPS = 1e-9


class LifePhase(str, Enum):
    ALIVE = "Alive"
    REVIVE_STASIS = "ReviveStasis"
    REVIVED = "Revived"
    DEAD = "Dead"


class CelestialPhase(str, Enum):
    READY = "Ready"
    LINGERING = "Lingering"
    COOLDOWN = "Cooldown"


class BonePlatingPhase(str, Enum):
    READY = "Ready"
    ARMED = "Armed"
    COOLDOWN = "Cooldown"


class SpellShieldPhase(str, Enum):
    UNARMED = "Unarmed"
    ARMED = "Armed"
    CONSUMED = "Consumed"


@dataclass(slots=True)
class LifeStateMachine:
    """Explicit actor life/death/revive lifecycle: Alive -> ReviveStasis -> Revived -> Dead."""

    phase: LifePhase = LifePhase.ALIVE
    revive_available: bool = False
    death_time: float | None = None
    first_death_time: float | None = None
    revive_time: float | None = None
    revive_stasis_until: float = 0.0
    _trace: TraceSink | None = field(default=None, repr=False)

    def _emit(self, action: str | None) -> None:
        if self._trace is not None:
            self._trace(
                action,
                {
                    "lifePhase": self.phase.value,
                    "reviveAvailable": self.revive_available,
                },
            )

    @property
    def is_alive(self) -> bool:
        return self.phase in (LifePhase.ALIVE, LifePhase.REVIVED)

    def take_lethal(
        self, event_time: float, duration: float, revive_stasis_duration: float = 0.0
    ) -> LifePhase:
        if not self.is_alive:
            return self.phase
        if self.first_death_time is None:
            self.first_death_time = event_time
        self.death_time = min(duration, event_time)
        if self.revive_available and revive_stasis_duration > 0.0:
            self.revive_available = False
            self.phase = LifePhase.REVIVE_STASIS
            self.revive_stasis_until = event_time + revive_stasis_duration
        else:
            self.phase = LifePhase.DEAD
        self._emit("TakeLethal")
        return self.phase

    def complete_revive(self, event_time: float) -> bool:
        if self.phase is not LifePhase.REVIVE_STASIS:
            return False
        self.phase = LifePhase.REVIVED
        self.death_time = None
        self.revive_time = event_time
        self._emit("CompleteRevive")
        return True


@dataclass(slots=True)
class CelestialOppositionFSM:
    """Explicit Celestial Opposition lifecycle: Ready -> Lingering(linger) -> Cooldown(cd) -> Ready."""

    multiplier: float = 1.0
    linger: float = 0.0
    cooldown: float = 0.0
    phase: CelestialPhase = CelestialPhase.READY
    linger_until: float = 0.0
    ready_at: float = 0.0
    _trace: TraceSink | None = field(default=None, repr=False)

    def _advance(self, now: float) -> None:
        if self.phase is CelestialPhase.LINGERING and now >= self.linger_until - _EPS:
            self.phase = CelestialPhase.COOLDOWN
        if self.phase is CelestialPhase.COOLDOWN and now >= self.ready_at - _EPS:
            self.phase = CelestialPhase.READY

    def on_damage_received(self, now: float) -> float:
        """Apply incoming damage multiplier if active/arming; return multiplier."""
        if self.multiplier >= 1.0 or self.multiplier <= 0.0:
            return 1.0
        self._advance(now)
        if self.phase is CelestialPhase.READY:
            self.phase = CelestialPhase.LINGERING
            self.linger_until = now + self.linger if self.linger > 0.0 else float("inf")
            self.ready_at = now + self.linger + self.cooldown
            return self.multiplier
        if self.phase is CelestialPhase.LINGERING:
            return self.multiplier
        return 1.0


@dataclass(slots=True)
class BonePlatingFSM:
    """Explicit Bone Plating lifecycle: Ready -> Armed(3 hits, 1.5s) -> Cooldown -> Ready."""

    flat_reduction: float
    hits_max: int
    window: float
    cooldown: float
    phase: BonePlatingPhase = BonePlatingPhase.READY
    hits_left: int = 0
    active_until: float = 0.0
    ready_at: float = 0.0

    def _advance(self, now: float) -> None:
        if self.phase is BonePlatingPhase.ARMED and (
            self.hits_left <= 0 or now >= self.active_until - _EPS
        ):
            self.phase = BonePlatingPhase.COOLDOWN
        if self.phase is BonePlatingPhase.COOLDOWN and now >= self.ready_at - _EPS:
            self.phase = BonePlatingPhase.READY

    def on_hit(self, now: float) -> tuple[bool, float]:
        """Return ``(reduced, flat_reduction)``. First hit arms without reducing itself."""
        self._advance(now)
        if self.phase is BonePlatingPhase.READY:
            self.phase = BonePlatingPhase.ARMED
            self.hits_left = self.hits_max
            self.active_until = now + self.window
            self.ready_at = now + self.cooldown
            return False, 0.0
        if self.phase is BonePlatingPhase.ARMED and self.hits_left > 0:
            self.hits_left -= 1
            if self.hits_left <= 0:
                self.phase = BonePlatingPhase.COOLDOWN
            return True, self.flat_reduction
        return False, 0.0


@dataclass(slots=True)
class RegenWindowFSM:
    """Single-instance refreshing regeneration window (Doran's Shield / Second Wind).

    At most one active regen window may run at a time: a subsequent hit refreshes
    the end timestamp rather than stacking overlapping tick schedules.
    """

    active_until: float = -1.0
    last_tick_scheduled: float = -1.0

    def schedule_ticks(
        self, now: float, duration: float, interval: float, limit: float
    ) -> list[float]:
        """Return only the newly extended tick timestamps in ``(last_tick, min(now+duration, limit)]``."""
        if duration <= 0.0 or interval <= 0.0:
            return []
        end = min(limit, now + duration)
        if now >= self.active_until - _EPS:
            # Fresh window
            start = now + interval
            self.active_until = now + duration
            self.last_tick_scheduled = now
        else:
            # Refresh existing window without duplicating already-scheduled ticks
            self.active_until = max(self.active_until, now + duration)
            start = max(now + interval, self.last_tick_scheduled + interval)
        ticks: list[float] = []
        t = start
        while t <= end + _EPS:
            ticks.append(t)
            self.last_tick_scheduled = t
            t += interval
        return ticks


@dataclass(slots=True)
class VenomWindowFSM:
    """Explicit Serpent's Fang Shield Reaver debuff window.

    Per https://wiki.leagueoflegends.com/en-us/Serpent%27s_Fang:
    - Does NOT refresh duration while already active.
    - Reduces existing active non-magic shields when applied (and future non-magic shields while active).
    """

    active_until: float = -1.0
    keep_factor: float = 1.0

    def factor_at(self, now: float) -> float:
        if now >= self.active_until - _EPS:
            self.keep_factor = 1.0
            self.active_until = -1.0
            return 1.0
        return self.keep_factor

    def on_hit(self, now: float, keep_factor: float, duration: float) -> tuple[bool, float]:
        """Return ``(newly_applied, active_keep_factor)``."""
        if now >= self.active_until - _EPS:
            self.active_until = now + duration
            self.keep_factor = keep_factor
            return True, self.keep_factor
        # Active window does NOT refresh duration; a stronger melee venom can deepen factor.
        if keep_factor < self.keep_factor:
            self.keep_factor = keep_factor
            return True, self.keep_factor
        return False, self.keep_factor


@dataclass(slots=True)
class ManaflowChargeFSM:
    """Explicit token-bucket charge bank for Manaflow (Tear family).

    Strictly enforces ``0 <= charges <= max_charges`` at every instant and never
    allows waiting to bank more than ``max_charges`` instantaneous bursts.
    """

    max_charges: int
    charge_interval: float
    charges: int = 1
    next_refill_at: float = 0.0
    used: int = 0
    _trace: TraceSink | None = field(default=None, repr=False)

    def __post_init__(self) -> None:
        self.charges = min(self.max_charges, max(0, self.charges))
        self.next_refill_at = self.charge_interval

    def _refill_to(self, now: float) -> None:
        if self.charge_interval <= 0.0:
            return
        if self.charges >= self.max_charges:
            self.next_refill_at = now + self.charge_interval
            return
        if now >= self.next_refill_at - _EPS:
            gained = 1 + int((now - self.next_refill_at + _EPS) // self.charge_interval)
            self.charges = min(self.max_charges, self.charges + gained)
            if self.charges >= self.max_charges:
                self.next_refill_at = now + self.charge_interval
            else:
                self.next_refill_at += gained * self.charge_interval

    def available_at(self, now: float) -> int:
        self._refill_to(now)
        return self.charges

    def spend(self, now: float) -> bool:
        self._refill_to(now)
        if self.charges <= 0:
            return False
        was_full = self.charges >= self.max_charges
        self.charges -= 1
        self.used += 1
        if was_full:
            self.next_refill_at = now + self.charge_interval
        if self._trace is not None:
            self._trace(
                "SpendCharge",
                {"charges": self.charges, "used": self.used},
            )
        return True
