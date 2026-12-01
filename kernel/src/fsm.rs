//! Explicit, total, zero-implicit-state Finite State Machines for every temporal League mechanic.
//!
//! Replaces the 132-key untyped `state: dict[str, Any]` in `survival/transitions.py`.
//! Every state machine enforces its conservation and lifecycle invariants by construction.

use crate::math::{DamageClass, EPS};

// ── 1. Actor Life & Revive Lifecycle ─────────────────────────────────────────

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum LifePhase {
    Alive,
    ReviveStasis,
    Revived,
    Dead,
}

#[derive(Debug, Clone)]
pub struct LifeFSM {
    pub phase: LifePhase,
    pub revive_available: bool,
    pub death_time: Option<f64>,
    pub first_death_time: Option<f64>,
    pub revive_time: Option<f64>,
    pub revive_stasis_until: f64,
}

impl LifeFSM {
    pub fn new(revive_available: bool) -> Self {
        Self {
            phase: LifePhase::Alive,
            revive_available,
            death_time: None,
            first_death_time: None,
            revive_time: None,
            revive_stasis_until: 0.0,
        }
    }

    #[inline]
    pub fn is_alive(&self) -> bool {
        matches!(self.phase, LifePhase::Alive | LifePhase::Revived)
    }

    #[inline]
    pub fn in_stasis(&self, now: f64) -> bool {
        self.phase == LifePhase::ReviveStasis && now < self.revive_stasis_until - EPS
    }

    pub fn take_lethal(&mut self, event_time: f64, duration: f64, revive_stasis_duration: f64) -> LifePhase {
        if !self.is_alive() {
            return self.phase;
        }
        if self.first_death_time.is_none() {
            self.first_death_time = Some(event_time);
        }
        self.death_time = Some(event_time.min(duration));
        if self.revive_available && revive_stasis_duration > 0.0 {
            self.revive_available = false;
            self.phase = LifePhase::ReviveStasis;
            self.revive_stasis_until = event_time + revive_stasis_duration;
        } else {
            self.phase = LifePhase::Dead;
        }
        self.phase
    }

    pub fn complete_revive(&mut self, event_time: f64) -> bool {
        if self.phase != LifePhase::ReviveStasis || event_time < self.revive_stasis_until - EPS {
            return false;
        }
        self.phase = LifePhase::Revived;
        self.death_time = None;
        self.revive_time = Some(event_time);
        true
    }
}

// ── 2. Shield Pools + Lifeline + Execute (Exact Conservation) ────────────────

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum ShieldPoolKind {
    General,
    Physical,
    Magic,
}

#[derive(Debug, Clone)]
pub struct TimedShield {
    pub amount: f64,
    pub expires_at: f64,
    pub kind: ShieldPoolKind,
    pub grants_cc_immunity: bool, // e.g. Morgana Black Shield
}

#[derive(Debug, Clone)]
pub struct ThresholdShield {
    pub amount: f64,
    pub health_threshold: f64,
    pub duration: f64,
    pub kind: ShieldPoolKind,
    pub triggered: bool,
}

#[derive(Debug, Clone, Copy)]
pub struct ThresholdHealth {
    pub bonus: f64,
    pub heal: f64,
    pub health_ratio: f64,
    pub duration: f64,
    pub triggered: bool,
    pub expires_at: Option<f64>,
    pub expired: bool,
}

#[derive(Debug, Clone, Copy, Default)]
pub struct AbsorbOutcome {
    pub absorbed: f64,
    pub applied_to_health: f64,
    pub overkill: f64,
    pub lifeline_triggered: bool,
    pub threshold_health_healed: f64,
}

#[derive(Debug, Clone)]
pub struct ShieldPools {
    pub init_health: f64,
    pub max_health: f64,
    pub health: f64,
    pub general_shield: f64,
    pub physical_shield: f64,
    pub magic_shield: f64,
    pub timed: Vec<TimedShield>,
    pub threshold_shield: Option<ThresholdShield>,
    pub threshold_health: Option<ThresholdHealth>,
    // Exact conservation accounting
    pub total_shield_granted: f64,
    pub shield_absorbed: f64,
    pub shield_expired: f64,
    pub health_damage: f64,
    pub overkill: f64,
    pub damage_taken: f64,
    pub heal_received: f64,
}

