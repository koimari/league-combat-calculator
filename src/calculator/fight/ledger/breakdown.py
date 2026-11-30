from collections.abc import Mapping, Sequence
from typing import Any

from ...event_row_field import optional_field


def _is_auto_stream_key(key: str) -> bool:
    return key.startswith(("auto_attacks", "on_hit_", "spellblade_")) or key == "fiendhunter_true_damage"


def source_total_damage(row: Mapping[str, Any]) -> float | None:
    if source_total_damage_is_malformed(row):
        raise ValueError(
            f"a breakdown row stamped total_damage={row['total_damage']!r}; "
            "every fight step that prices a row computes that total "
            f"arithmetically, so this row ({sorted(row)}) came from a "
            "producer that broke"
        )
    return optional_field(row, "total_damage", float)


def source_total_damage_is_malformed(row: Mapping[str, Any]) -> bool:
    if "total_damage" not in row:
        return False
    value = row["total_damage"]
    return isinstance(value, bool) or not isinstance(value, (int, float))


def source_damage_type(row: Mapping[str, Any]) -> str | None:
    return optional_field(row, "damage_type", str)


def source_casts(row: Mapping[str, Any]) -> int | None:
    return optional_field(row, "casts", int)


def source_total_raw(row: Mapping[str, Any]) -> float | None:
    return optional_field(row, "total_raw", float)


def source_damage_events(row: Mapping[str, Any]) -> Sequence[Any] | None:
    return row.get("damage_events")


def source_event_phase(row: Mapping[str, Any]) -> str | None:
    return optional_field(row, "event_phase", str)


def source_hit_count(row: Mapping[str, Any]) -> int | None:
    return optional_field(row, "count", int)


def source_damage_per_hit(row: Mapping[str, Any]) -> float | None:
    return optional_field(row, "damage_per_hit", float)
