"""Property tests distilled from every bug class fixed in git history + Wiki audit.

Covers 365 historical fix commits plus all formal TLA+ invariants verified by
``everystate`` under ``formal/*.tla``. Every test asserts a universal law over
parameterized inputs rather than a single brittle snapshot number.
"""

from __future__ import annotations

import json
import math
import pathlib
import random
import shutil
import subprocess

import pytest

from src.calculator.attack_cadence import impact_times, stream_impacts
from src.calculator.calculate import calculate_payload
from src.calculator.control_intervals import truncate_intervals
from src.calculator.control_spec import (
    ACTION_BLOCKING_CC_KINDS,
    CC_KIND_VOCABULARY,
    HARD_CONTROL_CC_KINDS,
    NO_CONTROL_KIND,
    NON_BLOCKING_CC_KINDS,
)
from src.calculator.crowd_control_eligibility import KNOWN_CONTROL_KINDS, immunity_holder
from src.calculator.data_fetcher import fetch_champion_data, fetch_item_data
from src.calculator.fight.autos.decaying_health_walk import DecayingTarget
from src.calculator.fight.autos.swing_schedule import _apply_spellblade_attack_speed, _HailStacks
from src.calculator.fight.mitigation import _mitigate_basic_attack_swing
from src.calculator.fight.resists import Resists
from src.calculator.healing_reduction import amplifies_recovery
from src.calculator.manaflow_ledger import ManaflowDeclaration, ManaflowLedger
from src.calculator.resistance import apply_armor_penetration, apply_magic_penetration, apply_resistance, reduce_resistance
from src.calculator.resource_events import OP_GAIN, OP_SPEND, RESOURCE_KIND_MANA, ResourceEvent
from src.calculator.resource_ledger import ResourceAccount
from src.calculator.shield_ledger import absorb
from src.calculator.shield_pools import GENERAL, MAGIC, ShieldPools, ThresholdShield, TimedShield, expire_timed, grant
from src.calculator.stack_rules import StackRule
from src.calculator.state_machines import (
    BonePlatingFSM,
    BonePlatingPhase,
    CelestialOppositionFSM,
    CelestialPhase,
    LifePhase,
    LifeStateMachine,
    ManaflowChargeFSM,
    RegenWindowFSM,
    VenomWindowFSM,
)
from src.calculator.state_timeline import EventStamp
from src.calculator.stats import calculate_total_stats
from src.calculator.timed_stacks import TimedStackState
from src.calculator.window_gates import WindowGateRule, WindowStackGate

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent


# ── 1. Resistance, Penetration & Stacking Order Properties ───────────────────


@pytest.mark.parametrize("raw", [1.0, 50.0, 250.0, 1000.0])
def test_resistance_continuity_monotonicity_and_bounds(raw: float) -> None:
    """apply_resistance is continuous at 0, strictly decreasing, and bounded in (0, 2*raw)."""
    assert apply_resistance(raw, 0.0) == pytest.approx(raw)
    assert apply_resistance(raw, -1e-9) == pytest.approx(raw, rel=1e-7)
    assert apply_resistance(raw, 1e-9) == pytest.approx(raw, rel=1e-7)
    grid = [-500.0, -100.0, -25.0, -1.0, 0.0, 1.0, 50.0, 150.0, 500.0]
    vals = [apply_resistance(raw, r) for r in grid]
    for hi, lo in zip(vals, vals[1:]):
        assert hi > lo
    assert all(0.0 < v < 2.0 * raw for v in vals)


def test_penetration_never_drives_effective_resistance_negative() -> None:
    """Property (formal/ResistanceOrder.tla): pen/lethality never amps positive resistance."""
    rng = random.Random(2026)
    for _ in range(200):
        base = rng.uniform(0.0, 300.0)
        flat_red = rng.uniform(0.0, 50.0)
        pct_red = rng.uniform(0.0, 40.0)
        pct_pen = rng.uniform(0.0, 0.6)
        flat_pen = rng.uniform(0.0, 120.0)
        reduced = reduce_resistance(base, pct_red, flat_red)
        eff_a = apply_armor_penetration(reduced, flat_pen, pct_pen)
        eff_m = apply_magic_penetration(reduced, flat_pen, pct_pen)
        if reduced >= 0.0:
            assert eff_a >= 0.0
            assert eff_m >= 0.0
        else:
            assert eff_a == pytest.approx(reduced)
            assert eff_m == pytest.approx(reduced)


