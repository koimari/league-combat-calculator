//! Complete League of Legends auto-attack swing scheduler, basic-attack simulator,
//! and on-hit / spellblade / phantom-hit stream in Rust.

use crate::math::{apply_resistance, attack_speed, effective_resistance, mitigate_damage, DamageClass, ResistanceInput, EPS};

pub const ATTACK_SPEED_CAP: f64 = 3.003;
const SWING_EPS: f64 = 1e-12;

/// Windup timing model matching `attack_cadence.Windup`.
#[repr(C)]
#[derive(Debug, Clone, Copy, Default)]
pub struct WindupSpec {
    pub percent: f64,
    pub modifier: f64,
    pub base_attack_speed: f64,
}

impl WindupSpec {
    #[inline]
    pub fn phase(&self, cur_as: f64) -> f64 {
        if (self.modifier - 1.0).abs() <= 1e-12 {
            self.percent
        } else {
            let base_share = self.percent * cur_as / self.base_attack_speed;
            self.modifier * self.percent + (1.0 - self.modifier) * base_share
        }
    }
}

/// Time-indexed attack speed buff window `[start, end)` with non-stacking `stack_group_id`.
#[repr(C)]
#[derive(Debug, Clone, Copy, Default)]
pub struct AsWindowSpec {
    pub start: f64,
    pub end: f64,
    pub bonus_percent: f64,
    pub stack_group_id: u32,
}

/// Decaying stack ramp (Jinx Q Pow-Pow, Jax P, Guinsoo's, Terminus, etc.).
#[repr(C)]
#[derive(Debug, Clone, Copy, Default)]
pub struct DecayingRampSpec {
    pub active: i32,
    pub per_stack: f64,
    pub first_stack: f64, // if < 0, equals per_stack
    pub max_stacks: i32,
    pub stack_duration: f64,
    pub stacks_from_swings: i32,
}

impl DecayingRampSpec {
    #[inline]
    pub fn bonus_percent(&self, live: usize) -> f64 {
        if self.active == 0 || live == 0 {
            return 0.0;
        }
        let capped = (live as i32).min(self.max_stacks).max(0);
        if capped <= 0 {
            return 0.0;
        }
        let first = if self.first_stack < 0.0 { self.per_stack } else { self.first_stack };
        100.0 * (first + ((capped - 1) as f64) * self.per_stack)
    }
}

/// Rearmed attack speed window with per-attack / per-crit cooldown refund (Yun Tal Flurry).
#[repr(C)]
#[derive(Debug, Clone, Copy, Default)]
pub struct RearmedWindowSpec {
    pub active: i32,
    pub bonus_percent: f64,
    pub duration: f64,
    pub cooldown: f64,
    pub refund_per_attack: f64,
    pub refund_per_crit: f64,
}

/// Keystone cadence override mode.
#[repr(C)]
#[derive(Debug, Clone, Copy, PartialEq, Eq, Default)]
pub enum KeystoneCadenceKind {
    #[default]
    None = 0,
    HailOfBlades = 1,
    LethalTempo = 2,
}

#[repr(C)]
#[derive(Debug, Clone, Copy, Default)]
pub struct SwingScheduleCfg {
    pub base_attack_speed: f64,
    pub attack_speed_ratio: f64,
    pub duration: f64,
    pub uptime: f64,
    pub crit_chance: f64,
    pub windup: WindupSpec,
    // Champion active AS steroid window [as_win_start, as_win_end)
    pub as_win_start: f64,
    pub as_win_end: f64,
    pub as_win_bonus_pct: f64,
    // Item & kit ramps
    pub item_ramp: DecayingRampSpec,
    pub kit_ramp: DecayingRampSpec,
    pub rearmed_window: RearmedWindowSpec,
    // Keystone cadence
    pub keystone_kind: u32, // 0=None, 1=HailOfBlades, 2=LethalTempo
    pub keystone_bonus_as_pct: f64,
    pub keystone_initial_stacks: i32,
    pub keystone_max_stacks: i32,
    pub keystone_stack_duration: f64,
    pub keystone_expiry_step: f64,
    pub keystone_cooldown: f64,
    // Spellblade AS advance (e.g. Sheen/Lich Bane/Trinity)
    pub spellblade_as_pct: f64,
}