impl ShieldPools {
    pub fn new(health: f64, max_health: f64) -> Self {
        let h = health.max(0.0);
        let mh = max_health.max(h);
        Self {
            init_health: h,
            max_health: mh,
            health: h,
            general_shield: 0.0,
            physical_shield: 0.0,
            magic_shield: 0.0,
            timed: Vec::new(),
            threshold_shield: None,
            threshold_health: None,
            total_shield_granted: 0.0,
            shield_absorbed: 0.0,
            shield_expired: 0.0,
            health_damage: 0.0,
            overkill: 0.0,
            damage_taken: 0.0,
            heal_received: 0.0,
        }
    }

    pub fn grant(&mut self, amount: f64, kind: ShieldPoolKind, expires_at: Option<f64>, grants_cc_immunity: bool) {
        if amount <= 0.0 {
            return;
        }
        match kind {
            ShieldPoolKind::General => self.general_shield += amount,
            ShieldPoolKind::Physical => self.physical_shield += amount,
            ShieldPoolKind::Magic => self.magic_shield += amount,
        }
        self.total_shield_granted += amount;
        if let Some(exp) = expires_at {
            self.timed.push(TimedShield {
                amount,
                expires_at: exp,
                kind,
                grants_cc_immunity,
            });
        }
    }

    pub fn expire_timed(&mut self, now: f64) {
        for ts in &mut self.timed {
            if ts.amount > 0.0 && now >= ts.expires_at - EPS {
                let pool = match ts.kind {
                    ShieldPoolKind::General => &mut self.general_shield,
                    ShieldPoolKind::Physical => &mut self.physical_shield,
                    ShieldPoolKind::Magic => &mut self.magic_shield,
                };
                let expired = ts.amount.min(*pool);
                *pool -= expired;
                self.shield_expired += expired;
                ts.amount = 0.0;
            }
        }
        self.timed.retain(|ts| ts.amount > EPS);
        if let Some(ref mut th) = self.threshold_health {
            if th.triggered && !th.expired {
                if let Some(exp) = th.expires_at {
                    if now >= exp - EPS {
                        th.expired = true;
                        let removed = th.bonus.max(0.0).min(self.max_health);
                        self.max_health -= removed;
                        self.health = self.health.min(self.max_health);
                    }
                }
            }
        }
    }

    /// Wiki: Black Shield immunity skips expired/depleted grants and finds any active positive grant.
    pub fn has_active_cc_immunity_shield(&self, now: f64) -> bool {
        self.timed
            .iter()
            .any(|ts| ts.grants_cc_immunity && ts.amount > EPS && now < ts.expires_at - EPS)
    }

    fn drain_pool(&mut self, kind: ShieldPoolKind, amount: f64) -> f64 {
        if amount <= 0.0 {
            return 0.0;
        }
        let pool = match kind {
            ShieldPoolKind::General => &mut self.general_shield,
            ShieldPoolKind::Physical => &mut self.physical_shield,
            ShieldPoolKind::Magic => &mut self.magic_shield,
        };
        let used = amount.min(*pool);
        *pool -= used;
        // Drain timed entries in earliest-expiry-first order
        let mut rem = used;
        self.timed
            .sort_by(|a, b| a.expires_at.partial_cmp(&b.expires_at).unwrap_or(std::cmp::Ordering::Equal));
        for ts in &mut self.timed {
            if rem <= EPS {
                break;
            }
            if ts.kind == kind && ts.amount > 0.0 {
                let take = rem.min(ts.amount);
                ts.amount -= take;
                rem -= take;
            }
        }
        used
    }

