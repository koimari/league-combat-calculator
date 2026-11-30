from collections.abc import Iterable
from typing import Any

from ...ability_atoms import ability_field, ability_payload
from ...interpreters import damage_routing
from ..state import FightState, _held_owners


def _stamp_execute_thresholds(state: FightState, damage_events: Iterable[Any]) -> None:
    item_execute = damage_routing.declared_execution(_held_owners(state))
    for event in damage_events:
        if not isinstance(event, dict):
            continue
        source_key = str(event["source_key"])
        ability = ability_payload(state.ability_damages, source_key)
        if not ability and source_key == "on_hit_ability_passive":
            ability = ability_payload(state.ability_damages, "passive")
        ability_ratio = float(ability_field(ability, "execute_threshold_ratio"))
        item_ratio = float(item_execute.threshold) if item_execute is not None else 0.0
        if ability_ratio >= item_ratio and ability_ratio > 0:
            event["execute_threshold_ratio"] = ability_ratio
            event["execute_source"] = str(ability.get("execute_source") or ability.get("name") or source_key)
            event["execute_declared_by_cast"] = True
        elif item_ratio > 0:
            event["execute_threshold_ratio"] = item_ratio
            event["execute_source"] = item_execute.owner