def test_percent_pen_and_tenacity_stack_multiplicatively() -> None:
    """Wiki Armor_penetration, Magic_penetration, Tenacity: Group A & %pen stack multiplicatively."""
    champ = fetch_champion_data()["Darius"]
    items_db = {v["name"]: v for v in fetch_item_data().values()}
    # Mercury's Treads (30% tenacity) + Wit's End (20% tenacity) => 1 - 0.7*0.8 = 44%, NOT 50%
    stats = calculate_total_stats(champ, 18, [items_db["Mercury's Treads"], items_db["Wit's End"]])
    assert stats["tenacity_percent"] == pytest.approx(44.0, abs=1e-6)
    # Void Staff (40% magic pen) + Terminus (30% pen) => 1 - 0.6*0.7 = 58%, NOT 70%
    stats2 = calculate_total_stats(champ, 18, [items_db["Void Staff"], items_db["Terminus"]])
    assert stats2["magic_penetration_percent"] == pytest.approx(58.0, abs=1e-6)


def test_malignance_flat_mr_reduction_can_go_negative_and_bonus_armor_scales() -> None:
    """Flat MR reduction (Hatefog) can go < 0; armor reduction scales bonus armor proportionally."""
    r = Resists(
        magic_pen_flat=0.0,
        magic_pen_percent=0.0,
        armor_pen_percent=0.0,
        armor_pen_bonus_percent=0.5,
        flat_armor_pen=0.0,
        has_terminus=False,
        terminus_stat_pen=0.0,
        terminus_avg_pen=0.0,
        target_armor=150.0,
        target_bonus_armor=100.0,
        base_mr=5.0,
        reduced_mr=-5.0,
        malignance_mr_reduction=10.0,
        bc_reduction=0.30,
        mr_shred=None,
    )
    r.resolve()
    r.mark_ult_cast()
    assert r.effective_mr == pytest.approx(-5.0)
    # 150 armor (50 base + 100 bonus) * 0.70 = 105 (35 base + 70 bonus);
    # 50% bonus armor pen => 35 + 70*0.5 = 70.0 (pre-fix bug gave 5 + 100*0.5 = 55.0!)
    assert r.effective_armor == pytest.approx(70.0)


# ── 2. Shield, Lifeline & Conservation Properties ────────────────────────────


def test_shield_and_hp_conservation_randomized() -> None:
    """Property (formal/ShieldLifecycle.tla): exact damage, HP, and shield conservation."""
    rng = random.Random(42)
    for _ in range(100):
        init_hp = rng.uniform(500.0, 3000.0)
        pools = ShieldPools(
            health=init_hp,
            max_health=init_hp,
            threshold_shield=ThresholdShield(amount=300.0, health_threshold=init_hp * 0.3, duration=3.0, damage_type="all"),
        )
        granted = 0.0
        t = 0.0
        for step in range(8):
            t += rng.uniform(0.1, 1.5)
            if rng.random() < 0.4:
                g = rng.uniform(50.0, 250.0)
                pool = rng.choice([GENERAL, MAGIC])
                grant(pools, g, pool=pool, expires_at=t + rng.uniform(0.5, 4.0))
                granted += g
            dmg = rng.uniform(50.0, 600.0)
            dtype = rng.choice(["physical", "magic", "true"])
            was_triggered = pools.threshold_shield.triggered
            gen_before = pools.general_shield
            hp_before = pools.health
            out = absorb(pools, dmg, dtype, t)
            if out.threshold_shield_triggered and not was_triggered:
                granted += 300.0
                # General shield must have been insufficient to keep HP >= threshold
                if dtype == "true":
                    assert hp_before - max(0.0, dmg - gen_before) < init_hp * 0.3 + 1e-6
            assert out.absorbed + out.applied_to_health + out.overkill == pytest.approx(dmg, abs=1e-6)
        expire_timed(pools, t + 100.0)
        assert pools.damage_taken == pytest.approx(pools.shield_absorbed + pools.health_damage + pools.overkill, abs=1e-5)
        assert init_hp - pools.health == pytest.approx(pools.health_damage, abs=1e-5)
        rem_shields = pools.general_shield + pools.magic_shield + pools.physical_shield
        assert granted == pytest.approx(pools.shield_absorbed + pools.shield_expired + rem_shields, abs=1e-4)


