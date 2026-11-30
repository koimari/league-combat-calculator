from __future__ import annotations

from collections.abc import Mapping
from functools import partial
from typing import Any

from .event_row_field import required_field

__all__ = ["cast_ordinal", "cast_slot", "cast_time"]

_required = partial(required_field, kind="cast event", stamper="ability_rotation")


def cast_time(event: Mapping[str, Any]) -> float:
    return float(_required(event, "time"))


def cast_slot(event: Mapping[str, Any]) -> str:
    return str(_required(event, "slot"))


def cast_ordinal(event: Mapping[str, Any]) -> int:
    return int(_required(event, "ordinal"))
