"""Parity checks between the canonical Rust combat kernel (`kernel/`) and Python formulas."""

from __future__ import annotations

import math
import random

import pytest

from src.calculator import fast_eval, resistance, rust_kernel, stat_formulas
from src.calculator.data_fetcher import get_champion
from src.calculator.fight_params import FightParams
from src.calculator.optimizer_candidates import get_selectable_items
from src.calculator.pipeline import run_fight

pytestmark = pytest.mark.skipif(not rust_kernel.is_available(), reason="liblcc_kernel not built")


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


def test_rust_one_rot_evaluator_parity() -> None:
    assert fast_eval._kernel_backend is rust_kernel  # pylint: disable=protected-access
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
    ev = fast_eval.compile_one_rot_evaluator(ahri, 18, params, items)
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
