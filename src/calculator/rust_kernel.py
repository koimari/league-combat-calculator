"""Zero-dependency ctypes bridge to the canonical Rust combat kernel (`liblcc_kernel`)."""

from __future__ import annotations

import ctypes
import platform
from collections.abc import Sequence
from pathlib import Path
from typing import Any


class _ItemDesc(ctypes.Structure):
    _fields_ = [
        ("can_compile", ctypes.c_int32),
        ("flags", ctypes.c_uint32),
        ("ad", ctypes.c_double),
        ("ap", ctypes.c_double),
        ("hp", ctypes.c_double),
        ("mana", ctypes.c_double),
        ("armor", ctypes.c_double),
        ("mr", ctypes.c_double),
        ("ah", ctypes.c_double),
        ("as_pct", ctypes.c_double),
        ("crit", ctypes.c_double),
        ("lethality", ctypes.c_double),
        ("armor_pen_pct", ctypes.c_double),
        ("flat_mpen", ctypes.c_double),
        ("mpen_pct", ctypes.c_double),
        ("mana_regen_pct", ctypes.c_double),
        ("ap_mult", ctypes.c_double),
        ("bmana_to_ap", ctypes.c_double),
        ("bhp_to_ap", ctypes.c_double),
        ("mmana_to_ad", ctypes.c_double),
        ("bhp_to_ad", ctypes.c_double),
        ("base_ad_to_ad", ctypes.c_double),
        ("bmana_to_hp", ctypes.c_double),
        ("item_bhp_mult", ctypes.c_double),
        ("flat_bonus_ap", ctypes.c_double),
        ("flat_bonus_hp", ctypes.c_double),
        ("flat_bonus_mana", ctypes.c_double),
        ("ap_per_mr_unit", ctypes.c_double),
        ("mr_unit_thresh", ctypes.c_double),
        ("blackfire_ap_amp", ctypes.c_double),
        ("whole_total_amp", ctypes.c_double),
        ("p1", ctypes.c_double),
        ("p2", ctypes.c_double),
        ("p3", ctypes.c_double),
        ("p4", ctypes.c_double),
        ("gold", ctypes.c_int32),
        ("is_complete", ctypes.c_int32),
    ]


class _AbilityPartDesc(ctypes.Structure):
    _fields_ = [
        ("slot_idx", ctypes.c_int32),
        ("dmg_type", ctypes.c_int32),
        ("is_ult", ctypes.c_int32),
        ("is_ability", ctypes.c_int32),
        ("hit_count", ctypes.c_int32),
        ("time", ctypes.c_double),
        ("base", ctypes.c_double),
        ("c_ap", ctypes.c_double),
        ("c_ad", ctypes.c_double),
        ("c_bad", ctypes.c_double),
        ("c_hp", ctypes.c_double),
        ("c_bhp", ctypes.c_double),
        ("c_mana", ctypes.c_double),
        ("c_bmana", ctypes.c_double),
        ("c_armor", ctypes.c_double),
        ("c_mr", ctypes.c_double),
        ("c_leth", ctypes.c_double),
        ("c_crit", ctypes.c_double),
    ]


