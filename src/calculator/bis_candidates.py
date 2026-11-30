from collections.abc import Iterable, Mapping
from dataclasses import replace

from .champion_loadout import MAX_LOADOUT_ITEMS, ChampionLoadout
from .item_coverage import optimizer_supported_items, target_build_coverage
from .loadout_rules import role_quest_legal_items, role_scoped_shop_items
from .optimizer_candidates import get_eligible_boots, get_eligible_legendaries
from .scenario import ScenarioRequest

def bis_main_request(request: ScenarioRequest, data: Mapping[str, object]) -> ChampionLoadout:
    ally_effects_enabled = data.get("ally_effects_enabled", True)
    if not isinstance(ally_effects_enabled, bool):
        raise ValueError("ally_effects_enabled must be true or false")
    return ChampionLoadout(
        champion=request.champion,
        level=request.level,
        items=request.items,
        boots=request.boots,
        item_options=dict(request.fight_params.item_options or {}),
        role=request.fight_params.role,
        role_quest_complete=request.fight_params.role_quest_complete,
        ally_effects_enabled=ally_effects_enabled,
        ability_ranks=dict(request.fight_params.ability_ranks or {}),
        champion_options=dict(request.fight_params.champion_options or {}),
        cast_order=request.fight_params.cast_order,
        rune_page=request.fight_params.rune_page,
    )

def bis_replaced_loadout(
    loadout: ChampionLoadout,
    *,
    slot_index: int,
    slot_kind: str,
    candidate_name: str,
    candidate_item_options: dict[str, int | float] | None = None,
) -> ChampionLoadout:
    item_options = dict(loadout.item_options or {})
    if candidate_item_options:
        item_options[candidate_name] = dict(candidate_item_options)
    if slot_kind == "boots":
        return replace(loadout, boots=candidate_name, item_options=item_options)
    items = list(loadout.items)
    if slot_index < 0 or slot_index > MAX_LOADOUT_ITEMS - 1:
        raise ValueError("slot_index must be between 0 and 5")
    if slot_index >= len(items):
        items.append(candidate_name)
    else:
        items[slot_index] = candidate_name
    return replace(loadout, items=tuple(items), item_options=item_options)

def bis_candidate_pool(slot_kind: str, *, boots_tier: int, role: str = "", role_quest_complete: bool = False,) -> list[dict]:
    legal = (get_eligible_boots(tier=boots_tier) if slot_kind == "boots" else get_eligible_legendaries())
    supported = optimizer_supported_items(legal)
    scoped = (supported if slot_kind == "boots" else role_scoped_shop_items(supported, role))
    if slot_kind != "boots":
        scoped = role_quest_legal_items(scoped, role=role, role_quest_complete=role_quest_complete)
    return sorted(scoped, key=lambda item: item.get("name", ""))

def roster_target_coverage(loadouts: Iterable[ChampionLoadout],) -> list[dict[str, object]]:
    blocked: list[dict[str, object]] = []
    for loadout in loadouts:
        coverage = target_build_coverage(list(loadout.item_data))
        blocked.extend(
            {
                "champion": loadout.champion_data.get("name", loadout.request.champion),
                "name": entry.get("name", ""),
                "reason": entry.get("reason", ""),
            }
            for entry in coverage.get("withheld", [])
        )
    return blocked

def enemy_bis_rank_key(objective: Mapping[str, object], survival: Mapping[str, object], *, duration: float,) -> tuple[float, ...]:
    death_time = survival.get("death_time")
    survival_time = float(duration if death_time is None else death_time)
    threat = float(objective.get("focus_damage_before_death", 0.0))
    effective_health = float(survival.get("effective_health", 0.0))
    healing = float(survival.get("healing_received", 0.0))
    support_shield = float(survival.get("support_shield_received", 0.0))
    shield_absorbed = float(survival.get("shield_absorbed", 0.0))
    survived_window = 1.0 if death_time is None else 0.0
    return (survived_window, survival_time, threat, effective_health, healing, support_shield, shield_absorbed,)
