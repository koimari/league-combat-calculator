//! Executable League of Legends Wiki `LAWS` Proof Suite.
//!
//! Every test in this module encodes a universal mathematical or behavioral invariant from the
//! League of Legends Wiki (`https://wiki.leagueoflegends.com/en-us/`) and verifies it across both
//! exact boundary cases and thousands of deterministic property-fuzzed inputs against the single
//! canonical Rust combat kernel (`math`, `fsm`, `modifiers`, `world`, `fight`, `stats`, `optimize`).

use crate::fight::{
    run_fight_rust, AbilitySlotC, BurnSpecC, CastProcSpecC, DamagePartC, FightConfigC, ItemFightSpecC,
    RuneFightSpecC,
};
use crate::fsm::{
    BlockResult, BonePlatingFSM, CelestialOppositionFSM, ControlKind, ControlTimeline, DefenseBlockFSM, LifeFSM,
    LifePhase, ManaflowFSM, RegenWindowFSM, ShieldPoolKind, ShieldPools, ThresholdShield, TimedStackFSM,
    VenomWindowFSM, WindowPhase,
};
use crate::math::{
    apply_resistance, apply_strongest_slow, attack_speed, combine_multiplicative, combine_multiplicative_iter,
    critical_strike_damage, deaths_dance_split, effective_cooldown, effective_health, effective_resistance,
    expected_crit_multiplier, hsp_amplifies, mitigate_damage, percent_hp_damage, plated_steelcaps_damage,
    resist_multiplier, resolve_move_speed, resolve_recovery, scaled_bonus_resistance, stat_growth,
    vamp_heal_from_damage, DamageClass, RecoveryKind, ResistanceInput, BASE_CRIT_MULTIPLIER,
    DEFAULT_ATTACK_SPEED_CAP,
};
use crate::modifiers::{ActiveGrievous, ActiveShred, ActiveStatBuff, ModifierSet, ResistTarget};
use crate::stats::{compute_total_stats, ChampionSpec, ItemStatSpec, StatModifiersInput};
use crate::world::{ActorState, BaseStats, CombatEvent, EventKind, Team, WorldState};

// ── Deterministic SplitMix64 PRNG (zero external crate deps) ─────────────────

struct Rng(u64);

impl Rng {
    fn new(seed: u64) -> Self {
        Self(seed)
    }
    fn next_u64(&mut self) -> u64 {
        self.0 = self.0.wrapping_add(0x9E37_79B9_7F4A_7C15);
        let mut z = self.0;
        z = (z ^ (z >> 30)).wrapping_mul(0xBF58_476D_1CE4_E5B9);
        z = (z ^ (z >> 27)).wrapping_mul(0x94D0_49BB_1331_11EB);
        z ^ (z >> 31)
    }
    fn f64_01(&mut self) -> f64 {
        (self.next_u64() >> 11) as f64 / ((1_u64 << 53) as f64)
    }
    fn range(&mut self, lo: f64, hi: f64) -> f64 {
        lo + (hi - lo) * self.f64_01()
    }
    fn usize_below(&mut self, n: usize) -> usize {
        (self.next_u64() as usize) % n
    }
}

fn assert_close(a: f64, b: f64, tol: f64, ctx: &str) {
    assert!(
        (a - b).abs() <= tol,
        "LAW VIOLATION [{ctx}]: left={a:.12}, right={b:.12}, diff={:.12} > tol={tol}",
        (a - b).abs()
    );
}

// =============================================================================
// FAMILY 1: CHAMPION STATISTICS & SCALING (LAW-STAT-01 .. LAW-STAT-05)
// =============================================================================

/// LAW-STAT-01 — Wiki: Champion_statistic#Increasing_Statistics
/// Exact formula at L1 (`base`), L18 (`base + 17*growth`), L20 (top lane cap), and strict convexity.
#[test]
fn law_stat_01_stat_growth_exact_and_convex() {
    let mut rng = Rng::new(0x57A7_01);
    for _ in 0..500 {
        let base = rng.range(10.0, 1200.0);
        let growth = rng.range(0.0, 150.0);
        assert_close(stat_growth(base, growth, 1), base, 1e-12, "L1 == base");
        assert_close(
            stat_growth(base, growth, 18),
            base + 17.0 * growth,
            1e-9,
            "L18 == base + 17*growth",
        );
        // L20 (top lane cap): n = 19, factor = 19 * (0.7025 + 0.0175*19) = 19 * 1.035 = 19.665
        assert_close(
            stat_growth(base, growth, 20),
            base + growth * 19.665,
            1e-9,
            "L20 exact factor 19.665",
        );
        // Monotonicity & increasing increments (convexity) for levels 1..=20
        let mut prev_inc = -1.0;
        for lvl in 1..20 {
            let cur = stat_growth(base, growth, lvl);
            let nxt = stat_growth(base, growth, lvl + 1);
            let inc = nxt - cur;
            assert!(inc >= -1e-12, "stat_growth must be non-decreasing");
            if prev_inc >= 0.0 {
                assert!(inc + 1e-9 >= prev_inc, "stat_growth increments must be non-decreasing");
            }
            prev_inc = inc;
        }
    }
}

/// LAW-STAT-02 — Wiki: Attack_speed
/// Bounded in `[0, cap]`, default cap 3.0, monotone in bonus_percent.
#[test]
fn law_stat_02_attack_speed_cap_and_monotonicity() {
    let mut rng = Rng::new(0x57A7_02);
    for _ in 0..1000 {
        let base_as = rng.range(0.45, 0.85);
        let as_ratio = rng.range(0.45, 0.85);
        let b1 = rng.range(-50.0, 500.0);
        let b2 = b1 + rng.range(0.0, 200.0);
        let a1 = attack_speed(base_as, as_ratio, b1, DEFAULT_ATTACK_SPEED_CAP);
        let a2 = attack_speed(base_as, as_ratio, b2, DEFAULT_ATTACK_SPEED_CAP);
        assert!(a1 >= 0.0 && a1 <= DEFAULT_ATTACK_SPEED_CAP);
        assert!(a2 >= 0.0 && a2 <= DEFAULT_ATTACK_SPEED_CAP);
        assert!(a2 >= a1 - 1e-12, "attack_speed must be monotone in bonus%");
    }
    assert_close(
        attack_speed(0.625, 0.625, 1000.0, DEFAULT_ATTACK_SPEED_CAP),
        3.0,
        1e-12,
        "AS hard cap 3.0",
    );
}

/// LAW-STAT-03 — Wiki: Haste
/// `cd = base * 100 / (100 + ah)` — identity at 0, halves at 100, cast rate strictly linear in AH.
#[test]
fn law_stat_03_ability_haste_linear_cast_rate() {
    let mut rng = Rng::new(0x57A7_03);
    for _ in 0..1000 {
        let base_cd = rng.range(0.5, 180.0);
        assert_close(effective_cooldown(base_cd, 0.0), base_cd, 1e-12, "AH=0 identity");
        assert_close(effective_cooldown(base_cd, 100.0), base_cd * 0.5, 1e-12, "AH=100 halves CD");
        let ah1 = rng.range(0.0, 200.0);
        let ah2 = ah1 + rng.range(1.0, 200.0);
        let cd1 = effective_cooldown(base_cd, ah1);
        let cd2 = effective_cooldown(base_cd, ah2);
        assert!(cd2 < cd1 && cd2 > 0.0 && cd1 <= base_cd);
        // Casts-per-second scaling: (base_cd / cd) == 1 + ah/100
        assert_close(base_cd / cd1, 1.0 + ah1 / 100.0, 1e-9, "AH linear cast-rate");
    }
}

/// LAW-STAT-04 — Wiki: Movement_speed#Movement_speed_caps
/// Exact continuity at thresholds 220, 415, 490; floor >= 110; strict monotonicity above 0.
#[test]
fn law_stat_04_move_speed_soft_caps_continuous_and_monotone() {
    // Continuity at 220, 415, 490
    for &knot in &[220.0, 415.0, 490.0] {
        let lo = resolve_move_speed(knot - 1e-7, 0.0);
        let at = resolve_move_speed(knot, 0.0);
        let hi = resolve_move_speed(knot + 1e-7, 0.0);
        assert_close(lo, at, 1e-5, "MS left continuity at knot");
        assert_close(hi, at, 1e-5, "MS right continuity at knot");
    }
    assert_close(resolve_move_speed(0.0, 0.0), 110.0, 1e-12, "MS hard floor 110");
    assert_close(resolve_move_speed(350.0, 0.0), 350.0, 1e-12, "MS unsoftcapped band");
    assert_close(resolve_move_speed(490.0, 0.0), 475.0, 1e-12, "MS at 490 == 475");

    let mut prev = resolve_move_speed(0.0, 0.0);
    for raw in 1..=1200 {
        let cur = resolve_move_speed(raw as f64, 0.0);
        assert!(cur >= 110.0, "MS floor >= 110");
        assert!(cur >= prev - 1e-12, "MS monotone");
        prev = cur;
    }
}

/// LAW-STAT-05 — Wiki: Multiplicative stacking (`1 - (1-a)(1-b)`)
/// Commutative, associative, identity 0, absorbing 1, sub-additive on `(0,1)`.
#[test]
fn law_stat_05_multiplicative_stacking_algebra() {
    let mut rng = Rng::new(0x57A7_05);
    for _ in 0..1000 {
        let a = rng.range(0.001, 0.999);
        let b = rng.range(0.001, 0.999);
        let c = rng.range(0.001, 0.999);
        assert_close(combine_multiplicative(a, b), combine_multiplicative(b, a), 1e-12, "commutative");
        assert_close(
            combine_multiplicative(combine_multiplicative(a, b), c),
            combine_multiplicative(a, combine_multiplicative(b, c)),
            1e-12,
            "associative",
        );
        assert_close(combine_multiplicative(a, 0.0), a, 1e-12, "identity 0");
        assert_close(combine_multiplicative(a, 1.0), 1.0, 1e-12, "absorbing 1");
        assert!(combine_multiplicative(a, b) < a + b, "strictly sub-additive");
        assert_close(
            combine_multiplicative_iter([a, b, c]),
            combine_multiplicative(combine_multiplicative(a, b), c),
            1e-12,
            "iter parity",
        );
    }
}

// =============================================================================
// FAMILY 2: RESISTANCE & DAMAGE MITIGATION (LAW-RES-01 .. LAW-RES-08)
// =============================================================================

