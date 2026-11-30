from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Literal

from .delivery_classes import action_flag
from .delivery_facts import PacketFacts
from .state_timeline import SourceReceipt


@dataclass(frozen=True, slots=True)
class UseBudget:
    action_mode: str
    uses: int | None = None
    consume: Literal["first_eligible", "each_eligible", "per_cast"] = "first_eligible"
    source: SourceReceipt | None = None

    def __post_init__(self) -> None:
        if self.uses is not None and self.uses < 1:
            raise ValueError(f"UseBudget for {self.action_mode!r}: uses must be >= 1 or " f"None (unlimited), got {self.uses!r}")
        if self.consume not in ("first_eligible", "each_eligible", "per_cast"):
            raise ValueError(f"UseBudget for {self.action_mode!r}: unknown consume policy " f"{self.consume!r}")

    def initial_remaining(self) -> int | None:
        return self.uses

    def public_receipt(self) -> dict[str, Any]:
        return {
            "action_mode": self.action_mode,
            "uses": self.uses,
            "consume": self.consume,
            "source": self.source.public() if self.source is not None else None,
        }


@dataclass(frozen=True, slots=True)
class FullBlockRule:
    mode: Literal["none", "first", "all"] = "none"
    blocks_true_damage: bool = False
    source: SourceReceipt | None = None

    def __post_init__(self) -> None:
        if self.mode not in ("none", "first", "all"):
            raise ValueError(f"FullBlockRule: unknown mode {self.mode!r} " "(must be 'none', 'first', or 'all')")

    def public_receipt(self) -> dict[str, Any]:
        return {
            "mode": self.mode,
            "blocks_true_damage": self.blocks_true_damage,
            "source": self.source.public() if self.source is not None else None,
        }


@dataclass(frozen=True, slots=True)
class DestructionRule:
    enabled: bool = False
    source: SourceReceipt | None = None

    def public_receipt(self) -> dict[str, Any]:
        return {"enabled": self.enabled, "source": self.source.public() if self.source is not None else None}


@dataclass(frozen=True, slots=True)
class ReductionRule:
    later_hit_reduction: float = 0.0
    area_damage_reduction: float = 0.0
    applies_to_true_damage: bool = False
    source: SourceReceipt | None = None

    def reduction_for(self, action: PacketFacts) -> float:
        if self.area_damage_reduction > 0.0 and action_flag(action, "area_damage"):
            return self.area_damage_reduction
        return self.later_hit_reduction

    def public_receipt(self) -> dict[str, Any]:
        return {
            "later_hit_reduction": round(self.later_hit_reduction, 6),
            "area_damage_reduction": round(self.area_damage_reduction, 6),
            "applies_to_true_damage": self.applies_to_true_damage,
            "source": self.source.public() if self.source is not None else None,
        }


@dataclass(frozen=True, slots=True)
class DefenseComposition:
    full_block: FullBlockRule = FullBlockRule()
    full_block_uses: UseBudget | None = None
    destroy: DestructionRule = DestructionRule()
    reduction: ReductionRule = ReductionRule()

    def public_receipt(self) -> dict[str, Any]:
        return {
            "full_block": self.full_block.public_receipt(),
            "full_block_uses": (self.full_block_uses.public_receipt() if self.full_block_uses is not None else None),
            "destroy": self.destroy.public_receipt(),
            "reduction": self.reduction.public_receipt(),
        }


def initial_full_block_uses(composition: DefenseComposition) -> int | None:
    if composition.full_block_uses is None:
        return None
    return composition.full_block_uses.initial_remaining()