    /// Exact Wiki absorption order:
    ///   1. Expire timed shields at `now`
    ///   2. Drain typed shield (Physical for Physical, Magic for Magic; True bypasses typed shields)
    ///   3. Drain existing General shield BEFORE checking Lifeline threshold!
    ///   4. Check Lifeline threshold on remaining damage vs HP; if triggered, grant & absorb
    ///   5. Apply remaining damage to HP; book exact overkill
    pub fn absorb(&mut self, dmg: f64, class: DamageClass, now: f64) -> AbsorbOutcome {
        self.absorb_with_healing_factor(dmg, class, now, 1.0)
    }

    pub fn absorb_with_healing_factor(
        &mut self,
        dmg: f64,
        class: DamageClass,
        now: f64,
        healing_factor: f64,
    ) -> AbsorbOutcome {
        self.expire_timed(now);
        if dmg <= 0.0 {
            return AbsorbOutcome::default();
        }
        let mut rem = dmg;
        let mut absorbed = 0.0;

        // 1. Typed shield (True damage bypasses typed shields)
        match class {
            DamageClass::Physical => {
                let u = self.drain_pool(ShieldPoolKind::Physical, rem);
                rem -= u;
                absorbed += u;
            }
            DamageClass::Magic => {
                let u = self.drain_pool(ShieldPoolKind::Magic, rem);
                rem -= u;
                absorbed += u;
            }
            DamageClass::True => {}
        }

        // 2. Existing General shield MUST drain before Lifeline threshold check
        let u_gen = self.drain_pool(ShieldPoolKind::General, rem);
        rem -= u_gen;
        absorbed += u_gen;

        // 3. Lifeline & ThresholdHealth (Protoplasm Harness) check on post-shield HP
        let mut lifeline_triggered = false;
        let mut threshold_health_healed = 0.0;
        if rem > 0.0 {
            if let Some(ts) = self.threshold_shield.as_mut() {
                let can_block = match (ts.kind, class) {
                    (ShieldPoolKind::General, _) => true,
                    (ShieldPoolKind::Magic, DamageClass::Magic) => true,
                    (ShieldPoolKind::Physical, DamageClass::Physical) => true,
                    _ => false,
                };
                if !ts.triggered && self.health - rem < ts.health_threshold {
                    ts.triggered = true;
                    lifeline_triggered = true;
                    let grant_amt = ts.amount;
                    let kind = ts.kind;
                    let exp = now + ts.duration;
                    self.grant(grant_amt, kind, Some(exp), false);
                    if can_block {
                        let u_ll = self.drain_pool(kind, rem);
                        rem -= u_ll;
                        absorbed += u_ll;
                    }
                }
            }
            if let Some(th) = self.threshold_health.as_mut() {
                let thresh = self.max_health * th.health_ratio;
                if !th.triggered && th.bonus > 0.0 && th.duration > 0.0 && self.health - rem < thresh {
                    th.triggered = true;
                    th.expires_at = Some(now + th.duration);
                    let bonus = th.bonus;
                    let raw_heal = th.heal;
                    self.max_health += bonus;
                    self.health += bonus;
                    if raw_heal > 0.0 {
                        let eff = raw_heal * healing_factor.max(0.0);
                        let healed = eff.min((self.max_health - self.health).max(0.0));
                        self.health += healed;
                        self.heal_received += healed;
                        threshold_health_healed = healed;
                    }
                }
            }
        }

        // 4. Health & overkill
        let hp_dmg = rem.min(self.health);
        let ovk = (rem - hp_dmg).max(0.0);
        self.health -= hp_dmg;
        self.shield_absorbed += absorbed;
        self.health_damage += hp_dmg;
        self.overkill += ovk;
        self.damage_taken += dmg;

        AbsorbOutcome {
            absorbed,
            applied_to_health: hp_dmg,
            overkill: ovk,
            lifeline_triggered,
            threshold_health_healed,
        }
    }