/// LAW-RES-01 — Wiki: Armor / Magic_resistance damage multiplier
/// Continuous at 0, symmetric `m(r) + m(-r) == 2`, strictly decreasing, bounded in `(0, 2)`.
#[test]
fn law_res_01_resist_multiplier_symmetry_and_monotonicity() {
    assert_close(resist_multiplier(0.0), 1.0, 1e-12, "r=0 -> 1.0");
    assert_close(resist_multiplier(100.0), 0.5, 1e-12, "r=100 -> 0.5");
    assert_close(resist_multiplier(-100.0), 1.5, 1e-12, "r=-100 -> 1.5");
    assert_close(resist_multiplier(-1e-9), resist_multiplier(1e-9), 1e-7, "continuity at 0");

    let mut rng = Rng::new(0xAE5_01);
    for _ in 0..2000 {
        let r = rng.range(0.0, 2000.0);
        let pos = resist_multiplier(r);
        let neg = resist_multiplier(-r);
        assert!(pos > 0.0 && pos <= 1.0);
        assert!(neg >= 1.0 && neg < 2.0);
        assert_close(pos + neg, 2.0, 1e-12, "m(r) + m(-r) == 2");

        let r1 = rng.range(-500.0, 500.0);
        let r2 = r1 + rng.range(1e-4, 500.0);
        assert!(resist_multiplier(r1) > resist_multiplier(r2), "strictly decreasing");
    }
}

/// LAW-RES-02 — Wiki: Exact 4-step Resistance Reduction & Penetration Order
/// 1. Flat reduction -> 2. % reduction -> 3. % penetration (total + scaled bonus) -> 4. Flat pen/lethality.
#[test]
fn law_res_02_four_step_wiki_order() {
    let mut rng = Rng::new(0xAE5_02);
    for _ in 0..5000 {
        let opening = rng.range(0.0, 400.0);
        let bonus = rng.range(0.0, opening);
        let flat_red = rng.range(0.0, 80.0);
        let pct_red = rng.range(0.0, 0.5);
        let pct_pen = rng.range(0.0, 0.45);
        let pct_bpen = rng.range(0.0, 0.5);
        let flat_pen = rng.range(0.0, 80.0);

        let got = effective_resistance(ResistanceInput {
            opening_res: opening,
            bonus_res: Some(bonus),
            flat_reduction: flat_red,
            pct_reduction: pct_red,
            pct_pen,
            pct_bonus_pen: pct_bpen,
            flat_pen,
        });

        // Independent step-by-step specification
        let s1 = opening - flat_red;
        let s2 = if s1 > 0.0 { s1 * (1.0 - pct_red) } else { s1 };
        let expected = if s2 <= 0.0 {
            s2
        } else {
            let scaled_b = if opening > 0.0 {
                (bonus * (s2 / opening)).clamp(0.0, s2)
            } else {
                0.0
            };
            let base = (s2 - scaled_b).max(0.0);
            let s3 = base * (1.0 - pct_pen) + scaled_b * (1.0 - pct_pen) * (1.0 - pct_bpen);
            (s3 - flat_pen).max(0.0)
        };
        assert_close(got, expected, 1e-11, "4-step Wiki order");
    }

    // Concrete textbook example: 100 Armor, 10 flat shred, 30% BC, 35% LDR, 18 Lethality
    // Step 1: 90 -> Step 2: 63 -> Step 3: 40.95 -> Step 4: 22.95
    let eff = effective_resistance(ResistanceInput {
        opening_res: 100.0,
        bonus_res: Some(40.0),
        flat_reduction: 10.0,
        pct_reduction: 0.30,
        pct_pen: 0.35,
        pct_bonus_pen: 0.0,
        flat_pen: 18.0,
    });
    assert_close(eff, 22.95, 1e-12, "textbook 100 AR -> 22.95");
}

/// LAW-RES-03 — Wiki: Flat shred CAN go negative; penetration NEVER makes positive resist negative!
#[test]
fn law_res_03_pen_never_amps_positive_resist_but_flat_shred_can() {
    let mut rng = Rng::new(0xAE5_03);
    for _ in 0..3000 {
        let opening = rng.range(0.0, 300.0);
        let pct_red = rng.range(0.0, 0.9);
        let pct_pen = rng.range(0.0, 0.9);
        let flat_pen = rng.range(0.0, 500.0);

        // Zero flat shred -> effective resistance can NEVER be negative!
        let eff_no_flat = effective_resistance(ResistanceInput {
            opening_res: opening,
            bonus_res: None,
            flat_reduction: 0.0,
            pct_reduction: pct_red,
            pct_pen,
            pct_bonus_pen: 0.0,
            flat_pen,
        });
        assert!(eff_no_flat >= 0.0, "pen/%shred alone must never go negative: {eff_no_flat}");

        // Flat shred exceeding opening_res DOES go negative (e.g. Malignance on low-MR target),
        // and adding penetration on top does NOT make it even more negative!
        let flat_red = opening + rng.range(1.0, 40.0);
        let eff_neg = effective_resistance(ResistanceInput {
            opening_res: opening,
            bonus_res: None,
            flat_reduction: flat_red,
            pct_reduction: pct_red,
            pct_pen,
            pct_bonus_pen: 0.0,
            flat_pen,
        });
        assert_close(eff_neg, opening - flat_red, 1e-12, "negative resist ignores %shred & all pen");
        assert!(apply_resistance(100.0, eff_neg) > 100.0, "negative resist amplifies damage");
    }
}

/// LAW-RES-04 — Wiki: Lethality 1:1 (V14.1+) & Monotonicity in Flat Shred / Pen
/// Adding more flat shred, % shred, % pen, bonus % pen, or lethality NEVER increases effective resistance.
#[test]
fn law_res_04_resistance_monotonicity_in_all_shreds_and_pens() {
    let mut rng = Rng::new(0xAE5_04);
    for _ in 0..3000 {
        let opening = rng.range(0.0, 300.0);
        let bonus = rng.range(0.0, opening);
        let base_in = ResistanceInput {
            opening_res: opening,
            bonus_res: Some(bonus),
            flat_reduction: rng.range(0.0, 60.0),
            pct_reduction: rng.range(0.0, 0.4),
            pct_pen: rng.range(0.0, 0.4),
            pct_bonus_pen: rng.range(0.0, 0.4),
            flat_pen: rng.range(0.0, 60.0),
        };
        let r0 = effective_resistance(base_in);

        let mut more_flat_red = base_in;
        more_flat_red.flat_reduction += rng.range(0.1, 80.0);
        assert!(effective_resistance(more_flat_red) <= r0 + 1e-11, "monotone in flat shred");

        let mut more_pct_red = base_in;
        more_pct_red.pct_reduction = (more_pct_red.pct_reduction + 0.1).min(1.0);
        assert!(effective_resistance(more_pct_red) <= r0 + 1e-11, "monotone in % shred");

        let mut more_pct_pen = base_in;
        more_pct_pen.pct_pen = (more_pct_pen.pct_pen + 0.1).min(1.0);
        assert!(effective_resistance(more_pct_pen) <= r0 + 1e-11, "monotone in % pen");

        let mut more_bpen = base_in;
        more_bpen.pct_bonus_pen = (more_bpen.pct_bonus_pen + 0.1).min(1.0);
        assert!(effective_resistance(more_bpen) <= r0 + 1e-11, "monotone in bonus % pen");

        let mut more_leth = base_in;
        more_leth.flat_pen += rng.range(0.1, 40.0);
        assert!(effective_resistance(more_leth) <= r0 + 1e-11, "monotone in lethality");
    }
}

/// LAW-RES-05 — Wiki: Bonus Armor Proportional Scaling (guards `resistance_windows.py` bug class)
#[test]
fn law_res_05_bonus_armor_clamps_to_zero_when_reduced_le_zero() {
    assert_eq!(scaled_bonus_resistance(100.0, -10.0, Some(60.0)), Some(0.0));
    assert_eq!(scaled_bonus_resistance(100.0, 0.0, Some(60.0)), Some(0.0));
    assert_close(
        scaled_bonus_resistance(100.0, 70.0, Some(60.0)).unwrap(),
        42.0,
        1e-12,
        "proportional bonus armor",
    );
}

/// LAW-RES-06 — Wiki: True Damage Invariance
/// True damage ignores positive/negative resistance, Rock Solid flat reduction, and Abyssal magic amp.
#[test]
fn law_res_06_true_damage_ignores_all_resistances_and_amps() {
    let mut rng = Rng::new(0xAE5_06);
    for _ in 0..1000 {
        let raw = rng.range(0.0, 5000.0);
        let eff_res = rng.range(-200.0, 1000.0);
        let magic_amp = rng.range(0.5, 2.0);
        let flat_red = rng.range(0.0, 200.0);
        let cap_ratio = rng.range(0.0, 0.5);
        assert_close(
            mitigate_damage(raw, DamageClass::True, eff_res, magic_amp, flat_red, cap_ratio),
            raw,
            1e-12,
            "True damage exact invariance",
        );
    }
}

/// LAW-RES-07 — Wiki: Rock Solid (Capped Flat Physical Reduction)
/// Applies pre-armor, capped at `cap_ratio * raw`, never makes damage negative.
#[test]
fn law_res_07_rock_solid_capped_flat_physical_reduction() {
    // 100 raw, 20% cap -> max reduction is 20 even if flat_red is 50; then 100 armor halves 80 -> 40.
    let dmg = mitigate_damage(100.0, DamageClass::Physical, 100.0, 1.5, 50.0, 0.20);
    assert_close(dmg, 40.0, 1e-12, "Rock Solid 20% cap before armor, ignores magic_amp");
    // Uncapped branch: 100 raw, 20% cap = 20, flat_red = 12 -> 88 * 0.5 = 44.
    let dmg2 = mitigate_damage(100.0, DamageClass::Physical, 100.0, 1.5, 12.0, 0.20);
    assert_close(dmg2, 44.0, 1e-12, "Rock Solid below cap");
}

