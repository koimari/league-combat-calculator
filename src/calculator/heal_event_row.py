from __future__ import annotations

from collections.abc import Mapping
from functools import partial
from typing import Any

from .event_row_field import optional_field, required_field

__all__ = ["HEAL_REQUIRED_FIELDS", "healed_amount", "healed_category", "healed_source", "healed_time"]

HEAL_REQUIRED_FIELDS = ("time", "amount", "source")

_required = partial(required_field, kind="heal event", stamper="every walk that authors one")


def healed_time(event: Mapping[str, Any]) -> float:
    return float(_required(event, "time"))


def healed_amount(event: Mapping[str, Any]) -> float:
    return float(_required(event, "amount"))


def healed_source(event: Mapping[str, Any]) -> str:
    return str(_required(event, "source"))


def healed_category(event: Mapping[str, Any]) -> str | None:
    return optional_field(event, "healing_category", str)
