"""Single-home League Wiki stat formulas delegating to the canonical Rust kernel."""

from __future__ import annotations

from . import rust_kernel

MAX_LEVEL = 20
ATTACK_SPEED_CAP = 3.003


def growth_multiplier(level: int) -> float:
    if level < 1 or level > MAX_LEVEL:
        raise ValueError(f"Level must be between 1 and {MAX_LEVEL}, got {level}")
    return 0.7025 + 0.0175 * (level - 1)


def growth_stat(base: float, growth: float, level: int) -> float:
    if level < 1 or level > MAX_LEVEL:
        raise ValueError(f"Level must be between 1 and {MAX_LEVEL}, got {level}")
    return rust_kernel.stat_growth(base, growth, level)


def calculate_attack_speed(base_attack_speed: float, attack_speed_ratio: float, bonus_percent: float) -> float:
    return base_attack_speed + attack_speed_ratio * (bonus_percent / 100.0)


def resolve_move_speed(flat_total: float, percent_total: float) -> float:
    return rust_kernel.resolve_move_speed(flat_total, percent_total)


def apply_movement_speed_soft_caps(raw_speed: float) -> float:
    return rust_kernel.resolve_move_speed(raw_speed, 0.0)


def effective_cooldown(base_cooldown: float, ability_haste: float) -> float:
    return rust_kernel.effective_cooldown(base_cooldown, ability_haste)