class _OneRotCfg(ctypes.Structure):
    _fields_ = [
        ("level", ctypes.c_int32),
        ("is_melee", ctypes.c_int32),
        ("takes_item_mana", ctypes.c_int32),
        ("hp_to_ad_conv", ctypes.c_double),
        ("fight_duration", ctypes.c_double),
        ("target_hp", ctypes.c_double),
        ("target_armor", ctypes.c_double),
        ("target_mr", ctypes.c_double),
        ("base_ad", ctypes.c_double),
        ("base_ap", ctypes.c_double),
        ("base_hp", ctypes.c_double),
        ("base_mana", ctypes.c_double),
        ("base_armor", ctypes.c_double),
        ("base_mr", ctypes.c_double),
        ("base_ah", ctypes.c_double),
        ("base_as_pct", ctypes.c_double),
        ("base_crit", ctypes.c_double),
        ("base_leth", ctypes.c_double),
        ("base_mpen", ctypes.c_double),
        ("base_mana_regen_pct", ctypes.c_double),
        ("base_armor_pen_pct", ctypes.c_double),
        ("base_mpen_pct", ctypes.c_double),
        ("n_cast_slots", ctypes.c_int32),
        ("muramana_procs", ctypes.c_int32),
        ("damaging_ability_hits", ctypes.c_int32),
        ("r_cast_instances", ctypes.c_int32),
        ("has_ult", ctypes.c_int32),
        ("has_hard_cc", ctypes.c_int32),
        ("dot_tail", ctypes.c_double),
    ]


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
        lib.lcc_one_rot_create.argtypes = (
            ctypes.POINTER(_OneRotCfg),
            ctypes.POINTER(_AbilityPartDesc),
            ctypes.c_size_t,
            ctypes.POINTER(_ItemDesc),
            ctypes.c_size_t,
        )
        lib.lcc_one_rot_create.restype = ctypes.c_void_p
        lib.lcc_one_rot_free.argtypes = (ctypes.c_void_p,)
        lib.lcc_one_rot_free.restype = None
        lib.lcc_one_rot_eval.argtypes = (ctypes.c_void_p, ctypes.POINTER(ctypes.c_int32), ctypes.c_size_t, ctypes.POINTER(ctypes.c_double))
        lib.lcc_one_rot_eval.restype = ctypes.c_int32
        return lib
    return None


_LIB: ctypes.CDLL | None = _load_library()


def is_available() -> bool:
    return _LIB is not None


class RustOneRotCtx:
    """RAII handle owning a heap-allocated Rust `OneRotCtx`."""

    __slots__ = ("_ptr", "_lib", "_idx_buf", "_out_val")

    def __init__(self, lib: ctypes.CDLL, ptr: int) -> None:
        self._lib = lib
        self._ptr = ptr
        self._idx_buf = (ctypes.c_int32 * 8)()
        self._out_val = ctypes.c_double(0.0)

    def eval_indices(self, idxs: Sequence[int]) -> float | None:
        if not self._ptr:
            return None
        n = len(idxs)
        if n > len(self._idx_buf):
            self._idx_buf = (ctypes.c_int32 * n)()
        buf = self._idx_buf
        for i, val in enumerate(idxs):
            buf[i] = val
        ok = self._lib.lcc_one_rot_eval(self._ptr, buf, n, ctypes.byref(self._out_val))
        if ok:
            return float(self._out_val.value)
        return None

    def __del__(self) -> None:
        if self._ptr:
            ptr = self._ptr
            self._ptr = 0
            self._lib.lcc_one_rot_free(ptr)


def create_one_rot_ctx(cfg_tuple: Sequence[Any], parts_rows: Sequence[Sequence[Any]], items_rows: Sequence[Sequence[Any]]) -> RustOneRotCtx:
    if _LIB is None:
        raise RuntimeError("Rust combat kernel library (liblcc_kernel) is not built")
    cfg = _OneRotCfg(*cfg_tuple)
    n_parts = len(parts_rows)
    n_items = len(items_rows)
    parts_arr = (_AbilityPartDesc * n_parts)(*(_AbilityPartDesc(*r) for r in parts_rows))
    items_arr = (_ItemDesc * n_items)(*(_ItemDesc(*r) for r in items_rows))
    ptr = _LIB.lcc_one_rot_create(ctypes.byref(cfg), parts_arr, n_parts, items_arr, n_items)
    if not ptr:
        raise RuntimeError("lcc_one_rot_create returned NULL")
    return RustOneRotCtx(_LIB, ptr)


def eval_one_rot(ctx: RustOneRotCtx, idxs: Sequence[int]) -> float | None:
    return ctx.eval_indices(idxs)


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