/// LAW-RES-08 — Wiki: Magic Damage Amplification (Abyssal Mask)
/// Multiplies post-MR magic damage linearly; zero effect on Physical or True damage.
#[test]
fn law_res_08_magic_amp_only_affects_magic() {
    let base_mag = mitigate_damage(200.0, DamageClass::Magic, 100.0, 1.0, 50.0, 0.20);
    let amp_mag = mitigate_damage(200.0, DamageClass::Magic, 100.0, 1.12, 50.0, 0.20);
    assert_close(base_mag, 100.0, 1e-12, "Magic ignores Rock Solid");
    assert_close(amp_mag, 112.0, 1e-12, "Magic 1.12x Abyssal amp");
}

// =============================================================================
// FAMILY 3: CRITICAL STRIKES & CRIT RESILIENCE (LAW-CRIT-01 .. LAW-CRIT-03)
// =============================================================================

/// LAW-CRIT-01 & LAW-CRIT-02 — Wiki: Critical_strike + Randuin's Omen
/// Base crit = 200%, +IE bonus crit dmg; Randuin's reduces Physical & Magic crits, NOT True crits!
#[test]
fn law_crit_01_02_base_ie_and_randuin_true_exemption() {
    assert_close(BASE_CRIT_MULTIPLIER, 2.0, 1e-12, "base crit 200%");
    let mut rng = Rng::new(0xC817_01);
    for _ in 0..1000 {
        let base = rng.range(1.0, 2000.0);
        let ie = rng.range(0.0, 0.6);
        let randuin = rng.range(0.0, 0.5);

        let phys = critical_strike_damage(base, DamageClass::Physical, ie, randuin);
        let mag = critical_strike_damage(base, DamageClass::Magic, ie, randuin);
        let tru = critical_strike_damage(base, DamageClass::True, ie, randuin);

        assert_close(phys, base * (2.0 + ie) * (1.0 - randuin), 1e-9, "Phys crit w/ Randuin");
        assert_close(mag, base * (2.0 + ie) * (1.0 - randuin), 1e-9, "Magic crit w/ Randuin");
        assert_close(tru, base * (2.0 + ie), 1e-9, "True crit EXEMPT from Randuin");
    }
}

/// LAW-CRIT-03 — Wiki: Expected Critical Strike Multiplier
/// Affine interpolation in `crit_chance ∈ [0, 1]`, clamps outside `[0, 1]`.
#[test]
fn law_crit_03_expected_crit_multiplier_affine() {
    assert_close(expected_crit_multiplier(0.0, DamageClass::Physical, 0.4, 0.3), 1.0, 1e-12, "p=0");
    assert_close(expected_crit_multiplier(1.0, DamageClass::Physical, 0.4, 0.0), 2.4, 1e-12, "p=1 IE");
    assert_close(expected_crit_multiplier(1.5, DamageClass::Physical, 0.4, 0.0), 2.4, 1e-12, "p>1 clamp");
    assert_close(expected_crit_multiplier(0.5, DamageClass::Physical, 0.0, 0.0), 1.5, 1e-12, "p=0.5 base");
}

// =============================================================================
// FAMILY 4: HEALING, SHIELDING, VAMP & GRIEVOUS WOUNDS (LAW-REC-01 .. LAW-REC-04)
// =============================================================================

/// LAW-REC-01 & LAW-REC-02 — Wiki: Heal_and_shield_power & Grievous_Wounds
/// HSP amplifies ability/item heals & shields ONLY (never vamp or regen).
/// Grievous Wounds reduces all heals/vamp/regen, NEVER shields, and never stacks (strongest wins).
#[test]
fn law_rec_01_02_hsp_and_grievous_partition() {
    let hsp = 0.25;
    let gw = 0.40;
    assert!(hsp_amplifies(RecoveryKind::AbilityHeal));
    assert!(hsp_amplifies(RecoveryKind::ItemHeal));
    assert!(hsp_amplifies(RecoveryKind::Shield));
    assert!(!hsp_amplifies(RecoveryKind::LifeSteal));
    assert!(!hsp_amplifies(RecoveryKind::Omnivamp));
    assert!(!hsp_amplifies(RecoveryKind::Regeneration));

    assert_close(resolve_recovery(100.0, RecoveryKind::AbilityHeal, hsp, gw), 75.0, 1e-12, "AbilityHeal: 100*1.25*0.6");
    assert_close(resolve_recovery(100.0, RecoveryKind::Shield, hsp, gw), 125.0, 1e-12, "Shield: HSP yes, GW NO");
    assert_close(resolve_recovery(100.0, RecoveryKind::LifeSteal, hsp, gw), 60.0, 1e-12, "LifeSteal: HSP NO, GW yes");
    assert_close(resolve_recovery(100.0, RecoveryKind::Omnivamp, hsp, gw), 60.0, 1e-12, "Omnivamp: HSP NO, GW yes");
    assert_close(resolve_recovery(100.0, RecoveryKind::Regeneration, hsp, gw), 60.0, 1e-12, "Regen: HSP NO, GW yes");

    // GW strongest-wins (never stacks!)
    let mut mods = ModifierSet::default();
    mods.grievous.push(ActiveGrievous { start: 0.0, end: 3.0, reduction: 0.40 });
    mods.grievous.push(ActiveGrievous { start: 1.0, end: 4.0, reduction: 0.40 });
    mods.grievous.push(ActiveGrievous { start: 1.5, end: 2.5, reduction: 0.60 });
    assert_close(mods.grievous_at(0.5), 0.40, 1e-12, "GW single");
    assert_close(mods.grievous_at(1.2), 0.40, 1e-12, "GW 40%+40% stays 40% (no stack)");
    assert_close(mods.grievous_at(2.0), 0.60, 1e-12, "GW strongest wins");
    assert_close(mods.grievous_at(4.0), 0.0, 1e-12, "GW expired at end");
}

/// LAW-REC-03 & LAW-REC-04 — Wiki: Omnivamp vs Lifesteal
/// Omnivamp heals off Physical, Magic, AND True damage; Lifesteal heals ONLY off Physical basic/on-hit.
#[test]
fn law_rec_03_04_omnivamp_vs_lifesteal() {
    // True damage basic hit: Omnivamp heals, Lifesteal does NOT
    assert_close(
        vamp_heal_from_damage(100.0, DamageClass::True, true, 0.20, 0.10, 0.0),
        10.0,
        1e-12,
        "True dmg: Omnivamp yes, Lifesteal NO",
    );
    // Magic damage basic hit: Omnivamp heals, Lifesteal does NOT
    assert_close(
        vamp_heal_from_damage(100.0, DamageClass::Magic, true, 0.20, 0.10, 0.0),
        10.0,
        1e-12,
        "Magic dmg: Omnivamp yes, Lifesteal NO",
    );
    // Physical ability (non-basic): Omnivamp heals, Lifesteal does NOT
    assert_close(
        vamp_heal_from_damage(100.0, DamageClass::Physical, false, 0.20, 0.10, 0.0),
        10.0,
        1e-12,
        "Phys spell: Omnivamp yes, Lifesteal NO",
    );
    // Physical basic/on-hit: BOTH heal, reduced by GW
    assert_close(
        vamp_heal_from_damage(100.0, DamageClass::Physical, true, 0.20, 0.10, 0.40),
        18.0,
        1e-12,
        "Phys basic: (20+10)*0.6 == 18",
    );
}

// =============================================================================
// FAMILY 5: SHIELD POOLS, LIFELINE, EXECUTE & CONSERVATION (LAW-SHIELD-01..06)
// =============================================================================

fn assert_pool_conservation(p: &ShieldPools, label: &str) {
    assert_close(
        p.init_health + p.heal_received - p.health,
        p.health_damage,
        1e-7,
        &format!("{label}: HP conservation"),
    );
    assert_close(
        p.damage_taken,
        p.shield_absorbed + p.health_damage + p.overkill,
        1e-7,
        &format!("{label}: damage_taken == absorbed + hp_dmg + overkill"),
    );
    assert_close(
        p.total_shield_granted,
        p.shield_absorbed + p.shield_expired + p.total_remaining_shields(),
        1e-7,
        &format!("{label}: shield conservation"),
    );
    assert!(p.health >= -1e-9 && p.health <= p.max_health + 1e-9);
    assert!(p.general_shield >= -1e-9 && p.physical_shield >= -1e-9 && p.magic_shield >= -1e-9);
}

/// LAW-SHIELD-01 — Exact Universal Conservation Law across 2,000 randomized combat histories
#[test]
fn law_shield_01_universal_conservation_fuzz() {
    let mut rng = Rng::new(0x541E_1D01);
    let classes = [DamageClass::Physical, DamageClass::Magic, DamageClass::True];
    let kinds = [ShieldPoolKind::General, ShieldPoolKind::Physical, ShieldPoolKind::Magic];

    for trial in 0..2000 {
        let max_hp = rng.range(500.0, 5000.0);
        let init_hp = rng.range(100.0, max_hp);
        let mut pools = ShieldPools::new(init_hp, max_hp);
        if rng.f64_01() < 0.6 {
            pools.threshold_shield = Some(ThresholdShield {
                amount: rng.range(150.0, 800.0),
                health_threshold: max_hp * 0.30,
                duration: rng.range(2.0, 5.0),
                kind: kinds[rng.usize_below(3)],
                triggered: false,
            });
        }
        let mut t = 0.0;
        for _ in 0..25 {
            t += rng.range(0.0, 1.5);
            match rng.usize_below(5) {
                0 => {
                    let kind = kinds[rng.usize_below(3)];
                    let exp = if rng.f64_01() < 0.7 { Some(t + rng.range(0.5, 4.0)) } else { None };
                    pools.grant(rng.range(20.0, 400.0), kind, exp, rng.f64_01() < 0.2);
                }
                1 => {
                    pools.heal(rng.range(10.0, 300.0));
                }
                2 => {
                    pools.execute_if_below(0.05);
                }
                _ => {
                    let cls = classes[rng.usize_below(3)];
                    pools.absorb(rng.range(10.0, 700.0), cls, t);
                }
            }
            assert_pool_conservation(&pools, &format!("trial-{trial}-step"));
        }
        pools.expire_timed(t + 100.0);
        assert_pool_conservation(&pools, &format!("trial-{trial}-final"));
    }
}

