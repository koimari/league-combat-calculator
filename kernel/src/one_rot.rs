//! Memory-safe Rust One-Rotation build evaluator (replaces unsafe C `_fast_kernel.c`).
//!
//! Uses `crate::math::effective_resistance` and `crate::math::resist_multiplier` directly
//! (zero duplicate resistance math!) and `Vec<SimEvent>` (zero fixed-buffer stack overflows!).

use crate::math::{effective_resistance, resist_multiplier, ResistanceInput};

pub const DMG_PHYS: i32 = 0;
pub const DMG_MAGIC: i32 = 1;
pub const DMG_TRUE: i32 = 2;

pub const PF_RABADON: u32 = 1 << 0;
pub const PF_ACTUALIZER: u32 = 1 << 1;
pub const PF_SHADOWFLAME: u32 = 1 << 2;
pub const PF_STORMSURGE: u32 = 1 << 3;
pub const PF_MALIGNANCE: u32 = 1 << 4;
pub const PF_LUDENS: u32 = 1 << 5;
pub const PF_LIANDRY: u32 = 1 << 6;
pub const PF_BLACKFIRE: u32 = 1 << 7;
pub const PF_RIFTMAKER: u32 = 1 << 8;
pub const PF_HORIZON: u32 = 1 << 9;
pub const PF_SHOJIN: u32 = 1 << 10;
pub const PF_BLOODLETTER: u32 = 1 << 11;
pub const PF_BLACK_CLEAVER: u32 = 1 << 12;
pub const PF_GUNBLADE: u32 = 1 << 13;
pub const PF_ROCKETBELT: u32 = 1 << 14;
pub const PF_HYDRA_ACTIVE: u32 = 1 << 15;
pub const PF_IMMOLATE: u32 = 1 << 16;
pub const PF_ZEKE: u32 = 1 << 17;
pub const PF_ZAZZAK: u32 = 1 << 18;
pub const PF_MURAMANA: u32 = 1 << 19;
pub const PF_ECLIPSE: u32 = 1 << 20;
pub const PF_BASTION: u32 = 1 << 21;
pub const PF_UNENDING: u32 = 1 << 22;
pub const PF_VOLTAIC: u32 = 1 << 23;
pub const PF_COLLECTOR: u32 = 1 << 24;
pub const PF_ABYSSAL: u32 = 1 << 25;
pub const PF_WARMOG: u32 = 1 << 26;

#[repr(C)]
#[derive(Debug, Clone, Copy, Default)]
pub struct ItemDesc {
    pub can_compile: i32,
    pub flags: u32,
    pub ad: f64,
    pub ap: f64,
    pub hp: f64,
    pub mana: f64,
    pub armor: f64,
    pub mr: f64,
    pub ah: f64,
    pub as_pct: f64,
    pub crit: f64,
    pub lethality: f64,
    pub armor_pen_pct: f64,
    pub flat_mpen: f64,
    pub mpen_pct: f64,
    pub mana_regen_pct: f64,
    pub ap_mult: f64,
    pub bmana_to_ap: f64,
    pub bhp_to_ap: f64,
    pub mmana_to_ad: f64,
    pub bhp_to_ad: f64,
    pub base_ad_to_ad: f64,
    pub bmana_to_hp: f64,
    pub item_bhp_mult: f64,
    pub flat_bonus_ap: f64,
    pub flat_bonus_hp: f64,
    pub flat_bonus_mana: f64,
    pub ap_per_mr_unit: f64,
    pub mr_unit_thresh: f64,
    pub blackfire_ap_amp: f64,
    pub whole_total_amp: f64,
    pub p1: f64,
    pub p2: f64,
    pub p3: f64,
    pub p4: f64,
    pub gold: i32,
    pub is_complete: i32,
}