#[derive(Debug, Clone, Default)]
pub struct ScheduledSwings {
    pub times: Vec<f64>,
    pub hail_active_indices: Vec<usize>,
    pub lethal_stack_counts: Vec<i32>,
    pub lethal_bolt_indices: Vec<usize>,
}

#[inline]
pub fn window_bonus_at(windows: &[AsWindowSpec], t: f64) -> f64 {
    if windows.is_empty() {
        return 0.0;
    }
    // Small stack-allocated group dedup (at most ~8 active buff groups)
    let mut groups: [(u32, f64); 16] = [(0, 0.0); 16];
    let mut n_groups = 0usize;
    for w in windows {
        if w.start <= t && t < w.end {
            let mut found = false;
            for g in &mut groups[..n_groups] {
                if g.0 == w.stack_group_id {
                    if w.bonus_percent > g.1 {
                        g.1 = w.bonus_percent;
                    }
                    found = true;
                    break;
                }
            }
            if !found && n_groups < groups.len() {
                groups[n_groups] = (w.stack_group_id, w.bonus_percent);
                n_groups += 1;
            }
        }
    }
    groups[..n_groups].iter().map(|g| g.1).sum()
}

/// Exact match for `attack_cadence.impact_times(spans, phase)`.
pub fn impact_times(spans: &[(f64, f64, f64)], phase: f64) -> Vec<f64> {
    let mut times = Vec::new();
    let mut progress = 0.0;
    for &(start, end, rate) in spans {
        if end <= start || rate <= 0.0 {
            continue;
        }
        let reach = progress + (end - start) * rate;
        while (times.len() as f64) + phase < reach - EPS {
            times.push(start + ((times.len() as f64) + phase - progress) / rate);
        }
        progress = reach;
    }
    times
}

/// Exact match for `attack_windows.attack_times_for_windows`.
pub fn attack_times_for_windows(
    windows: &[AsWindowSpec],
    base_as: f64,
    ratio: f64,
    duration: f64,
    uptime: f64,
    phase: f64,
) -> Vec<f64> {
    if uptime <= 0.0 || duration <= 0.0 || base_as <= 0.0 {
        return Vec::new();
    }
    let mut pts = Vec::with_capacity(2 + windows.len() * 2);
    pts.push(0.0);
    pts.push(duration);
    for w in windows {
        pts.push(w.start.clamp(0.0, duration));
        pts.push(w.end.clamp(0.0, duration));
    }
    pts.sort_by(|a, b| a.total_cmp(b));
    pts.dedup_by(|a, b| (*a - *b).abs() <= 1e-12);
    let mut spans = Vec::with_capacity(pts.len().saturating_sub(1));
    for pair in pts.windows(2) {
        let (s, e) = (pair[0], pair[1]);
        let bonus = window_bonus_at(windows, s);
        let rate = attack_speed(base_as, ratio, bonus, ATTACK_SPEED_CAP) * uptime;
        spans.push((s, e, rate));
    }
    impact_times(&spans, phase)
}

