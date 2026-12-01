"""Live executable conformance against all five `formal/*.tla` specifications.

Verifies every invariant defined across:
  1. formal/ManaflowCharges.tla
  2. formal/ResistanceOrder.tla
  3. formal/ShieldLifecycle.tla
  4. formal/SurvivalActorLifecycle.tla
  5. formal/TimedStacksAndCleanse.tla
directly on live execution traces from the canonical Rust kernel and Python FSMs.
"""

from __future__ import annotations

import math
import random

from src.calculator import control_intervals, resistance, rust_kernel, shield_ledger, shield_pools
from src.calculator.data_bundle import DataBundle
from src.calculator.state_machines import (
    BonePlatingFSM,
    CelestialOppositionFSM,
    LifePhase,
    LifeStateMachine,
    ManaflowChargeFSM,
    RegenWindowFSM,
    VenomWindowFSM,
)


def test_tla_manaflow_charges_live_conformance() -> None:
    """formal/ManaflowCharges.tla: TypeOK, burst <= MaxCharges, pure available_at."""
    fsm = ManaflowChargeFSM(max_charges=2, charge_interval=15.0, charges=1)
    rng = random.Random(101)
    now = 0.0
    for _ in range(200):
        step = rng.choice([0.0, 0.0, 2.5, 7.5, 15.0, 30.0])
        now += step
        before = (fsm.charges, fsm.next_refill_at, fsm.used)
        avail = fsm.available_at(now)
        assert 0 <= avail <= fsm.max_charges
        assert (fsm.charges, fsm.next_refill_at, fsm.used) == before
        burst = 0
        while fsm.spend(now):
            burst += 1
            assert 0 <= fsm.charges <= fsm.max_charges
        assert burst <= fsm.max_charges


def test_tla_resistance_order_live_conformance() -> None:
    """formal/ResistanceOrder.tla: exact 4-step Wiki order; pen never amps positive resist."""
    rng = random.Random(202)
    for _ in range(500):
        opening = rng.uniform(0.0, 400.0)
        flat_red = rng.uniform(0.0, 100.0)
        pct_red = rng.uniform(0.0, 0.50)
        pct_pen = rng.uniform(0.0, 0.45)
        flat_pen = rng.uniform(0.0, 80.0)

        no_flat = rust_kernel.effective_resistance(opening, None, 0.0, pct_red, pct_pen, 0.0, flat_pen)
        assert no_flat >= 0.0
        eff = rust_kernel.effective_resistance(opening, None, flat_red, pct_red, pct_pen, 0.0, flat_pen)
        s1 = opening - flat_red
        s2 = s1 * (1.0 - pct_red) if s1 > 0.0 else s1
        expected = s2 if s2 <= 0.0 else max(0.0, s2 * (1.0 - pct_pen) - flat_pen)
        assert math.isclose(eff, expected, rel_tol=1e-11, abs_tol=1e-11)
        assert math.isclose(resistance.apply_resistance(100.0, eff), rust_kernel.apply_resistance(100.0, eff), rel_tol=1e-12, abs_tol=1e-12)


