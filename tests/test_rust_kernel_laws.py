"""Parity checks and universal combat laws over the canonical Rust combat kernel (`kernel/`)."""

from __future__ import annotations

import json
import math
from pathlib import Path
import random

import pytest

from src.calculator import resistance, rust_eval, rust_kernel, stat_formulas
from src.calculator.champions import registered_champion_names
from src.calculator.data_fetcher import fetch_champion_data, fetch_item_data, get_champion
from src.calculator.fight_params import FightParams
from src.calculator.optimizer_candidates import get_selectable_items
from src.calculator.pipeline import run_fight

pytestmark = pytest.mark.skipif(not rust_kernel.is_available(), reason="liblcc_kernel not built")

_IMPACT_TIME_RESIST_IMPROVEMENTS = frozenset({"Jarvan IV", "Jayce", "Renekton", "Rumble"})


def test_rust_python_math_abi_parity() -> None:
    rng = random.Random(2026)
    for _ in range(500):
        raw = rng.uniform(0.0, 2000.0)
        res = rng.uniform(-150.0, 400.0)
        assert math.isclose(rust_kernel.apply_resistance(raw, res), resistance.apply_resistance(raw, res), rel_tol=1e-12, abs_tol=1e-12)

        opening = rng.uniform(0.0, 350.0)
        bonus = rng.uniform(0.0, opening)
        flat_red = rng.uniform(0.0, 60.0)
        pct_red = rng.uniform(0.0, 0.45)
        pct_pen = rng.uniform(0.0, 0.40)
        pct_bpen = rng.uniform(0.0, 0.50)
        flat_pen = rng.uniform(0.0, 60.0)

        py_reduced = resistance.reduce_resistance(opening, reduction_percent=pct_red * 100.0, reduction_flat=flat_red)
        if py_reduced <= 0.0:
            py_scaled_bonus = 0.0
        elif opening > 0.0:
            py_scaled_bonus = min(max(0.0, bonus * (py_reduced / opening)), py_reduced)
        else:
            py_scaled_bonus = min(max(0.0, bonus), py_reduced)
        py_eff = resistance.apply_armor_penetration(
            py_reduced,
            flat_penetration=flat_pen,
            percent_penetration=pct_pen,
            percent_bonus_penetration=pct_bpen,
            bonus_armor=py_scaled_bonus,
        )
        rust_eff = rust_kernel.effective_resistance(opening, bonus, flat_red, pct_red, pct_pen, pct_bpen, flat_pen)
        assert math.isclose(rust_eff, py_eff, rel_tol=1e-11, abs_tol=1e-11)

        base = rng.uniform(20.0, 700.0)
        growth = rng.uniform(0.0, 120.0)
        lvl = rng.randint(1, 20)
        assert math.isclose(
            rust_kernel.stat_growth(base, growth, lvl), stat_formulas.growth_stat(base, growth, lvl), rel_tol=1e-12, abs_tol=1e-12
        )

        flat_ms = rng.uniform(100.0, 600.0)
        pct_ms = rng.uniform(-30.0, 80.0)
        assert math.isclose(
            rust_kernel.resolve_move_speed(flat_ms, pct_ms), stat_formulas.resolve_move_speed(flat_ms, pct_ms), rel_tol=1e-12, abs_tol=1e-12
        )

        cd = rng.uniform(0.5, 160.0)
        ah = rng.uniform(0.0, 250.0)
        assert math.isclose(rust_kernel.effective_cooldown(cd, ah), stat_formulas.effective_cooldown(cd, ah), rel_tol=1e-12, abs_tol=1e-12)


def test_rust_build_evaluator_parity() -> None:
    ahri = get_champion("Ahri")
    items = get_selectable_items()
    params = FightParams(
        fight_duration_seconds=10.0,
        one_rotation=True,
        auto_attack_uptime=0.0,
        target_health=2400.0,
        target_armor=90.0,
        target_magic_resistance=55.0,
    )
    ev = rust_eval.compile_build_evaluator(ahri, 18, params, items)
    assert ev is not None
    comp = [it for it in items if it["name"] in ev.compilable_names]
    rng = random.Random(7)
    for _ in range(30):
        build = rng.sample(comp, rng.randint(1, 5))
        try:
            py_val = float(run_fight(ahri, 18, build, params, score_only=True)["total_damage"])
        except ValueError:
            continue
        r_val = ev.eval_items(build)
        assert r_val is not None
        assert math.isclose(r_val, py_val, rel_tol=1e-9, abs_tol=1e-3)