/// Exact match for `rearmed_swings.swing_times` (with `extra_windows` + `kit_ramp`).
pub fn schedule_rearmed_swings(
    cfg: &SwingScheduleCfg,
    extra_windows: &[AsWindowSpec],
    kit_ability_stack_times: &[f64],
) -> Vec<f64> {
    if cfg.duration <= 0.0 || cfg.uptime <= 0.0 || cfg.base_attack_speed <= 0.0 {
        return Vec::new();
    }
    let active_win_at = |t: f64| -> f64 {
        if cfg.as_win_end > 0.0 && cfg.as_win_start <= t && t < cfg.as_win_end {
            cfg.as_win_bonus_pct
        } else {
            0.0
        }
    };
    let opening_bonus = active_win_at(0.0) + window_bonus_at(extra_windows, 0.0);
    let opening_as = attack_speed(cfg.base_attack_speed, cfg.attack_speed_ratio, opening_bonus, ATTACK_SPEED_CAP);
    let opening_rate = opening_as * cfg.uptime;
    if opening_rate <= 0.0 {
        return Vec::new();
    }
    let phase = cfg.windup.phase(opening_as);
    let mut current = phase / opening_rate;
    if current >= cfg.duration - SWING_EPS {
        return Vec::new();
    }
    let mut times = vec![current];
    let mut stack_times: Vec<f64> = Vec::new();
    let mut kit_stack_times: Vec<f64> = Vec::new();
    let mut pending = kit_ability_stack_times.to_vec();
    pending.sort_by(|a, b| a.total_cmp(b));
    let mut admitted = 0usize;

    let has_rw = cfg.rearmed_window.active != 0;
    let mut active_until = if has_rw { current + cfg.rearmed_window.duration } else { 0.0 };
    let mut cooldown = if has_rw { cfg.rearmed_window.cooldown } else { 0.0 };
    let refund = if has_rw {
        cfg.rearmed_window.refund_per_attack + cfg.crit_chance.clamp(0.0, 1.0) * cfg.rearmed_window.refund_per_crit
    } else {
        0.0
    };
    let mut first_attack = true;

    loop {
        let mut bonus = 0.0;
        if cfg.item_ramp.active != 0 {
            stack_times.retain(|&st| current - st < cfg.item_ramp.stack_duration);
            bonus += cfg.item_ramp.bonus_percent(stack_times.len());
        }
        if cfg.kit_ramp.active != 0 {
            while admitted < pending.len() && pending[admitted] <= current + SWING_EPS {
                kit_stack_times.push(pending[admitted]);
                admitted += 1;
            }
            kit_stack_times.retain(|&st| current - st < cfg.kit_ramp.stack_duration);
            bonus += cfg.kit_ramp.bonus_percent(kit_stack_times.len());
        }
        bonus += active_win_at(current) + window_bonus_at(extra_windows, current);
        let mut rate = attack_speed(cfg.base_attack_speed, cfg.attack_speed_ratio, bonus, ATTACK_SPEED_CAP) * cfg.uptime;
        if has_rw && !first_attack && current < active_until {
            rate = attack_speed(
                cfg.base_attack_speed,
                cfg.attack_speed_ratio,
                bonus + cfg.rearmed_window.bonus_percent,
                ATTACK_SPEED_CAP,
            ) * cfg.uptime;
        }
        if rate <= 0.0 {
            break;
        }
        let next_time = current + 1.0 / rate;
        if next_time >= cfg.duration - SWING_EPS {
            break;
        }
        if has_rw {
            cooldown = (cooldown - (next_time - current)).max(0.0);
            if !first_attack {
                cooldown = (cooldown - refund).max(0.0);
                if cooldown <= 0.0 {
                    active_until = next_time + cfg.rearmed_window.duration;
                    cooldown = cfg.rearmed_window.cooldown;
                }
            }
        }
        times.push(next_time);
        if cfg.item_ramp.active != 0 {
            stack_times.push(current);
        }
        if cfg.kit_ramp.active != 0 && (cfg.kit_ramp.stacks_from_swings & 1) != 0 {
            kit_stack_times.push(current);
        }
        current = next_time;
        first_attack = false;
    }
    times
}

