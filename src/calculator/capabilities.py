from __future__ import annotations

from collections.abc import Mapping
from copy import deepcopy
from typing import Any

from .capability_fields import _feature_fields, _field, _participant_fields

from .cast_dependency import BASE_CAST_SLOTS

from .survival.phases import TransitionRank, public_phase

CAPABILITY_SCHEMA_VERSION = 9

PRE_COMBAT_STATS = "pre_combat"
FIGHT_EFFECTIVE_STATS = "fight_effective"
STAT_SURFACE_CONTRACT: dict[str, Any] = {
    "name": "published_stat_surfaces",
    "label_key": "stats_state",
    "sibling_label_keys": {"champion_stats": "champion_stats_state"},
    "states": {
        PRE_COMBAT_STATS: (
            "base stats and level growth, items and their declared state, "
            "and rune stat grants; no ability stat buff, because no fight "
            "has been run"
        ),
        FIGHT_EFFECTIVE_STATS: ("the pre-combat block plus every ability stat buff the fight's " "cast schedule actually applied"),
    },
}

SUPPORT_TARGET_RESOLUTION_SCOPES: frozenset[str] = frozenset(
    {"self", "one_teammate", "all_teammates", "self_and_all_teammates", "self_and_one_teammate"}
)

SUPPORT_TARGET_SCOPES: frozenset[str] = SUPPORT_TARGET_RESOLUTION_SCOPES | frozenset(
    {
        "all_selected_teammates",
        "enemy_champions_in_radius",
        "enemy_champions_within_range",
        "explicit_selected_ally",
        "healed_or_shielded_ally",
        "holder_from_worthy_damage",
        "most_wounded_ally",
        "nearest_most_wounded_ally",
        "nova_allied_champions",
        "other_nearest_wounded_ally",
        "redemption_allies_in_radius",
        "self_per_champion_hit",
    }
)

def _target_policy_label(scope: str) -> str:
    return {
        "self": "self",
        "all_teammates": "all_selected_teammates",
        "self_and_all_teammates": "self_and_all_selected_teammates",
        "self_and_one_teammate": "self_and_first_selected_teammate",
        "one_teammate": "first_selected_teammate",
    }[scope]

def _ledger_phases() -> list[str]:
    return list(dict.fromkeys(public_phase(rank) for rank in TransitionRank))

PARTICIPANT_LEDGER_CONTRACT: dict[str, Any] = {
    "name": "ordered_participant_ledger",
    "certification": "event_order_certified",
    "phases": _ledger_phases(),
    "target_policy": {scope: _target_policy_label(scope) for scope in sorted(SUPPORT_TARGET_RESOLUTION_SCOPES)}
    | {"none_selected": "no_selected_teammate"},
    "fail_closed": True,
}

def public_capability_contract(
    *,
    input_limits: Mapping[str, tuple[float, float]],
    champion_option_count: int,
    item_option_count: int,
) -> dict[str, Any]:
    participants = {kind: {"supported": True, "fields": _participant_fields(kind)} for kind in ("main", "enemy", "ally")}
    scenario_fields = {
        "window": _field(payload_field="fight_duration", state_path="fight.duration", frontend_token='data-proto-range="duration"',),
        "auto_attack_uptime": _field(
            payload_field="auto_attack_uptime",
            state_path="fight.aaUptime",
            frontend_token='data-proto-range="aaUptime"',
        ),
        "auto_attack_uptime_mode": _field(
            payload_field="auto_attack_uptime_mode",
            state_path="fight.aaUptimeMode",
            frontend_token="uptimeModeToggle",
        ),
        "actions": _field(payload_field="fight_mode", state_path="fight.autosOnly", frontend_token="data-fight-mode",),
        "enemies_attack": _field(payload_field="enemies_attack", state_path="fight.enemiesAttack", frontend_token='id="enemyHitsToggle"',),
    }
    return {
        "schema_version": CAPABILITY_SCHEMA_VERSION,
        "scope": "public_calculator_controls",
        "participant_ledger": deepcopy(PARTICIPANT_LEDGER_CONTRACT),
        "stat_surfaces": deepcopy(STAT_SURFACE_CONTRACT),
        "participants": participants,
        "scenario": {"supported": True, "fields": scenario_fields, "limits": {key: list(value) for key, value in input_limits.items()}},
        "controls": {"supported": True, "fields": _feature_fields()},
        "catalogs": {
            "champion_options": {
                "supported": champion_option_count > 0,
                "count": champion_option_count,
                "keys": ["options", "assumptions", "sources"],
                "reason": (None if champion_option_count > 0 else "No declared champion options are available in the pinned modules."),
            },
            "item_options": {
                "supported": item_option_count > 0,
                "count": item_option_count,
                "keys": ["options", "stat_effects", "source_url", "source_revision_id"],
                "reason": (None if item_option_count > 0 else "No stateful item options are available in the pinned item catalog."),
            },
            "role_quest": {"supported": True, "keys": ["support_item", "boot_upgrades"], "reason": None},
            "keystones": {"supported": True, "reason": None},
            "runes": {"supported": True, "keys": ["name", "path", "row", "icon", "implemented", "options"], "reason": None},
            "rune_shards": {"supported": True, "keys": ["row", "name", "options"], "reason": None},
            "abilities": {"supported": True, "slots": list(BASE_CAST_SLOTS), "keys": ["slot", "name", "icon", "ingested"], "reason": None},
        },
    }
