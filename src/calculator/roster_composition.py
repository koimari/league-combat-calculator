from __future__ import annotations

import math
from collections.abc import Iterable, Mapping, MutableMapping
from dataclasses import dataclass, field, replace
from typing import TYPE_CHECKING, Any

from .fight_params import FightParams
from .interpreters.stat_derivation import declared_stat_derivations
from .interpreters.sustain import SustainSlot, declared_sustain
from .item_behavior import DerivedStat, ManaSpentHealRule, StatAuraRule
from .starting_defenses import StartingDefenses

if TYPE_CHECKING:
    from .champion_loadout import ResolvedLoadout


@dataclass(frozen=True, slots=True)
class ActorRequest:
    role: str = ""
    role_quest_complete: bool = False
    ability_ranks: dict[str, int] | None = None
    champion_options: dict[str, Any] | None = None
    support_target_selections: dict[str, int] | None = None
    cast_order: list[str] | None = None
    item_options: dict[str, dict[str, int]] | None = None
    ally_effects_enabled: bool = False
    current_health: float | None = None
    include_auto_attacks: bool | None = None
    auto_attack_uptime_mode: str | None = None
    auto_attack_uptime: float | None = None
    rune_page: Any | None = None

    @classmethod
    def of_params(cls, params: FightParams) -> ActorRequest:
        return cls(
            include_auto_attacks=params.include_auto_attacks,
            auto_attack_uptime_mode=params.auto_attack_uptime_mode,
            auto_attack_uptime=params.auto_attack_uptime,
            role=params.role,
            role_quest_complete=params.role_quest_complete,
            ability_ranks=params.ability_ranks,
            champion_options=params.champion_options,
            support_target_selections=params.support_target_selections,
            cast_order=params.cast_order,
            item_options=params.item_options,
            rune_page=params.rune_page,
        )


@dataclass(frozen=True, slots=True)
class Combatant:
    participant_id: str
    team: str
    champion_data: dict[str, Any]
    level: int
    items: tuple[dict[str, Any], ...]
    stats: dict[str, float]
    defenses: StartingDefenses
    request: ActorRequest = field(default_factory=ActorRequest)
    is_practice_dummy: bool = False


def coalesce_darius_q_heals(healing: MutableMapping[str, list[dict[str, Any]]]) -> None:
    for events in healing.values():
        groups: dict[tuple[float, int], tuple[int, int]] = {}
        kept: list[dict[str, Any]] = []
        for event in events:
            marker = event.get("_darius_q_group")
            if not isinstance(marker, tuple) or len(marker) != 2:
                kept.append(event)
                continue
            key = (float(marker[0]), int(marker[1]))
            first = groups.get(key)
            if first is None:
                groups[key] = (len(kept), 1)
                kept.append(event)
            else:
                groups[key] = (first[0], first[1] + 1)
        for index, count in groups.values():
            kept[index] = {
                **kept[index],
                "amount_formula": (
                    lambda current_health, maximum_health, count=count: (
                        max(0.0, maximum_health - current_health) * min(0.51, 0.17 * count)
                    )
                ),
            }
        events[:] = kept


def from_loadout(participant_id: str, team: str, loadout: ResolvedLoadout) -> Combatant:
    card = loadout.request
    return Combatant(
        participant_id=participant_id,
        team=team,
        champion_data=loadout.champion_data,
        level=card.level,
        items=loadout.item_data,
        stats=loadout.stats,
        defenses=loadout.defenses,
        request=ActorRequest(
            role=card.role,
            role_quest_complete=card.role_quest_complete,
            ability_ranks=card.ability_ranks,
            champion_options=card.champion_options,
            support_target_selections=card.support_target_selections or None,
            cast_order=card.cast_order,
            item_options=card.item_options,
            ally_effects_enabled=card.ally_effects_enabled,
            current_health=card.current_health,
            include_auto_attacks=card.include_auto_attacks,
            auto_attack_uptime_mode=card.auto_attack_uptime_mode,
            auto_attack_uptime=card.auto_attack_uptime,
        ),
        is_practice_dummy=card.is_practice_dummy,
    )


def main_combatant(
    champion_data: dict[str, Any],
    level: int,
    items: list[dict[str, Any]],
    *,
    stats: dict[str, float],
    defenses: StartingDefenses,
    params: FightParams,
) -> Combatant:
    return Combatant(
        participant_id="main",
        team="main",
        champion_data=champion_data,
        level=level,
        items=tuple(items),
        stats=stats,
        defenses=defenses,
        request=ActorRequest.of_params(params),
    )


def actor_params(base: FightParams, actor: Combatant) -> FightParams:
    request = actor.request
    return replace(
        base,
        include_auto_attacks=(base.include_auto_attacks if request.include_auto_attacks is None else request.include_auto_attacks),
        auto_attack_uptime_mode=(
            base.auto_attack_uptime_mode if request.auto_attack_uptime_mode is None else request.auto_attack_uptime_mode
        ),
        auto_attack_uptime=(base.auto_attack_uptime if request.auto_attack_uptime is None else request.auto_attack_uptime),
        role=request.role,
        event_actor_id=actor.participant_id,
        role_quest_complete=request.role_quest_complete,
        ability_ranks=request.ability_ranks or None,
        champion_options=request.champion_options,
        support_target_selections=request.support_target_selections,
        cast_order=request.cast_order,
        item_options=request.item_options,
        ally_stat_bonuses=None,
        **(
            {}
            if actor.participant_id == "main"
            else {"keystone": "", "keystone_options": {}, "minor_runes": (), "stat_shards": (), "rune_options": None}
        ),
    )