/// Unified swing scheduler covering base cadence, AS windows, kit/item ramps, Hail of Blades,
/// Lethal Tempo, and Spellblade AS advance.
pub fn schedule_swings(
    cfg: &SwingScheduleCfg,
    extra_windows: &[AsWindowSpec],
    kit_ability_stack_times: &[f64],
    spellblade_proc_times: &[f64],
) -> ScheduledSwings {
    let mut out = ScheduledSwings::default();
    if cfg.duration <= 0.0 || cfg.uptime <= 0.0 || cfg.base_attack_speed <= 0.0 {
        return out;
    }
    let opening_bonus = window_bonus_at(extra_windows, 0.0)
        + if cfg.as_win_end > 0.0 && cfg.as_win_start <= SWING_EPS { cfg.as_win_bonus_pct } else { 0.0 };
    let opening_as = attack_speed(cfg.base_attack_speed, cfg.attack_speed_ratio, opening_bonus, ATTACK_SPEED_CAP);
    let phase = cfg.windup.phase(opening_as);

    if cfg.keystone_kind == KeystoneCadenceKind::HailOfBlades as u32 {
        let opening_rate = attack_speed(
            cfg.base_attack_speed,
            cfg.attack_speed_ratio,
            window_bonus_at(extra_windows, 0.0),
            f64::INFINITY,
        ) * cfg.uptime;
        if opening_rate <= 0.0 || cfg.keystone_initial_stacks <= 0 || cfg.keystone_stack_duration <= 0.0 {
            return out;
        }
        let mut current = phase / opening_rate;
        let mut stacks = 0_i32;
        let mut ready_at = f64::NEG_INFINITY;
        let mut active_until = f64::NEG_INFINITY;
        while current < cfg.duration - SWING_EPS {
            let idx = out.times.len();
            out.times.push(current);
            if stacks <= 0 && current + EPS >= ready_at {
                stacks = cfg.keystone_initial_stacks;
                active_until = current + cfg.keystone_stack_duration;
            }
            if stacks > 0 && current <= active_until + EPS {
                stacks -= 1;
                active_until = current + cfg.keystone_stack_duration;
                if stacks == 0 {
                    ready_at = current + cfg.keystone_cooldown;
                }
                out.hail_active_indices.push(idx);
            }
            let win_b = window_bonus_at(extra_windows, current);
            let cur_base = attack_speed(cfg.base_attack_speed, cfg.attack_speed_ratio, win_b, f64::INFINITY) * cfg.uptime;
            let cur_act = attack_speed(
                cfg.base_attack_speed,
                cfg.attack_speed_ratio,
                cfg.keystone_bonus_as_pct + win_b,
                f64::INFINITY,
            ) * cfg.uptime;
            let mut next_t = current + if stacks > 0 { 1.0 / cur_act } else { 1.0 / cur_base };
            if next_t > active_until + EPS {
                if stacks > 0 {
                    stacks = 0;
                    ready_at = ready_at.max(active_until + cfg.keystone_cooldown);
                }
                next_t = current + 1.0 / cur_base;
            }
            current = next_t;
        }
    } else if cfg.keystone_kind == KeystoneCadenceKind::LethalTempo as u32 {
        let opening_rate = attack_speed(
            cfg.base_attack_speed,
            cfg.attack_speed_ratio,
            window_bonus_at(extra_windows, 0.0),
            f64::INFINITY,
        ) * cfg.uptime;
        if opening_rate <= 0.0 || cfg.keystone_max_stacks <= 0 || cfg.keystone_stack_duration <= 0.0 || cfg.keystone_expiry_step <= 0.0 {
            return out;
        }
        let mut current = phase / opening_rate;
        let mut stacks = 0_i32;
        let mut last_attack: Option<f64> = None;
        while current < cfg.duration - SWING_EPS {
            out.times.push(current);
            if let Some(la) = last_attack {
                if current >= la + cfg.keystone_stack_duration {
                    let elapsed = current - (la + cfg.keystone_stack_duration);
                    let expired = 1 + ((elapsed / cfg.keystone_expiry_step) + EPS).floor() as i32;
                    stacks = (stacks - expired).max(0);
                }
            }
            stacks = (stacks + 1).min(cfg.keystone_max_stacks);
            if stacks >= cfg.keystone_max_stacks {
                out.lethal_bolt_indices.push(out.lethal_stack_counts.len());
            }
            out.lethal_stack_counts.push(stacks);
            last_attack = Some(current);
            let bonus = cfg.keystone_bonus_as_pct * (stacks as f64) + window_bonus_at(extra_windows, current);
            let rate = attack_speed(cfg.base_attack_speed, cfg.attack_speed_ratio, bonus, ATTACK_SPEED_CAP) * cfg.uptime;
            if rate <= 0.0 {
                break;
            }
            current += 1.0 / rate;
        }
    } else if cfg.item_ramp.active != 0 || cfg.kit_ramp.active != 0 || cfg.rearmed_window.active != 0 {
        out.times = schedule_rearmed_swings(cfg, extra_windows, kit_ability_stack_times);
    } else if !extra_windows.is_empty() || cfg.as_win_end > 0.0 {
        let mut all_wins = extra_windows.to_vec();
        if cfg.as_win_end > 0.0 {
            all_wins.push(AsWindowSpec {
                start: cfg.as_win_start,
                end: cfg.as_win_end,
                bonus_percent: cfg.as_win_bonus_pct,
                stack_group_id: 9999,
            });
        }
        out.times = attack_times_for_windows(&all_wins, cfg.base_attack_speed, cfg.attack_speed_ratio, cfg.duration, cfg.uptime, phase);
    } else {
        let rate = cfg.base_attack_speed * cfg.uptime;
        let count = ((cfg.duration * rate - phase - EPS).ceil() as i32).max(0) as usize;
        out.times = (0..count).map(|i| ((i as f64) + phase) / rate).collect();
    }

    // Spellblade attack speed advance (matching `_apply_spellblade_attack_speed`)
    if cfg.spellblade_as_pct > 0.0 && !spellblade_proc_times.is_empty() && out.times.len() >= 2 {
        let normal_rate = cfg.base_attack_speed * cfg.uptime;
        let buffed_rate = attack_speed(cfg.base_attack_speed, cfg.attack_speed_ratio, cfg.spellblade_as_pct, f64::INFINITY) * cfg.uptime;
        if normal_rate > 0.0 && buffed_rate > normal_rate {
            let advance = 1.0 / normal_rate - 1.0 / buffed_rate;
            let mut next_swing = 0usize;
            for &proc_t in spellblade_proc_times {
                while next_swing < out.times.len() && out.times[next_swing] < proc_t {
                    next_swing += 1;
                }
                if next_swing + 1 >= out.times.len() {
                    break;
                }
                let gap = (out.times[next_swing + 1] - out.times[next_swing]).max(0.0);
                let clamped = advance.min(gap);
                for t in &mut out.times[next_swing + 1..] {
                    *t -= clamped;
                }
                next_swing += 1;
            }
        }
    }
    out
}