#[repr(C)]
#[derive(Debug, Clone, Copy, Default)]
pub struct AbilityPartDesc {
    pub slot_idx: i32,
    pub dmg_type: i32,
    pub is_ult: i32,
    pub is_ability: i32,
    pub hit_count: i32,
    pub time: f64,
    pub base: f64,
    pub c_ap: f64,
    pub c_ad: f64,
    pub c_bad: f64,
    pub c_hp: f64,
    pub c_bhp: f64,
    pub c_mana: f64,
    pub c_bmana: f64,
    pub c_armor: f64,
    pub c_mr: f64,
    pub c_leth: f64,
    pub c_crit: f64,
}

#[repr(C)]
#[derive(Debug, Clone, Copy, Default)]
pub struct OneRotCfg {
    pub level: i32,
    pub is_melee: i32,
    pub takes_item_mana: i32,
    pub hp_to_ad_conv: f64,
    pub fight_duration: f64,
    pub target_hp: f64,
    pub target_armor: f64,
    pub target_mr: f64,
    pub base_ad: f64,
    pub base_ap: f64,
    pub base_hp: f64,
    pub base_mana: f64,
    pub base_armor: f64,
    pub base_mr: f64,
    pub base_ah: f64,
    pub base_as_pct: f64,
    pub base_crit: f64,
    pub base_leth: f64,
    pub base_mpen: f64,
    pub base_mana_regen_pct: f64,
    pub base_armor_pen_pct: f64,
    pub base_mpen_pct: f64,
    pub n_cast_slots: i32,
    pub muramana_procs: i32,
    pub damaging_ability_hits: i32,
    pub r_cast_instances: i32,
    pub has_ult: i32,
    pub has_hard_cc: i32,
    pub dot_tail: f64,
}

#[derive(Debug, Clone)]
pub struct OneRotCtx {
    pub cfg: OneRotCfg,
    pub parts: Vec<AbilityPartDesc>,
    pub items: Vec<ItemDesc>,
}

#[derive(Debug, Clone, Copy)]
struct SimEvent {
    time: f64,
    order_value: f64,
    dmg: f64,
    dmg_type: i32,
    phase: i32,
    seq: usize,
}

#[inline]
fn round_even(x: f64) -> f64 {
    x.round_ties_even()
}

#[inline]
fn eff_res(base_res: f64, flat_red: f64, pct_red: f64, pct_pen: f64, flat_pen: f64) -> f64 {
    effective_resistance(ResistanceInput {
        opening_res: base_res,
        bonus_res: None,
        flat_reduction: flat_red,
        pct_reduction: pct_red,
        pct_pen,
        pct_bonus_pen: 0.0,
        flat_pen,
    })
}