def _attack_speed_aura_multiplier(defender: Combatant) -> float:
    slots = [
        slot
        for slot in declared_stat_derivations(sorted({str(item.get("name", "")) for item in defender.items}), StatAuraRule)
        if slot.granted is DerivedStat.ATTACK_SPEED_PERCENT
    ]
    if not slots:
        return 1.0
    if len(slots) > 1:
        raise ValueError(
            f"{[slot.owner for slot in slots]} all declare an attack-speed "
            "aura and nothing declares how two of them compose on one "
            "defender"
        )
    return 1.0 - float(slots[0].value("reduction"))


def target_overrides(defender: Combatant) -> dict[str, float | str]:
    defenses = defender.defenses
    attack_speed_multiplier = _attack_speed_aura_multiplier(defender)
    return {
        "target_health": float(defender.stats.get("health", 0.0)),
        "target_bonus_health": float(defender.stats.get("bonus_health", 0.0)),
        "target_armor": float(defender.stats.get("armor", 0.0)),
        "target_magic_resistance": float(defender.stats.get("magic_resistance", 0.0)),
        "target_magic_shield": float(defenses.magic_shield),
        "target_physical_shield": float(defenses.physical_shield),
        "target_general_shield": float(defenses.general_shield),
        "target_basic_damage_multiplier": float(defenses.basic_damage_multiplier),
        "target_basic_damage_flat_reduction": float(defenses.basic_damage_flat_reduction),
        "target_basic_damage_flat_reduction_cap": float(defenses.basic_damage_flat_reduction_cap),
        "target_critical_strike_damage_multiplier": float(defenses.critical_strike_damage_multiplier),
        "attacker_attack_speed_multiplier": attack_speed_multiplier,
        "target_threshold_shield_amount": float(defenses.threshold_shield_amount),
        "target_threshold_shield_health_ratio": float(defenses.threshold_shield_health_ratio),
        "target_threshold_shield_duration": float(defenses.threshold_shield_duration),
        "target_threshold_shield_damage_type": str(defenses.threshold_shield_damage_type),
        "target_threshold_health_bonus": float(defenses.threshold_health_bonus),
        "target_threshold_health_heal": float(defenses.threshold_health_heal),
        "target_threshold_health_ratio": float(defenses.threshold_health_ratio),
        "target_threshold_health_duration": float(defenses.threshold_health_duration),
    }


def target_params(base: FightParams, defender: Combatant) -> FightParams:
    return replace(base, event_target_id=defender.participant_id, **target_overrides(defender))


def defensive_signature(defender: Combatant) -> tuple[float | str, ...]:
    return tuple(target_overrides(defender).values())


def mana_spent_heal_slot(items: Iterable[Mapping[str, Any]]) -> SustainSlot | None:
    return declared_sustain(sorted({str(item.get("name", "")) for item in items}), ManaSpentHealRule)


def resource_restores(
    actor: Combatant, incoming: Mapping[str, Iterable[Mapping[str, Any]]], duration: float
) -> tuple[tuple[tuple[float, float], ...], bool]:
    slot = mana_spent_heal_slot(actor.items)
    if slot is None:
        return (), True
    ratio = slot.value("damage_taken_to_mana_ratio")
    restores: list[tuple[float, float]] = []
    for event in incoming.get(actor.participant_id, ()):
        if not isinstance(event, Mapping):
            continue
        source_id = str(event.get("attacker", ""))
        if not source_id or source_id == actor.participant_id:
            continue
        if event.get("_reactive") or event.get("_deferred"):
            continue
        try:
            event_time = float(event.get("time", 0.0))
            raw_damage = float(event.get("raw_damage", 0.0) or 0.0)
        except (TypeError, ValueError):
            return (), False
        if not math.isfinite(event_time) or not math.isfinite(raw_damage) or event_time < 0.0:
            return (), False
        if event_time > duration + 1e-9:
            continue
        if raw_damage <= 0.0:
            continue
        amount = raw_damage * ratio
        if amount > 0.0:
            restores.append((event_time, amount))
    restores.sort(key=lambda row: row[0])
    return tuple(restores), True


def actor_params_with_resource_restores(
    base: FightParams,
    actor: Combatant,
    resource_restores: Mapping[str, tuple[tuple[float, float], ...]] | None,
    ally_stat_buffs: Mapping[str, Any] | None = None,
) -> FightParams:
    params = actor_params(base, actor)
    extra = ally_stat_buffs.get(actor.participant_id) if ally_stat_buffs is not None else None
    merged_bonuses: dict[str, float] | None = None
    if isinstance(extra, Mapping) and extra:
        merged_bonuses = dict(base.ally_stat_bonuses or {}) if actor.participant_id == "main" else {}
        for key, value in extra.items():
            if value:
                merged_bonuses[key] = merged_bonuses.get(key, 0.0) + float(value)
    as_windows = params.event_attack_speed_windows
    extra_windows = ally_stat_buffs.get("__as_windows__") if ally_stat_buffs is not None else None
    if extra_windows:
        actor_windows = tuple(w for w in extra_windows if w.recipient_id == actor.participant_id)
        if actor_windows:
            as_windows = tuple(as_windows) + actor_windows
    return replace(
        params,
        ally_stat_bonuses=(merged_bonuses or None),
        event_attack_speed_windows=as_windows,
        resource_restore_events=(tuple(resource_restores.get(actor.participant_id, ())) if resource_restores is not None else ()),
        resource_ledger_owner=actor.participant_id,
    )