/// Complete on-hit & basic-attack damage configuration for one fight.
#[repr(C)]
#[derive(Debug, Clone, Copy, Default)]
pub struct AutoCombatSpec {
    pub attack_damage: f64,
    pub base_ad: f64,
    pub bonus_ad: f64,
    pub ap: f64,
    pub max_mana: f64,
    pub bonus_hp: f64,
    pub crit_chance: f64,
    pub crit_multiplier: f64,
    pub basic_amp: f64,
    pub magic_amp: f64,
    pub target_hp: f64,
    pub target_armor: f64,
    pub target_bonus_armor: f64,
    pub has_target_bonus_armor: i32,
    pub target_mr: f64,
    pub lethality: f64,
    pub armor_pen_pct: f64,
    pub armor_pen_bonus_pct: f64,
    pub flat_mpen: f64,
    pub mpen_pct: f64,
    pub target_basic_mult: f64,     // e.g. 0.88 Plated Steelcaps
    pub target_crit_mult: f64,      // e.g. 0.70 Randuin's
    pub target_phys_flat_red: f64,  // Rock Solid / Warden's
    pub target_phys_flat_cap: f64,  // 0.20
    // On-hit item specs
    pub flat_phys_on_hit: f64,      // Muramana Shock, Recurve, etc.
    pub flat_magic_on_hit: f64,     // Nashor's, Wit's End, Guinsoo's, Terminus
    pub botrk_current_hp_ratio: f64,
    pub botrk_min_damage: f64,
    pub kraken_base_damage: f64,    // 3rd-hit base (scaled up to 1.5x by missing HP)
    pub kraken_missing_hp_amp_max: f64,
    pub guinsoo_phantom_enabled: i32,
    pub guinsoo_stacks_required: i32,
    pub guinsoo_phantom_every: i32,
    pub hullbreaker_every: i32,
    pub hullbreaker_damage: f64,
}

#[repr(C)]
#[derive(Debug, Clone, Copy, Default)]
pub struct AutoCombatSummary {
    pub auto_count: u32,
    pub auto_damage: f64,
    pub on_hit_physical: f64,
    pub on_hit_magic: f64,
    pub botrk_damage: f64,
    pub kraken_damage: f64,
    pub hullbreaker_damage: f64,
    pub phantom_hits: u32,
    pub total_damage: f64,
}

