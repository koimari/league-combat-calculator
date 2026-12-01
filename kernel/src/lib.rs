//! League Combat Calculator — Single Canonical Rust Combat Kernel & Wiki LAWS Suite.

pub mod fsm;
pub mod math;
pub mod modifiers;
pub mod one_rot;
pub mod world;

#[cfg(test)]
pub mod laws;

use crate::math::{
    apply_resistance, attack_speed, combine_multiplicative, critical_strike_damage, effective_cooldown,
    effective_resistance, mitigate_damage, resist_multiplier, resolve_move_speed, stat_growth, DamageClass,
    ResistanceInput,
};
use crate::one_rot::{eval_one_rot, AbilityPartDesc, ItemDesc, OneRotCfg, OneRotCtx};

// ── C ABI exports for zero-dependency Python ctypes bridge ───────────────────

#[no_mangle]
pub extern "C" fn lcc_resist_multiplier(resistance: f64) -> f64 {
    resist_multiplier(resistance)
}

#[no_mangle]
pub extern "C" fn lcc_apply_resistance(raw_damage: f64, resistance: f64) -> f64 {
    apply_resistance(raw_damage, resistance)
}

#[no_mangle]
pub extern "C" fn lcc_effective_resistance(
    opening_res: f64,
    has_bonus_res: i32,
    bonus_res: f64,
    flat_reduction: f64,
    pct_reduction: f64,
    pct_pen: f64,
    pct_bonus_pen: f64,
    flat_pen: f64,
) -> f64 {
    effective_resistance(ResistanceInput {
        opening_res,
        bonus_res: if has_bonus_res != 0 { Some(bonus_res) } else { None },
        flat_reduction,
        pct_reduction,
        pct_pen,
        pct_bonus_pen,
        flat_pen,
    })
}

#[no_mangle]
pub extern "C" fn lcc_mitigate_damage(
    raw_damage: f64,
    dmg_class: u8,
    eff_res: f64,
    magic_amp: f64,
    phys_flat_red: f64,
    phys_flat_cap_ratio: f64,
) -> f64 {
    let Some(class) = DamageClass::from_u8(dmg_class) else {
        return 0.0;
    };
    mitigate_damage(raw_damage, class, eff_res, magic_amp, phys_flat_red, phys_flat_cap_ratio)
}

#[no_mangle]
pub extern "C" fn lcc_critical_strike_damage(
    base_damage: f64,
    dmg_class: u8,
    bonus_crit_damage: f64,
    randuin_crit_reduction: f64,
) -> f64 {
    let Some(class) = DamageClass::from_u8(dmg_class) else {
        return 0.0;
    };
    critical_strike_damage(base_damage, class, bonus_crit_damage, randuin_crit_reduction)
}

#[no_mangle]
pub extern "C" fn lcc_combine_multiplicative(a: f64, b: f64) -> f64 {
    combine_multiplicative(a, b)
}

#[no_mangle]
pub extern "C" fn lcc_stat_growth(base: f64, growth: f64, level: u32) -> f64 {
    stat_growth(base, growth, level)
}

#[no_mangle]
pub extern "C" fn lcc_attack_speed(base_as: f64, as_ratio: f64, bonus_percent: f64, cap: f64) -> f64 {
    attack_speed(base_as, as_ratio, bonus_percent, cap)
}

#[no_mangle]
pub extern "C" fn lcc_effective_cooldown(base_cd: f64, ability_haste: f64) -> f64 {
    effective_cooldown(base_cd, ability_haste)
}

#[no_mangle]
pub extern "C" fn lcc_resolve_move_speed(flat_ms: f64, percent_ms: f64) -> f64 {
    resolve_move_speed(flat_ms, percent_ms)
}

/// Allocate an opaque OneRotCtx for fast optimizer evaluation.
///
/// # Safety
/// `cfg`, `parts` (len `n_parts`), and `items` (len `n_items`) must be valid non-null pointers.
#[no_mangle]
pub unsafe extern "C" fn lcc_one_rot_create(
    cfg: *const OneRotCfg,
    parts: *const AbilityPartDesc,
    n_parts: usize,
    items: *const ItemDesc,
    n_items: usize,
) -> *mut OneRotCtx {
    if cfg.is_null() || (n_parts > 0 && parts.is_null()) || (n_items > 0 && items.is_null()) {
        return std::ptr::null_mut();
    }
    let cfg_val = unsafe { *cfg };
    let parts_vec = if n_parts == 0 {
        Vec::new()
    } else {
        unsafe { std::slice::from_raw_parts(parts, n_parts) }.to_vec()
    };
    let items_vec = if n_items == 0 {
        Vec::new()
    } else {
        unsafe { std::slice::from_raw_parts(items, n_items) }.to_vec()
    };
    Box::into_raw(Box::new(OneRotCtx {
        cfg: cfg_val,
        parts: parts_vec,
        items: items_vec,
    }))
}

/// Free an opaque OneRotCtx allocated by `lcc_one_rot_create`.
///
/// # Safety
/// `ctx` must be a pointer previously returned by `lcc_one_rot_create` and not yet freed.
#[no_mangle]
pub unsafe extern "C" fn lcc_one_rot_free(ctx: *mut OneRotCtx) {
    if !ctx.is_null() {
        drop(unsafe { Box::from_raw(ctx) });
    }
}

/// Evaluate a build of `n_sel` item indices on `ctx`. Returns `1` on success (writing `*out_score`), `0` on fallback.
///
/// # Safety
/// `ctx`, `out_score`, and `idxs` (if `n_sel > 0`) must be valid pointers.
#[no_mangle]
pub unsafe extern "C" fn lcc_one_rot_eval(
    ctx: *const OneRotCtx,
    idxs: *const i32,
    n_sel: usize,
    out_score: *mut f64,
) -> i32 {
    if ctx.is_null() || out_score.is_null() || (n_sel > 0 && idxs.is_null()) {
        return 0;
    }
    let ctx_ref = unsafe { &*ctx };
    let slice = if n_sel == 0 {
        &[]
    } else {
        unsafe { std::slice::from_raw_parts(idxs, n_sel) }
    };
    match eval_one_rot(ctx_ref, slice) {
        Some(score) => {
            unsafe { *out_score = score };
            1
        }
        None => 0,
    }
}
