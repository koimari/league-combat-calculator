from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any

from ...ability_atoms import ability_field
from ...resistance import apply_magic_penetration, reduce_resistance
from ..resists import Resists

def _ability_mr(resists: Resists, vile_decay_stacks: int) -> float:
    if resists.mr_shred is None or vile_decay_stacks <= 0:
        return resists.effective_mr
    base = resists.reduced_mr if resists.ult_cast else resists.base_mr
    reduced = reduce_resistance(base, resists.mr_shred.reduction_percent(vile_decay_stacks),)
    return apply_magic_penetration(max(reduced, min(0.0, base)), resists.magic_pen_flat, resists.effective_magic_pen_percent,)

def _debuff_coverage(cast_times: Sequence[float], duration: float, fight_duration: float,) -> float:
    if duration <= 0 or fight_duration <= 0:
        return 1.0
    windows = sorted((start, min(start + duration, fight_duration)) for start in cast_times if start < fight_duration)
    covered = 0.0
    open_start = open_end = 0.0
    for start, end in windows:
        if open_end == 0.0 or start > open_end:
            covered += open_end - open_start
            open_start, open_end = start, end
        else:
            open_end = max(open_end, end)
    covered += open_end - open_start
    return min(1.0, covered / fight_duration)

def _apply_target_shred(resists: Resists, debuff: dict[str, Any], fraction: float = 1.0,) -> None:
    armor_pct = ability_field(debuff, "armor_reduction_percent", form="target_debuff")
    armor_flat = (ability_field(debuff, "armor_reduction_flat", form="target_debuff") * fraction)
    if armor_pct or armor_flat:
        resists.shred_armor(armor_pct * fraction, armor_flat)
    mr_pct = ability_field(debuff, "mr_reduction_percent", form="target_debuff")
    mr_flat = (ability_field(debuff, "mr_reduction_flat", form="target_debuff") * fraction)
    if mr_pct or mr_flat:
        resists.shred_mr(mr_pct * fraction, mr_flat)

@dataclass
class _ShredRamp:
    resists: Resists
    debuff: dict[str, Any]
    stacks: int
    ability_mr: Callable[[], float]
    fired: int = 0

    def stage(self, current_mr: float) -> float:
        if self.fired >= self.stacks:
            return current_mr
        self.fired += 1
        _apply_target_shred(self.resists, self.debuff, 1.0 / self.stacks)
        return self.ability_mr()

    def apply_remainder(self, coverage: float = 1.0) -> None:
        _apply_target_shred(self.resists, self.debuff, coverage - self.fired / self.stacks)

@dataclass
class _ThresholdShred:
    resists: Resists
    debuff: dict[str, Any]
    threshold_hits: int
    fired: bool = False

    def stage(self, current_mr: float) -> float:
        if not self.fired:
            self._hits += 1
            if self._hits >= self.threshold_hits:
                self.fired = True
                _apply_target_shred(self.resists, self.debuff)
        return self.resists.effective_mr

    def apply_remainder(self, coverage: float = 1.0) -> None:
        pass

    _hits: int = 0

def _make_shred_ramp(resists: Resists, ability_info: dict[str, Any], vile_decay_stacks: int,) -> _ShredRamp | _ThresholdShred | None:
    debuff = ability_info.get("target_debuff")
    threshold_hits = (int(ability_field(debuff, "threshold_hits", form="target_debuff")) if debuff else 0)
    if threshold_hits > 0:
        if debuff.get("stacks"):
            raise ValueError(f"{ability_field(ability_info, 'name')!r}: target_debuff cannot " "declare both threshold_hits and stacks")
        return _ThresholdShred(resists=resists, debuff=debuff, threshold_hits=threshold_hits,)
    stacks = int(ability_field(debuff, "stacks", form="target_debuff")) if debuff else 0
    if stacks <= 0:
        return None
    if debuff.get("armor_reduction_percent") or debuff.get("mr_reduction_percent"):
        raise ValueError(
            f"{ability_field(ability_info, 'name')!r}: a ramped target_debuff must "
            "reduce resistances by a FLAT amount — percent stages compound "
            "multiplicatively and cannot be split into equal shares"
        )
    return _ShredRamp(resists=resists, debuff=debuff, stacks=stacks, ability_mr=lambda: _ability_mr(resists, vile_decay_stacks),)
