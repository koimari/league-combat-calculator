from __future__ import annotations

import math
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any

from .resource_events import (_EPS, OP_GAIN, OP_SPEND, RESOURCE_KIND_MANA, TIER_RESTORE, ResourceEvent, ResourceReceipt,)

@dataclass(frozen=True, slots=True)
class EnlightenDeclaration:
    restore_percent: float = 20.0
    duration_seconds: float = 3.0
    ticks: int = 3
    source_url: str = "https://wiki.leagueoflegends.com/en-us/Lost_Chapter"
    source_revision_id: int = 3989340
    atom: tuple[str, str] | None = ("stat.mana", "05327ad078be2bde")

    def __post_init__(self) -> None:
        for name, value in (("restore_percent", self.restore_percent), ("duration_seconds", self.duration_seconds),):
            if isinstance(value, bool) or not math.isfinite(float(value)):
                raise ValueError(f"EnlightenDeclaration.{name} must be finite")
            if float(value) <= 0.0:
                raise ValueError(f"EnlightenDeclaration.{name} must be positive")
        if self.ticks < 1:
            raise ValueError(f"EnlightenDeclaration.ticks must be an int >= 1, got {self.ticks!r}")

    def public(self) -> dict[str, Any]:
        row: dict[str, Any] = {
            "restore_percent": self.restore_percent,
            "duration_seconds": self.duration_seconds,
            "ticks": self.ticks,
            "source_url": self.source_url,
            "source_revision_id": self.source_revision_id,
        }
        if self.atom is not None:
            row["atom"] = list(self.atom)
        return row

def enlighten_schedule(
    *,
    level_up_time: float,
    maximum_mana: float,
    declaration: EnlightenDeclaration,
    sequence: int = 0,
    owner: str = "",
) -> tuple[ResourceEvent, ...]:
    if isinstance(level_up_time, bool) or not math.isfinite(float(level_up_time)):
        raise ValueError(f"level_up_time must be finite, got {level_up_time!r}")
    if float(level_up_time) < 0.0:
        raise ValueError(f"level_up_time must be non-negative, got {level_up_time!r}")
    if isinstance(maximum_mana, bool) or not math.isfinite(float(maximum_mana)):
        raise ValueError(f"maximum_mana must be finite, got {maximum_mana!r}")
    if float(maximum_mana) < 0.0:
        raise ValueError(f"maximum_mana must be non-negative, got {maximum_mana!r}")
    per_tick = (float(maximum_mana) * declaration.restore_percent / 100.0 / declaration.ticks)
    step = declaration.duration_seconds / declaration.ticks
    return tuple(
        ResourceEvent(
            owner=owner,
            kind=RESOURCE_KIND_MANA,
            operation=OP_GAIN,
            amount=per_tick,
            time=float(level_up_time) + k * step,
            source="Lost Chapter — Enlighten",
            sequence=int(sequence) + k,
            tier=TIER_RESTORE,
            atoms=tuple((declaration.atom,) if declaration.atom is not None else ()),
            detail={"tick": k, "ticks": declaration.ticks, "level_up_time": float(level_up_time)},
        )
        for k in range(1, declaration.ticks + 1)
    )

@dataclass(frozen=True, slots=True)
class CatalystHealRow:
    time: float
    amount: float
    slot: str
    ordinal: int
    spend_amount: float
    bucket: int

    def public(self) -> dict[str, Any]:
        return {
            "time": round(float(self.time), 6),
            "amount": round(float(self.amount), 6),
            "slot": self.slot,
            "ordinal": int(self.ordinal),
            "spend_amount": round(float(self.spend_amount), 6),
            "per_second_bucket": int(self.bucket),
        }

def catalyst_eternity_heal_schedule(
    receipts: Iterable[ResourceReceipt],
    *,
    heal_ratio: float,
    cap_per_cast: float,
    cap_per_second: float,
) -> tuple[CatalystHealRow, ...]:
    for value, name in ((heal_ratio, "heal_ratio"), (cap_per_cast, "cap_per_cast"), (cap_per_second, "cap_per_second"),):
        if isinstance(value, bool) or not math.isfinite(float(value)):
            raise ValueError(f"catalyst_eternity_heal_schedule {name} must be a finite " f"number, got {value!r}")
        if float(value) < 0.0:
            raise ValueError(f"catalyst_eternity_heal_schedule {name} must be non-negative, " f"got {value!r}")
    rows: list[CatalystHealRow] = []
    healed_by_second: dict[int, float] = {}
    for receipt in receipts:
        if receipt.operation != OP_SPEND or not receipt.accepted:
            continue
        if receipt.amount <= 0.0:
            continue
        detail = receipt.detail if isinstance(receipt.detail, Mapping) else {}
        slot = str(detail.get("slot", ""))
        if not slot:
            continue
        bucket = math.floor(receipt.time + _EPS)
        remaining = max(0.0, cap_per_second - healed_by_second.get(bucket, 0.0))
        amount = min(cap_per_cast, heal_ratio * receipt.amount, remaining)
        if amount <= 0.0:
            continue
        healed_by_second[bucket] = healed_by_second.get(bucket, 0.0) + amount
        rows.append(
            CatalystHealRow(
                time=receipt.time,
                amount=amount,
                slot=slot,
                ordinal=int(detail.get("ordinal", 1)),
                spend_amount=receipt.amount,
                bucket=bucket,
            )
        )
    return tuple(rows)
