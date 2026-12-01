//! Pure League of Legends Wiki combat mathematics.
//!
//! Single source of truth for every stateless combat formula in the engine.
//! Every function here is verified by universal laws in `laws.rs` (and Z3 SMT).

pub const EPS: f64 = 1e-9;
pub const BASE_CRIT_MULTIPLIER: f64 = 2.0;
pub const DEFAULT_ATTACK_SPEED_CAP: f64 = 3.0;

#[repr(u8)]
#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash)]
pub enum DamageClass {
    Physical = 0,
    Magic = 1,
    True = 2,
}

impl DamageClass {
    #[inline]
    pub fn from_u8(v: u8) -> Option<Self> {
        match v {
            0 => Some(Self::Physical),
            1 => Some(Self::Magic),
            2 => Some(Self::True),
            _ => None,
        }
    }
}

/// Wiki: Champion_statistic#Increasing_Statistics
/// `base + growth * (level - 1) * (0.7025 + 0.0175 * (level - 1))`
#[inline]
pub fn stat_growth(base: f64, growth: f64, level: u32) -> f64 {
    let n = (level.saturating_sub(1)) as f64;
    base + growth * n * (0.7025 + 0.0175 * n)
}

/// Wiki: Attack_speed
/// `min(cap, base_as + as_ratio * (bonus_percent / 100))`
#[inline]
pub fn attack_speed(base_as: f64, as_ratio: f64, bonus_percent: f64, cap: f64) -> f64 {
    let raw = base_as + as_ratio * (bonus_percent / 100.0);
    if raw < 0.0 {
        0.0
    } else if raw > cap {
        cap
    } else {
        raw
    }
}

/// Wiki: Haste — `effective_cd = base_cd * 100 / (100 + ability_haste)`
#[inline]
pub fn effective_cooldown(base_cd: f64, ability_haste: f64) -> f64 {
    if base_cd <= 0.0 {
        return 0.0;
    }
    let denom = 100.0 + ability_haste.max(0.0);
    base_cd * (100.0 / denom)
}

/// Wiki: Movement_speed#Movement_speed_caps
/// Soft cap 1 at 415 (80% excess), soft cap 2 at 490 (50% excess), floor at 110 (50% below 220).
#[inline]
pub fn resolve_move_speed(flat_ms: f64, percent_ms: f64) -> f64 {
    let raw = flat_ms * (1.0 + percent_ms / 100.0);
    if raw > 490.0 {
        raw * 0.5 + 230.0
    } else if raw > 415.0 {
        raw * 0.8 + 83.0
    } else if raw < 220.0 {
        (raw * 0.5 + 110.0).max(110.0)
    } else {
        raw
    }
}

/// Wiki: Armor_penetration / Magic_penetration / Tenacity
/// Multiplicative stacking: `1 - (1 - a) * (1 - b)` for fractions in `[0, 1]`.
#[inline]
pub fn combine_multiplicative(a: f64, b: f64) -> f64 {
    let a = a.clamp(0.0, 1.0);
    let b = b.clamp(0.0, 1.0);
    1.0 - (1.0 - a) * (1.0 - b)
}

/// Combine an iterator of multiplicative fractional reductions/penetrations (`0.0..=1.0`).
#[inline]
pub fn combine_multiplicative_iter<I: IntoIterator<Item = f64>>(vals: I) -> f64 {
    let mut rem = 1.0;
    for v in vals {
        rem *= 1.0 - v.clamp(0.0, 1.0);
    }
    1.0 - rem
}

/// Wiki: Armor / Magic_resistance damage multiplier.
/// - `r >= 0`: `100 / (100 + r)`
/// - `r < 0`:  `2 - 100 / (100 - r)` (symmetric negative resistance amplification, continuous at 0)
#[inline]
pub fn resist_multiplier(resistance: f64) -> f64 {
    if resistance >= 0.0 {
        100.0 / (100.0 + resistance)
    } else {
        2.0 - 100.0 / (100.0 - resistance)
    }
}

/// Wiki: Apply resistance to raw damage.
#[inline]
pub fn apply_resistance(raw_damage: f64, resistance: f64) -> f64 {
    raw_damage * resist_multiplier(resistance)
}

/// Wiki: Exact 4-step Resistance Reduction & Penetration Order:
///   1. Flat reduction (can take resistance < 0)
///   2. Percent reduction (multiplicative, only applies when `r > 0`)
///   3. Percent penetration (total + bonus-armor-only, multiplicative, only applies when `r > 0`)
///   4. Flat penetration / Lethality (1:1 since V14.1, only applies when `r > 0`, floors at `0.0`)
///
/// Bonus armor scales proportionally with resistance reductions (`r_reduced / opening_armor`)
/// and clamps to `0.0` if `r_reduced <= 0.0`.
#[derive(Debug, Clone, Copy, Default)]
pub struct ResistanceInput {
    pub opening_res: f64,
    pub bonus_res: Option<f64>,
    pub flat_reduction: f64,
    pub pct_reduction: f64,       // fraction 0..=1 (already combined multiplicatively)
    pub pct_pen: f64,             // fraction 0..=1 (already combined multiplicatively)
    pub pct_bonus_pen: f64,       // fraction 0..=1 (bonus armor pen only, e.g. Yasuo R)
    pub flat_pen: f64,            // Lethality or Flat Magic Pen (>= 0)
}

