"""Single-home League Wiki resistance math delegating to the canonical Rust kernel."""

from __future__ import annotations

from . import rust_kernel


def apply_resistance(raw_damage: float, resistance: float) -> float:
    return rust_kernel.apply_resistance(raw_damage, resistance)


def reduce_resistance(resistance: float, reduction_percent: float = 0.0, reduction_flat: float = 0.0) -> float:
    return rust_kernel.effective_resistance(resistance, None, reduction_flat, reduction_percent / 100.0, 0.0, 0.0, 0.0)


def apply_magic_penetration(target_magic_resistance: float, flat_penetration: float, percent_penetration: float) -> float:
    return rust_kernel.effective_resistance(target_magic_resistance, None, 0.0, 0.0, percent_penetration, 0.0, flat_penetration)


def apply_armor_penetration(
    target_armor: float,
    flat_penetration: float,
    percent_penetration: float,
    percent_bonus_penetration: float = 0.0,
    *,
    bonus_armor: float | None = None,
) -> float:
    return rust_kernel.effective_resistance(
        target_armor, bonus_armor, 0.0, 0.0, percent_penetration, percent_bonus_penetration, flat_penetration
    )


def rescale_mitigated(mitigated: float, met: float, meets: float) -> float:
    return mitigated * (rust_kernel.resist_multiplier(meets) / rust_kernel.resist_multiplier(met))
