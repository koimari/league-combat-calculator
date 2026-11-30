"""Cross-ally champion shred propagation, chained resistance order, and unique debuff dedup."""

from __future__ import annotations

import pytest

from src.calculator.calculate import calculate_payload
from src.calculator.resistance import reduce_resistance, rescale_mitigated


def _tank_enemy() -> dict:
    return {
        "champion": "Ornn",
        "level": 18,
        "role": "top",
        "items": [
            "Warmog's Armor",
            "Sunfire Aegis",
            "Thornmail",
            "Frozen Heart",
            "Kaenic Rookern",
        ],
        "boots": "Plated Steelcaps",
    }


def _last_live_main_event(
    res: dict, damage_type: str, t_min: float, t_max: float
) -> dict:
    events = [
        e
        for e in res["combat"]["events"]
        if e.get("attacker") == "main"
        and e.get("damage_type") == damage_type
        and t_min <= float(e.get("time", 0.0)) <= t_max
        and float(e.get("damage", 0.0)) > 0.0
        and float(e.get("overkill", 0.0)) == 0.0
    ]
    assert events, "expected at least one live event in window"
    return events[-1]


def test_ldr_penetrates_total_armor_on_dummy() -> None:
    res = calculate_payload(
        {
            "champion": "Caitlyn",
            "level": 14,
            "role": "bottom",
            "fight_mode": "time_based",
            "fight_duration": 8.0,
            "include_auto_attacks": True,
            "auto_attack_uptime": 1.0,
            "items": ["Lord Dominik's Regards", "The Collector"],
            "boots": "Berserker's Greaves",
            "target_hp": 3000,
            "target_armor": 200,
            "target_mr": 100,
        }
    )
    assert res["effective_armor"] == pytest.approx(120.0)


def test_penetration_trio_reduces_effective_armor_below_classmates() -> None:
    def eff_armor(champ: str) -> float:
        return calculate_payload(
            {
                "champion": champ,
                "level": 15,
                "role": "top",
                "fight_mode": "time_based",
                "fight_duration": 8.0,
                "include_auto_attacks": True,
                "auto_attack_uptime": 1.0,
                "items": ["Sundered Sky", "Sterak's Gage", "Death's Dance"],
                "boots": "Plated Steelcaps",
                "target_hp": 3200,
                "target_armor": 216.0,
                "target_mr": 100.0,
            }
        )["effective_armor"]

    for champ in ("Renekton", "Zaahen", "Pantheon"):
        assert eff_armor(champ) < 200.0, f"{champ} should penetrate/shred 216 armor"
    for swap in ("Sett", "Aatrox", "Poppy"):
        assert eff_armor(swap) == pytest.approx(216.0)


def test_two_black_cleavers_do_not_double_stack() -> None:
    bc1 = {
        "champion": "Aatrox",
        "level": 14,
        "role": "top",
        "items": ["Black Cleaver"],
        "boots": "Plated Steelcaps",
        "include_auto_attacks": True,
        "auto_attack_uptime": 1.0,
    }
    bc2 = {
        "champion": "Darius",
        "level": 14,
        "role": "jungle",
        "items": ["Black Cleaver"],
        "boots": "Plated Steelcaps",
        "include_auto_attacks": True,
        "auto_attack_uptime": 1.0,
    }
    r1 = calculate_payload(
        {
            "champion": "Caitlyn",
            "level": 14,
            "role": "bottom",
            "fight_mode": "time_based",
            "fight_duration": 8.0,
            "include_auto_attacks": True,
            "auto_attack_uptime": 1.0,
            "enemies_attack": False,
            "items": ["Infinity Edge"],
            "allies": [bc1],
            "enemies": [_tank_enemy()],
        }
    )
    r2 = calculate_payload(
        {
            "champion": "Caitlyn",
            "level": 14,
            "role": "bottom",
            "fight_mode": "time_based",
            "fight_duration": 8.0,
            "include_auto_attacks": True,
            "auto_attack_uptime": 1.0,
            "enemies_attack": False,
            "items": ["Infinity Edge"],
            "allies": [bc1, bc2],
            "enemies": [_tank_enemy()],
        }
    )
    e1 = _last_live_main_event(r1, "physical", 4.0, 8.0)
    e2 = _last_live_main_event(r2, "physical", 4.0, 8.0)
    assert len(e1["support_resistance_reduction"]) == 1
    assert len(e2["support_resistance_reduction"]) == 1
    assert e2["support_resistance_reduction"][0]["factor"] == pytest.approx(
        e1["support_resistance_reduction"][0]["factor"]
    )


def test_corki_and_renekton_shreds_propagate_and_chain_in_league_order() -> None:
    corki = {
        "champion": "Corki",
        "level": 14,
        "role": "mid",
        "items": [],
        "boots": "Ionian Boots of Lucidity",
        "include_auto_attacks": True,
        "auto_attack_uptime": 1.0,
    }
    renek = {
        "champion": "Renekton",
        "level": 14,
        "role": "top",
        "items": [],
        "boots": "Plated Steelcaps",
        "include_auto_attacks": True,
        "auto_attack_uptime": 1.0,
    }
    base_ally = {
        "champion": "Aatrox",
        "level": 14,
        "role": "top",
        "items": [],
        "boots": "Plated Steelcaps",
        "include_auto_attacks": True,
        "auto_attack_uptime": 1.0,
    }

    def run(allies: list[dict]) -> dict:
        return calculate_payload(
            {
                "champion": "Caitlyn",
                "level": 14,
                "role": "bottom",
                "fight_mode": "time_based",
                "fight_duration": 8.0,
                "include_auto_attacks": True,
                "auto_attack_uptime": 1.0,
                "enemies_attack": False,
                "items": ["Infinity Edge"],
                "allies": allies,
                "enemies": [_tank_enemy()],
            }
        )

    r_base = run([base_ally])
    r_corki = run([corki])
    r_renek = run([renek])
    r_both = run([corki, renek])

    e_base = _last_live_main_event(r_base, "physical", 1.0, 3.8)
    e_corki = _last_live_main_event(r_corki, "physical", 1.0, 3.8)
    e_renek = _last_live_main_event(r_renek, "physical", 1.0, 3.8)
    e_both = _last_live_main_event(r_both, "physical", 1.0, 3.8)

    assert e_corki["damage"] > e_base["damage"]
    assert e_renek["damage"] > e_base["damage"]
    assert e_both["damage"] > max(e_corki["damage"], e_renek["damage"])

    # Flat reduction must apply before percent reduction, chaining on reduced armor.
    shreds = e_both["support_resistance_reduction"]
    assert [s["type"] for s in shreds] == [
        "armor_reduction_flat",
        "armor_reduction_percent",
    ]
    ornn_ar = next(
        p["stats"]["armor"]
        for p in r_both["combat"]["participants"]
        if p["champion"] == "Ornn"
    )
    after_flat = reduce_resistance(ornn_ar, 0.0, shreds[0]["flat"])
    after_pct = reduce_resistance(after_flat, shreds[1]["fraction"] * 100.0)
    expected_total = rescale_mitigated(1.0, ornn_ar, after_pct)
    applied_total = shreds[0]["factor"] * shreds[1]["factor"]
    assert applied_total == pytest.approx(expected_total, rel=1e-4)
