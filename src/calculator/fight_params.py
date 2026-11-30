from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from .auto_attack_policy import (
    AUTO_ATTACK_UPTIME_MODE_CALCULATED, AUTO_ATTACK_UPTIME_MODE_EXPLICIT, AUTO_ATTACK_UPTIME_MODE_LEGACY,
    AUTO_ATTACK_UPTIME_MODES,
)
from .cast_dependency import BASE_CAST_SLOTS, orderable_slots
from .champions import get_custom_cast_order_refusal
from .champions.skill_orders import get_ability_rank
from .combat_events import parse_combat_events, parse_combat_events_mode
from .fight.config import FightConfig
from .fight_request_bounds import (
    _PUBLIC_FIGHT_MODES, DEFAULT_AUTO_ATTACK_UPTIME, DEFAULT_FIGHT_DURATION, DEFAULT_FIGHT_MODE, DEFAULT_TARGET, MAX_ALLIES,
    MAX_ROTATIONS, ONE_ROTATION_DURATION, _bounded_request_float, _request_minion_type, _request_target_class,
    _request_target_durability, cast_slot_surface, validate_cast_order_shape,
)
from .item_effects import validate_item_input_options
from .rank_allocation import validate_manual_ranks
from .request_parsing import request_bool, request_index_map, request_int
from .role_quests import max_champion_level, validate_role
from .rune_effects import rune_page_from_request
from .stats import resolve_pre_combat_stats