/// LAW-SHIELD-02 — Wiki: Typed shields absorb before General; True damage bypasses typed shields.
#[test]
fn law_shield_02_typed_before_general_and_true_bypass() {
    let mut p = ShieldPools::new(1000.0, 1000.0);
    p.grant(200.0, ShieldPoolKind::Magic, None, false);
    p.grant(150.0, ShieldPoolKind::General, None, false);

    // True damage (100) bypasses Magic shield, drains General shield!
    let r1 = p.absorb(100.0, DamageClass::True, 0.5);
    assert_close(r1.absorbed, 100.0, 1e-12, "True absorbed by General");
    assert_close(p.magic_shield, 200.0, 1e-12, "True bypassed Magic shield");
    assert_close(p.general_shield, 50.0, 1e-12, "General drained to 50");

    // Magic damage (220) drains Magic shield (200) FIRST, then General (20)!
    let r2 = p.absorb(220.0, DamageClass::Magic, 1.0);
    assert_close(r2.absorbed, 220.0, 1e-12, "Magic absorbed by Magic+General");
    assert_close(p.magic_shield, 0.0, 1e-12, "Magic emptied first");
    assert_close(p.general_shield, 30.0, 1e-12, "General keeps 30");
    assert_pool_conservation(&p, "typed-order");
}

/// LAW-SHIELD-03 & LAW-SHIELD-04 — Wiki: Lifeline
/// Existing general shield drains BEFORE Lifeline threshold check; Lifeline triggers at most once.
#[test]
fn law_shield_03_04_lifeline_after_existing_shield_and_once() {
    let mut p = ShieldPools::new(400.0, 1000.0);
    p.threshold_shield = Some(ThresholdShield {
        amount: 350.0,
        health_threshold: 300.0,
        duration: 4.0,
        kind: ShieldPoolKind::General,
        triggered: false,
    });
    p.grant(200.0, ShieldPoolKind::General, None, false);

    // Incoming 250: 200 absorbed by existing shield -> only 50 hits HP -> HP=350 >= 300 -> NO Lifeline!
    let r1 = p.absorb(250.0, DamageClass::Physical, 0.5);
    assert!(!r1.lifeline_triggered, "existing shield prevented premature Lifeline");
    assert_close(p.health, 350.0, 1e-12, "HP at 350");

    // Next 100 hits HP: 350 - 100 = 250 < 300 -> Lifeline triggers, grants 350, absorbs all 100!
    let r2 = p.absorb(100.0, DamageClass::Physical, 1.0);
    assert!(r2.lifeline_triggered, "Lifeline triggers when HP would drop < 300");
    assert_close(r2.absorbed, 100.0, 1e-12, "Lifeline absorbs triggering blow");
    assert_close(p.health, 350.0, 1e-12, "HP protected by Lifeline");

    // Subsequent massive hit cannot re-trigger Lifeline
    let r3 = p.absorb(400.0, DamageClass::Physical, 2.0);
    assert!(!r3.lifeline_triggered, "Lifeline triggers at most once");
    assert_pool_conservation(&p, "lifeline");
}

/// LAW-SHIELD-05 — Wiki: The Collector execute preserves exact conservation
#[test]
fn law_shield_05_collector_execute_exact_conservation() {
    let mut p = ShieldPools::new(1000.0, 1000.0);
    p.absorb(960.0, DamageClass::Physical, 0.5);
    assert_close(p.health, 40.0, 1e-12, "40 HP left (4% < 5%)");
    let exec = p.execute_if_below(0.05);
    assert_close(exec, 40.0, 1e-12, "Collector books exact 40 execute dmg");
    assert_close(p.health, 0.0, 1e-12, "target dead");
    assert_pool_conservation(&p, "collector");
}

/// LAW-SHIELD-06 — Wiki: Morgana Black Shield immunity skips expired/depleted grants
#[test]
fn law_shield_06_black_shield_skips_depleted_finds_active() {
    let mut p = ShieldPools::new(1000.0, 1000.0);
    // Early Black Shield [0, 3] of 100, and second overlapping grant [0, 5] of 200
    p.grant(100.0, ShieldPoolKind::Magic, Some(3.0), true);
    p.grant(200.0, ShieldPoolKind::Magic, Some(5.0), true);
    assert!(p.has_active_cc_immunity_shield(1.0));
    // Break the first grant completely with 100 magic damage; second still active!
    p.absorb(100.0, DamageClass::Magic, 1.0);
    assert!(p.has_active_cc_immunity_shield(1.5), "second Black Shield grant still active");
    // Break the second grant too -> immunity gone
    p.absorb(200.0, DamageClass::Magic, 2.0);
    assert!(!p.has_active_cc_immunity_shield(2.5), "all Black Shields depleted");
}

// =============================================================================
// FAMILY 6: CROWD CONTROL, TENACITY & CLEANSE (LAW-CC-01 .. LAW-CC-05)
// =============================================================================

/// LAW-CC-01 — Wiki: Crowd_control (Root/Snare allow attacks & casts!)
#[test]
fn law_cc_01_blocking_vs_non_blocking_partition() {
    for &k in &[
        ControlKind::Stun,
        ControlKind::Airborne,
        ControlKind::Suppression,
        ControlKind::Charm,
        ControlKind::Fear,
        ControlKind::Taunt,
        ControlKind::Sleep,
        ControlKind::Polymorph,
        ControlKind::Stasis,
    ] {
        assert!(k.blocks_actions(), "{k:?} must block actions");
        assert!(k.is_hard_cc(), "{k:?} is hard CC");
    }
    for &k in &[ControlKind::Root, ControlKind::Snare] {
        assert!(!k.blocks_actions(), "{k:?} must NOT block attacks/casts");
        assert!(k.is_hard_cc(), "{k:?} IS hard CC (triggers Aftershock/Horizon)");
    }
    for &k in &[
        ControlKind::Slow,
        ControlKind::Blind,
        ControlKind::Ground,
        ControlKind::Nearsight,
        ControlKind::Silence,
    ] {
        assert!(!k.blocks_actions());
        assert!(!k.is_hard_cc());
    }
}

/// LAW-CC-02 — Wiki: Tenacity (0.3s floor, Airborne/Suppression/Stasis/Nearsight exempt)
#[test]
fn law_cc_02_tenacity_floor_and_exemptions() {
    let mut tl = ControlTimeline::default();
    // Stun 1.0s with 80% tenacity -> floor 0.3s (NOT 0.2s!)
    tl.apply(ControlKind::Stun, 1.0, 1.0, 0.80, false);
    assert_close(tl.intervals[0].end - tl.intervals[0].start, 0.3, 1e-12, "tenacity 0.3s floor");

    // Airborne & Suppression ignore tenacity completely
    for &exempt in &[
        ControlKind::Airborne,
        ControlKind::Suppression,
        ControlKind::Stasis,
        ControlKind::Nearsight,
    ] {
        let mut t2 = ControlTimeline::default();
        t2.apply(exempt, 0.0, 1.5, 0.70, false);
        assert_close(t2.intervals[0].end, 1.5, 1e-12, &format!("{exempt:?} ignores tenacity"));
    }
}

/// LAW-CC-03 & LAW-CC-04 — Wiki: Cleanse / QSS / Mikael's
/// Cleanse truncates active CC, preserves historical CC, NEVER deletes future CC; QSS removes Suppression.
#[test]
fn law_cc_03_04_cleanse_preserves_history_and_future_and_qss_suppression() {
    let mut tl = ControlTimeline::default();
    tl.apply(ControlKind::Stun, 0.0, 0.5, 0.0, false);        // historical at t=1.0
    tl.apply(ControlKind::Stun, 0.8, 1.2, 0.0, false);        // active [0.8, 2.0] at t=1.0
    tl.apply(ControlKind::Stun, 2.5, 1.0, 0.0, false);        // future [2.5, 3.5]
    tl.apply(ControlKind::Airborne, 0.9, 1.0, 0.0, false);    // uncleansable
    tl.apply(ControlKind::Suppression, 0.9, 1.0, 0.0, false); // only QSS

    // Regular Cleanse at t = 1.0 (removes_suppression = false)
    tl.cleanse_at(1.0, false);
    assert!(tl.intervals.iter().any(|i| i.kind == ControlKind::Stun && (i.end - 0.5).abs() < 1e-9), "historical kept");
    assert!(
        tl.intervals.iter().any(|i| i.kind == ControlKind::Stun && (i.start - 0.8).abs() < 1e-9 && (i.end - 1.0).abs() < 1e-9),
        "active truncated to t=1.0"
    );
    assert!(tl.intervals.iter().any(|i| i.kind == ControlKind::Stun && (i.start - 2.5).abs() < 1e-9), "future kept (no immunity)");
    assert!(tl.intervals.iter().any(|i| i.kind == ControlKind::Airborne), "Airborne untouched");
    assert!(
        tl.intervals.iter().any(|i| i.kind == ControlKind::Suppression && (i.end - 1.9).abs() < 1e-9),
        "Suppression NOT removed by Cleanse/Mikael"
    );

    // QSS at t = 1.2 DOES remove Suppression, STILL leaves Airborne!
    tl.cleanse_at(1.2, true);
    assert!(
        tl.intervals.iter().any(|i| i.kind == ControlKind::Suppression && (i.end - 1.2).abs() < 1e-9),
        "QSS truncates Suppression"
    );
    assert!(
        tl.intervals.iter().any(|i| i.kind == ControlKind::Airborne && (i.end - 1.9).abs() < 1e-9),
        "Airborne still untouched by QSS"
    );
}

/// LAW-CC-05 — Wiki: CC Immunity (Olaf R / Black Shield) blocks CC during window, expires cleanly
#[test]
fn law_cc_05_cc_immunity_window() {
    let mut tl = ControlTimeline::default();
    tl.immunity_until = 3.0;
    assert!(!tl.apply(ControlKind::Stun, 1.0, 2.0, 0.0, false), "blocked during immunity");
    assert!(tl.apply(ControlKind::Stun, 3.0, 1.0, 0.0, false), "lands once immunity expires");
}

// =============================================================================
// FAMILY 7: TEMPORAL FSM LIFECYCLES (LAW-FSM-01 .. LAW-FSM-07)
// =============================================================================

/// LAW-FSM-01 — Wiki: Guardian Angel / Revive Lifecycle (`Alive -> ReviveStasis -> Revived -> Dead`)
#[test]
fn law_fsm_01_life_revive_once_and_stasis() {
    let mut life = LifeFSM::new(true);
    assert_eq!(life.phase, LifePhase::Alive);
    assert_eq!(life.take_lethal(2.0, 10.0, 4.0), LifePhase::ReviveStasis);
    assert!(life.in_stasis(4.0));
    assert!(!life.complete_revive(5.0), "cannot complete revive early");
    assert!(life.complete_revive(6.0));
    assert_eq!(life.phase, LifePhase::Revived);
    assert!(life.is_alive());
    // Second lethal death is permanent!
    assert_eq!(life.take_lethal(8.0, 10.0, 4.0), LifePhase::Dead);
    assert!(!life.is_alive());
}

