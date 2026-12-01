"""Zero-dependency ctypes bridge to the canonical Rust combat kernel (`liblcc_kernel`)."""

from __future__ import annotations

import ctypes
import platform
from pathlib import Path


def _lib_candidates() -> tuple[Path, Path]:
    sys_name = platform.system()
    if sys_name == "Darwin":
        name = "liblcc_kernel.dylib"
    elif sys_name == "Windows":
        name = "lcc_kernel.dll"
    else:
        name = "liblcc_kernel.so"
    here = Path(__file__).resolve().parent
    return (here / name, here.parent.parent / "kernel" / "target" / "release" / name)


def _load_library() -> ctypes.CDLL | None:
    for path in _lib_candidates():
        if not path.is_file():
            continue
        try:
            lib = ctypes.CDLL(str(path))
        except OSError:
            continue
        lib.lcc_resist_multiplier.argtypes = (ctypes.c_double,)
        lib.lcc_resist_multiplier.restype = ctypes.c_double
        lib.lcc_apply_resistance.argtypes = (ctypes.c_double, ctypes.c_double)
        lib.lcc_apply_resistance.restype = ctypes.c_double
        lib.lcc_effective_resistance.argtypes = (
            ctypes.c_double,
            ctypes.c_int32,
            ctypes.c_double,
            ctypes.c_double,
            ctypes.c_double,
            ctypes.c_double,
            ctypes.c_double,
            ctypes.c_double,
        )
        lib.lcc_effective_resistance.restype = ctypes.c_double
        lib.lcc_mitigate_damage.argtypes = (
            ctypes.c_double,
            ctypes.c_uint8,
            ctypes.c_double,
            ctypes.c_double,
            ctypes.c_double,
            ctypes.c_double,
        )
        lib.lcc_mitigate_damage.restype = ctypes.c_double
        lib.lcc_critical_strike_damage.argtypes = (ctypes.c_double, ctypes.c_uint8, ctypes.c_double, ctypes.c_double)
        lib.lcc_critical_strike_damage.restype = ctypes.c_double
        lib.lcc_combine_multiplicative.argtypes = (ctypes.c_double, ctypes.c_double)
        lib.lcc_combine_multiplicative.restype = ctypes.c_double
        lib.lcc_stat_growth.argtypes = (ctypes.c_double, ctypes.c_double, ctypes.c_uint32)
        lib.lcc_stat_growth.restype = ctypes.c_double
        lib.lcc_attack_speed.argtypes = (ctypes.c_double, ctypes.c_double, ctypes.c_double, ctypes.c_double)
        lib.lcc_attack_speed.restype = ctypes.c_double
        lib.lcc_effective_cooldown.argtypes = (ctypes.c_double, ctypes.c_double)
        lib.lcc_effective_cooldown.restype = ctypes.c_double
        lib.lcc_resolve_move_speed.argtypes = (ctypes.c_double, ctypes.c_double)
        lib.lcc_resolve_move_speed.restype = ctypes.c_double
        return lib
    return None


_LIB: ctypes.CDLL | None = _load_library()


def is_available() -> bool:
    return _LIB is not None


def _require_lib() -> ctypes.CDLL:
    if _LIB is None:
        raise RuntimeError("Rust combat kernel library (liblcc_kernel) is not built")
    return _LIB


def resist_multiplier(resistance: float) -> float:
    return float(_require_lib().lcc_resist_multiplier(resistance))


def apply_resistance(raw_damage: float, resistance: float) -> float:
    return float(_require_lib().lcc_apply_resistance(raw_damage, resistance))


def effective_resistance(
    opening_res: float,
    bonus_res: float | None,
    flat_reduction: float,
    pct_reduction: float,
    pct_pen: float,
    pct_bonus_pen: float,
    flat_pen: float,
) -> float:
    has_bonus = 1 if bonus_res is not None else 0
    bonus_val = bonus_res if bonus_res is not None else 0.0
    return float(
        _require_lib().lcc_effective_resistance(
            opening_res, has_bonus, bonus_val, flat_reduction, pct_reduction, pct_pen, pct_bonus_pen, flat_pen
        )
    )


def stat_growth(base: float, growth: float, level: int) -> float:
    return float(_require_lib().lcc_stat_growth(base, growth, level))


def resolve_move_speed(flat_ms: float, percent_ms: float) -> float:
    return float(_require_lib().lcc_resolve_move_speed(flat_ms, percent_ms))


def effective_cooldown(base_cd: float, ability_haste: float) -> float:
    return float(_require_lib().lcc_effective_cooldown(base_cd, ability_haste))
