from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from typing import Any

from .crowd_control_eligibility import KNOWN_CONTROL_KINDS

_EPS = 1e-9

def _interval_bounds(interval: Mapping[str, Any]) -> tuple[float, float]:
    start = float(interval.get("start", 0.0) or 0.0)
    end = float(interval.get("end", 0.0) or 0.0)
    return start, end

def _interval_kind(interval: Mapping[str, Any]) -> str:
    return str(interval.get("kind", "") or "").strip().lower()

def interval_active(interval: Mapping[str, Any], at: float) -> bool:
    start, end = _interval_bounds(interval)
    return start <= at + _EPS and end > at + _EPS

def merged_spans(spans: Iterable[tuple[float, float]],) -> tuple[tuple[float, float], ...]:
    merged: list[list[float]] = []
    for start, end in sorted(spans):
        if merged and start <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], end)
        else:
            merged.append([start, end])
    return tuple((start, end) for start, end in merged)

def held_span(intervals: Sequence[Mapping[str, Any]], at: float, *, began_before: bool = False) -> tuple[float, float] | None:
    if not intervals:
        return None
    for start, end in merged_spans(_interval_bounds(row) for row in intervals):
        opened = start < at - _EPS if began_before else start <= at + _EPS
        if opened and end > at + _EPS:
            return start, end
    return None

def free_at(intervals: Sequence[Mapping[str, Any]], at: float) -> float | None:
    span = held_span(intervals, at)
    return None if span is None else span[1]

def merged_interval_duration(intervals: Sequence[Mapping[str, Any]]) -> float:
    if not intervals:
        return 0.0
    spans = merged_spans(bounds for bounds in (_interval_bounds(interval) for interval in intervals) if bounds[1] > bounds[0])
    total = 0.0
    for start, end in spans:
        if end > 0.0:
            total += end - max(0.0, start)
    return max(0.0, total)

def movement_entry(declaration: Mapping[str, Any]) -> dict[str, Any] | None:
    movement = declaration.get("movement")
    if movement is None:
        return None
    return {
        "amount": max(0.0, float(movement.get("amount", 0.0) or 0.0)),
        "duration": max(0.0, float(movement.get("duration", 0.0) or 0.0)),
        "source": str(movement.get("source", "") or ""),
        "source_atoms": [dict(atom) for atom in movement.get("source_atoms", ())],
    }

def truncate_intervals(
    intervals: Iterable[Mapping[str, Any]],
    activation_time: float,
    eligible_kinds: Iterable[str],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    activation = float(activation_time)
    eligible = frozenset(str(kind) for kind in eligible_kinds)
    kept: list[dict[str, Any]] = []
    removed: list[dict[str, Any]] = []
    for interval in intervals:
        row = dict(interval)
        kind = _interval_kind(row)
        if kind not in KNOWN_CONTROL_KINDS or kind not in eligible:
            kept.append(row)
            continue
        start, end = _interval_bounds(row)
        if end <= activation + _EPS:
            kept.append(row)
            continue
        if start > activation + _EPS:
            kept.append(row)
            continue
        if start >= activation - _EPS:
            removed.append({**row, "start": start, "end": end})
            continue
        kept.append({**row, "end": activation})
        removed.append({**row, "start": activation, "end": end})
    return kept, removed