/// LAW-FSM-02 — Wiki: Braum E Unbreakable precedes Banshee's Veil Spell Shield
#[test]
fn law_fsm_02_braum_e_before_banshee_veil() {
    let mut b = DefenseBlockFSM {
        braum_full_block_uses: 1,
        braum_wall_until: 4.0,
        braum_wall_reduction: 0.35,
        spell_shield_armed: true,
        spell_shield_until: 10.0,
    };
    // 1st projectile spell -> Braum E full-block; Banshee's Veil UNTOUCHED!
    let (r1, f1) = b.intercept(0.5, true, true);
    assert_eq!(r1, BlockResult::BlockedByBraumFullBlock);
    assert_close(f1, 0.0, 1e-12, "full block 0x");
    assert!(b.spell_shield_armed, "Banshee MUST remain armed after Braum E full-block");

    // 2nd projectile spell -> consumes Banshee's Veil
    let (r2, f2) = b.intercept(1.0, true, true);
    assert_eq!(r2, BlockResult::BlockedBySpellShield);
    assert_close(f2, 0.0, 1e-12, "spell shield 0x");
    assert!(!b.spell_shield_armed);

    // 3rd projectile spell -> reduced by Braum wall (1 - 0.35 = 0.65)
    let (r3, f3) = b.intercept(1.5, true, true);
    assert_eq!(r3, BlockResult::ReducedByBraumWall);
    assert_close(f3, 0.65, 1e-12, "wall 35% reduction");
}

/// LAW-FSM-03 — Wiki: Celestial Opposition (`Ready -> Active (no refresh) -> Cooldown -> Ready`)
#[test]
fn law_fsm_03_celestial_opposition_no_refresh() {
    let mut cel = CelestialOppositionFSM::new(0.65, 2.0, 20.0);
    assert_close(cel.on_damage_received(1.0), 0.65, 1e-12, "triggers Active");
    assert_eq!(cel.phase, WindowPhase::Active);
    // Hit at 2.5 does NOT refresh linger_until (still 3.0)
    assert_close(cel.on_damage_received(2.5), 0.65, 1e-12, "active at 2.5");
    assert_close(cel.linger_until, 3.0, 1e-12, "linger not refreshed");
    assert_close(cel.on_damage_received(3.1), 1.0, 1e-12, "expired into Cooldown");
    assert_eq!(cel.phase, WindowPhase::Cooldown);
    // Ready at 1.0 + 2.0 + 20.0 = 23.0
    assert_close(cel.on_damage_received(23.0), 0.65, 1e-12, "rearmed after CD");
}

/// LAW-FSM-04 — Wiki: Bone Plating (1st hit arms unreduced, next 3 reduced, 5th unreduced)
#[test]
fn law_fsm_04_bone_plating_lifecycle() {
    let mut bp = BonePlatingFSM::new(40.0, 3, 1.5, 55.0);
    assert_eq!(bp.on_hit(0.0), (false, 0.0)); // arms
    assert_eq!(bp.on_hit(0.2), (true, 40.0)); // hit 1
    assert_eq!(bp.on_hit(0.4), (true, 40.0)); // hit 2
    assert_eq!(bp.on_hit(0.6), (true, 40.0)); // hit 3 -> enters Cooldown
    assert_eq!(bp.phase, WindowPhase::Cooldown);
    assert_eq!(bp.on_hit(0.8), (false, 0.0)); // 5th hit unreduced
    assert_eq!(bp.on_hit(55.0), (false, 0.0)); // rearms at CD
    assert_eq!(bp.on_hit(55.2), (true, 40.0)); // reduces again
}

/// LAW-FSM-05 & LAW-FSM-06 — Wiki: Doran's Shield Refresh (no N-stack) & Serpent's Fang Venom
#[test]
fn law_fsm_05_06_regen_refresh_and_venom_non_refresh() {
    let mut rw = RegenWindowFSM::default();
    let t1 = rw.schedule_ticks(0.0, 8.0, 1.0, 20.0);
    let t2 = rw.schedule_ticks(2.0, 8.0, 1.0, 20.0); // extends from 8 -> 10, only adds 9.0, 10.0!
    assert_eq!(t1.len(), 8);
    assert_eq!(t2, vec![9.0, 10.0], "refresh extends tail without duplicate ticks");

    let mut vw = VenomWindowFSM::default();
    assert_eq!(vw.on_hit(1.0, 0.65, 3.0), (true, 0.65)); // ranged 35% shield cut until 4.0
    // Weaker or equal hit at 2.0 does NOT refresh end time
    assert_eq!(vw.on_hit(2.0, 0.65, 3.0), (false, 0.65));
    assert_close(vw.active_until, 4.0, 1e-12, "non-refreshing");
    // Stronger melee 50% cut at 2.5 overrides factor without refreshing end time
    assert_eq!(vw.on_hit(2.5, 0.50, 3.0), (true, 0.50));
    assert_close(vw.active_until, 4.0, 1e-12, "still expires at 4.0");
    assert_close(vw.factor_at(4.0), 1.0, 1e-12, "expired cleanly");
}

/// LAW-FSM-07 — Wiki: Manaflow Token Bucket Purity & TimedStack Cap/Expiry
#[test]
fn law_fsm_07_manaflow_purity_and_timed_stacks() {
    let mut mf = ManaflowFSM::new(2, 15.0);
    let snap = mf.clone();
    assert_eq!(mf.available_at(100.0), 2, "clamped at max_charges");
    assert_eq!(mf.charges, snap.charges, "available_at is strictly pure");
    assert_eq!(mf.next_refill_at, snap.next_refill_at, "available_at does not mutate clock");
    assert!(mf.spend(0.0));
    assert!(!mf.spend(1.0), "empty at t=1");
    assert!(mf.spend(15.0), "refilled at t=15");

    let mut ts = TimedStackFSM::new(4, 6.0);
    assert_eq!(ts.gain(0.0, 3), 3);
    assert_eq!(ts.gain(2.0, 5), 4, "clamped at max_stacks=4");
    ts.advance(8.0);
    assert_eq!(ts.stacks, 0, "expired at t=8");
}

// =============================================================================
// FAMILY 8: MULTI-ACTOR WORLD KERNEL LAWS (LAW-WORLD-01 .. LAW-WORLD-08)
// =============================================================================

fn mk_actor(id: usize, team: Team, hp: f64, armor: f64, mr: f64) -> ActorState {
    ActorState::new(
        id,
        team,
        BaseStats {
            max_hp: hp,
            armor,
            bonus_armor: armor * 0.4,
            mr,
            bonus_mr: mr * 0.3,
            magic_amp: 1.0,
            ..BaseStats::default()
        },
        false,
    )
}

/// LAW-WORLD-01 — Time-indexed ally stat buffs strictly active on `[start, end)` (zero leakage!)
#[test]
fn law_world_01_stat_buffs_strictly_time_indexed() {
    let mut mods = ModifierSet::default();
    mods.stat_buffs.push(ActiveStatBuff {
        source_id: 1,
        unique_group: Some(10),
        start: 2.0,
        end: 6.0,
        ap: 45.0,
        ah: 0.0,
        as_pct: 25.0,
        armor: 20.0,
        mr: 20.0,
        ad: 0.0,
    });
    // Duplicate unique_group from second support -> must NOT double-stack!
    mods.stat_buffs.push(ActiveStatBuff {
        source_id: 2,
        unique_group: Some(10),
        start: 3.0,
        end: 7.0,
        ap: 45.0,
        ah: 0.0,
        as_pct: 25.0,
        armor: 20.0,
        mr: 20.0,
        ad: 0.0,
    });
    assert_close(mods.stats_at(1.9).ap, 0.0, 1e-12, "no pre-start leak");
    assert_close(mods.stats_at(2.0).ap, 45.0, 1e-12, "active at start");
    assert_close(mods.stats_at(4.0).ap, 45.0, 1e-12, "unique group no double-stack");
    assert_close(mods.stats_at(6.5).ap, 45.0, 1e-12, "second holder covers [6,7)");
    assert_close(mods.stats_at(7.0).ap, 0.0, 1e-12, "no post-end leak");
}

/// LAW-WORLD-02 & LAW-WORLD-03 — Unique shred dedup + cross-ally shred in exact Wiki order at impact time
#[test]
fn law_world_02_03_unique_shred_dedup_and_impact_time_wiki_order() {
    let mut attacker = mk_actor(0, Team::Ally, 2000.0, 50.0, 40.0);
    attacker.base.armor_pen_pct = 0.35;
    attacker.base.lethality = 18.0;
    let target = mk_actor(1, Team::Enemy, 3000.0, 100.0, 50.0);
    let mut world = WorldState::new(10.0, vec![attacker, target]);

    let events = vec![
        // Hit 1 at t=0.5 BEFORE shred lands: eff_ar = 100*(1-0.35) - 18 = 47
        CombatEvent {
            id: 1,
            time: 0.5,
            order: 0,
            kind: EventKind::Damage {
                attacker: 0,
                target: 1,
                raw: 100.0,
                class: DamageClass::Physical,
                is_basic_or_on_hit: true,
                is_projectile: false,
                is_spell: false,
                is_dot_tick: false,
                deferred_from_parent: None,
            },
        },
        // Ally applies 10 flat armor shred + TWO Black Cleavers (unique_group=1, 30% each) at t=1.0
        CombatEvent {
            id: 2,
            time: 1.0,
            order: 0,
            kind: EventKind::ApplyShred {
                target: 1,
                shred: ActiveShred {
                    target: ResistTarget::Armor,
                    unique_group: None,
                    start: 1.0,
                    end: 5.0,
                    flat: 10.0,
                    percent: 0.0,
                },
            },
        },
        CombatEvent {
            id: 3,
            time: 1.0,
            order: 1,
            kind: EventKind::ApplyShred {
                target: 1,
                shred: ActiveShred {
                    target: ResistTarget::Armor,
                    unique_group: Some(1),
                    start: 1.0,
                    end: 5.0,
                    flat: 0.0,
                    percent: 0.30,
                },
            },
        },
        CombatEvent {
            id: 4,
            time: 1.0,
            order: 2,
            kind: EventKind::ApplyShred {
                target: 1,
                shred: ActiveShred {
                    target: ResistTarget::Armor,
                    unique_group: Some(1),
                    start: 1.0,
                    end: 5.0,
                    flat: 0.0,
                    percent: 0.30,
                },
            },
        },
        // Hit 2 at t=2.0 WITH shreds active: (100 - 10) * 0.70 * 0.65 - 18 = 22.95 (NOT double BC!)
        CombatEvent {
            id: 5,
            time: 2.0,
            order: 0,
            kind: EventKind::Damage {
                attacker: 0,
                target: 1,
                raw: 100.0,
                class: DamageClass::Physical,
                is_basic_or_on_hit: true,
                is_projectile: false,
                is_spell: false,
                is_dot_tick: false,
                deferred_from_parent: None,
            },
        },
    ];
    world.simulate(events);

    let tr1 = world.trace.iter().find(|t| t.event_id == 1).unwrap();
    let tr5 = world.trace.iter().find(|t| t.event_id == 5).unwrap();
    assert_close(tr1.resistance_met.unwrap(), 47.0, 1e-12, "pre-shred hit NOT retroactively rescaled");
    assert_close(tr5.resistance_met.unwrap(), 22.95, 1e-12, "post-shred exact 4-step Wiki order, no double BC");
}

