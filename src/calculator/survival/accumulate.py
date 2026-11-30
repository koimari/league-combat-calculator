from __future__ import annotations

from collections.abc import Mapping, Sequence
from itertools import chain
from typing import Any


def accumulate_support_values(
    applied: Sequence[float],
    fresh_entries: Sequence[tuple[str, int, int, bool]],
    base_entries: Sequence[tuple[str, int, int, bool]],
    sig_entries: Sequence[tuple[str, int, int, bool]],
    *,
    count: int,
) -> tuple[list[float], list[float]]:
    support_value = [0.0] * count
    healing_output = [0.0] * count
    by_target: dict[str, list[tuple[int, int, bool]]] = {}
    for target_id, attacker_i, aidx, is_heal in chain(fresh_entries, base_entries, sig_entries):
        by_target.setdefault(target_id, []).append((attacker_i, aidx, is_heal))
    for entries in by_target.values():
        for attacker_i, aidx, is_heal in entries:
            amount = applied[aidx]
            support_value[attacker_i] += amount
            if is_heal:
                healing_output[attacker_i] += amount
    return support_value, healing_output


def accumulate_damage_totals(
    survival_rows: Sequence[Mapping[str, Any]],
    applied: Sequence[float],
    *,
    sig_damage_order: Mapping[int, Sequence[tuple[int, float]]],
    base_damage_order: Mapping[int, Sequence[tuple[int, float]]],
    fresh_damage_order: Mapping[int, Sequence[tuple[int, float]]],
    fresh_thorns_order: Mapping[int, Sequence[tuple[int, float]]],
    base_thorns_order: Mapping[int, Sequence[tuple[int, float]]],
    count: int,
) -> list[float]:
    totals: list[float] = []
    for index in range(count):
        death_cutoff = survival_rows[index].get("death_time")
        running = 0.0
        for order in (
            sig_damage_order.get(index),
            base_damage_order.get(index),
            fresh_damage_order.get(index),
            fresh_thorns_order.get(index),
            base_thorns_order.get(index),
        ):
            if not order:
                continue
            if death_cutoff is None:
                for aidx, _event_time in order:
                    running += applied[aidx]
            else:
                for aidx, event_time in order:
                    if event_time <= death_cutoff:
                        running += applied[aidx]
        totals.append(round(running, 1))
    return totals


__all__ = ["accumulate_damage_totals", "accumulate_support_values"]