    /// Collector / execute threshold: cleanly books exact health_damage & damage_taken!
    pub fn execute_if_below(&mut self, threshold_ratio: f64) -> f64 {
        if self.health > 0.0 && self.health < threshold_ratio * self.max_health {
            let exec_dmg = self.health;
            self.health = 0.0;
            self.health_damage += exec_dmg;
            self.damage_taken += exec_dmg;
            exec_dmg
        } else {
            0.0
        }
    }

    pub fn heal(&mut self, amount: f64) -> f64 {
        if amount <= 0.0 || self.health <= 0.0 {
            return 0.0;
        }
        let applied = amount.min(self.max_health - self.health);
        self.health += applied;
        self.heal_received += applied;
        applied
    }

    #[inline]
    pub fn total_remaining_shields(&self) -> f64 {
        self.general_shield + self.physical_shield + self.magic_shield
    }
}

// ── 3. Crowd Control, Cleanse & Immunity ─────────────────────────────────────

#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash)]
pub enum ControlKind {
    // Action-blocking hard CC
    Stun,
    Airborne,
    Suppression,
    Charm,
    Fear,
    Taunt,
    Sleep,
    Polymorph,
    Silence,
    Stasis,
    // Non-action-blocking CC (Wiki: rooted/snared champion STILL attacks and casts!)
    Root,
    Snare,
    Slow,
    Blind,
    Ground,
    Nearsight,
}

impl ControlKind {
    #[inline]
    pub fn blocks_actions(self) -> bool {
        matches!(
            self,
            Self::Stun
                | Self::Airborne
                | Self::Suppression
                | Self::Charm
                | Self::Fear
                | Self::Taunt
                | Self::Sleep
                | Self::Polymorph
                | Self::Stasis
        )
    }

    #[inline]
    pub fn is_hard_cc(self) -> bool {
        self.blocks_actions() || matches!(self, Self::Root | Self::Snare)
    }

    /// Wiki: Tenacity reduces most CC durations EXCEPT Airborne, Suppression, Stasis, Nearsight.
    #[inline]
    pub fn reduced_by_tenacity(self) -> bool {
        !matches!(self, Self::Airborne | Self::Suppression | Self::Stasis | Self::Nearsight)
    }

    /// Wiki: Cleanse / Mikael's cannot remove Airborne, Suppression (QSS removes Suppression), or Stasis.
    #[inline]
    pub fn cleansable(self, removes_suppression: bool) -> bool {
        match self {
            Self::Airborne | Self::Stasis => false,
            Self::Suppression => removes_suppression,
            _ => true,
        }
    }
}

#[derive(Debug, Clone, Copy, PartialEq)]
pub struct ControlInterval {
    pub kind: ControlKind,
    pub start: f64,
    pub end: f64,
}

#[derive(Debug, Clone, Default)]
pub struct ControlTimeline {
    pub intervals: Vec<ControlInterval>,
    pub immunity_until: f64, // e.g. Olaf Ragnarok
}

impl ControlTimeline {
    /// Apply a CC interval with multiplicative tenacity (floors at 0.3s minimum for reducible CC if base >= 0.3s).
    pub fn apply(
        &mut self,
        kind: ControlKind,
        start: f64,
        raw_duration: f64,
        tenacity: f64,
        cc_immune: bool,
    ) -> bool {
        if raw_duration <= 0.0 {
            return false;
        }
        if cc_immune || start < self.immunity_until - EPS {
            return false;
        }
        let dur = if kind.reduced_by_tenacity() {
            let scaled = raw_duration * (1.0 - tenacity.clamp(0.0, 1.0));
            if raw_duration >= 0.3 { scaled.max(0.3) } else { scaled }
        } else {
            raw_duration
        };
        self.intervals.push(ControlInterval {
            kind,
            start,
            end: start + dur,
        });
        true
    }

    #[inline]
    pub fn is_action_blocked_at(&self, t: f64) -> bool {
        self.intervals
            .iter()
            .any(|iv| iv.kind.blocks_actions() && iv.start <= t + EPS && t < iv.end - EPS)
    }