/// LAW-WORLD-04, LAW-WORLD-05 & LAW-WORLD-06:
/// - Dead/CC'd attacker skipped packet NEVER consumes Braum E or Spell Shield!
/// - DoT burn ticks keep ticking through caster CC/death!
/// - Blocked parent hit cancels Death's Dance deferred bleed!
#[test]
fn law_world_04_05_06_gate_order_dot_persistence_and_dd_linkage() {
    let mut attacker = mk_actor(0, Team::Ally, 1000.0, 40.0, 40.0);
    let mut target = mk_actor(1, Team::Enemy, 2000.0, 40.0, 40.0);
    target.blocks = DefenseBlockFSM {
        braum_full_block_uses: 1,
        braum_wall_until: 5.0,
        braum_wall_reduction: 0.35,
        spell_shield_armed: true,
        spell_shield_until: 10.0,
    };
    // Stun attacker [0.0, 2.0]
    attacker.cc.apply(ControlKind::Stun, 0.0, 2.0, 0.0, false);

    let mut world = WorldState::new(10.0, vec![attacker, target]);
    world.simulate(vec![
        // Attempted cast while stunned at t=0.5 -> skipped BEFORE Braum E / Banshee!
        CombatEvent {
            id: 10,
            time: 0.5,
            order: 0,
            kind: EventKind::Damage {
                attacker: 0,
                target: 1,
                raw: 300.0,
                class: DamageClass::Magic,
                is_basic_or_on_hit: false,
                is_projectile: true,
                is_spell: true,
                is_dot_tick: false,
                deferred_from_parent: None,
            },
        },
        // Previously-applied burn tick at t=1.0 while caster is stunned -> STILL APPLIES!
        CombatEvent {
            id: 11,
            time: 1.0,
            order: 0,
            kind: EventKind::Damage {
                attacker: 0,
                target: 1,
                raw: 70.0,
                class: DamageClass::Magic,
                is_basic_or_on_hit: false,
                is_projectile: false,
                is_spell: false,
                is_dot_tick: true,
                deferred_from_parent: None,
            },
        },
        // Live projectile spell at t=2.5 after stun ends -> blocked by Braum E (still intact!)
        CombatEvent {
            id: 12,
            time: 2.5,
            order: 0,
            kind: EventKind::Damage {
                attacker: 0,
                target: 1,
                raw: 400.0,
                class: DamageClass::Magic,
                is_basic_or_on_hit: false,
                is_projectile: true,
                is_spell: true,
                is_dot_tick: false,
                deferred_from_parent: None,
            },
        },
        // Death's Dance bleed deferred from blocked event 12 -> MUST BE CANCELLED!
        CombatEvent {
            id: 13,
            time: 3.5,
            order: 0,
            kind: EventKind::Damage {
                attacker: 0,
                target: 1,
                raw: 120.0,
                class: DamageClass::True,
                is_basic_or_on_hit: false,
                is_projectile: false,
                is_spell: false,
                is_dot_tick: true,
                deferred_from_parent: Some(12),
            },
        },
    ]);

    assert_eq!(world.trace[0].skip_reason, Some("attacker_cc_blocked"));
    assert!(world.trace[1].applied, "DoT persists through caster CC");
    assert_eq!(world.trace[2].skip_reason, Some("blocked_by_braum_e"), "Braum E was NOT consumed by CC-skipped hit");
    assert!(world.actors[1].blocks.spell_shield_armed, "Banshee STILL armed after Braum E");
    assert_eq!(world.trace[3].skip_reason, Some("parent_blocked_or_skipped"), "DD bleed cancelled");
}

/// LAW-WORLD-07 — Multi-Actor (5v5) Trace Conservation & Pool Conservation under Randomized Fuzzing
#[test]
fn law_world_07_5v5_trace_and_pool_conservation_fuzz() {
    let mut rng = Rng::new(0x5050_07);
    let classes = [DamageClass::Physical, DamageClass::Magic, DamageClass::True];

    for trial in 0..200 {
        let mut actors = Vec::with_capacity(10);
        for i in 0..10 {
            let team = if i < 5 { Team::Ally } else { Team::Enemy };
            let mut a = mk_actor(
                i,
                team,
                rng.range(1200.0, 4000.0),
                rng.range(30.0, 250.0),
                rng.range(30.0, 200.0),
            );
            a.base.lethality = rng.range(0.0, 40.0);
            a.base.armor_pen_pct = rng.range(0.0, 0.35);
            a.base.omnivamp = rng.range(0.0, 0.12);
            a.base.lifesteal = rng.range(0.0, 0.15);
            a.base.collector_threshold = if rng.f64_01() < 0.2 { 0.05 } else { 0.0 };
            if rng.f64_01() < 0.3 {
                a.bone_plating = Some(BonePlatingFSM::new(40.0, 3, 1.5, 55.0));
            }
            if rng.f64_01() < 0.25 {
                a.celestial = Some(CelestialOppositionFSM::new(0.65, 2.0, 20.0));
            }
            actors.push(a);
        }

        let mut events = Vec::new();
        for eid in 1..=80_u64 {
            let t = rng.range(0.0, 10.0);
            let att = rng.usize_below(10);
            let tgt = if att < 5 { 5 + rng.usize_below(5) } else { rng.usize_below(5) };
            let kind = match rng.usize_below(6) {
                0 => EventKind::Shield {
                    caster: att,
                    target: att,
                    base_amount: rng.range(80.0, 300.0),
                    pool: ShieldPoolKind::General,
                    duration: rng.range(1.5, 4.0),
                    grants_cc_immunity: false,
                },
                1 => EventKind::Heal {
                    caster: att,
                    target: att,
                    base_amount: rng.range(50.0, 250.0),
                    kind: RecoveryKind::AbilityHeal,
                },
                2 => EventKind::ApplyShred {
                    target: tgt,
                    shred: ActiveShred {
                        target: ResistTarget::Armor,
                        unique_group: Some(1),
                        start: t,
                        end: t + 4.0,
                        flat: rng.range(0.0, 15.0),
                        percent: rng.range(0.0, 0.30),
                    },
                },
                _ => EventKind::Damage {
                    attacker: att,
                    target: tgt,
                    raw: rng.range(50.0, 500.0),
                    class: classes[rng.usize_below(3)],
                    is_basic_or_on_hit: rng.f64_01() < 0.5,
                    is_projectile: rng.f64_01() < 0.4,
                    is_spell: rng.f64_01() < 0.5,
                    is_dot_tick: rng.f64_01() < 0.2,
                    deferred_from_parent: None,
                },
            };
            events.push(CombatEvent { id: eid, time: t, order: 0, kind });
        }

        let mut world = WorldState::new(10.0, actors);
        world.simulate(events);

        // Trace conservation: sum(applied trace.mitigated) == sum(actor.damage_dealt)
        let trace_sum: f64 = world.trace.iter().filter(|e| e.applied).map(|e| e.mitigated).sum();
        let actor_sum: f64 = world.actors.iter().map(|a| a.damage_dealt).sum();
        assert_close(trace_sum, actor_sum, 1e-7, &format!("5v5 trial-{trial} trace conservation"));

        // Exact ShieldPools conservation on EVERY actor!
        for a in &world.actors {
            assert_pool_conservation(&a.pools, &format!("5v5 trial-{trial} actor-{}", a.id));
        }
    }
}

/// LAW-WORLD-08 — Side-Swap Symmetry & Target Armor Monotonicity
#[test]
fn law_world_08_side_swap_symmetry_and_armor_monotonicity() {
    let run_pair = |swap: bool, extra_armor: f64| -> (f64, f64) {
        let mut a = mk_actor(0, if swap { Team::Enemy } else { Team::Ally }, 2200.0, 80.0, 50.0);
        let mut b = mk_actor(1, if swap { Team::Ally } else { Team::Enemy }, 2200.0, 80.0 + extra_armor, 50.0);
        a.base.lethality = 18.0;
        b.base.lethality = 18.0;
        let actors = if swap {
            b.id = 0;
            a.id = 1;
            vec![b, a]
        } else {
            vec![a, b]
        };
        let mut w = WorldState::new(5.0, actors);
        let mk_hit = |id, time, attacker, target, raw| CombatEvent {
            id,
            time,
            order: 0,
            kind: EventKind::Damage {
                attacker,
                target,
                raw,
                class: DamageClass::Physical,
                is_basic_or_on_hit: true,
                is_projectile: false,
                is_spell: false,
                is_dot_tick: false,
                deferred_from_parent: None,
            },
        };
        let evs = if swap {
            vec![mk_hit(1, 0.5, 1, 0, 300.0), mk_hit(2, 1.0, 0, 1, 250.0)]
        } else {
            vec![mk_hit(1, 0.5, 0, 1, 300.0), mk_hit(2, 1.0, 1, 0, 250.0)]
        };
        w.simulate(evs);
        (w.team_damage(Team::Ally), w.team_damage(Team::Enemy))
    };

    let (ally1, enemy1) = run_pair(false, 0.0);
    let (ally2, enemy2) = run_pair(true, 0.0);
    assert_close(ally1, enemy2, 1e-12, "side-swap Ally == mirrored Enemy");
    assert_close(enemy1, ally2, 1e-12, "side-swap Enemy == mirrored Ally");

    let (ally_more_ar, _) = run_pair(false, 60.0);
    assert!(ally_more_ar < ally1, "higher target armor strictly reduces physical damage");
}