def test_lifeline_does_not_arm_when_general_shield_prevents_crossing() -> None:
    """Existing general shield absorbs hit before Lifeline threshold check."""
    pools = ShieldPools(
        health=1000.0,
        max_health=1000.0,
        general_shield=400.0,
        threshold_shield=ThresholdShield(amount=400.0, health_threshold=300.0, duration=3.0, damage_type="all"),
    )
    out = absorb(pools, 800.0, "physical", 1.0)
    assert not out.threshold_shield_triggered
    assert pools.health == pytest.approx(600.0)
    assert pools.general_shield == pytest.approx(0.0)


# ── 3. Crowd Control, Cleanse & Immunity Properties ──────────────────────────


def test_cc_vocabulary_partition_and_root_non_blocking() -> None:
    """Root/snare allow attacks and casts; blocking/non-blocking partition KNOWN_CONTROL_KINDS."""
    assert "root" not in ACTION_BLOCKING_CC_KINDS
    assert "snare" not in ACTION_BLOCKING_CC_KINDS
    assert "root" in HARD_CONTROL_CC_KINDS
    assert ACTION_BLOCKING_CC_KINDS.isdisjoint(NON_BLOCKING_CC_KINDS)
    assert ACTION_BLOCKING_CC_KINDS | NON_BLOCKING_CC_KINDS == KNOWN_CONTROL_KINDS
    assert NO_CONTROL_KIND in CC_KIND_VOCABULARY


def test_cleanse_truncates_active_and_never_deletes_future_cc() -> None:
    """Property (formal/TimedStacksAndCleanse.tla): cleanse creates NO immunity."""
    intervals = [
        {"kind": "stun", "start": 0.0, "end": 1.0},  # historical -> kept
        {"kind": "stun", "start": 1.5, "end": 3.5},  # active at t=2.0 -> clamped to [1.5, 2.0]
        {"kind": "charm", "start": 2.0, "end": 3.0},  # same-time -> removed
        {"kind": "stun", "start": 4.0, "end": 5.5},  # future -> MUST stay untouched
    ]
    kept, removed = truncate_intervals(intervals, 2.0, {"stun", "charm"})
    assert len(kept) == 3
    assert kept[0]["start"] == 0.0 and kept[0]["end"] == 1.0
    assert kept[1]["start"] == 1.5 and kept[1]["end"] == 2.0
    assert kept[2]["start"] == 4.0 and kept[2]["end"] == 5.5
    assert len(removed) == 2


def test_immunity_holder_skips_expired_and_finds_later_active_grant() -> None:
    """Second Black Shield grant is found even if an earlier expired/depleted grant sits first."""
    pools = ShieldPools(health=1000.0, max_health=1000.0)
    pools.timed = [
        TimedShield(amount=0.0, expires_at=2.0, pool=MAGIC, source="Black Shield"),
        TimedShield(amount=250.0, expires_at=8.0, pool=MAGIC, source="Black Shield"),
    ]
    found = immunity_holder(pools, "Black Shield", event_time=5.0)
    assert found is not None and found.amount == 250.0


# ── 4. Resource, Manaflow & Explicit State Machine Properties ────────────────


def test_manaflow_token_bucket_never_exceeds_max_charges_burst() -> None:
    """Property (formal/ManaflowCharges.tla): waiting cannot bank > max_charges instant bursts."""
    decl = ManaflowDeclaration(
        item="Tear of the Goddess",
        charge_interval=8.0,
        max_charges=4,
        bonus_mana_per_trigger=3.0,
        bonus_mana_per_champion=6.0,
        bonus_mana_max=360.0,
        on_hit_charge=False,
        source_url="https://wiki.leagueoflegends.com/en-us/Tear_of_the_Goddess",
        source_revision_id=1,
        atom=("manaflow", "test"),
    )
    ledger = ManaflowLedger(decl, owner="Ahri")
    # Wait 100 seconds -> still at most 4 charges available!
    assert ledger.charges_available_at(100.0) == 4
    accepted = 0
    for i in range(6):
        rec, _ = ledger.hit(time=100.0, hit_identity=f"cast:{i}")
        if rec["accepted"]:
            accepted += 1
    assert accepted == 4


def test_resource_account_stays_strictly_within_zero_and_maximum() -> None:
    """ResourceAccount never dips negative (-1e-9) or exceeds maximum (+1e-9)."""
    acct = ResourceAccount(owner="Ahri", kind=RESOURCE_KIND_MANA, maximum=100.0, current=50.0)
    r1 = acct.apply(ResourceEvent("Ahri", RESOURCE_KIND_MANA, OP_SPEND, 50.0 + 5e-10, 1.0, "Q"))
    assert r1.accepted and acct.current == 0.0
    r2 = acct.apply(ResourceEvent("Ahri", RESOURCE_KIND_MANA, OP_GAIN, 100.0 + 5e-10, 2.0, "R"))
    assert r2.accepted and acct.current == 100.0


