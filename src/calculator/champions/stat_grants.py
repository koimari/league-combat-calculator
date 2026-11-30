from __future__ import annotations

from collections.abc import Callable
from typing import Any

from .module_helpers import buff_window_share, steroid_entry
from .shared_mechanics import ranked_packet_slot
from .slot_context import SlotCtx, SlotParser
from .slot_extract import extract_named, extract_value

ATTACK_SPEED_ROW = "Bonus Attack Speed"

def attack_speed_steroid(ctx: SlotCtx, ability: dict[str, Any], rank_value: int, *, duration: float, aside: str,) -> dict[str, Any]:

    granted = extract_value(ability, ATTACK_SPEED_ROW, rank_value)
    published = granted * buff_window_share(ctx, duration)
    return steroid_entry(
        ability,
        rank_value,
        {"bonus_attack_speed": published},
        f"+{granted:g}% bonus attack speed for {duration:g}s "
        f"({published:g}% over the fight window); {aside}",
    )

def attack_speed_window(ctx: SlotCtx, entry: dict[str, Any], ability: dict[str, Any], rank_value: int, *, duration: float,) -> float:

    granted = extract_named(ability, ATTACK_SPEED_ROW, rank_value, ctx.stats, ctx.target)
    entry.setdefault("stat_buff", {})["bonus_attack_speed"] = granted
    entry.setdefault("auto_attack_override", {})["active_duration"] = duration
    return granted

def with_attack_speed_window(parser: SlotParser, *, duration: float, aside: str) -> SlotParser:

    def body(ctx: SlotCtx, entry: dict[str, Any], ability: dict[str, Any], rank_value: int) -> dict[str, Any]:
        granted = attack_speed_window(ctx, entry, ability, rank_value, duration=duration)
        inherited = str(entry["detail"]).strip() if "detail" in entry else ""
        entry["detail"] = (
            f"+{granted:g}% bonus attack speed for {duration:g}s from the cast "
            f"(one window per fight); {aside}" + (f" {inherited}" if inherited else "")
        )
        return entry

    return ranked_packet_slot(parser, body)

def move_speed_grant(
    ctx: SlotCtx,
    entry: dict[str, Any],
    *,
    granted: float,
    duration: float,
    detail: Callable[[float], str],
) -> dict[str, Any]:

    published = granted * buff_window_share(ctx, duration)
    entry["stat_buff"] = {"move_speed_percent": published}
    entry["detail"] = detail(published)
    return entry