// =============================================================================
// FAMILY 9: CANONICAL FIGHT KERNEL LAWS (LAW-FIGHT-01 .. LAW-FIGHT-03)
// =============================================================================

/// LAW-FIGHT-01 — Memory safety & finiteness on >350 events (zero fixed-size stack overflow!)
#[test]
fn law_fight_01_high_event_count_memory_safety() {
    let stats = crate::stats::ComputedStats {
        level: 18,
        health: 2900.0,
        base_health: 2200.0,
        bonus_health: 700.0,
        attack_damage: 110.0,
        base_attack_damage: 110.0,
        ability_power: 340.0,
        magic_penetration_flat: 30.0,
        attack_speed: 0.9,
        ..Default::default()
    };
    let mut parts = Vec::new();
    let mut slots = Vec::new();
    for s in 0..4u32 {
        let offset = parts.len() as u32;
        for j in 0..5 {
            parts.push(DamagePartC {
                damage_type: 1,
                amount: 25.0 + 0.15 * stats.ability_power,
                count: 15, // 4 * 5 * 15 = 300 ability hits + Liandry/Blackfire/Immolate/Stormsurge!
                time_offset: (j as f64) * 0.25,
                hit_interval: 0.05,
                ..Default::default()
            });
        }
        slots.push(AbilitySlotC {
            slot_id: s,
            is_ultimate: if s == 3 { 1 } else { 0 },
            cooldown: 6.0,
            parts_offset: offset,
            parts_len: 5,
            ..Default::default()
        });
    }
    let mut items = ItemFightSpecC::default();
    items.burns[0] = BurnSpecC { kind: 1, max_hp_ratio: 0.02, duration: 3.0, tick_interval: 0.5, damage_type: 1, ..Default::default() };
    items.burns[1] = BurnSpecC { kind: 2, base: 20.0, ap_ratio: 0.02, duration: 3.0, tick_interval: 0.5, damage_type: 1, ..Default::default() };
    items.burns[2] = BurnSpecC { kind: 3, base: 20.0, bonus_hp_ratio: 0.015, duration: 30.0, tick_interval: 1.0, damage_type: 1, ..Default::default() };
    items.num_burns = 3;
    items.procs[0] = CastProcSpecC { kind: 3, raw_damage: 125.0, ap_ratio: 0.10, damage_type: 1, cooldown: 30.0, damage_threshold_ratio: 0.25, ..Default::default() };
    items.num_procs = 1;
    items.shadowflame_amp = 0.20;
    items.shadowflame_threshold = 0.40;

    let cfg = FightConfigC {
        level: 18,
        duration: 30.0,
        one_rotation: 1,
        target_health: 3000.0,
        target_max_health: 3000.0,
        target_armor: 100.0,
        target_mr: 60.0,
        base_attack_speed: 0.65,
        ..Default::default()
    };
    let res = run_fight_rust(&stats, &slots, &parts, &items, &RuneFightSpecC::default(), &cfg, None);
    assert!(res.total_damage.is_finite() && res.total_damage > 0.0);
}

/// LAW-FIGHT-02 — Exact parity with `math::effective_resistance` including negative MR from Malignance
#[test]
fn law_fight_02_negative_mr_malignance_exact_math() {
    let stats = crate::stats::ComputedStats {
        level: 11,
        attack_speed: 0.8,
        ..Default::default()
    };
    let parts = [DamagePartC {
        damage_type: 1,
        amount: 200.0,
        count: 1,
        time_offset: 0.0,
        ..Default::default()
    }];
    let slots = [AbilitySlotC {
        slot_id: 3,
        is_ultimate: 1,
        cooldown: 60.0,
        parts_offset: 0,
        parts_len: 1,
        ..Default::default()
    }];
    let mut items = ItemFightSpecC::default();
    items.burns[0] = BurnSpecC {
        kind: 5, // Malignance ult zone
        base: 0.0,
        duration: 3.0,
        tick_interval: 0.5,
        damage_type: 1,
        mr_shred_flat: 10.0, // 5 MR - 10 Malignance flat shred = -5 MR -> damage amplified > 1.0x!
        ..Default::default()
    };
    items.num_burns = 1;
    let cfg = FightConfigC {
        level: 11,
        duration: 5.0,
        one_rotation: 1,
        target_health: 2000.0,
        target_max_health: 2000.0,
        target_armor: 60.0,
        target_mr: 5.0,
        base_attack_speed: 0.65,
        ..Default::default()
    };
    let res = run_fight_rust(&stats, &slots, &parts, &items, &RuneFightSpecC::default(), &cfg, None);
    let expected = 200.0 * resist_multiplier(-5.0);
    assert_close(res.total_damage, expected, 1e-11, "Malignance negative MR amplification exact");
}

/// LAW-FIGHT-03 — Shadowflame Magic/True only (never Physical) + Horizon Focus amp ordering
#[test]
fn law_fight_03_shadowflame_magic_true_only_and_horizon_order() {
    let stats = crate::stats::ComputedStats {
        level: 11,
        attack_speed: 0.8,
        ..Default::default()
    };
    // Part 0: 700 physical (drops HP to 300 < 400 threshold).
    // Part 1: 100 physical (NOT crit by Shadowflame!) + Part 2: 100 true (CRIT by Shadowflame: +20!)
    let parts = [
        DamagePartC { damage_type: 0, amount: 700.0, count: 1, time_offset: 0.0, ..Default::default() },
        DamagePartC { damage_type: 0, amount: 100.0, count: 1, time_offset: 0.5, ..Default::default() },
        DamagePartC { damage_type: 2, amount: 100.0, count: 1, time_offset: 1.0, ..Default::default() },
    ];
    let slots = [
        AbilitySlotC { slot_id: 0, cooldown: 8.0, parts_offset: 0, parts_len: 1, ..Default::default() },
        AbilitySlotC { slot_id: 1, cooldown: 8.0, parts_offset: 1, parts_len: 1, ..Default::default() },
        AbilitySlotC { slot_id: 2, cooldown: 8.0, parts_offset: 2, parts_len: 1, ..Default::default() },
    ];
    let items = ItemFightSpecC {
        shadowflame_amp: 0.20,
        shadowflame_threshold: 0.40,
        horizon_amp: 0.10,
        ..Default::default()
    };
    let cfg = FightConfigC {
        level: 11,
        duration: 4.0,
        one_rotation: 1,
        target_health: 1000.0,
        target_max_health: 1000.0,
        target_armor: 0.0,
        target_mr: 0.0,
        base_attack_speed: 0.65,
        ..Default::default()
    };
    let mut ev_buf = [crate::fight::FightEventOut::default(); 16];
    let res = run_fight_rust(&stats, &slots, &parts, &items, &RuneFightSpecC::default(), &cfg, Some(&mut ev_buf));
    // Raw = 700 (trigger, no Horizon) + 100 phys (no Shadowflame!) + 100 true (Shadowflame +20% = 120).
    // Horizon Focus (+10%) applies to post-trigger damage: (100 + 120) * 0.10 = +22 -> total = 942.0.
    let phys_total: f64 = ev_buf[..res.event_count as usize]
        .iter()
        .filter(|e| e.source_kind == 0 && e.damage_type == 0)
        .map(|e| e.mitigated_damage)
        .sum();
    let true_total: f64 = ev_buf[..res.event_count as usize]
        .iter()
        .filter(|e| e.source_kind == 0 && e.damage_type == 2)
        .map(|e| e.mitigated_damage)
        .sum();
    let trace_sum: f64 = ev_buf[..res.event_count as usize]
        .iter()
        .filter(|e| e.source_kind <= 10)
        .map(|e| e.mitigated_damage)
        .sum();
    assert_close(phys_total, 800.0, 1e-10, "Physical never gets Shadowflame");
    assert_close(true_total, 120.0, 1e-10, "True gets Shadowflame (+20%)");
    assert_close(res.total_damage, 942.0, 1e-10, "Total includes Horizon (+10%) on post-trigger damage only");
    assert_close(trace_sum, res.total_damage, 1e-10, "Trace-sum conservation: sum(damage events) == total_damage");
}

// =============================================================================
// FAMILY 10: EXTENDED WIKI INTERACTION LAWS (EHP, TRUE DMG, SLOW, STEELCAPS, DD, %HP, STAT CONV)
// =============================================================================

/// LAW-RES-09 — Wiki: Armor#Stacking_armor (Linear EHP, Zero Diminishing Returns)
/// For ALL `r >= 0`, every +1 Armor/MR adds EXACTLY +1% Max HP in Effective Health (`HP * (1 + r/100)`).
#[test]
fn law_res_09_linear_effective_health_no_diminishing_returns() {
    let mut rng = Rng::new(0xAE5_09);
    for _ in 0..1000 {
        let hp = rng.range(500.0, 8000.0);
        let r = rng.range(0.0, 1000.0);
        let dr = rng.range(1.0, 200.0);
        let ehp1 = effective_health(hp, r);
        let ehp2 = effective_health(hp, r + dr);
        assert_close(ehp1, hp * (1.0 + r / 100.0), 1e-8, "EHP == HP*(1 + r/100)");
        assert_close(ehp2 - ehp1, hp * (dr / 100.0), 1e-8, "marginal EHP per armor is constant (linear)");
    }
}