    /// Wiki: Cleanse truncates ACTIVE cleansable intervals at `t`, keeps historical (`end <= t`),
    /// and NEVER deletes future intervals (`start > t`) — Cleanse creates NO immunity!
    pub fn cleanse_at(&mut self, t: f64, removes_suppression: bool) -> usize {
        let mut removed = 0;
        let mut kept = Vec::with_capacity(self.intervals.len());
        for iv in self.intervals.drain(..) {
            if !iv.kind.cleansable(removes_suppression) {
                kept.push(iv);
            } else if iv.end <= t + EPS {
                // Historical -> kept untouched
                kept.push(iv);
            } else if iv.start > t + EPS {
                // Future -> MUST stay untouched! (No immunity!)
                kept.push(iv);
            } else if (iv.start - t).abs() <= EPS {
                // Same-time -> removed
                removed += 1;
            } else {
                // Active at t (start < t < end) -> truncate to [start, t]
                kept.push(ControlInterval {
                    kind: iv.kind,
                    start: iv.start,
                    end: t,
                });
                removed += 1;
            }
        }
        self.intervals = kept;
        removed
    }
}

// ── 4. Reusable Window FSMs (Celestial Opposition, Bone Plating, Doran's, Venom) ──

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum WindowPhase {
    Ready,
    Active,
    Cooldown,
}

/// Celestial Opposition: Ready -> Active (linger) -> Cooldown -> Ready.
/// Never refreshes linger on subsequent hits!
#[derive(Debug, Clone)]
pub struct CelestialOppositionFSM {
    pub multiplier: f64,
    pub linger: f64,
    pub cooldown: f64,
    pub phase: WindowPhase,
    pub linger_until: f64,
    pub ready_at: f64,
}

impl CelestialOppositionFSM {
    pub fn new(multiplier: f64, linger: f64, cooldown: f64) -> Self {
        Self {
            multiplier,
            linger,
            cooldown,
            phase: WindowPhase::Ready,
            linger_until: 0.0,
            ready_at: 0.0,
        }
    }

    pub fn advance(&mut self, now: f64) {
        if self.phase == WindowPhase::Active && now >= self.linger_until - EPS {
            self.phase = WindowPhase::Cooldown;
        }
        if self.phase == WindowPhase::Cooldown && now >= self.ready_at - EPS {
            self.phase = WindowPhase::Ready;
        }
    }

    pub fn on_damage_received(&mut self, now: f64) -> f64 {
        if self.multiplier >= 1.0 || self.multiplier <= 0.0 {
            return 1.0;
        }
        self.advance(now);
        match self.phase {
            WindowPhase::Ready => {
                self.phase = WindowPhase::Active;
                self.linger_until = if self.linger > 0.0 { now + self.linger } else { f64::INFINITY };
                self.ready_at = now + self.linger + self.cooldown;
                self.multiplier
            }
            WindowPhase::Active => self.multiplier,
            WindowPhase::Cooldown => 1.0,
        }
    }
}

/// Bone Plating: first hit arms (no reduction), next `hits_max` hits within `window` reduced by `flat_reduction`.
#[derive(Debug, Clone)]
pub struct BonePlatingFSM {
    pub flat_reduction: f64,
    pub hits_max: u32,
    pub window: f64,
    pub cooldown: f64,
    pub phase: WindowPhase,
    pub hits_left: u32,
    pub active_until: f64,
    pub ready_at: f64,
}

impl BonePlatingFSM {
    pub fn new(flat_reduction: f64, hits_max: u32, window: f64, cooldown: f64) -> Self {
        Self {
            flat_reduction,
            hits_max,
            window,
            cooldown,
            phase: WindowPhase::Ready,
            hits_left: 0,
            active_until: 0.0,
            ready_at: 0.0,
        }
    }

    pub fn advance(&mut self, now: f64) {
        if self.phase == WindowPhase::Active && (self.hits_left == 0 || now > self.active_until + EPS) {
            self.phase = WindowPhase::Cooldown;
        }
        if self.phase == WindowPhase::Cooldown && now >= self.ready_at - EPS {
            self.phase = WindowPhase::Ready;
        }
    }

