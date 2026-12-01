//! Time-indexed combat buffs, debuffs, unique-source shred deduplication, and Grievous Wounds.
//!
//! Eliminates both the 2-pass pre-combat ally buff hack (PR #445) and retroactive damage rescaling.

use crate::math::{combine_multiplicative_iter, EPS};
use std::collections::HashMap;

/// Time-indexed stat bonus active on `[start, end)`.
#[derive(Debug, Clone)]
pub struct ActiveStatBuff {
    pub source_id: u32,
    pub unique_group: Option<u32>, // If Some(g), strongest per group wins (no double-stacking)
    pub start: f64,
    pub end: f64,
    pub ap: f64,
    pub ah: f64,
    pub as_pct: f64,
    pub armor: f64,
    pub mr: f64,
    pub ad: f64,
}

#[derive(Debug, Clone, Copy, Default)]
pub struct StatDelta {
    pub ap: f64,
    pub ah: f64,
    pub as_pct: f64,
    pub armor: f64,
    pub mr: f64,
    pub ad: f64,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum ResistTarget {
    Armor,
    MagicResist,
}

/// Time-indexed resistance shred active on `[start, end)`.
/// Unique debuffs (Black Cleaver, Bloodletter's Curse) share a `unique_group` so two holders
/// never double-stack shred (strongest magnitude wins).
#[derive(Debug, Clone)]
pub struct ActiveShred {
    pub target: ResistTarget,
    pub unique_group: Option<u32>,
    pub start: f64,
    pub end: f64,
    pub flat: f64,
    pub percent: f64, // fraction 0..=1
}

/// Time-indexed Grievous Wounds window (never stacks; strongest reduction wins).
#[derive(Debug, Clone, Copy)]
pub struct ActiveGrievous {
    pub start: f64,
    pub end: f64,
    pub reduction: f64, // e.g. 0.40
}

#[derive(Debug, Clone, Default)]
pub struct ModifierSet {
    pub stat_buffs: Vec<ActiveStatBuff>,
    pub shreds: Vec<ActiveShred>,
    pub grievous: Vec<ActiveGrievous>,
}

impl ModifierSet {
    /// Live stat bonuses at timestamp `t` (strictly `[start, end)` — never leaks before `start` or after `end`!).
    pub fn stats_at(&self, t: f64) -> StatDelta {
        let mut unique_best: HashMap<u32, StatDelta> = HashMap::new();
        let mut total = StatDelta::default();
        for b in &self.stat_buffs {
            if t + EPS < b.start || t >= b.end - EPS {
                continue;
            }
            if let Some(g) = b.unique_group {
                let entry = unique_best.entry(g).or_default();
                entry.ap = entry.ap.max(b.ap);
                entry.ah = entry.ah.max(b.ah);
                entry.as_pct = entry.as_pct.max(b.as_pct);
                entry.armor = entry.armor.max(b.armor);
                entry.mr = entry.mr.max(b.mr);
                entry.ad = entry.ad.max(b.ad);
            } else {
                total.ap += b.ap;
                total.ah += b.ah;
                total.as_pct += b.as_pct;
                total.armor += b.armor;
                total.mr += b.mr;
                total.ad += b.ad;
            }
        }
        for v in unique_best.values() {
            total.ap += v.ap;
            total.ah += v.ah;
            total.as_pct += v.as_pct;
            total.armor += v.armor;
            total.mr += v.mr;
            total.ad += v.ad;
        }
        total
    }

    /// Live combined `(flat_reduction, pct_reduction)` for `target` at timestamp `t`.
    /// - Flat reductions sum additively.
    /// - Percent reductions combine multiplicatively (`1 - prod(1 - p_i)`).
    /// - Unique debuff groups (Black Cleaver, Bloodletter) deduplicate by strongest magnitude.
    pub fn shred_at(&self, target: ResistTarget, t: f64) -> (f64, f64) {
        let mut unique_best: HashMap<u32, (f64, f64)> = HashMap::new();
        let mut flat_sum = 0.0;
        let mut pct_list: Vec<f64> = Vec::new();
        for s in &self.shreds {
            if s.target != target || t + EPS < s.start || t >= s.end - EPS {
                continue;
            }
            if let Some(g) = s.unique_group {
                let e = unique_best.entry(g).or_insert((0.0, 0.0));
                if s.flat > e.0 {
                    e.0 = s.flat;
                }
                if s.percent > e.1 {
                    e.1 = s.percent;
                }
            } else {
                flat_sum += s.flat.max(0.0);
                if s.percent > 0.0 {
                    pct_list.push(s.percent);
                }
            }
        }
        for (f, p) in unique_best.values() {
            flat_sum += f.max(0.0);
            if *p > 0.0 {
                pct_list.push(*p);
            }
        }
        (flat_sum, combine_multiplicative_iter(pct_list))
    }

    /// Live Grievous Wounds reduction at timestamp `t` (strongest wins; never stacks).
    pub fn grievous_at(&self, t: f64) -> f64 {
        self.grievous
            .iter()
            .filter(|g| t + EPS >= g.start && t < g.end - EPS)
            .map(|g| g.reduction.clamp(0.0, 1.0))
            .fold(0.0_f64, f64::max)
    }
}