/// LAW-TRUE-01 — Wiki: True_damage (Exempt from Braum wall, Celestial Opposition, Bone Plating; absorbed by General shield)
#[test]
fn law_true_01_true_damage_immune_to_damage_reduction_but_absorbed_by_general_shield() {
    let att = mk_actor(0, Team::Ally, 2000.0, 50.0, 50.0);
    let mut tgt = mk_actor(1, Team::Enemy, 2000.0, 500.0, 500.0);
    tgt.celestial = Some(CelestialOppositionFSM::new(0.65, 2.0, 20.0));
    tgt.bone_plating = Some(BonePlatingFSM::new(50.0, 3, 1.5, 55.0));
    tgt.blocks = DefenseBlockFSM {
        braum_full_block_uses: 0,
        braum_wall_until: 5.0,
        braum_wall_reduction: 0.40,
        spell_shield_armed: false,
        spell_shield_until: 0.0,
    };
    tgt.pools.grant(150.0, ShieldPoolKind::Physical, None, false);
    tgt.pools.grant(150.0, ShieldPoolKind::Magic, None, false);
    tgt.pools.grant(100.0, ShieldPoolKind::General, None, false);

    let mut world = WorldState::new(5.0, vec![att, tgt]);
    world.simulate(vec![CombatEvent {
        id: 1,
        time: 0.5,
        order: 0,
        kind: EventKind::Damage {
            attacker: 0,
            target: 1,
            raw: 250.0,
            class: DamageClass::True,
            is_basic_or_on_hit: false,
            is_projectile: true,
            is_spell: false,
            is_dot_tick: false,
            deferred_from_parent: None,
        },
    }]);

    // True damage ignores 500 armor/MR, Celestial (35%), Bone Plating, Braum wall (40%), AND typed shields!
    // General shield absorbs 100 -> 150 hits HP -> remaining HP = 1850.
    assert_close(world.trace[0].mitigated, 250.0, 1e-12, "True damage ignores all reductions");
    assert_close(world.actors[1].pools.physical_shield, 150.0, 1e-12, "Physical shield untouched");
    assert_close(world.actors[1].pools.magic_shield, 150.0, 1e-12, "Magic shield untouched");
    assert_close(world.actors[1].pools.general_shield, 0.0, 1e-12, "General shield absorbed 100");
    assert_close(world.actors[1].pools.health, 1850.0, 1e-12, "150 HP damage applied");
}

/// LAW-SLOW-01 — Wiki: Slow (Strongest-wins, never stacks; slow resist reduces slow strength; soft floor 110)
#[test]
fn law_slow_01_strongest_slow_never_stacks_and_slow_resist() {
    let single = apply_strongest_slow(400.0, &[0.50], 0.0);
    let stacked = apply_strongest_slow(400.0, &[0.30, 0.50, 0.40], 0.0);
    assert_close(single, stacked, 1e-12, "multiple weaker slows do NOT stack");
    // 400 * (1 - 0.50) = 200 -> below 220 soft floor: 200*0.5 + 110 = 210
    assert_close(single, 210.0, 1e-12, "slow below 220 applies MS soft floor");
    // With 25% slow resist (Swifties): eff_slow = 0.50 * 0.75 = 0.375 -> 400 * 0.625 = 250
    let swift = apply_strongest_slow(400.0, &[0.50], 0.25);
    assert_close(swift, 250.0, 1e-12, "slow resistance reduces slow multiplicatively");
    // 100% slow still obeys 110 MS hard floor
    assert_close(apply_strongest_slow(400.0, &[1.0], 0.0), 110.0, 1e-12, "100% slow floors at 110 MS");
}

/// LAW-STEEL-01 — Wiki: Plated_Steelcaps (12% basic-attack reduction; exempts spells & True damage)
#[test]
fn law_steel_01_plated_steelcaps_basic_only_and_true_exempt() {
    assert_close(plated_steelcaps_damage(100.0, DamageClass::Physical, true, 0.12), 88.0, 1e-12, "Phys basic -12%");
    assert_close(plated_steelcaps_damage(100.0, DamageClass::Physical, false, 0.12), 100.0, 1e-12, "Phys spell exempt");
    assert_close(plated_steelcaps_damage(100.0, DamageClass::True, true, 0.12), 100.0, 1e-12, "True dmg exempt");
}

/// LAW-DD-01 — Wiki: Death's_Dance (Ignore Pain exact conservation; True damage NOT deferred)
#[test]
fn law_dd_01_deaths_dance_conservation_and_true_exemption() {
    let mut rng = Rng::new(0xDD_01);
    for _ in 0..500 {
        let dmg = rng.range(1.0, 2000.0);
        let (imm_p, def_p) = deaths_dance_split(dmg, DamageClass::Physical, 0.30);
        assert_close(imm_p + def_p, dmg, 1e-10, "DD physical conservation");
        assert_close(def_p, dmg * 0.30, 1e-10, "DD melee 30% defer");

        let (imm_m, def_m) = deaths_dance_split(dmg, DamageClass::Magic, 0.10);
        assert_close(imm_m + def_m, dmg, 1e-10, "DD magic conservation");
        assert_close(def_m, dmg * 0.10, 1e-10, "DD ranged 10% defer");

        let (imm_t, def_t) = deaths_dance_split(dmg, DamageClass::True, 0.30);
        assert_close(imm_t, dmg, 1e-12, "DD never defers True damage");
        assert_close(def_t, 0.0, 1e-12, "DD True bleed == 0");
    }
}

/// LAW-HP-01 — Wiki: Health#Damage_based_on_health (%Max invariant, %Current decreases, %Missing increases)
#[test]
fn law_hp_01_percent_health_damage_monotonicity() {
    let max_hp = 3000.0;
    let hi_hp = 2400.0;
    let lo_hp = 600.0;
    // % max HP invariant to current HP
    assert_close(
        percent_hp_damage(max_hp, hi_hp, 0.08, 0.0, 0.0),
        percent_hp_damage(max_hp, lo_hp, 0.08, 0.0, 0.0),
        1e-12,
        "%max HP invariant",
    );
    // % current HP strictly decreases as target loses HP (BoRK)
    assert!(
        percent_hp_damage(max_hp, hi_hp, 0.0, 0.08, 0.0) > percent_hp_damage(max_hp, lo_hp, 0.0, 0.08, 0.0),
        "%current HP decreases as HP falls"
    );
    // % missing HP strictly increases as target loses HP (Garen R / Veigar R)
    assert!(
        percent_hp_damage(max_hp, lo_hp, 0.0, 0.0, 0.25) > percent_hp_damage(max_hp, hi_hp, 0.0, 0.0, 0.25),
        "%missing HP increases as HP falls"
    );
    assert_close(percent_hp_damage(max_hp, max_hp, 0.0, 0.0, 0.25), 0.0, 1e-12, "%missing HP == 0 at full HP");
}

/// LAW-CONV-01 — Wiki: Stat Conversion Order (Flat -> Conversion passives -> Rabadon's %AP multiplier)
#[test]
fn law_conv_01_conversion_feeds_into_rabadon_not_vice_versa() {
    let champ = ChampionSpec {
        hp_flat: 590.0,
        mana_flat: 400.0,
        takes_item_mana: 1,
        as_flat: 0.65,
        as_ratio: 0.65,
        move_speed_flat: 330.0,
        ..Default::default()
    };
    // Seraph's (+70 AP, +1000 mana, 2% bonus mana -> +20 AP) + Rabadon's (+130 AP, +30% AP)
    // Flat AP = 200; + conversion 20 = 220; * 1.30 = 286 (NOT 200*1.30 + 20 = 280!)
    let items = [
        ItemStatSpec { ability_power: 70.0, mana: 1000.0, bonus_mana_to_ap_ratio: 0.02, ..Default::default() },
        ItemStatSpec { ability_power: 130.0, ap_multiplier_add: 0.30, ..Default::default() },
    ];
    let mods = StatModifiersInput { level: 18, ..Default::default() };
    let out = compute_total_stats(&champ, &items, &mods);
    assert_close(out.ability_power, 286.0, 1e-10, "Conversion (Seraph) feeds into Rabadon %AP");
}

/// LAW-FIGHT-04 — Wiki: Lethal_Tempo max-stack adaptive bolts MUST be mitigated by target Armor/MR
#[test]
fn law_fight_04_lethal_tempo_bolt_wiki_mitigated() {
    use crate::autos::WindupSpec;
    use crate::fight::FightEventOut;
    let stats = crate::stats::ComputedStats {
        health: 2200.0,
        attack_damage: 120.0,
        base_attack_damage: 100.0,
        bonus_attack_damage: 20.0,
        attack_speed: 1.5,
        attack_speed_ratio: 0.65,
        bonus_attack_speed: 100.0,
        level: 18,
        is_melee: 1,
        ..Default::default()
    };
    let runes = RuneFightSpecC {
        keystone_kind: 11, // Lethal Tempo
        ks_bonus_as_pct: 6.0,
        ks_max_stacks: 6,
        ks_stack_duration: 6.0,
        ks_expiry_step: 1.0,
        ks_bolt_raw: 30.0,
        ks_bolt_as_scale: 0.0,
        ks_dmg_type: 0, // Physical adaptive
        ..Default::default()
    };
    let items = ItemFightSpecC::default();
    let make_cfg = |armor: f64| FightConfigC {
        level: 18,
        duration: 10.0,
        auto_attacks_only: 1,
        auto_attack_uptime: 1.0,
        deterministic: 1,
        clip_to_window: 1,
        target_health: 5000.0,
        target_max_health: 5000.0,
        target_armor: armor,
        target_mr: 0.0,
        windup: WindupSpec { percent: 0.2, modifier: 1.0, base_attack_speed: 0.65 },
        base_attack_speed: 0.65,
        lethal_bolt_unmitigated: 0,
        ..Default::default()
    };
    let mut ev0 = vec![FightEventOut::default(); 64];
    let mut ev100 = vec![FightEventOut::default(); 64];
    let r0 = run_fight_rust(&stats, &[], &[], &items, &runes, &make_cfg(0.0), Some(&mut ev0));
    let r100 = run_fight_rust(&stats, &[], &[], &items, &runes, &make_cfg(100.0), Some(&mut ev100));
    let bolt_0: f64 = ev0[..r0.event_count as usize]
        .iter()
        .filter(|e| e.source_kind == 7 && e.source_id == 11)
        .map(|e| e.mitigated_damage)
        .sum();
    let bolt_100: f64 = ev100[..r100.event_count as usize]
        .iter()
        .filter(|e| e.source_kind == 7 && e.source_id == 11)
        .map(|e| e.mitigated_damage)
        .sum();
    assert!(bolt_0 > 0.0, "Lethal Tempo must fire bolts at 6 stacks");
    assert_close(bolt_100, bolt_0 * 0.5, 1e-6, "100 armor halves physical Lethal Tempo bolt damage");
}