    pub fn on_hit(&mut self, now: f64) -> (bool, f64) {
        self.advance(now);
        match self.phase {
            WindowPhase::Ready => {
                self.phase = WindowPhase::Active;
                self.hits_left = self.hits_max;
                self.active_until = now + self.window;
                self.ready_at = now + self.cooldown;
                (false, 0.0)
            }
            WindowPhase::Active if self.hits_left > 0 => {
                self.hits_left -= 1;
                if self.hits_left == 0 {
                    self.phase = WindowPhase::Cooldown;
                }
                (true, self.flat_reduction)
            }
            _ => (false, 0.0),
        }
    }
}

/// Doran's Shield / Second Wind single-window regen scheduler (refreshes, NEVER N-stacks!).
#[derive(Debug, Clone)]
pub struct RegenWindowFSM {
    pub active_until: f64,
    pub last_tick_scheduled: f64,
}

impl Default for RegenWindowFSM {
    fn default() -> Self {
        Self {
            active_until: -1.0,
            last_tick_scheduled: -1.0,
        }
    }
}

impl RegenWindowFSM {
    pub fn schedule_ticks(&mut self, now: f64, duration: f64, interval: f64, limit: f64) -> Vec<f64> {
        if duration <= 0.0 || interval <= 0.0 {
            return Vec::new();
        }
        let end = limit.min(now + duration);
        let start = if now >= self.active_until - EPS {
            self.active_until = now + duration;
            self.last_tick_scheduled = now;
            now + interval
        } else {
            self.active_until = self.active_until.max(now + duration);
            (now + interval).max(self.last_tick_scheduled + interval)
        };
        let mut ticks = Vec::new();
        let mut t = start;
        while t <= end + EPS {
            ticks.push(t);
            self.last_tick_scheduled = t;
            t += interval;
        }
        ticks
    }
}

/// Serpent's Fang Shield Reaver non-refreshing window.
#[derive(Debug, Clone)]
pub struct VenomWindowFSM {
    pub active_until: f64,
    pub keep_factor: f64,
}

impl Default for VenomWindowFSM {
    fn default() -> Self {
        Self {
            active_until: -1.0,
            keep_factor: 1.0,
        }
    }
}

impl VenomWindowFSM {
    pub fn factor_at(&mut self, now: f64) -> f64 {
        if now >= self.active_until - EPS {
            self.keep_factor = 1.0;
            self.active_until = -1.0;
        }
        self.keep_factor
    }

    pub fn on_hit(&mut self, now: f64, keep_factor: f64, duration: f64) -> (bool, f64) {
        if now >= self.active_until - EPS {
            self.active_until = now + duration;
            self.keep_factor = keep_factor;
            (true, self.keep_factor)
        } else if keep_factor < self.keep_factor {
            self.keep_factor = keep_factor;
            (true, self.keep_factor)
        } else {
            (false, self.keep_factor)
        }
    }
}

// ── 5. Manaflow Token Bucket & Timed Stacks ──────────────────────────────────

#[derive(Debug, Clone)]
pub struct ManaflowFSM {
    pub max_charges: u32,
    pub charge_interval: f64,
    pub charges: u32,
    pub next_refill_at: f64,
    pub used: u32,
}

impl ManaflowFSM {
    pub fn new(max_charges: u32, charge_interval: f64) -> Self {
        Self {
            max_charges,
            charge_interval,
            charges: 1.min(max_charges),
            next_refill_at: charge_interval,
            used: 0,
        }
    }

    /// Pure read-only query (no clock-advancing side effects!).
    pub fn available_at(&self, now: f64) -> u32 {
        if self.charge_interval <= 0.0 || self.charges >= self.max_charges || now < self.next_refill_at - EPS {
            return self.charges;
        }
        let gained = 1 + ((now - self.next_refill_at + EPS) / self.charge_interval).floor() as u32;
        self.max_charges.min(self.charges.saturating_add(gained))
    }

