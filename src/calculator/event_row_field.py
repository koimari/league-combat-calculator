from __future__ import annotations

from collections.abc import Callable, Mapping
from functools import partial
from typing import Any


def required_field(event: Mapping[str, Any], field: str, *, kind: str, stamper: str) -> Any:
    if field not in event:
        raise ValueError(
            f"a {kind} carries no {field!r}; {stamper} stamps it on every row it "
            f"builds, so this row ({sorted(event)}) is not a {kind} or its "
            "producer stopped stamping it"
        )
    return event[field]


def optional_field[T](event: Mapping[str, Any], field: str, read: Callable[[Any], T]) -> T | None:
    return None if (value := event.get(field)) is None else read(value)


build_stat_field = partial(required_field, kind="champion stat block", stamper="stats.calculate_total_stats")
