from collections.abc import Callable
from dataclasses import dataclass, field
from enum import Enum
from typing import Any


class DamageClass(Enum):
    MAGIC = "magic"
    PHYSICAL = "physical"
    TRUE = "true"

    @classmethod
    def named(cls, damage_type: str) -> "DamageClass | None":
        return _DAMAGE_CLASSES.get(damage_type)

    @property
    def is_mitigable(self) -> bool:
        return self in _MITIGATING_RESISTANCE

    @property
    def resistance_name(self) -> str:
        name = _MITIGATING_RESISTANCE.get(self)
        if name is None:
            raise KeyError(f"{self.value!r} damage meets no resistance, so it has no " "resistance name")
        return name

    def resistance_term(self, *, armor: float | None, magic_resistance: float | None) -> float | None:
        if self is DamageClass.PHYSICAL:
            return armor
        return magic_resistance if self is DamageClass.MAGIC else None


class AttackClass(Enum):
    BASIC_ATTACK = "basic_attack"
    ABILITY = "ability"
    OTHER = "other"


class Disposition(Enum):
    MEASURED = "MEASURED"
    STRUCTURAL_ZERO = "STRUCTURAL_ZERO"
    WITHHELD = "WITHHELD"
    STARVED = "STARVED"


@dataclass(frozen=True, slots=True)
class ZeroPolicy:
    disposition: Disposition
    reason: str

    def __post_init__(self) -> None:
        if not self.reason.strip():
            raise ValueError("zero_policy needs a reason")


class Authority(Enum):
    PAIR_ONLY = "PAIR_ONLY"
    SPLIT = "SPLIT"
    COUPLED_AUTHORITATIVE = "COUPLED_AUTHORITATIVE"
    COUPLED_AUTHORITATIVE_WITH_PAIR_PREVIEW = "COUPLED_AUTHORITATIVE_WITH_PAIR_PREVIEW"
    COUPLED_ONLY = "COUPLED_ONLY"


_DAMAGE_CLASSES = {member.value: member for member in DamageClass}

_MITIGATING_RESISTANCE = {DamageClass.PHYSICAL: "armor", DamageClass.MAGIC: "magic_resistance"}

_PART_DAMAGE_TYPES = frozenset(_DAMAGE_CLASSES)


def part_damage_types() -> frozenset[str]:
    return _PART_DAMAGE_TYPES


@dataclass(frozen=True)
class DamagePart:
    damage_type: str
    amount: float = 0.0
    count: int = 1
    hp_scaled_damage: Callable[[float], float] | None = None
    stack_scaled_damage: Callable[[int], float] | None = None
    crit_effectiveness: float = 0.0
    basic_damage: bool = False
    bonus_ad_ratio: float = 0.0
    dot_stack_scaled: bool = False
    time_offset: float | None = None
    hit_interval: float | None = None
    cc_kind: str | None = None
    zero_policy: "ZeroPolicy | None" = field(default=None, compare=False)
    cc_duration: float = 0.0
    skillshot: bool = False
    control_source_atoms: tuple[dict[str, Any], ...] = ()

    def __post_init__(self) -> None:
        if self.damage_type not in part_damage_types():
            raise ValueError(f"DamagePart damage_type must be one of " f"{sorted(part_damage_types())}, got {self.damage_type!r}")
        if self.time_offset is not None and self.time_offset < 0:
            raise ValueError("DamagePart time_offset cannot be negative")
        if self.hit_interval is not None and self.hit_interval < 0:
            raise ValueError("DamagePart hit_interval cannot be negative")
        if self.cc_duration < 0:
            raise ValueError("DamagePart cc_duration cannot be negative")

    def __repr__(self) -> str:
        hp_scaled = "yes" if self.hp_scaled_damage is not None else "no"
        extras = ", basic_damage=yes" if self.basic_damage else ""
        if self.bonus_ad_ratio:
            extras += f", bonus_ad_ratio={self.bonus_ad_ratio}"
        if self.dot_stack_scaled:
            extras += ", dot_stack_scaled=yes"
        if self.time_offset is not None:
            extras += f", time_offset={self.time_offset}"
        if self.hit_interval is not None:
            extras += f", hit_interval={self.hit_interval}"
        if self.cc_kind is not None:
            extras += f", cc_kind={self.cc_kind!r}"
        if self.cc_duration:
            extras += f", cc_duration={self.cc_duration}"
        if self.skillshot:
            extras += ", skillshot=yes"
        if self.control_source_atoms:
            extras += ", control_source_atoms=yes"
        return (
            f"DamagePart({self.damage_type}, amount={self.amount}, "
            f"count={self.count}, hp_scaled={hp_scaled}, "
            f"crit_effectiveness={self.crit_effectiveness}{extras})"
        )