    fn refill_to(&mut self, now: f64) {
        if self.charge_interval <= 0.0 {
            return;
        }
        if self.charges >= self.max_charges {
            self.next_refill_at = now + self.charge_interval;
            return;
        }
        if now >= self.next_refill_at - EPS {
            let gained = 1 + ((now - self.next_refill_at + EPS) / self.charge_interval).floor() as u32;
            self.charges = self.max_charges.min(self.charges.saturating_add(gained));
            if self.charges >= self.max_charges {
                self.next_refill_at = now + self.charge_interval;
            } else {
                self.next_refill_at += (gained as f64) * self.charge_interval;
            }
        }
    }

    pub fn spend(&mut self, now: f64) -> bool {
        self.refill_to(now);
        if self.charges == 0 {
            return false;
        }
        let was_full = self.charges >= self.max_charges;
        self.charges -= 1;
        self.used += 1;
        if was_full {
            self.next_refill_at = now + self.charge_interval;
        }
        true
    }
}

#[derive(Debug, Clone)]
pub struct TimedStackFSM {
    pub max_stacks: u32,
    pub duration: f64,
    pub stacks: u32,
    pub expires_at: f64,
}

impl TimedStackFSM {
    pub fn new(max_stacks: u32, duration: f64) -> Self {
        Self {
            max_stacks,
            duration,
            stacks: 0,
            expires_at: -1.0,
        }
    }

    pub fn advance(&mut self, now: f64) {
        if self.stacks > 0 && now >= self.expires_at - EPS {
            self.stacks = 0;
        }
    }

    pub fn gain(&mut self, now: f64, amount: u32) -> u32 {
        self.advance(now);
        self.stacks = self.max_stacks.min(self.stacks.saturating_add(amount));
        self.expires_at = now + self.duration;
        self.stacks
    }

    pub fn reset_to(&mut self, now: f64, target: u32) -> u32 {
        self.stacks = self.max_stacks.min(target);
        if self.stacks > 0 {
            self.expires_at = now + self.duration;
        }
        self.stacks
    }
}

// ── 6. Spell Shield & Projectile Block (Braum E precedes Banshee's Veil!) ────

#[derive(Debug, Clone, Default)]
pub struct DefenseBlockFSM {
    pub braum_full_block_uses: u32,
    pub braum_wall_until: f64,
    pub braum_wall_reduction: f64,
    pub spell_shield_armed: bool,
    pub spell_shield_until: f64,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum BlockResult {
    NotBlocked,
    BlockedByBraumFullBlock,
    BlockedBySpellShield,
    ReducedByBraumWall,
}

impl DefenseBlockFSM {
    /// Exact Wiki precedence:
    ///   - Dead attacker check MUST happen BEFORE calling this (in world::step)!
    ///   - Braum E full-block intercepts the first projectile WITHOUT spending Banshee's Veil!
    ///   - Non-projectile spells or subsequent projectiles hit Spell Shield next.
    pub fn intercept(&mut self, now: f64, is_projectile: bool, is_spell: bool) -> (BlockResult, f64) {
        if is_projectile && now < self.braum_wall_until - EPS {
            if self.braum_full_block_uses > 0 {
                self.braum_full_block_uses -= 1;
                return (BlockResult::BlockedByBraumFullBlock, 0.0);
            }
            if self.spell_shield_armed && is_spell && now < self.spell_shield_until - EPS {
                self.spell_shield_armed = false;
                return (BlockResult::BlockedBySpellShield, 0.0);
            }
            return (BlockResult::ReducedByBraumWall, 1.0 - self.braum_wall_reduction.clamp(0.0, 1.0));
        }
        if self.spell_shield_armed && is_spell && now < self.spell_shield_until - EPS {
            self.spell_shield_armed = false;
            return (BlockResult::BlockedBySpellShield, 0.0);
        }
        (BlockResult::NotBlocked, 1.0)
    }
}
