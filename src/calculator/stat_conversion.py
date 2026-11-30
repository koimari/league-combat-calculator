from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class BonusHealthConversion:
    source: str
    attack_damage_ratio: float