#[inline]
pub fn scaled_bonus_resistance(opening_res: f64, reduced_res: f64, bonus_res: Option<f64>) -> Option<f64> {
    let b = bonus_res?;
    if reduced_res <= 0.0 {
        Some(0.0)
    } else if opening_res > 0.0 {
        Some((b * (reduced_res / opening_res)).clamp(0.0, reduced_res))
    } else {
        Some(b.clamp(0.0, reduced_res))
    }
}

#[inline]
pub fn effective_resistance(input: ResistanceInput) -> f64 {
    // Step 1: Flat reduction (CAN go below 0)
    let mut r = input.opening_res - input.flat_reduction.max(0.0);

    // Step 2: Percent reduction (only if r > 0)
    if r > 0.0 && input.pct_reduction > 0.0 {
        r *= 1.0 - input.pct_reduction.clamp(0.0, 1.0);
    }

    // Steps 3 & 4: Penetration never applies to <= 0 resistance
    if r <= 0.0 {
        return r;
    }

    let pct_pen = input.pct_pen.clamp(0.0, 1.0);
    let pct_bonus_pen = input.pct_bonus_pen.clamp(0.0, 1.0);

    // Step 3: Percent penetration (with proportional bonus-armor scaling if bonus pen is active)
    let after_pct_pen = if pct_bonus_pen > 0.0 {
        if let Some(scaled_bonus) = scaled_bonus_resistance(input.opening_res, r, input.bonus_res) {
            let base = (r - scaled_bonus).max(0.0);
            base * (1.0 - pct_pen) + scaled_bonus * (1.0 - pct_pen) * (1.0 - pct_bonus_pen)
        } else {
            r * (1.0 - pct_pen)
        }
    } else {
        r * (1.0 - pct_pen)
    };

    // Step 4: Flat penetration / Lethality (floors at 0.0; never amplifies!)
    (after_pct_pen - input.flat_pen.max(0.0)).max(0.0)
}

/// Mitigate raw damage of any DamageClass.
/// - True damage ignores ALL resistances, flat physical reduction, and magic amp.
/// - Physical damage applies capped flat reduction (e.g. Rock Solid) before armor mitigation.
/// - Magic damage applies MR mitigation and magic damage amplification (e.g. Abyssal Mask).
#[inline]
pub fn mitigate_damage(
    raw_damage: f64,
    class: DamageClass,
    eff_res: f64,
    magic_amp: f64,
    phys_flat_red: f64,
    phys_flat_cap_ratio: f64,
) -> f64 {
    if raw_damage <= 0.0 {
        return 0.0;
    }
    match class {
        DamageClass::True => raw_damage,
        DamageClass::Physical => {
            let reduced_raw = if phys_flat_red > 0.0 && phys_flat_cap_ratio > 0.0 {
                (raw_damage - phys_flat_red.min(raw_damage * phys_flat_cap_ratio)).max(0.0)
            } else {
                raw_damage
            };
            apply_resistance(reduced_raw, eff_res)
        }
        DamageClass::Magic => apply_resistance(raw_damage, eff_res) * magic_amp.max(0.0),
    }
}

/// Wiki: Critical_strike + Randuin's Omen (Crit Resilience).
/// - Base crit multiplier = 2.0 (200%) + bonus_crit_damage (e.g. +0.40 IE).
/// - Randuin's Omen reduces incoming critical strike damage by `crit_reduction` (e.g. 0.30),
///   EXCEPT True damage crits are strictly exempt from Randuin's reduction!
#[inline]
pub fn critical_strike_damage(
    base_damage: f64,
    class: DamageClass,
    bonus_crit_damage: f64,
    randuin_crit_reduction: f64,
) -> f64 {
    if base_damage <= 0.0 {
        return 0.0;
    }
    let crit_raw = base_damage * (BASE_CRIT_MULTIPLIER + bonus_crit_damage.max(0.0));
    match class {
        DamageClass::True => crit_raw,
        DamageClass::Physical | DamageClass::Magic => {
            crit_raw * (1.0 - randuin_crit_reduction.clamp(0.0, 1.0))
        }
    }
}

/// Expected auto-attack multiplier given crit chance in `[0, 1]`.
#[inline]
pub fn expected_crit_multiplier(
    crit_chance: f64,
    class: DamageClass,
    bonus_crit_damage: f64,
    randuin_crit_reduction: f64,
) -> f64 {
    let p = crit_chance.clamp(0.0, 1.0);
    let crit_mult = critical_strike_damage(1.0, class, bonus_crit_damage, randuin_crit_reduction);
    (1.0 - p) + p * crit_mult
}

/// Wiki: Heal_and_shield_power / Life_steal / Omnivamp / Grievous_Wounds
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum RecoveryKind {
    AbilityHeal,
    ItemHeal,
    Shield,
    LifeSteal,
    Omnivamp,
    Regeneration,
}