@dataclass(frozen=True)
class FightParams(FightConfig):
    include_auto_attacks: bool | None = None
    ability_ranks: dict[str, int] | None = None
    champion_options: dict[str, Any] | None = None
    item_options: dict[str, dict[str, int | float]] | None = None
    support_target_selections: dict[str, int] | None = None
    role: str = ""
    role_quest_complete: bool = False
    ally_stat_bonuses: dict[str, float] | None = None
    enemies_attack: bool = True

    def pre_combat_stats(self, champion_data: dict[str, Any], level: int, items: list[dict[str, Any]],) -> dict[str, float]:
        return resolve_pre_combat_stats(
            champion_data,
            level,
            items,
            item_options=self.item_options,
            role=self.role,
            role_quest_complete=self.role_quest_complete,
            rune_page=self.rune_page,
            external_stat_bonuses=self.ally_stat_bonuses,
        )

    @classmethod
    def from_request(cls, data: Mapping[str, Any], *, deterministic: bool = False,) -> "FightParams":
        fight_mode = data.get("fight_mode", DEFAULT_FIGHT_MODE)
        if not isinstance(fight_mode, str) or fight_mode not in _PUBLIC_FIGHT_MODES:
            raise ValueError("fight_mode must be one_rotation, time_based, timed, or auto_only")
        one_rotation = fight_mode == "one_rotation"
        auto_attacks_only = (request_bool(data, "auto_attacks_only", False) or fight_mode == "auto_only")
        requested_duration = _bounded_request_float(data, "fight_duration", DEFAULT_FIGHT_DURATION)
        requested_uptime = _bounded_request_float(data, "auto_attack_uptime", DEFAULT_AUTO_ATTACK_UPTIME)
        rotation_count = request_int(data, "rotations", 1, minimum=1, maximum=MAX_ROTATIONS)
        uptime_mode = data.get("auto_attack_uptime_mode", AUTO_ATTACK_UPTIME_MODE_LEGACY)
        if (not isinstance(uptime_mode, str) or uptime_mode not in AUTO_ATTACK_UPTIME_MODES):
            raise ValueError("auto_attack_uptime_mode must be legacy, explicit, or calculated")

        if one_rotation:
            duration = ONE_ROTATION_DURATION
            uptime = (requested_uptime if uptime_mode == AUTO_ATTACK_UPTIME_MODE_EXPLICIT else 0.0)
        else:
            duration = requested_duration
            include_autos = request_bool(data, "include_auto_attacks", False)
            uptime = (
                requested_uptime
                if (include_autos or auto_attacks_only or uptime_mode == AUTO_ATTACK_UPTIME_MODE_CALCULATED)
                else 0.0
            )

        ability_ranks = data.get("ability_ranks")
        if ability_ranks is not None and not isinstance(ability_ranks, Mapping):
            raise ValueError("ability_ranks must be an object")
        champion_options = data.get("champion_options")
        if champion_options is not None and not isinstance(champion_options, Mapping):
            raise ValueError("champion_options must be an object")
        item_options = validate_item_input_options(data.get("item_options"))
        support_target_selections = request_index_map(
            data.get("support_target_selections"),
            field="support_target_selections",
            maximum_index=MAX_ALLIES - 1,
        )
        rune_page, keystone_options = rune_page_from_request(data)
        role = validate_role(data.get("role"))
        role_quest_complete = request_bool(data, "role_quest_complete", False)
        if role_quest_complete and not role:
            raise ValueError("role is required when role_quest_complete is true")

        target_class = _request_target_class(data)
        minion_type = _request_minion_type(data, target_class)
        params = cls(
            **_request_target_durability(data, minion_type),
            target_magic_resistance=_bounded_request_float(data, "target_mr", DEFAULT_TARGET["mr"]),
            fight_duration_seconds=duration,
            include_auto_attacks=(request_bool(data, "include_auto_attacks", False) if "include_auto_attacks" in data else None),
            auto_attack_uptime=uptime,
            auto_attack_uptime_mode=uptime_mode,
            rotation_count=rotation_count,
            one_rotation=one_rotation,
            include_actives=request_bool(data, "include_actives", True),
            count_damage_after_fight_end=request_bool(data, "count_damage_after_fight_end", True),
            cast_order=data.get("cast_order"),
            combat_events=parse_combat_events(data.get("combat_events")),
            combat_events_mode=parse_combat_events_mode(data.get("combat_events_mode")),
            auto_attacks_only=auto_attacks_only,
            ability_ranks=dict(ability_ranks) if ability_ranks is not None else None,
            champion_options=(dict(champion_options) if champion_options is not None else None),
            item_options=item_options or None,
            support_target_selections=support_target_selections or None,
            keystone=rune_page.keystone,
            minor_runes=rune_page.minor_runes,
            stat_shards=rune_page.stat_shards,
            rune_options=dict(rune_page.options) or None,
            keystone_options=keystone_options,
            target_class=target_class,
            minion_type=minion_type,
            role=role,
            role_quest_complete=role_quest_complete,
            enemies_attack=request_bool(data, "enemies_attack", True),
            deterministic=deterministic or data.get("combat_events") is not None,
        )
        params._validate_request_values()
        return params

    def _validate_request_values(self) -> None:
        validate_cast_order_shape(self.cast_order, field="Cast order")

        if not self.ability_ranks:
            return
        unknown_keys = set(self.ability_ranks) - {"Q", "W", "E", "R"}
        if unknown_keys:
            raise ValueError(f"Unknown ability rank keys: {', '.join(sorted(unknown_keys))}")
        for key, value in self.ability_ranks.items():
            if isinstance(value, bool) or not isinstance(value, int):
                raise ValueError(f"{key} rank must be an integer")
            if value < 0 or value > 6:
                raise ValueError(f"{key} rank must be 0-6")

    def target_stats(self) -> dict[str, float]:
        return {
            "target_max_health": self.target_health,
            "target_current_health": self.target_health,
            "target_missing_health": 0.0,
            "roster_target_index": float(self.roster_target_index),
            "roster_target_count": float(self.roster_target_count),
        }

    def validate_for_champion(self, champion_name: str, level: int, *, kit: Mapping[str, Any] | None = None,) -> None:
        if level > max_champion_level(self.role, self.role_quest_complete):
            raise ValueError(f"Level {level} requires the completed top role quest")

        custom_order_reason = get_custom_cast_order_refusal(champion_name)
        if self.cast_order is not None and custom_order_reason is not None:
            raise ValueError(custom_order_reason)
        if kit is not None:
            self.validate_cast_order_for_kit(champion_name, kit)

        if self.ability_ranks is None:
            return
        effective = {key: self.ability_ranks.get(key, get_ability_rank(key, level, champion_name)) for key in ("Q", "W", "E", "R")}
        validate_manual_ranks(champion_name, level, effective)

    def validate_cast_order_for_kit(self, champion_name: str, kit: Mapping[str, Any]) -> None:
        if self.cast_order is None:
            return
        surface = cast_slot_surface(kit)
        orderable = orderable_slots(surface)
        unparsed_base = {slot for slot in BASE_CAST_SLOTS if slot != "P"} - set(surface)
        legal = set(orderable) | unparsed_base
        refused = [slot for slot in self.cast_order or () if slot not in legal]
        if refused:
            raise ValueError(
                f"Cast order names {', '.join(refused)}, which "
                f"{champion_name} cannot be told to cast; "
                f"orderable slots are {', '.join(orderable)}"
            )
