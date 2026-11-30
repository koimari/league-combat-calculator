from __future__ import annotations

import math
from .slot_context import SlotCtx

def derived_attack_count(
    ctx: SlotCtx,
    option_key: str,
    *,
    attack_speed: float,
    fallback_window: float,
    lifetime: float | None = None,
    maximum: int,
) -> int:
    requested = ctx.options.get(option_key)
    if requested is not None:
        return min(max(int(requested), 0), maximum)
    window = float(ctx.options.get("fight_duration_seconds") or fallback_window)
    if lifetime is not None:
        window = min(window, lifetime)
    if attack_speed <= 0.0 or window <= 0.0:
        return 0
    return min(int(math.floor(window * attack_speed)), maximum)
