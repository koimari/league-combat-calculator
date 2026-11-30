from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from .slot_extract import extract_cooldown, extract_value
from .slot_control import extract_recharge

_STOCK_SENTENCE = re.compile(r"stocks?\b[^.]*?up to a maximum of (\d+)", re.IGNORECASE)
_MAX_CHARGE_ROW = "maximum charges"


@dataclass(frozen=True)
class ChargeRule:
    why: str
    charges: int | None = None
    authored_cadence: bool = False

    def __post_init__(self) -> None:
        if not self.why.strip():
            raise ValueError("ChargeRule must carry its review in why")
        if self.charges is not None and self.charges < 1:
            raise ValueError(f"ChargeRule charges must be at least 1, got {self.charges}")


def _slot_prose(ability_json: Mapping[str, Any]) -> str:
    parts: list[str] = []
    for key in ("notes", "blurb"):
        text = ability_json.get(key)
        if text:
            parts.append(str(text))
    for effect in _rows(ability_json, "effects"):
        description = effect.get("description")
        if description:
            parts.append(str(description))
    return " ".join(parts)


def _rows(payload: Mapping[str, Any], key: str) -> tuple[Any, ...]:
    rows = payload.get(key)
    return tuple(rows) if rows else ()


def _cached_stock(ability_json: Mapping[str, Any], rank: int) -> int | None:
    for effect in _rows(ability_json, "effects"):
        for leveling in _rows(effect, "leveling"):
            attribute = leveling.get("attribute")
            if attribute is None:
                continue
            attribute = str(attribute).strip()
            if attribute.lower() == _MAX_CHARGE_ROW:
                return int(extract_value(ability_json, attribute, rank))
    match = _STOCK_SENTENCE.search(_slot_prose(ability_json))
    return int(match.group(1)) if match else None


def stamp_charge_cadence(
    entry: dict[str, Any],
    ability_json: Mapping[str, Any] | None,
    rule: ChargeRule | None,
    *,
    champion_name: str,
    slot: str,
    rank: int,
    level: int,
) -> None:
    ability = dict(ability_json) if ability_json else {}
    if not _rows(ability, "rechargeRate"):
        if rule is not None:
            raise ValueError(f"{champion_name} {slot}: ChargeRule declared for a slot whose " "cached ability carries no rechargeRate")
        return
    if "cooldown" not in entry:
        return
    recharge = extract_recharge(ability, rank, level=level)
    between = extract_cooldown(ability, rank, level=level)
    if rule is None:
        priced = float(entry["cooldown"])
        raise ValueError(
            f"{champion_name} {slot} is a charge ability and declares no "
            f"ChargeRule: its cached rechargeRate is {recharge:g}s and the "
            f"cached cooldown, {between:g}s, is the gap between two banked "
            f"casts, not the time to bank one (the slot prices {priced:g}s "
            "today). Declaring the rule prices the cached recharge and the "
            "cached stock; charges and authored_cadence are how a module "
            "keeps a number of its own, and why says which and for what."
        )
    if not rule.authored_cadence:
        entry["cooldown"] = recharge
    entry["charge_between_casts"] = between
    charges = rule.charges if rule.charges is not None else _cached_stock(ability, rank)
    if charges is None:
        raise ValueError(
            f"{champion_name} {slot}: the cache states no charge stock — no "
            "'Maximum charges' leveling row and no stocking sentence — so the "
            "module's ChargeRule must carry the reviewed count in charges"
        )
    if charges > 1:
        entry["charge_pool"] = charges
