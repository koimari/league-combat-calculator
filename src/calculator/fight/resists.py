from dataclasses import dataclass, field

from ..ability_spec import DamageClass
from ..interpreters import resistance_shred
from ..resistance import apply_armor_penetration, apply_magic_penetration, apply_resistance, reduce_resistance


@dataclass
class Resists:
    magic_pen_flat: float
    magic_pen_percent: float
    armor_pen_percent: float
    flat_armor_pen: float
    has_terminus: bool
    terminus_stat_pen: float
    terminus_avg_pen: float
    target_armor: float
    base_mr: float
    reduced_mr: float
    malignance_mr_reduction: float
    bc_reduction: float
    mr_shred: "resistance_shred.ShredSlot | None"
    armor_pen_bonus_percent: float = 0.0
    target_bonus_armor: float | None = None
    physical_damage_flat_reduction: float = 0.0
    physical_damage_flat_reduction_cap: float = 0.0
    effective_armor_pen_percent: float = 0.0
    effective_magic_pen_percent: float = 0.0
    reduced_armor: float = 0.0
    effective_armor: float = 0.0
    effective_mr_pre_ult: float = 0.0
    effective_mr_post_ult: float = 0.0
    effective_mr: float = 0.0
    ult_cast: bool = False
    shred_stacks: int = 0
    opening_armor: float = field(init=False)
    opening_mr: float = field(init=False)
    shredded_targets: list[tuple[float, float]] = field(init=False, default_factory=list)

    def __post_init__(self) -> None:
        self.opening_armor = self.target_armor
        self.opening_mr = self.base_mr

    def mark_ult_cast(self) -> None:
        self.ult_cast = True
        self._select_mr()

    def apply_shred_stacks(self, stacks: int) -> None:
        self.shred_stacks = stacks
        self._select_mr()

    def _select_mr(self) -> None:
        if self.mr_shred is None or self.shred_stacks <= 0:
            self.effective_mr = self.effective_mr_post_ult if self.ult_cast else self.effective_mr_pre_ult
            return
        base = self.reduced_mr if self.ult_cast else self.base_mr
        stacked = max(reduce_resistance(base, self.mr_shred.reduction_percent(self.shred_stacks)), min(0.0, base))
        self.effective_mr = apply_magic_penetration(stacked, self.magic_pen_flat, self.effective_magic_pen_percent)

    def _served_pen(self, stat_pen: float) -> float:
        if not self.has_terminus:
            return stat_pen
        if self.terminus_stat_pen >= 1.0:
            stripped = 0.0
        else:
            stripped = max(0.0, 1.0 - (1.0 - stat_pen) / (1.0 - self.terminus_stat_pen))
        if self.terminus_avg_pen <= 0:
            return stripped
        return 1.0 - (1.0 - stripped) * (1.0 - self.terminus_avg_pen)

    def resolve(self) -> None:
        self.resolve_magic()
        self._resolve_mr_from_target()
        self.resolve_armor()

    def resolve_magic(self) -> None:
        self.effective_magic_pen_percent = self._served_pen(self.magic_pen_percent)
        self.effective_mr_pre_ult = apply_magic_penetration(self.base_mr, self.magic_pen_flat, self.effective_magic_pen_percent)
        self.effective_mr_post_ult = apply_magic_penetration(self.reduced_mr, self.magic_pen_flat, self.effective_magic_pen_percent)
        self._select_mr()

    def resolve_armor(self) -> None:
        self.effective_armor_pen_percent = self._served_pen(self.armor_pen_percent)
        self._resolve_armor_from_target()

    def scaled_bonus_armor(self) -> float | None:
        if self.target_bonus_armor is None:
            return None
        if self.reduced_armor <= 0.0:
            return 0.0
        if self.opening_armor > 0.0:
            return self.target_bonus_armor * (self.reduced_armor / self.opening_armor)
        return self.target_bonus_armor

    def _resolve_armor_from_target(self) -> None:
        self.reduced_armor = reduce_resistance(self.target_armor, self.bc_reduction * 100.0)
        self.effective_armor = apply_armor_penetration(
            self.reduced_armor,
            self.flat_armor_pen,
            self.effective_armor_pen_percent,
            self.armor_pen_bonus_percent,
            bonus_armor=self.scaled_bonus_armor(),
        )

    def _resolve_mr_from_target(self) -> None:
        self.reduced_mr = reduce_resistance(self.base_mr, reduction_flat=self.malignance_mr_reduction)
        self.effective_mr_pre_ult = apply_magic_penetration(self.base_mr, self.magic_pen_flat, self.effective_magic_pen_percent)
        self.effective_mr_post_ult = apply_magic_penetration(self.reduced_mr, self.magic_pen_flat, self.effective_magic_pen_percent)
        self._select_mr()

    def shred_armor(self, reduction_percent: float = 0.0, reduction_flat: float = 0.0) -> None:
        self.target_armor = reduce_resistance(self.target_armor, reduction_percent, reduction_flat)
        self.shredded_targets.append((self.target_armor, self.base_mr))
        self._resolve_armor_from_target()

    def shred_mr(self, reduction_percent: float = 0.0, reduction_flat: float = 0.0) -> None:
        self.base_mr = reduce_resistance(self.base_mr, reduction_percent, reduction_flat)
        self.shredded_targets.append((self.target_armor, self.base_mr))
        self._resolve_mr_from_target()


def _mitigate(raw_damage: float, damage_type: str, resists: Resists, magic_amp: float, *, ability_mr: float | None = None) -> float:
    damage_class = DamageClass.named(damage_type)
    if damage_class is DamageClass.MAGIC:
        mr = resists.effective_mr if ability_mr is None else ability_mr
        return apply_resistance(raw_damage, mr) * magic_amp
    if damage_class is DamageClass.PHYSICAL:
        reduced_raw = _apply_physical_damage_reduction(raw_damage, resists)
        return apply_resistance(reduced_raw, resists.effective_armor)
    return raw_damage


def _resistance_met_fields(damage_type: str, resists: Resists, *, ability_mr: float | None = None) -> dict[str, float]:
    damage_class = DamageClass.named(damage_type)
    met = (
        None
        if damage_class is None
        else damage_class.resistance_term(
            armor=resists.effective_armor, magic_resistance=(resists.effective_mr if ability_mr is None else ability_mr)
        )
    )
    return {} if met is None else {"resistance_met": float(met)}


def _apply_physical_damage_reduction(raw_damage: float, resists: Resists) -> float:
    if raw_damage <= 0.0:
        return raw_damage
    flat = float(resists.physical_damage_flat_reduction or 0.0)
    cap = float(resists.physical_damage_flat_reduction_cap or 0.0)
    if flat <= 0.0 or cap <= 0.0:
        return raw_damage
    return max(0.0, raw_damage - min(flat, raw_damage * cap))
