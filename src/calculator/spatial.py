from __future__ import annotations

import math
from collections.abc import Iterable, Mapping

from .delivery_facts import CombatantFacts

_EPS = 1e-9

SPATIAL_UNAVAILABLE = "nearby_enemy_spatial_input_unavailable"

MISSING_HOLDER_POSITION = "missing_holder_position"


def _position_of(actor: CombatantFacts) -> tuple[float, float] | None:
    stats = getattr(actor, "stats", None)
    if not isinstance(stats, Mapping):
        return None
    raw = stats.get("position")
    if raw is None:
        return None
    if not isinstance(raw, tuple) or len(raw) != 2:
        return None
    try:
        x, y = float(raw[0]), float(raw[1])
    except (TypeError, ValueError):
        return None
    if not (math.isfinite(x) and math.isfinite(y)):
        return None
    return (x, y)


def euclidean(a: tuple[float, float], b: tuple[float, float]) -> float:
    return math.sqrt((a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2)


def enemies_within_range(holder: CombatantFacts, all_actors: Iterable[CombatantFacts], range_units: float) -> tuple[int, str | None]:
    holder_position = _position_of(holder)
    if holder_position is None:
        return 0, MISSING_HOLDER_POSITION
    holder_id = getattr(holder, "participant_id", None)
    if not isinstance(holder_id, str) or not holder_id.strip():
        return 0, "missing_holder_identity"

    count = 0
    any_enemy_missing_position = False
    for actor in all_actors:
        actor_id = getattr(actor, "participant_id", None)
        if isinstance(actor_id, str) and actor_id == holder_id:
            continue
        if getattr(actor, "team", None) == getattr(holder, "team", None):
            continue
        position = _position_of(actor)
        if position is None:
            any_enemy_missing_position = True
            continue
        if euclidean(holder_position, position) <= range_units + _EPS:
            count += 1
    if any_enemy_missing_position:
        return 0, SPATIAL_UNAVAILABLE
    return count, None