pub fn eval_one_rot(ctx: &OneRotCtx, idxs: &[i32]) -> Option<f64> {
    let c = &ctx.cfg;
    let mut ad_bonus = 0.0;
    let mut ap = c.base_ap;
    let mut hp_bonus = 0.0;
    let mut mana_bonus = 0.0;
    let mut armor_bonus = 0.0;
    let mut mr_bonus = 0.0;
    let mut crit = c.base_crit;
    let mut leth = c.base_leth;
    let mut flat_mpen = c.base_mpen;
    let mut mana_regen_pct = c.base_mana_regen_pct;
    let mut armor_pen_rem = 1.0 - c.base_armor_pen_pct;
    let mut mpen_rem = 1.0 - c.base_mpen_pct;

    let mut flags: u32 = 0;
    let mut ap_mult_bonus = 0.0;
    let mut bmana_to_ap = 0.0;
    let mut bhp_to_ap = 0.0;
    let mut mmana_to_ad = 0.0;
    let mut bhp_to_ad = 0.0;
    let mut base_ad_to_ad = 0.0;
    let mut bmana_to_hp = 0.0;
    let mut item_bhp_mult = 0.0;
    let mut ap_per_mr_unit = 0.0;
    let mut mr_unit_thresh = 100.0;
    let mut whole_total_amp = 0.0;

    let (mut act_base, mut act_per100) = (0.0, 0.0);
    let (mut sf_mult, mut sf_thresh) = (1.2, 0.4);
    let (mut ss_base, mut ss_ap, mut ss_thresh) = (0.0, 0.0, 0.25);
    let (mut mal_base, mut mal_ap, mut mal_mr_red, mut mal_dur) = (0.0, 0.0, 0.0, 3.0);
    let (mut lud_base, mut lud_ap, mut lud_mult) = (0.0, 0.0, 2.0);
    let (mut lia_hp_tot, mut lia_dur) = (0.0, 3.0);
    let (mut bft_base, mut bft_ap, mut bft_dur) = (0.0, 0.0, 3.0);
    let mut hor_amp = 0.1;
    let (mut blc_per, mut blc_max) = (0.075, 4_i32);
    let mut bc_red = 0.0;
    let (mut gun_base, mut gun_ap) = (0.0, 0.0);
    let (mut rkt_base, mut rkt_ap) = (0.0, 0.0);
    let mut hyd_ad_ratio = 0.0;
    let (mut imm_base, mut imm_bhp) = (0.0, 0.0);
    let (mut zeke_base, mut zeke_dur) = (0.0, 5.0);
    let (mut zaz_base, mut zaz_ap, mut zaz_hp) = (0.0, 0.0, 0.0);
    let mut mura_ratio = 0.0;
    let mut ecl_hp_ratio = 0.0;
    let (mut bast_base, mut bast_leth) = (0.0, 0.0);
    let (mut unend_bhp, mut unend_interval) = (0.0, 4.0);
    let mut abyssal_amp = 0.0;

    for &id in idxs {
        if id < 0 || (id as usize) >= ctx.items.len() {
            return None;
        }
        let it = &ctx.items[id as usize];
        if it.can_compile == 0 {
            return None;
        }
        ad_bonus += it.ad;
        ap += it.ap + it.flat_bonus_ap;
        hp_bonus += it.hp + it.flat_bonus_hp;
        if c.takes_item_mana != 0 {
            mana_bonus += it.mana + it.flat_bonus_mana;
            mana_regen_pct += it.mana_regen_pct;
        }
        armor_bonus += it.armor;
        mr_bonus += it.mr;
        crit += it.crit;
        leth += it.lethality;
        flat_mpen += it.flat_mpen;
        if it.armor_pen_pct > 0.0 {
            armor_pen_rem *= 1.0 - it.armor_pen_pct;
        }
        if it.mpen_pct > 0.0 {
            mpen_rem *= 1.0 - it.mpen_pct;
        }

        if it.ap_mult > 0.0 { ap_mult_bonus += it.ap_mult; }
        if it.blackfire_ap_amp > 0.0 { ap_mult_bonus += it.blackfire_ap_amp; }
        bmana_to_ap += it.bmana_to_ap;
        bhp_to_ap += it.bhp_to_ap;
        mmana_to_ad += it.mmana_to_ad;
        bhp_to_ad += it.bhp_to_ad;
        base_ad_to_ad += it.base_ad_to_ad;
        bmana_to_hp += it.bmana_to_hp;
        item_bhp_mult += it.item_bhp_mult;
        if it.ap_per_mr_unit > 0.0 {
            ap_per_mr_unit = it.ap_per_mr_unit;
            mr_unit_thresh = it.mr_unit_thresh;
        }
        whole_total_amp += it.whole_total_amp;

        let f = it.flags;
        flags |= f;
        if (f & PF_ACTUALIZER) != 0 { act_base = it.p1; act_per100 = it.p2; }
        if (f & PF_SHADOWFLAME) != 0 { sf_mult = it.p1; sf_thresh = it.p2; }
        if (f & PF_STORMSURGE) != 0 { ss_base = it.p1; ss_ap = it.p2; ss_thresh = it.p3; }
        if (f & PF_MALIGNANCE) != 0 { mal_base = it.p1; mal_ap = it.p2; mal_mr_red = it.p3; mal_dur = it.p4; }
        if (f & PF_LUDENS) != 0 { lud_base = it.p1; lud_ap = it.p2; lud_mult = it.p3; }
        if (f & PF_LIANDRY) != 0 { lia_hp_tot = it.p1; lia_dur = it.p4; }
        if (f & PF_BLACKFIRE) != 0 { bft_base = it.p1; bft_ap = it.p2; bft_dur = it.p3; }
        if (f & PF_HORIZON) != 0 { hor_amp = it.p1; }
        if (f & PF_BLOODLETTER) != 0 { blc_per = it.p1; blc_max = it.p2 as i32; }
        if (f & PF_BLACK_CLEAVER) != 0 { bc_red = it.p1; }
        if (f & PF_GUNBLADE) != 0 { gun_base = it.p1; gun_ap = it.p2; }
        if (f & PF_ROCKETBELT) != 0 { rkt_base = it.p1; rkt_ap = it.p2; }
        if (f & PF_HYDRA_ACTIVE) != 0 { hyd_ad_ratio += it.p1; }
        if (f & PF_IMMOLATE) != 0 { imm_base += it.p1; imm_bhp += it.p2; }
        if (f & PF_ZEKE) != 0 { zeke_base = it.p1; zeke_dur = it.p2; }
        if (f & PF_ZAZZAK) != 0 { zaz_base = it.p1; zaz_ap = it.p2; zaz_hp = it.p3; }
        if (f & PF_MURAMANA) != 0 { mura_ratio = it.p1; }
        if (f & PF_ECLIPSE) != 0 { ecl_hp_ratio = it.p1; }
        if (f & PF_BASTION) != 0 { bast_base = it.p1; bast_leth = it.p2; }
        if (f & PF_UNENDING) != 0 { unend_bhp = it.p1; unend_interval = it.p2; }
        if (f & PF_ABYSSAL) != 0 { abyssal_amp += it.p1; }
    }

    let pool_bonus_mana = if c.takes_item_mana != 0 { mana_bonus } else { 0.0 };
    let total_mana_raw = c.base_mana + pool_bonus_mana;
    let mut eff_bhp_raw = (hp_bonus + if bmana_to_hp > 0.0 { bmana_to_hp * pool_bonus_mana } else { 0.0 }) * (1.0 + item_bhp_mult);

    if bmana_to_ap > 0.0 { ap += bmana_to_ap * pool_bonus_mana; }
    if bhp_to_ap > 0.0 { ap += bhp_to_ap * eff_bhp_raw; }
    if ap_per_mr_unit > 0.0 && mr_unit_thresh > 0.0 { ap += (mana_regen_pct / mr_unit_thresh) * ap_per_mr_unit; }
    if mmana_to_ad > 0.0 { ad_bonus += mmana_to_ad * total_mana_raw; }
    if bhp_to_ad > 0.0 { ad_bonus += bhp_to_ad * eff_bhp_raw; }
    if base_ad_to_ad > 0.0 { ad_bonus += base_ad_to_ad * c.base_ad; }

    if c.hp_to_ad_conv > 0.0 {
        ad_bonus += eff_bhp_raw * c.hp_to_ad_conv;
        eff_bhp_raw = 0.0;
    }

    let max_hp = round_even(c.base_hp + eff_bhp_raw);
    let r_hp_bonus = round_even(eff_bhp_raw);
    let max_mana = round_even(total_mana_raw);
    let r_mana_bonus = round_even(pool_bonus_mana);

    if ap_mult_bonus > 0.0 {
        ap *= 1.0 + ap_mult_bonus;
    }
    ap = round_even(ap);
    let total_ad = round_even(c.base_ad + ad_bonus);
    let r_ad_bonus = round_even(ad_bonus);
    let armor = round_even(c.base_armor + armor_bonus);
    let mr = round_even(c.base_mr + mr_bonus);

    let armor_pen_pct = 1.0 - armor_pen_rem;
    let mpen_pct = 1.0 - mpen_rem;
    let magic_amp = 1.0 + abyssal_amp;

    let ar_pct_red = if (flags & PF_BLACK_CLEAVER) != 0 { bc_red } else { 0.0 };
    let base_phys_m = resist_multiplier(eff_res(c.target_armor, 0.0, ar_pct_red, armor_pen_pct, leth));

    let ability_amp = if (flags & PF_ACTUALIZER) != 0 {
        1.0 + act_base + act_per100 * (r_mana_bonus / 100.0)
    } else {
        1.0
    };

    let mut evs: Vec<SimEvent> = Vec::with_capacity(64);
    let push = |evs: &mut Vec<SimEvent>, time: f64, order_value: f64, dmg: f64, dmg_type: i32, phase: i32| {
        let seq = evs.len();
        evs.push(SimEvent { time, order_value, dmg, dmg_type, phase, seq });
    };

    let mut total_dmg = 0.0;
    let mut first_ability_dmg = 0.0;
    let mut first_ability_recorded = false;
    let mut first_ability_slot = -1_i32;
    let mut first_ability_mixed = false;
    let mut blc_stacks = 0_i32;
    let mut mal_active = false;

    for p in &ctx.parts {
        if (flags & PF_MALIGNANCE) != 0 && p.is_ult != 0 {
            mal_active = true;
        }
        if (flags & PF_BLOODLETTER) != 0 && p.dmg_type == DMG_MAGIC && p.is_ability != 0 && blc_stacks < blc_max {
            blc_stacks += 1;
        }
        let raw = p.base
            + p.c_ap * ap
            + p.c_ad * total_ad
            + p.c_bad * r_ad_bonus
            + p.c_hp * max_hp
            + p.c_bhp * r_hp_bonus
            + p.c_mana * max_mana
            + p.c_bmana * r_mana_bonus
            + p.c_armor * armor
            + p.c_mr * mr
            + p.c_leth * leth
            + p.c_crit * crit;
        if raw <= 0.0 {
            continue;
        }
        let raw_amped = raw * ability_amp;
        let mr_flat_red = if mal_active && (flags & PF_MALIGNANCE) != 0 { mal_mr_red } else { 0.0 };
        let mr_pct_red = if (flags & PF_BLOODLETTER) != 0 { (blc_stacks as f64) * blc_per } else { 0.0 };
        let m = match p.dmg_type {
            DMG_TRUE => 1.0,
            DMG_PHYS => base_phys_m,
            _ => resist_multiplier(eff_res(c.target_mr, mr_flat_red, mr_pct_red, mpen_pct, flat_mpen)) * magic_amp,
        };
        for h in 0..p.hit_count {
            let d = raw_amped * m;
            let ord = evs.len() as f64;
            push(&mut evs, p.time, ord, d, p.dmg_type, 0);
            total_dmg += d;
            if !first_ability_recorded {
                first_ability_dmg = d;
                first_ability_slot = p.slot_idx;
                first_ability_recorded = true;
            } else if p.slot_idx == first_ability_slot && !first_ability_mixed && h == 0 {
                first_ability_mixed = true;
                if ability_amp > 0.0 {
                    first_ability_dmg /= ability_amp;
                }
            }
        }
    }
    if (flags & PF_MALIGNANCE) != 0 && c.has_ult != 0 {
        mal_active = true;
    }

    let post_mr_flat_red = if mal_active && (flags & PF_MALIGNANCE) != 0 { mal_mr_red } else { 0.0 };
    let post_mr_pct_red = if (flags & PF_BLOODLETTER) != 0 { (blc_stacks as f64) * blc_per } else { 0.0 };
    let post_mag_m = resist_multiplier(eff_res(c.target_mr, post_mr_flat_red, post_mr_pct_red, mpen_pct, flat_mpen)) * magic_amp;
    let post_phys_m = base_phys_m;

    if (flags & PF_BASTION) != 0 {
        let d = bast_base + bast_leth * leth;
        let ord = evs.len() as f64;
        push(&mut evs, 0.0, ord, d, DMG_TRUE, 2);
        total_dmg += d;
    }

    let r_extra = if c.has_ult != 0 && c.r_cast_instances > 1 { c.r_cast_instances - 1 } else { 0 };
    let cast_spread = ((c.n_cast_slots - 1 + r_extra) as f64) * 0.5;
    let mut dot_refresh_end = cast_spread + c.dot_tail;
    if c.has_ult != 0 {
        let r_start = cast_spread - (r_extra as f64) * 0.5;
        if (flags & PF_MALIGNANCE) != 0 && r_start + mal_dur > dot_refresh_end { dot_refresh_end = r_start + mal_dur; }
        if (flags & PF_ZEKE) != 0 && r_start + zeke_dur > dot_refresh_end { dot_refresh_end = r_start + zeke_dur; }
    }

    // Burns in exact held-item order
    for &id in idxs {
        let bit = &ctx.items[id as usize];
        if (bit.flags & PF_LIANDRY) != 0 {
            let eff_t = dot_refresh_end + lia_dur;
            let mut raw_burn = lia_hp_tot * c.target_hp;
            if eff_t > lia_dur { raw_burn *= eff_t / lia_dur; }
            let tot_d = raw_burn * post_mag_m;
            let n_ticks = ((eff_t / 0.5 + 1e-9).floor() as i32).max(1);
            let tick_d = tot_d / (n_ticks as f64);
            for t in 1..=n_ticks {
                let ord = evs.len() as f64;
                push(&mut evs, 0.5 * (t as f64), ord, tick_d, DMG_MAGIC, 2);
            }
            total_dmg += tot_d;
        }
        if (bit.flags & PF_BLACKFIRE) != 0 {
            let eff_t = dot_refresh_end + bft_dur;
            let mut raw_burn = bft_base + bft_ap * ap;
            if eff_t > bft_dur { raw_burn *= eff_t / bft_dur; }
            let tot_d = raw_burn * post_mag_m;
            let n_ticks = ((eff_t / 0.5 + 1e-9).floor() as i32).max(1);
            let tick_d = tot_d / (n_ticks as f64);
            for t in 1..=n_ticks {
                let ord = evs.len() as f64;
                push(&mut evs, 0.5 * (t as f64), ord, tick_d, DMG_MAGIC, 2);
            }
            total_dmg += tot_d;
        }
    }
    if (flags & PF_IMMOLATE) != 0 {
        let tick_d = (imm_base + imm_bhp * r_hp_bonus) * post_mag_m;
        let ticks = c.fight_duration.floor() as i32;
        for t in 1..=ticks {
            let ord = evs.len() as f64;
            push(&mut evs, t as f64, ord, tick_d, DMG_MAGIC, 2);
            total_dmg += tick_d;
        }
    }
    if (flags & PF_UNENDING) != 0 {
        let d = (unend_bhp * r_hp_bonus) * post_mag_m;
        let ord = evs.len() as f64;
        push(&mut evs, unend_interval, ord, d, DMG_MAGIC, 2);
        total_dmg += d;
    }

    if (flags & PF_LUDENS) != 0 {
        let d = ((lud_base + lud_ap * ap) * lud_mult) * post_mag_m;
        push(&mut evs, 0.0, 0.0, d, DMG_MAGIC, 2);
        total_dmg += d;
    }
    if (flags & PF_ZAZZAK) != 0 {
        let d = ((zaz_base + zaz_ap * ap + zaz_hp * c.target_hp) * ability_amp) * post_mag_m;
        push(&mut evs, 0.0, 0.0, d, DMG_MAGIC, 2);
        total_dmg += d;
    }

    // Stormsurge 2.5s sliding window check
    if (flags & PF_STORMSURGE) != 0 {
        let ss_threshold = ss_thresh * c.target_hp;
        let mut ord: Vec<usize> = (0..evs.len()).collect();
        ord.sort_by(|&a, &b| {
            let ea = &evs[a];
            let eb = &evs[b];
            ea.time
                .total_cmp(&eb.time)
                .then_with(|| ea.order_value.total_cmp(&eb.order_value))
                .then_with(|| ea.phase.cmp(&eb.phase))
                .then_with(|| ea.seq.cmp(&eb.seq))
        });
        let mut wsum = 0.0;
        let mut wstart = 0;
        let mut trig_time = None;
        for &idx in &ord {
            let et = evs[idx].time;
            wsum += evs[idx].dmg;
            while evs[ord[wstart]].time < et - 2.5 - 1e-9 {
                wsum -= evs[ord[wstart]].dmg;
                wstart += 1;
            }
            if wsum + 1e-6 >= ss_threshold {
                trig_time = Some(et);
                break;
            }
        }
        if let Some(tt) = trig_time {
            let d = ((ss_base + ss_ap * ap) * ability_amp) * post_mag_m;
            let o = evs.len() as f64;
            push(&mut evs, tt, o, d, DMG_MAGIC, 2);
            total_dmg += d;
        }
    }

    let r_dash_spread = (r_extra as f64) * 0.5;
    if (flags & PF_MALIGNANCE) != 0 && c.has_ult != 0 {
        let d = ((mal_base + mal_ap * ap) * ((r_dash_spread + mal_dur) / mal_dur)) * post_mag_m;
        let o = evs.len() as f64;
        push(&mut evs, 0.0, o, d, DMG_MAGIC, 2);
        total_dmg += d;
    }
    if (flags & PF_ZEKE) != 0 && c.has_ult != 0 {
        let d = (zeke_base * ((r_dash_spread + zeke_dur) / zeke_dur)) * post_mag_m;
        let o = evs.len() as f64;
        push(&mut evs, 0.0, o, d, DMG_MAGIC, 2);
        total_dmg += d;
    }
    if (flags & PF_GUNBLADE) != 0 {
        let d = (gun_base + gun_ap * ap) * post_mag_m;
        let o = evs.len() as f64;
        push(&mut evs, 0.0, o, d, DMG_MAGIC, 2);
        total_dmg += d;
    }
    if (flags & PF_ROCKETBELT) != 0 {
        let d = (rkt_base + rkt_ap * ap) * post_mag_m;
        let o = evs.len() as f64;
        push(&mut evs, 0.0, o, d, DMG_MAGIC, 2);
        total_dmg += d;
    }
    if (flags & PF_HYDRA_ACTIVE) != 0 {
        let d = (hyd_ad_ratio * total_ad) * post_phys_m;
        let o = evs.len() as f64;
        push(&mut evs, 0.0, o, d, DMG_PHYS, 2);
        total_dmg += d;
    }
    if (flags & PF_ECLIPSE) != 0 && c.damaging_ability_hits >= 2 {
        let d = (ecl_hp_ratio * c.target_hp) * post_phys_m;
        let o = evs.len() as f64;
        push(&mut evs, 0.0, o, d, DMG_PHYS, 2);
        total_dmg += d;
    }
    if (flags & PF_MURAMANA) != 0 && c.muramana_procs > 0 {
        let d = (mura_ratio * max_mana * (c.muramana_procs as f64)) * post_phys_m;
        let o = evs.len() as f64;
        push(&mut evs, 0.0, o, d, DMG_PHYS, 2);
        total_dmg += d;
    }

    // Shadowflame Cinderbloom ordered HP walk
    if (flags & PF_SHADOWFLAME) != 0 {
        evs.sort_by(|a, b| {
            a.time
                .total_cmp(&b.time)
                .then_with(|| a.order_value.total_cmp(&b.order_value))
                .then_with(|| a.phase.cmp(&b.phase))
                .then_with(|| a.seq.cmp(&b.seq))
        });
        let mut cur_hp = c.target_hp;
        let thresh_hp = sf_thresh * c.target_hp;
        let mut sf_bonus = 0.0;
        for e in &evs {
            let mut d = e.dmg;
            if (e.dmg_type == DMG_MAGIC || e.dmg_type == DMG_TRUE) && cur_hp < thresh_hp {
                let bonus = d * (sf_mult - 1.0);
                sf_bonus += bonus;
                d += bonus;
            }
            cur_hp = (cur_hp - d).max(0.0);
        }
        total_dmg += sf_bonus;
    }

    if whole_total_amp > 0.0 {
        total_dmg += total_dmg * whole_total_amp;
    }
    if (flags & PF_HORIZON) != 0 && first_ability_recorded {
        let eligible = total_dmg - first_ability_dmg;
        if eligible > 0.0 {
            total_dmg += eligible * hor_amp;
        }
    }

    Some(total_dmg)
}