/// Whether Heal & Shield Power amplifies this recovery kind.
/// Wiki: HSP amplifies heals & shields from abilities/items, NEVER vamp (lifesteal/omnivamp) or health regen.
#[inline]
pub fn hsp_amplifies(kind: RecoveryKind) -> bool {
    matches!(kind, RecoveryKind::AbilityHeal | RecoveryKind::ItemHeal | RecoveryKind::Shield)
}

/// Compute effective recovery amount after Heal & Shield Power and Grievous Wounds (which never stacks; strongest wins).
#[inline]
pub fn resolve_recovery(base_amount: f64, kind: RecoveryKind, hsp_fraction: f64, grievous_reduction: f64) -> f64 {
    if base_amount <= 0.0 {
        return 0.0;
    }
    let amped = if hsp_amplifies(kind) {
        base_amount * (1.0 + hsp_fraction.max(0.0))
    } else {
        base_amount
    };
    match kind {
        RecoveryKind::Shield => amped, // Grievous Wounds reduces healing, not shielding
        _ => amped * (1.0 - grievous_reduction.clamp(0.0, 1.0)),
    }
}

/// Wiki: Omnivamp heals off ALL post-mitigation damage (Physical, Magic, AND True!).
/// Lifesteal heals ONLY off Physical basic-attack/on-hit damage.
#[inline]
pub fn vamp_heal_from_damage(
    post_mitigation_damage: f64,
    class: DamageClass,
    is_basic_or_on_hit: bool,
    lifesteal_fraction: f64,
    omnivamp_fraction: f64,
    grievous_reduction: f64,
) -> f64 {
    if post_mitigation_damage <= 0.0 {
        return 0.0;
    }
    let ls = if is_basic_or_on_hit && class == DamageClass::Physical {
        resolve_recovery(
            post_mitigation_damage * lifesteal_fraction.max(0.0),
            RecoveryKind::LifeSteal,
            0.0,
            grievous_reduction,
        )
    } else {
        0.0
    };
    let ov = resolve_recovery(
        post_mitigation_damage * omnivamp_fraction.max(0.0),
        RecoveryKind::Omnivamp,
        0.0,
        grievous_reduction,
    );
    ls + ov
}

/// Wiki: Armor#Stacking_armor / Magic_resistance — Effective Health = `HP / resist_multiplier(r)`.
/// For all `r >= 0`, `EHP(HP, r) == HP * (1 + r / 100)` (strictly linear: +1% HP per point, zero diminishing returns).
#[inline]
pub fn effective_health(hp: f64, resistance: f64) -> f64 {
    if hp <= 0.0 {
        return 0.0;
    }
    hp / resist_multiplier(resistance)
}

/// Wiki: Slow — Slows NEVER stack; only the strongest active slow applies, reduced by slow resistance.
#[inline]
pub fn apply_strongest_slow(base_ms: f64, active_slows: &[f64], slow_resist: f64) -> f64 {
    let strongest = active_slows
        .iter()
        .copied()
        .map(|s| s.clamp(0.0, 1.0))
        .fold(0.0_f64, f64::max);
    let eff_slow = strongest * (1.0 - slow_resist.clamp(0.0, 1.0));
    resolve_move_speed(base_ms * (1.0 - eff_slow), 0.0)
}

/// Wiki: Plated_Steelcaps — Reduces incoming basic-attack damage by `reduction` (12%),
/// NEVER reduces spell damage, on-hit bonus damage, or True damage.
#[inline]
pub fn plated_steelcaps_damage(
    damage: f64,
    class: DamageClass,
    is_basic_attack_base: bool,
    reduction: f64,
) -> f64 {
    if damage <= 0.0 {
        return 0.0;
    }
    if is_basic_attack_base && class != DamageClass::True {
        damage * (1.0 - reduction.clamp(0.0, 1.0))
    } else {
        damage
    }
}

/// Wiki: Death's_Dance (Ignore Pain) — Defers `defer_ratio` (0.30 melee / 0.10 ranged) of
/// post-mitigation Physical & Magic damage into True damage bleed; NEVER defers True damage.
/// Returns `(immediate_damage, deferred_true_bleed)`.
#[inline]
pub fn deaths_dance_split(post_mitigation_damage: f64, class: DamageClass, defer_ratio: f64) -> (f64, f64) {
    if post_mitigation_damage <= 0.0 {
        return (0.0, 0.0);
    }
    if class == DamageClass::True {
        return (post_mitigation_damage, 0.0);
    }
    let ratio = defer_ratio.clamp(0.0, 1.0);
    let deferred = post_mitigation_damage * ratio;
    (post_mitigation_damage - deferred, deferred)
}

/// Wiki: Health#Damage_based_on_health — Percent max/current/missing health damage.
#[inline]
pub fn percent_hp_damage(max_hp: f64, current_hp: f64, pct_max: f64, pct_cur: f64, pct_missing: f64) -> f64 {
    let mh = max_hp.max(0.0);
    let ch = current_hp.clamp(0.0, mh);
    let missing = mh - ch;
    (mh * pct_max.max(0.0)) + (ch * pct_cur.max(0.0)) + (missing * pct_missing.max(0.0))
}