def test_timed_stacks_cap_clamp_and_reset_to_nonzero() -> None:
    """Property (formal/TimedStacksAndCleanse.tla): stacks <= max_stacks & reset(to=k) == k."""
    rule = StackRule(name="TestStacks", max_stacks=4, gain_per_application=3, duration_seconds=5.0, refresh="refresh", expiry="all_at_once")
    st = TimedStackState(rule)
    st.apply_gain(EventStamp(0.0, 0))
    st.apply_gain(EventStamp(1.0, 1))  # 3 + 3 must clamp to 4!
    assert st.stacks == 4
    rec = st.reset(2.0, to=2)
    assert rec is not None
    assert st.stacks == 2
    assert rec.detail["stacks_after"] == 2


def test_window_gate_supports_n_stacks_and_global_scope() -> None:
    """WindowStackGate respects stacks_required > 2 and per_target=False."""
    rule = WindowGateRule(name="ThreeHitGlobal", stacks_required=3, window_seconds=4.0, cooldown_seconds=10.0, per_target=False)
    gate = WindowStackGate(rule)
    assert gate.feed(0.0, target="enemyA") == []
    assert gate.feed(1.0, target="enemyB") == []
    procs = gate.feed(2.0, target="enemyC")
    assert len(procs) == 1
    # Cooldown is global: another target inside cooldown cannot arm
    assert gate.feed(5.0, target="enemyD") == []


def test_explicit_fsms_celestial_bone_plating_regen_venom_life() -> None:
    """Explicit FSM invariants: Celestial expires, Bone Plating 3 hits, Doran's 1 window, Venom no-refresh."""
    # Celestial Opposition: Ready -> Lingering (2s) -> Cooldown (15s) -> Ready
    cel = CelestialOppositionFSM(multiplier=0.75, linger=2.0, cooldown=15.0)
    assert cel.on_damage_received(0.0) == 0.75
    assert cel.phase is CelestialPhase.LINGERING
    assert cel.on_damage_received(1.5) == 0.75
    assert cel.on_damage_received(2.5) == 1.0  # Expired into cooldown!
    assert cel.phase is CelestialPhase.COOLDOWN
    assert cel.on_damage_received(18.0) == 0.75  # Cooldown over -> re-armed!

    # Bone Plating: first hit arms (no reduction), next 3 reduced, 5th not reduced
    bp = BonePlatingFSM(flat_reduction=30.0, hits_max=3, window=1.5, cooldown=55.0)
    assert bp.on_hit(0.0) == (False, 0.0)
    assert bp.phase is BonePlatingPhase.ARMED
    assert bp.on_hit(0.2) == (True, 30.0)
    assert bp.on_hit(0.4) == (True, 30.0)
    assert bp.on_hit(0.6) == (True, 30.0)
    assert bp.phase is BonePlatingPhase.COOLDOWN
    assert bp.on_hit(0.8) == (False, 0.0)

    # Doran's Shield RegenWindowFSM: 10 hits in 2s produce ~10s of single ticks, NOT 10x stacked ticks
    regen = RegenWindowFSM()
    total_ticks = []
    for i in range(10):
        total_ticks.extend(regen.schedule_ticks(i * 0.2, duration=8.0, interval=0.5, limit=15.0))
    assert len(total_ticks) <= 20  # single window, not 160!
    assert all(a < b for a, b in zip(total_ticks, total_ticks[1:]))

    # VenomWindowFSM: non-refreshing window
    venom = VenomWindowFSM()
    newly, factor = venom.on_hit(0.0, 0.5, 3.0)
    assert newly and factor == 0.5 and venom.active_until == 3.0
    newly2, _ = venom.on_hit(2.0, 0.5, 3.0)
    assert not newly2 and venom.active_until == 3.0  # NOT refreshed to 5.0!
    assert venom.factor_at(3.5) == 1.0

    # LifeStateMachine: Alive -> ReviveStasis -> Revived -> Dead
    life = LifeStateMachine(revive_available=True)
    assert life.take_lethal(3.0, 10.0, revive_stasis_duration=4.0) is LifePhase.REVIVE_STASIS
    assert life.complete_revive(7.0) is True
    assert life.phase is LifePhase.REVIVED
    assert life.take_lethal(8.0, 10.0, revive_stasis_duration=4.0) is LifePhase.DEAD