/// Deterministic auto-attack + on-hit simulator (with decaying target HP for BotRK/Kraken
/// and exact Guinsoo's Rageblade phantom-hit cadence).
pub fn simulate_autos_and_on_hits(spec: &AutoCombatSpec, swing_times: &[f64]) -> AutoCombatSummary {
    let mut out = AutoCombatSummary {
        auto_count: swing_times.len() as u32,
        ..Default::default()
    };
    if swing_times.is_empty() {
        return out;
    }
    let eff_ar = effective_resistance(ResistanceInput {
        opening_res: spec.target_armor,
        bonus_res: if spec.has_target_bonus_armor != 0 {
            Some(spec.target_bonus_armor)
        } else {
            None
        },
        flat_reduction: 0.0,
        pct_reduction: 0.0,
        pct_pen: spec.armor_pen_pct,
        pct_bonus_pen: spec.armor_pen_bonus_pct,
        flat_pen: spec.lethality,
    });
    let eff_mr = effective_resistance(ResistanceInput {
        opening_res: spec.target_mr,
        bonus_res: None,
        flat_reduction: 0.0,
        pct_reduction: 0.0,
        pct_pen: spec.mpen_pct,
        pct_bonus_pen: 0.0,
        flat_pen: spec.flat_mpen,
    });

    let basic_mult = if spec.target_basic_mult > 0.0 { spec.target_basic_mult } else { 1.0 };
    let crit_red = if spec.target_crit_mult > 0.0 { spec.target_crit_mult } else { 1.0 };
    let magic_amp = if spec.magic_amp > 0.0 { spec.magic_amp } else { 1.0 };
    let basic_amp = if spec.basic_amp > 0.0 { spec.basic_amp } else { 1.0 };

    let non_crit_swing = mitigate_damage(
        spec.attack_damage * basic_amp,
        DamageClass::Physical,
        eff_ar,
        1.0,
        spec.target_phys_flat_red,
        spec.target_phys_flat_cap,
    ) * basic_mult;
    let crit_swing = mitigate_damage(
        spec.attack_damage * spec.crit_multiplier * crit_red * basic_amp,
        DamageClass::Physical,
        eff_ar,
        1.0,
        spec.target_phys_flat_red,
        spec.target_phys_flat_cap,
    ) * basic_mult;
    let avg_swing = (1.0 - spec.crit_chance) * non_crit_swing + spec.crit_chance * crit_swing;

    let mut cur_hp = spec.target_hp.max(0.0);
    let mut guinsoo_stacks = 0_i32;
    let mut phantom_counter = 0_i32;
    let mut kraken_counter = 0_i32;
    let mut hull_counter = 0_i32;

    for (swing_idx, _t) in swing_times.iter().enumerate() {
        let hp_before_swing = cur_hp;
        out.auto_damage += avg_swing;
        cur_hp = (cur_hp - avg_swing).max(0.0);

        let mut procs = 1_u32;
        if spec.guinsoo_phantom_enabled != 0 && spec.guinsoo_phantom_every > 0 {
            let start = spec.guinsoo_stacks_required.max(0) as usize;
            let every = spec.guinsoo_phantom_every as usize;
            if swing_idx >= start && (swing_idx - start) % every == 0 {
                procs = 2;
                out.phantom_hits += 1;
            }
        }
        let _ = (&mut guinsoo_stacks, &mut phantom_counter);

        for _ in 0..procs {
            if spec.flat_phys_on_hit > 0.0 {
                let d = apply_resistance(spec.flat_phys_on_hit, eff_ar);
                out.on_hit_physical += d;
                cur_hp = (cur_hp - d).max(0.0);
            }
            if spec.flat_magic_on_hit > 0.0 {
                let d = apply_resistance(spec.flat_magic_on_hit, eff_mr) * magic_amp;
                out.on_hit_magic += d;
                cur_hp = (cur_hp - d).max(0.0);
            }
            if spec.botrk_current_hp_ratio > 0.0 {
                let raw = (hp_before_swing * spec.botrk_current_hp_ratio).max(spec.botrk_min_damage);
                let d = apply_resistance(raw, eff_ar);
                out.botrk_damage += d;
                cur_hp = (cur_hp - d).max(0.0);
            }
            if spec.kraken_base_damage > 0.0 {
                kraken_counter += 1;
                if kraken_counter >= 3 {
                    kraken_counter = 0;
                    let missing_frac = if spec.target_hp > 0.0 {
                        ((spec.target_hp - hp_before_swing) / spec.target_hp).clamp(0.0, 1.0)
                    } else {
                        0.0
                    };
                    let raw = spec.kraken_base_damage * (1.0 + spec.kraken_missing_hp_amp_max * missing_frac);
                    let d = apply_resistance(raw, eff_ar);
                    out.kraken_damage += d;
                    cur_hp = (cur_hp - d).max(0.0);
                }
            }
            if spec.hullbreaker_every > 0 && spec.hullbreaker_damage > 0.0 {
                hull_counter += 1;
                if hull_counter >= spec.hullbreaker_every {
                    hull_counter = 0;
                    let d = apply_resistance(spec.hullbreaker_damage, eff_ar);
                    out.hullbreaker_damage += d;
                    cur_hp = (cur_hp - d).max(0.0);
                }
            }
        }
    }

    out.total_damage = out.auto_damage + out.on_hit_physical + out.on_hit_magic + out.botrk_damage + out.kraken_damage + out.hullbreaker_damage;
    out
}
