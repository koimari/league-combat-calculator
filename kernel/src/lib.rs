//! League Combat Calculator — Single Canonical Rust Combat Kernel & Wiki LAWS Suite.

pub mod autos;
pub mod defenses;
pub mod fight;
pub mod fsm;
pub mod math;
pub mod modifiers;
pub mod one_rot;
pub mod optimize;
pub mod stats;
pub mod survival;
pub mod world;

#[cfg(test)]
pub mod laws;

use crate::math::{
    apply_resistance, attack_speed, combine_multiplicative, critical_strike_damage, effective_cooldown,
    effective_resistance, mitigate_damage, resist_multiplier, resolve_move_speed, stat_growth, DamageClass,
    ResistanceInput,
};
use crate::autos::{
    schedule_swings, simulate_autos_and_on_hits, AsWindowSpec, AutoCombatSpec, AutoCombatSummary, SwingScheduleCfg,
};
use crate::defenses::{resolve_defenses, DefenseItemFlagSpec, DefenseSubjectInput, ResolvedDefenses};
use crate::fight::{
    run_fight_rust, AbilitySlotC, DamagePartC, FightConfigC, FightEventOut, FightResultC, ItemFightSpecC,
    RuneFightSpecC,
};
use crate::one_rot::{eval_one_rot, AbilityPartDesc, ItemDesc, OneRotCfg, OneRotCtx};
use crate::optimize::{eval_build_batch, PartScalingC, PoolItemC};
use crate::stats::{compute_total_stats, ChampionSpec, ComputedStats, ItemStatSpec, StatModifiersInput};
use crate::survival::{run_survival_walk_rust, SurvivalActionC, SurvivalActorInit, SurvivalActorOut};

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

/// Compute complete pre-combat stats in Rust. Returns 1 on success, 0 on null pointer.
///
/// # Safety
/// `champ`, `mods`, `out`, and `items` (if `n_items > 0`) must be valid pointers.
#[no_mangle]
pub unsafe extern "C" fn lcc_compute_stats(
    champ: *const ChampionSpec,
    items: *const ItemStatSpec,
    n_items: usize,
    mods: *const StatModifiersInput,
    out: *mut ComputedStats,
) -> i32 {
    if champ.is_null() || mods.is_null() || out.is_null() || (n_items > 0 && items.is_null()) {
        return 0;
    }
    let slice = if n_items == 0 {
        &[]
    } else {
        unsafe { std::slice::from_raw_parts(items, n_items) }
    };
    let result = compute_total_stats(unsafe { &*champ }, slice, unsafe { &*mods });
    unsafe { *out = result };
    1
}

/// Schedule auto-attack impact timestamps in Rust. Writes up to `max_out` timestamps to `out_times`
/// and returns total scheduled count (or -1 on error).
///
/// # Safety
/// Pointer arguments must be valid for their declared lengths.
#[no_mangle]
pub unsafe extern "C" fn lcc_schedule_swings(
    cfg: *const SwingScheduleCfg,
    windows: *const AsWindowSpec,
    n_windows: usize,
    kit_stack_times: *const f64,
    n_kit_stacks: usize,
    spellblade_times: *const f64,
    n_spellblade: usize,
    out_times: *mut f64,
    max_out: usize,
) -> i32 {
    if cfg.is_null() || (n_windows > 0 && windows.is_null()) || (n_kit_stacks > 0 && kit_stack_times.is_null()) || (n_spellblade > 0 && spellblade_times.is_null()) {
        return -1;
    }
    let w_slice = if n_windows == 0 { &[] } else { unsafe { std::slice::from_raw_parts(windows, n_windows) } };
    let k_slice = if n_kit_stacks == 0 { &[] } else { unsafe { std::slice::from_raw_parts(kit_stack_times, n_kit_stacks) } };
    let s_slice = if n_spellblade == 0 { &[] } else { unsafe { std::slice::from_raw_parts(spellblade_times, n_spellblade) } };
    let sched = schedule_swings(unsafe { &*cfg }, w_slice, k_slice, s_slice);
    if !out_times.is_null() && max_out > 0 {
        let count = sched.times.len().min(max_out);
        unsafe { std::ptr::copy_nonoverlapping(sched.times.as_ptr(), out_times, count) };
    }
    sched.times.len() as i32
}

/// Simulate basic attacks + on-hit stream in Rust. Returns 1 on success, 0 on null pointer.
///
/// # Safety
/// Pointer arguments must be valid for their declared lengths.
#[no_mangle]
pub unsafe extern "C" fn lcc_simulate_autos_and_on_hits(
    spec: *const AutoCombatSpec,
    swing_times: *const f64,
    n_swings: usize,
    out: *mut AutoCombatSummary,
) -> i32 {
    if spec.is_null() || out.is_null() || (n_swings > 0 && swing_times.is_null()) {
        return 0;
    }
    let slice = if n_swings == 0 { &[] } else { unsafe { std::slice::from_raw_parts(swing_times, n_swings) } };
    let res = simulate_autos_and_on_hits(unsafe { &*spec }, slice);
    unsafe { *out = res };
    1
}

/// Resolve complete StartingDefenses in Rust. Returns 1 on success, 0 on null pointer.
///
/// # Safety
/// Pointer arguments must be valid for their declared lengths.
#[no_mangle]
pub unsafe extern "C" fn lcc_resolve_defenses(
    subj: *const DefenseSubjectInput,
    items: *const DefenseItemFlagSpec,
    n_items: usize,
    out: *mut ResolvedDefenses,
) -> i32 {
    if subj.is_null() || out.is_null() || (n_items > 0 && items.is_null()) {
        return 0;
    }
    let slice = if n_items == 0 { &[] } else { unsafe { std::slice::from_raw_parts(items, n_items) } };
    let res = resolve_defenses(unsafe { &*subj }, slice);
    unsafe { *out = res };
    1
}