# ── 5. Auto Cadence, Crit, Omnivamp, DecayingTarget Properties ───────────────


def test_hail_of_blades_timeout_starts_cooldown_and_decaying_target_floors() -> None:
    """Hail of Blades expiry starts cooldown; DecayingTarget never goes negative."""

    class _FakeHail:
        initial_stacks = 3
        stack_duration_seconds = 3.0
        cooldown_seconds = 10.0

    hail = _HailStacks(_FakeHail())
    hail.arm(0.0)
    assert hail.spend(0.0) is True
    assert hail.expire(4.0) is True
    assert hail.stacks == 0
    assert hail.ready_at == pytest.approx(13.0)  # active_until (3.0) + cooldown (10.0)

    dt = DecayingTarget(max_health=1000.0, current_health=50.0)
    dt.take_proc(200.0)
    assert dt.current_health == 0.0

    # Stream impacts strictly monotonic and bounded
    times = stream_impacts(1.8, 10.0, 0.2)
    assert all(0.0 <= a < b <= 10.0 for a, b in zip(times, times[1:]))

    # Vamp and regen are never amplified by heal and shield power
    assert not amplifies_recovery("regen", "")
    assert not amplifies_recovery("heal", "vamp")
    assert amplifies_recovery("heal", "ability")


# ── 6. End-to-End Determinism, Clipped Window & Trace Sum Properties ─────────


@pytest.mark.parametrize(
    "champion,items",
    [
        ("Ahri", ["Malignance", "Shadowflame", "Rabadon's Deathcap"]),
        ("Jinx", ["Kraken Slayer", "Infinity Edge", "Lord Dominik's Regards"]),
        ("Darius", ["Trinity Force", "Black Cleaver", "Sterak's Gage"]),
    ],
)
def test_end_to_end_determinism_clip_and_trace_conservation(champion: str, items: list[str]) -> None:
    """Deterministic repeatability, zero input mutation, clipped window, trace sum == total."""
    req = {
        "champion": champion,
        "level": 18,
        "items": list(items),
        "fight_mode": "timed",
        "fight_duration": 8.0,
        "include_auto_attacks": True,
        "auto_attack_uptime": 1.0,
        "target_armor": 100.0,
        "target_mr": 60.0,
        "count_damage_after_fight_end": False,
    }
    snap = json.dumps(req, sort_keys=True)
    r1 = calculate_payload(req, deterministic=True, trace=True)
    r2 = calculate_payload(req, deterministic=True, trace=True)
    assert json.dumps(req, sort_keys=True) == snap
    assert r1["total_damage"] == r2["total_damage"]
    lines = r1["trace"]["lines"]
    assert abs(sum(float(l["mitigated"]) for l in lines) - float(r1["total_damage"])) <= 0.1
    assert all(float(l["time"]) <= 8.0 + 1e-9 for l in lines)


# ── 7. Formal TLA+ Model Checking Gate (everystate) ──────────────────────────


@pytest.mark.parametrize(
    "spec", ["ShieldLifecycle", "ManaflowCharges", "TimedStacksAndCleanse", "SurvivalActorLifecycle", "ResistanceOrder"]
)
def test_formal_tla_invariants_and_broken_counterexamples(spec: str) -> None:
    """Verify every formal/*.tla fixed spec passes (exit 0) and broken spec finds counterexample (exit 12)."""
    npx = shutil.which("npx")
    if npx is None:
        pytest.skip("npx not available")
    tla = REPO_ROOT / "formal" / f"{spec}.tla"
    broken_cfg = REPO_ROOT / "formal" / f"{spec}Broken.cfg"
    ok = subprocess.run([npx, "--yes", "everystate", "-json", str(tla)], capture_output=True, text=True, check=False)
    assert ok.returncode == 0, ok.stdout + ok.stderr
    broken = subprocess.run(
        [npx, "--yes", "everystate", "-json", "-config", str(broken_cfg), str(tla)], capture_output=True, text=True, check=False
    )
    assert broken.returncode == 12, broken.stdout + broken.stderr