def test_all_173_champions_universal_invariants() -> None:
    """Universal combat laws across ALL 173 champions on the live Rust combat kernel."""
    names = sorted(registered_champion_names())
    assert len(names) >= 173

    p_low_res = FightParams(
        fight_duration_seconds=5.0,
        one_rotation=False,
        auto_attack_uptime=0.5,
        target_health=2200.0,
        target_armor=50.0,
        target_magic_resistance=40.0,
        deterministic=True,
    )
    p_high_res = FightParams(
        fight_duration_seconds=5.0,
        one_rotation=False,
        auto_attack_uptime=0.5,
        target_health=2200.0,
        target_armor=150.0,
        target_magic_resistance=140.0,
        deterministic=True,
    )
    p_long = FightParams(
        fight_duration_seconds=10.0,
        one_rotation=False,
        auto_attack_uptime=0.5,
        target_health=2200.0,
        target_armor=50.0,
        target_magic_resistance=40.0,
        deterministic=True,
    )

    for name in names:
        cd = get_champion(name)
        r5 = run_fight(cd, 18, [], p_low_res)
        r_hi = run_fight(cd, 18, [], p_high_res)
        r10 = run_fight(cd, 18, [], p_long)
        r_l1 = run_fight(cd, 1, [], p_low_res)

        d5 = float(r5["total_damage"])
        d_hi = float(r_hi["total_damage"])
        d10 = float(r10["total_damage"])
        d_l1 = float(r_l1["total_damage"])

        assert math.isfinite(d5) and d5 >= 0.0, f"{name}: non-finite or negative damage"
        assert math.isfinite(float(r5["effective_armor"])) and math.isfinite(float(r5["effective_mr"]))
        assert float(r5["resource_spent"]) >= 0.0 and float(r5["resource_remaining"]) >= 0.0

        # Conservation law: sum of published damage events == total_damage
        ev_sum = sum(float(ev["damage"]) for ev in r5["damage_events"])
        assert math.isclose(ev_sum, d5, rel_tol=1e-4, abs_tol=1e-2), f"{name}: trace sum {ev_sum} != total {d5}"

        # Monotonicity laws: higher target resists <= damage, longer duration >= damage, L18 >= L1
        assert d_hi <= d5 + 1e-4, f"{name}: resistance monotonicity violated ({d_hi} > {d5})"
        assert d10 >= d5 - 1e-4, f"{name}: duration monotonicity violated ({d10} < {d5})"
        assert d5 >= d_l1 - 1e-4, f"{name}: level monotonicity violated (L18 {d5} < L1 {d_l1})"


def test_all_173_champions_golden_parity() -> None:
    """Live 2,768-fight golden parity gate across all 173 champions (1-rotation + sustained)."""
    from scripts.golden_snapshot import snapshot_registered_fights

    golden_path = Path(__file__).resolve().parent.parent / "scripts" / "golden_baseline.json"
    baseline = json.loads(golden_path.read_text(encoding="utf-8"))["registered_champion_fights"]
    champs = fetch_champion_data()
    items_by_name = {v["name"]: v for v in fetch_item_data().values()}
    actual = snapshot_registered_fights(champs, items_by_name, [])

    n_1rot = 0
    mismatches_1rot: list[str] = []
    n_sust = 0
    unexpected_sust: list[str] = []

    for cname, levels in baseline.items():
        for lvl_str, fights in levels.items():
            for bname, exp in fights.items():
                if bname == "sustained":
                    for sbname, sexp in exp.items():
                        n_sust += 1
                        got = float(actual[cname][lvl_str]["sustained"][sbname]["total_damage"])
                        want = float(sexp["total_damage"])
                        if abs(got - want) > max(0.05, abs(want) * 1e-3) and cname not in _IMPACT_TIME_RESIST_IMPROVEMENTS:
                            unexpected_sust.append(f"{cname}/L{lvl_str}/{sbname}: got={got:.2f} want={want:.2f}")
                else:
                    n_1rot += 1
                    got = float(actual[cname][lvl_str][bname]["total_damage"])
                    want = float(exp["total_damage"])
                    if abs(got - want) > max(0.05, abs(want) * 1e-3):
                        mismatches_1rot.append(f"{cname}/L{lvl_str}/{bname}: got={got:.2f} want={want:.2f}")

    assert n_1rot == 1384 and n_sust == 1384
    assert not mismatches_1rot, f"1-rotation mismatches: {mismatches_1rot[:5]}"
    assert not unexpected_sust, f"Unexpected sustained mismatches: {unexpected_sust[:5]}"