/// Execute a complete 5v5 discrete-event survival walk in Rust.
/// Returns number of actors written, or -1 on error.
///
/// # Safety
/// Pointer arguments must be valid for their declared lengths.
#[no_mangle]
pub unsafe extern "C" fn lcc_run_survival_walk(
    duration: f64,
    inits: *const SurvivalActorInit,
    n_actors: usize,
    actions: *const SurvivalActionC,
    n_actions: usize,
    out: *mut SurvivalActorOut,
) -> i32 {
    if (n_actors > 0 && (inits.is_null() || out.is_null())) || (n_actions > 0 && actions.is_null()) {
        return -1;
    }
    let init_slice = if n_actors == 0 { &[] } else { unsafe { std::slice::from_raw_parts(inits, n_actors) } };
    let act_slice = if n_actions == 0 { &[] } else { unsafe { std::slice::from_raw_parts(actions, n_actions) } };
    let res = run_survival_walk_rust(duration, init_slice, act_slice);
    if !res.is_empty() {
        unsafe { std::ptr::copy_nonoverlapping(res.as_ptr(), out, res.len()) };
    }
    res.len() as i32
}

/// Execute a complete universal pair fight in Rust (`fight.rs`).
/// Returns 1 on success, 0 on null pointer.
///
/// # Safety
/// Pointer arguments must be valid for their declared lengths.
#[no_mangle]
pub unsafe extern "C" fn lcc_run_fight(
    stats: *const ComputedStats,
    slots: *const AbilitySlotC,
    n_slots: usize,
    parts: *const DamagePartC,
    n_parts: usize,
    items: *const ItemFightSpecC,
    runes: *const RuneFightSpecC,
    cfg: *const FightConfigC,
    events_out: *mut FightEventOut,
    max_events: usize,
    result_out: *mut FightResultC,
) -> i32 {
    if stats.is_null()
        || items.is_null()
        || runes.is_null()
        || cfg.is_null()
        || result_out.is_null()
        || (n_slots > 0 && slots.is_null())
        || (n_parts > 0 && parts.is_null())
    {
        return 0;
    }
    let slot_slice = if n_slots == 0 { &[] } else { unsafe { std::slice::from_raw_parts(slots, n_slots) } };
    let part_slice = if n_parts == 0 { &[] } else { unsafe { std::slice::from_raw_parts(parts, n_parts) } };
    let mut ev_opt = if !events_out.is_null() && max_events > 0 {
        Some(unsafe { std::slice::from_raw_parts_mut(events_out, max_events) })
    } else {
        None
    };
    let res = run_fight_rust(
        unsafe { &*stats },
        slot_slice,
        part_slice,
        unsafe { &*items },
        unsafe { &*runes },
        unsafe { &*cfg },
        ev_opt.as_deref_mut(),
    );
    unsafe { *result_out = res };
    1
}

/// Evaluate a batch of candidate builds in Rust (`optimize.rs`) using the canonical `stats` + `fight` engine.
/// Returns `num_builds as i32` on success, `-1` on null pointer.
///
/// # Safety
/// Pointer arguments must be valid for their declared lengths.
#[no_mangle]
pub unsafe extern "C" fn lcc_eval_build_batch(
    champ: *const ChampionSpec,
    base_slots: *const AbilitySlotC,
    num_slots: usize,
    base_parts: *const DamagePartC,
    part_scalings: *const PartScalingC,
    num_parts: usize,
    pool: *const PoolItemC,
    pool_len: usize,
    stat_mods: *const StatModifiersInput,
    runes_fight: *const RuneFightSpecC,
    cfg: *const FightConfigC,
    build_indices: *const i32,
    build_stride: usize,
    num_builds: usize,
    objective: u32,
    out_scores: *mut f64,
) -> i32 {
    if champ.is_null()
        || stat_mods.is_null()
        || runes_fight.is_null()
        || cfg.is_null()
        || out_scores.is_null()
        || (num_slots > 0 && base_slots.is_null())
        || (num_parts > 0 && (base_parts.is_null() || part_scalings.is_null()))
        || (pool_len > 0 && pool.is_null())
        || (num_builds > 0 && build_stride > 0 && build_indices.is_null())
    {
        return -1;
    }
    let slots = if num_slots == 0 { &[] } else { unsafe { std::slice::from_raw_parts(base_slots, num_slots) } };
    let parts = if num_parts == 0 { &[] } else { unsafe { std::slice::from_raw_parts(base_parts, num_parts) } };
    let scalings = if num_parts == 0 { &[] } else { unsafe { std::slice::from_raw_parts(part_scalings, num_parts) } };
    let pool_s = if pool_len == 0 { &[] } else { unsafe { std::slice::from_raw_parts(pool, pool_len) } };
    let b_idx = if num_builds == 0 || build_stride == 0 {
        &[]
    } else {
        unsafe { std::slice::from_raw_parts(build_indices, num_builds * build_stride) }
    };
    let out = unsafe { std::slice::from_raw_parts_mut(out_scores, num_builds) };
    eval_build_batch(
        unsafe { &*champ },
        slots,
        parts,
        scalings,
        pool_s,
        unsafe { &*stat_mods },
        unsafe { &*runes_fight },
        unsafe { &*cfg },
        b_idx,
        build_stride,
        num_builds,
        objective,
        out,
    );
    num_builds as i32
}