def test_tla_shield_lifecycle_live_conformance() -> None:
    """formal/ShieldLifecycle.tla: Health, Damage, and Shield conservation + Lifeline invariants."""
    rng = random.Random(303)
    for _ in range(300):
        max_hp = rng.uniform(800.0, 4000.0)
        pools = shield_pools.build_pools(
            max_hp,
            general_shield=rng.uniform(0.0, 300.0),
            magic_shield=rng.uniform(0.0, 300.0),
            threshold_shield_amount=400.0,
            threshold_shield_health_ratio=0.30,
            threshold_shield_duration=4.0,
        )
        init_hp = pools.health
        total_granted = pools.general_shield + pools.magic_shield + pools.physical_shield
        lifeline_fires = 0
        for _ in range(15):
            if rng.random() < 0.25:
                amt = rng.uniform(50.0, 250.0)
                shield_pools.grant(pools, amt)
                total_granted += amt
            before_triggered = bool(pools.threshold_shield and pools.threshold_shield.triggered)
            cls = rng.choice(["physical", "magic", "true"])
            shield_ledger.absorb(pools, rng.uniform(20.0, 500.0), cls, event_time=1.0)
            if not before_triggered and pools.threshold_shield and pools.threshold_shield.triggered:
                lifeline_fires += 1
                total_granted += 400.0
            assert lifeline_fires <= 1
            assert math.isclose(init_hp - pools.health, pools.health_damage, rel_tol=1e-9, abs_tol=1e-6)
            assert math.isclose(
                pools.damage_taken, pools.shield_absorbed + pools.health_damage + pools.overkill, rel_tol=1e-9, abs_tol=1e-6
            )
            remaining = pools.general_shield + pools.magic_shield + pools.physical_shield
            assert math.isclose(total_granted, pools.shield_absorbed + pools.shield_expired + remaining, rel_tol=1e-9, abs_tol=1e-6)


def test_tla_survival_actor_lifecycle_live_conformance() -> None:
    """formal/SurvivalActorLifecycle.tla: LifeFSM revive-once, Celestial no-refresh, Doran's single window, Venom & Bone Plating."""
    life = LifeStateMachine(revive_available=True)
    assert life.take_lethal(2.0, 10.0, 4.0) is LifePhase.REVIVE_STASIS
    assert life.complete_revive(6.0) is True
    assert life.phase is LifePhase.REVIVED
    assert life.take_lethal(8.0, 10.0, 4.0) is LifePhase.DEAD
    assert life.complete_revive(12.0) is False

    cel = CelestialOppositionFSM(multiplier=0.65, linger=2.0, cooldown=20.0)
    assert cel.on_damage_received(1.0) == 0.65
    assert cel.on_damage_received(2.5) == 0.65
    assert cel.on_damage_received(3.1) == 1.0

    regen = RegenWindowFSM()
    t1 = regen.schedule_ticks(0.0, 8.0, 1.0, 20.0)
    t2 = regen.schedule_ticks(2.0, 8.0, 1.0, 20.0)
    assert len(set(t1) & set(t2)) == 0

    bp = BonePlatingFSM(flat_reduction=40.0, hits_max=3, window=1.5, cooldown=55.0)
    assert [bp.on_hit(t)[0] for t in (0.0, 0.2, 0.4, 0.6, 0.8)] == [False, True, True, True, False]

    venom = VenomWindowFSM()
    assert venom.on_hit(1.0, 0.65, 3.0) == (True, 0.65)
    assert venom.on_hit(2.0, 0.65, 3.0) == (False, 0.65)
    assert venom.on_hit(2.5, 0.50, 3.0) == (True, 0.50)
    assert venom.factor_at(4.0) == 1.0


def test_tla_timed_stacks_and_cleanse_live_conformance() -> None:
    """formal/TimedStacksAndCleanse.tla: Cleanse truncates active, keeps historical, never deletes future."""
    intervals = [
        {"kind": "stun", "start": 0.0, "end": 0.5},
        {"kind": "stun", "start": 0.8, "end": 2.0},
        {"kind": "stun", "start": 2.5, "end": 3.5},
    ]
    cleaned, _removed = control_intervals.truncate_intervals(intervals, 1.0, frozenset({"stun", "root", "silence"}))
    assert any(iv["start"] == 0.0 and iv["end"] == 0.5 for iv in cleaned)
    assert any(iv["start"] == 0.8 and iv["end"] == 1.0 for iv in cleaned)
    assert any(iv["start"] == 2.5 and iv["end"] == 3.5 for iv in cleaned)


def test_immutable_data_bundle_deterministically_sorted() -> None:
    """Pillar 5: DataBundle exposes frozen, deterministically sorted static data."""
    bundle = DataBundle.load()
    assert list(bundle.champions) == sorted(bundle.champions)
    assert list(bundle.items) == sorted(bundle.items)
    assert list(bundle.runes) == sorted(bundle.runes)
    assert len(bundle.champions) == 173
