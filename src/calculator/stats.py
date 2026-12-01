from collections.abc import Mapping
from typing import Any

from .rune_effects import RunePage
from .rust_eval import compute_stats_dict
from .stat_formulas import (
    ATTACK_SPEED_CAP,
    MAX_LEVEL,
    apply_movement_speed_soft_caps,
    calculate_attack_speed,
    effective_cooldown,
    growth_stat,
    resolve_move_speed,
)

__all__ = [
    "ATTACK_SPEED_CAP",
    "MAX_LEVEL",
    "apply_movement_speed_soft_caps",
    "calculate_attack_speed",
    "calculate_total_stats",
    "effective_cooldown",
    "growth_stat",
    "resolve_move_speed",
    "resolve_pre_combat_stats",
]


def calculate_total_stats(
    champion_data: dict[str, Any],
    level: int,
    items: list[dict[str, Any]],
    *,
    item_options: Mapping[str, Mapping[str, int]] | None = None,
    role: str = "",
    role_quest_complete: bool = False,
    external_stat_bonuses: Mapping[str, float] | None = None,
    rune_page: RunePage | None = None,
) -> dict[str, float]:
    return compute_stats_dict(
        champion_data,
        level,
        items,
        item_options=item_options,
        role=role,
        role_quest_complete=role_quest_complete,
        external_stat_bonuses=external_stat_bonuses,
        rune_page=rune_page,
    )


def resolve_pre_combat_stats(
    champion_data: dict[str, Any],
    level: int,
    items: list[dict[str, Any]],
    *,
    item_options: Mapping[str, Mapping[str, int]] | None,
    role: str,
    role_quest_complete: bool,
    rune_page: RunePage | None,
    external_stat_bonuses: Mapping[str, float] | None,
) -> dict[str, float]:
    return calculate_total_stats(
        champion_data,
        level,
        items,
        item_options=item_options,
        role=role,
        role_quest_complete=role_quest_complete,
        external_stat_bonuses=external_stat_bonuses,
        rune_page=rune_page,
    )