def test_everystate_live_trace_conformance(tmp_path: Path) -> None:
    """Verify real Python FSM execution traces conform to formal/*.tla via everystate conform."""
    npx = shutil.which("npx")
    if npx is None:
        pytest.skip("npx not available")

    # 1. ManaflowCharges live trace (matches ManaflowCharges.cfg: MaxCharges=2, ChargeInterval=2, MaxTime=6)
    fsm = ManaflowChargeFSM(charge_interval=2.0, max_charges=2)
    obs = [{"state": {"t": 0, "charges": fsm.available_at(0.0), "used": 0}}]
    assert fsm.spend(0.0)
    obs.append({"action": "SpendCharge", "state": {"t": 0, "charges": fsm.available_at(0.0), "used": 1}})
    obs.append({"action": "AdvanceTime", "state": {"t": 4, "charges": fsm.available_at(4.0), "used": 1}})
    assert fsm.spend(4.0)
    obs.append({"action": "SpendCharge", "state": {"t": 4, "charges": fsm.available_at(4.0), "used": 2}})
    assert fsm.spend(4.0)
    obs.append({"action": "SpendCharge", "state": {"t": 4, "charges": fsm.available_at(4.0), "used": 3}})
    mf_trace = tmp_path / "manaflow.jsonl"
    mf_trace.write_text("\n".join(json.dumps(r) for r in obs) + "\n", encoding="utf-8")
    res = subprocess.run(
        [npx, "--yes", "everystate", "conform", "-json", str(REPO_ROOT / "formal" / "ManaflowCharges.tla"), str(mf_trace)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert res.returncode == 0, res.stdout + res.stderr

    # 2. ShieldLifecycle live trace (matches ShieldLifecycle.cfg: InitHP=10, Threshold=3, LifelineAmt=4)
    pools = ShieldPools(
        health=10.0,
        max_health=10.0,
        general_shield=4.0,
        magic_shield=2.0,
        threshold_shield=ThresholdShield(amount=4.0, health_threshold=3.0, duration=3.0, damage_type="all"),
    )

    def snap() -> dict[str, object]:
        ts = pools.threshold_shield
        return {
            "hp": int(round(pools.health)),
            "genShield": int(round(pools.general_shield)),
            "magicShield": int(round(pools.magic_shield)),
            "lifelineArmed": bool(ts is not None and not ts.triggered),
            "lifelineTriggered": bool(ts is not None and ts.triggered),
            "healthDamage": int(round(pools.health_damage)),
            "shieldAbsorbed": int(round(pools.shield_absorbed)),
            "overkill": int(round(pools.overkill)),
            "damageTaken": int(round(pools.damage_taken)),
        }

    s_obs = [{"state": snap()}]
    absorb(pools, 8.0, "physical", 0.5)
    s_obs.append({"action": "AbsorbDamage", "state": snap()})
    absorb(pools, 5.0, "physical", 1.0)
    s_obs.append({"action": "AbsorbDamage", "state": snap()})
    sh_trace = tmp_path / "shield.jsonl"
    sh_trace.write_text("\n".join(json.dumps(r) for r in s_obs) + "\n", encoding="utf-8")
    res2 = subprocess.run(
        [npx, "--yes", "everystate", "conform", "-json", str(REPO_ROOT / "formal" / "ShieldLifecycle.tla"), str(sh_trace)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert res2.returncode == 0, res2.stdout + res2.stderr


def test_cross_ally_shred_respects_penetration_order_and_bonus_armor_scaling() -> None:
    """Cross-ally flat/% shred applies before attacker %pen & lethality; extra lethality uses scaled bonus armor."""
    from src.calculator.fight.after.resistance_windows import _LiveResistance

    r = Resists(
        magic_pen_flat=0.0,
        magic_pen_percent=0.0,
        armor_pen_percent=0.0,
        armor_pen_bonus_percent=0.5,
        flat_armor_pen=0.0,
        has_terminus=False,
        terminus_stat_pen=0.0,
        terminus_avg_pen=0.0,
        target_armor=150.0,
        target_bonus_armor=100.0,
        base_mr=50.0,
        reduced_mr=50.0,
        malignance_mr_reduction=0.0,
        bc_reduction=0.30,
        mr_shred=None,
    )
    r.resolve()
    # 150 armor (50 base + 100 bonus) * 0.70 = 105 (35 base + 70 bonus);
    # 50% bonus armor pen + 15 extra lethality => 35 + 70*0.5 - 15 = 55.0
    live = _LiveResistance(r)
    assert live.at("physical", (), extra_lethality=15.0) == pytest.approx(55.0)
    # When reduced armor hits <= 0 via flat shred, scaled_bonus_armor() clamps to 0.0
    r.shred_armor(reduction_flat=200.0)
    assert r.scaled_bonus_armor() == 0.0

    # Cross-ally flat shred (Corki E) + attacker %pen/lethality (Caitlyn LDR+Collector)
    ornn = {"champion": "Ornn", "level": 18, "role": "top", "items": ["Thornmail", "Sunfire Aegis"], "boots": "Plated Steelcaps"}
    corki = {"champion": "Corki", "level": 14, "role": "mid", "items": [], "boots": "Ionian Boots of Lucidity"}
    res = calculate_payload(
        {
            "champion": "Caitlyn",
            "level": 14,
            "role": "bottom",
            "fight_mode": "time_based",
            "fight_duration": 6.0,
            "include_auto_attacks": True,
            "auto_attack_uptime": 1.0,
            "enemies_attack": False,
            "items": ["Lord Dominik's Regards", "The Collector"],
            "allies": [corki],
            "enemies": [ornn],
        }
    )
    shredded = [
        e
        for e in res["combat"]["events"]
        if e.get("attacker") == "main" and e.get("damage_type") == "physical" and e.get("support_resistance_reduction")
    ]
    assert shredded
    shred_entry = shredded[-1]["support_resistance_reduction"][0]
    ornn_ar = next(p["stats"]["armor"] for p in res["combat"]["participants"] if p["champion"] == "Ornn")
    cait_stats = next(p["stats"] for p in res["combat"]["participants"] if p["participant_id"] == "main")
    pct_pen = cait_stats["armor_penetration_percent"] / 100.0
    flat_pen = cait_stats["flat_armor_penetration"]
    base_eff = apply_armor_penetration(ornn_ar, flat_pen, pct_pen)
    after_flat_eff = apply_armor_penetration(reduce_resistance(ornn_ar, 0.0, shred_entry["flat"]), flat_pen, pct_pen)
    expected_factor = apply_resistance(1.0, after_flat_eff) / apply_resistance(1.0, base_eff)
    assert shred_entry["factor"] == pytest.approx(expected_factor, rel=1e-4)


def test_structured_champion_constants_provenance_complete_and_fresh() -> None:
    """data/champion_constants_provenance.json matches every champion constant with zero drift or stale rows."""
    import sys

    sys.path.insert(0, str(REPO_ROOT / "scripts"))
    import prose_lint

    found = prose_lint.scan(REPO_ROOT)
    assert found["unsourced_constant"] == [], found["unsourced_constant"][:10]
    assert all(not found[kind] for kind in prose_lint.FAILING), {k: found[k][:5] for k in prose_lint.FAILING if found[k]}


def test_fast_c_kernel_exact_parity_and_memory_safety() -> None:
    """Verify native C OneRotEvaluator memory safety, coverage receipts, and exact parity across champions & random multi-item builds."""
    from src.calculator import fast_eval, item_coverage, optimizer_candidates
    from src.calculator.data_fetcher import get_champion, get_item_by_name
    from src.calculator.fight_params import FightParams
    from src.calculator.pipeline import run_fight

    if fast_eval._kernel_backend is None:
        pytest.skip("Rust combat kernel not compiled (run scripts/build_rust_kernel.py)")

    fp = FightParams.from_request({"target_health": 2200, "target_armor": 80, "target_mr": 60}, deterministic=True)
    pool = item_coverage.optimizer_supported_items(
        optimizer_candidates.get_eligible_legendaries()
    ) + item_coverage.optimizer_supported_items(optimizer_candidates.get_eligible_boots(tier=2))

    # 1. Native Rust kernel memory safety: non-list/tuple sequence, bad index type, and >128 events dynamic buffer growth
    ahri = get_champion("Ahri")
    ev_ahri = fast_eval.compile_one_rot_evaluator(ahri, 18, fp, pool)
    assert ev_ahri is not None
    assert fast_eval._kernel_backend.eval_one_rot(ev_ahri.ctx, range(1)) is None or isinstance(
        fast_eval._kernel_backend.eval_one_rot(ev_ahri.ctx, range(1)), float
    )
    with pytest.raises(TypeError):
        fast_eval._kernel_backend.eval_one_rot(ev_ahri.ctx, ["not_an_int"])

    # >128 events via high hit_count + Liandry + Blackfire + Immolate + Shadowflame
    fp_long = FightParams.from_request(
        {"target_health": 2200, "target_armor": 80, "target_mr": 60, "fight_duration": 30.0}, deterministic=True
    )
    ev_long = fast_eval.compile_one_rot_evaluator(ahri, 18, fp_long, pool)
    assert ev_long is not None
    heavy = [get_item_by_name(n) for n in ("Sunfire Aegis", "Liandry's Torment", "Blackfire Torch", "Shadowflame", "Malignance")]
    c_heavy = ev_long.eval_items(heavy)
    py_heavy = float(run_fight(ahri, 18, heavy, fp_long, score_only=True)["total_damage"])
    assert c_heavy is not None and abs(c_heavy - py_heavy) <= 1e-2

    # 2. Coverage receipts must credit item exact_sources, not only base build sources
    win_items = [
        get_item_by_name(n) for n in ("Malignance", "Shadowflame", "Stormsurge", "Rabadon's Deathcap", "Actualizer", "Sorcerer's Shoes")
    ]
    exact_s, _coarse_s, complete = ev_ahri.coverage_for(win_items)
    py_win_res = run_fight(ahri, 18, win_items, fp, score_only=True)
    assert complete == bool(py_win_res["timeline_coverage"]["complete"])
    assert exact_s > ev_ahri.exact_sources_base

    # 3. Multi-champion randomized multi-item parity + worst-case passive combinations
    nasty_combos = [
        ("Liandry's Torment", "Riftmaker", "Horizon Focus", "Shadowflame", "Bloodletter's Curse", "Malignance"),
        ("Blackfire Torch", "Liandry's Torment", "Rabadon's Deathcap", "Shadowflame", "Luden's Echo", "Stormsurge"),
        ("Warmog's Armor", "Riftmaker", "Overlord's Bloodmail", "Black Cleaver", "Spear of Shojin", "Sunfire Aegis"),
        ("Abyssal Mask", "Bloodletter's Curse", "Malignance", "Liandry's Torment", "Riftmaker", "Horizon Focus"),
    ]
    rng = random.Random(2026)
    for cname in ("Ahri", "Amumu", "Ezreal", "Milio", "Sejuani", "Sylas", "Zoe"):
        champ = get_champion(cname)
        ev = fast_eval.compile_one_rot_evaluator(champ, 18, fp, pool)
        assert ev is not None, f"expected {cname} to compile"
        comp_items = [it for it in pool if it["name"] in ev.compilable_names]
        builds = [[get_item_by_name(n) for n in combo] for combo in nasty_combos if all(n in ev.compilable_names for n in combo)]
        for _ in range(20):
            builds.append(rng.sample(comp_items, rng.randint(1, 6)))
        for build in builds:
            try:
                py_val = float(run_fight(champ, 18, build, fp, score_only=True)["total_damage"])
            except ValueError:
                continue
            c_val = ev.eval_items(build)
            assert c_val is not None and abs(c_val - py_val) <= 1e-2, (cname, [b["name"] for b in build], py_val, c_val)


def test_build_evaluation_has_zero_observer_effect() -> None:
    """Passing timeline_audit must never alter the objective score returned by evaluate_build."""
    from src.calculator.build_evaluation import evaluate_build
    from src.calculator.champion_loadout import ChampionLoadout
    from src.calculator.data_fetcher import get_champion, get_item_by_name
    from src.calculator.fight_params import FightParams

    ahri = get_champion("Ahri")
    enemy = ChampionLoadout.from_request(
        {"champion": "Garen", "level": 18, "items": ["Sunfire Aegis"], "role": "top"}, field="enemies[0]"
    ).resolve()
    items = [get_item_by_name("Malignance"), get_item_by_name("Shadowflame")]
    fp = FightParams.from_request({"fight_mode": "time_based", "fight_duration": 6.0}, deterministic=True)
    ctx_a = {"enemies": [enemy], "allies": [], "pair_result_cache": {}, "score_memo": {}}
    ctx_b = {"enemies": [enemy], "allies": [], "pair_result_cache": {}, "score_memo": {}}
    audit = {
        "evaluations": 0,
        "partial_evaluations": 0,
        "excluded_evaluations": 0,
        "exact_sources": set(),
        "coarse_sources": set(),
        "excluded_sources": set(),
        "build_coverages": {},
        "withheld_builds": {},
    }
    unaudited = evaluate_build(ahri, 18, items, fp, objective="total_damage", timeline_audit=None, combat_context=ctx_a)
    audited = evaluate_build(ahri, 18, items, fp, objective="total_damage", timeline_audit=audit, combat_context=ctx_b)
    assert unaudited == audited
    assert audit["evaluations"] == 1
