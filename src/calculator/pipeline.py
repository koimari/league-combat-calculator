from collections.abc import Iterable, Mapping
from dataclasses import replace
from functools import partial
from typing import Any

from .attack_cadence import champion_windup
from .auto_attack_policy import (AUTO_ATTACK_UPTIME_MODE_CALCULATED, AUTO_ATTACK_UPTIME_MODE_EXPLICIT, resolve_auto_attack_policy,)
from .cast_dependency import check_order_satisfies_dependencies, expand_user_order
from .champions import (
    RESERVED_OPTION_KEYS, get_champion_cast_dependencies, get_champion_cast_order, get_champion_ultimate_recasts,
    parse_champion_abilities,
)
from .champions.shared_option_keys import (LULU_WHIMSY_TARGET, LULU_WILD_GROWTH_TARGET,)
from .combat_events import combat_event_contract, event_receipt
from .damage import calculate_fight_damage
from .data_registry import data_version
from .event_row_field import build_stat_field, optional_field, required_field
from .fight_params import FightParams
from .fight_receipts import (_annotate_deathfire_categories, _attach_display_splits, _attach_engine_receipts,)
from .fight_result_row import (result_breakdown, result_cast_timeline, result_damage_events,)
from .healing import derive_self_healing, self_heal_rule_owner
from .interpreters.crit_profile import declared_crit_profile
from .item_effects import BuildDamageEffects, resolve_damage_effects, resolved_item_name
from .item_sustain_events import _item_self_healing_events
from .ledger_inputs import LedgerInputs, ResultProjection
from .ledger_projection import ledger_projection
from .rotation_resolver import build_rotation_receipt, resolve_cast_order
from .rune_sustain_events import (_keystone_self_healing_events, _rune_self_healing_events,)
from .self_state_effects import derive_self_state_effects

_self_heal_field = partial(required_field, kind="self-heal event", stamper="every producer run_fight sorts together",)

def resolve_ledger_inputs(
    params: "FightParams",
    champion_data: Mapping[str, Any],
    items: Iterable[dict[str, Any]],
    item_damage_effects: BuildDamageEffects,
    *,
    fight_stats: Mapping[str, Any],
    ability_damages: Mapping[str, Any],
) -> LedgerInputs:
    return LedgerInputs(
        self_heal_rule=self_heal_rule_owner(str(champion_data.get("name", ""))),
        item_names=tuple(str(item.get("name", "")) for item in items),
        stats=fight_stats,
        damage_effects=item_damage_effects,
        ability_damages=ability_damages,
        rune_page=params.rune_page,
        fight_duration_seconds=params.fight_duration_seconds,
        is_melee=bool(build_stat_field(fight_stats, "is_melee")),
        target_threshold_health_heal=params.target_threshold_health_heal,
    )

_CAST_ORDER_PARAMS_MEMO: dict[tuple[int, int, tuple[str, ...]], tuple["FightParams", "FightParams"]] = {}
_CAST_ORDER_PARAMS_MEMO_LIMIT = 512

def _params_with_cast_order(params: "FightParams", declared_order: list[str]) -> "FightParams":
    key = (data_version(), id(params), tuple(declared_order))
    memo = _CAST_ORDER_PARAMS_MEMO.get(key)
    if memo is not None and memo[0] is params:
        return memo[1]
    resolved = replace(params, cast_order=declared_order)
    if len(_CAST_ORDER_PARAMS_MEMO) > _CAST_ORDER_PARAMS_MEMO_LIMIT:
        _CAST_ORDER_PARAMS_MEMO.clear()
    _CAST_ORDER_PARAMS_MEMO[key] = (params, resolved)
    return resolved

def run_fight(
    champion_data: dict[str, Any],
    level: int,
    items: list[dict[str, Any]],
    params: FightParams,
    *,
    precomputed_stats: dict[str, float] | None = None,
    validated: bool = False,
    score_only: bool = False,
) -> dict[str, Any]:
    if params.include_auto_attacks is False:
        params = replace(params, auto_attack_uptime=0.0, auto_attack_uptime_mode=AUTO_ATTACK_UPTIME_MODE_EXPLICIT,)
    if (
        params.combat_events is not None
        and params.combat_events_mode == "overrides"
        and not any(event.caster_id == params.event_actor_id for event in params.combat_events)
    ):
        params = replace(params, combat_events=None)
    if params.combat_events is not None:
        actor_events = tuple(event for event in params.combat_events if event.caster_id == params.event_actor_id)
        certified_slots = combat_event_contract()["champions"].get(champion_data.get("name"), {})
        if any(event.slot not in certified_slots for event in actor_events):
            raise ValueError("This champion slot requires authored-event certification")
        authored_slots = list(dict.fromkeys(event.slot for event in actor_events))
        params = replace(
            params,
            cast_order=authored_slots or None,
            auto_attacks_only=not authored_slots,
            one_rotation=False,
            deterministic=True,
        )
        if champion_data.get("name") == "Lulu":
            params = replace(
                params,
                champion_options={**(params.champion_options or {}), LULU_WHIMSY_TARGET: "enemy", LULU_WILD_GROWTH_TARGET: "ally"},
            )
    if not validated:
        params.validate_for_champion(champion_data.get("name", ""), level)
    champion_stats = (precomputed_stats if precomputed_stats is not None else params.pre_combat_stats(champion_data, level, items))

    champion_options = dict(params.champion_options or {})
    for reserved_key in RESERVED_OPTION_KEYS:
        champion_options.pop(reserved_key, None)
    if not params.one_rotation:
        champion_options["fight_duration_seconds"] = params.fight_duration_seconds
        champion_options["auto_attack_uptime"] = params.auto_attack_uptime
        champion_options["auto_attacks_only"] = params.auto_attacks_only

    parse_stats = dict(champion_stats)
    item_damage_effects = resolve_damage_effects(items)
    parse_stats["crit_damage_bonus"] = declared_crit_profile([resolved_item_name(item) for item in items]).damage_bonus

    ability_damages = parse_champion_abilities(
        champion_data,
        level,
        champion_stats["ability_power"],
        ability_ranks=params.ability_ranks,
        champion_stats=parse_stats,
        target_stats=params.target_stats(),
        champion_options=champion_options,
    )
    if params.keystone == "Deathfire Touch":
        _annotate_deathfire_categories(ability_damages, champion_data)
    fight_stats = dict(champion_stats)
    resolved_rotation_rule = None
    resolved_certified_order = None
    resolved_user_order = None
    if params.cast_order is None:
        declared_order, combo_rule = resolve_cast_order(
            champion_data.get("name", ""),
            ability_damages,
            champion_data=champion_data,
            certified_order=get_champion_cast_order(champion_data.get("name", "")),
            champion_options=champion_options,
        )
        params = _params_with_cast_order(params, declared_order)
        resolved_rotation_rule = combo_rule
        resolved_certified_order = (combo_rule.order if combo_rule is not None and not combo_rule.derived else None)
    else:
        resolved_user_order = list(params.cast_order)
        params.validate_cast_order_for_kit(champion_data.get("name", ""), ability_damages)
        expanded_order = expand_user_order(resolved_user_order, ability_damages)
        check_order_satisfies_dependencies(expanded_order, get_champion_cast_dependencies(champion_data.get("name", "")), ability_damages,)
        params = _params_with_cast_order(params, expanded_order)
    resolved_uptime, auto_attack_policy = resolve_auto_attack_policy(
        champion_data,
        ability_damages,
        cast_order=params.cast_order,
        duration_seconds=params.fight_duration_seconds,
        requested_uptime=params.auto_attack_uptime,
        mode=params.auto_attack_uptime_mode,
        one_rotation=params.one_rotation,
    )
    if params.auto_attack_uptime_mode == AUTO_ATTACK_UPTIME_MODE_CALCULATED:
        prev_uptime = params.auto_attack_uptime
        params = replace(params, auto_attack_uptime=resolved_uptime)
        if not params.one_rotation and not params.auto_attacks_only and resolved_uptime != prev_uptime:
            champion_options["fight_duration_seconds"] = params.fight_duration_seconds
            champion_options["auto_attack_uptime"] = resolved_uptime
            ability_damages = parse_champion_abilities(
                champion_data,
                level,
                champion_stats["ability_power"],
                ability_ranks=params.ability_ranks,
                champion_stats=parse_stats,
                target_stats=params.target_stats(),
                champion_options=champion_options,
            )
            if params.keystone == "Deathfire Touch":
                _annotate_deathfire_categories(ability_damages, champion_data)
    tuple_ledger = score_only and (
        ledger_projection(
            resolve_ledger_inputs(
                params,
                champion_data,
                items,
                item_damage_effects,
                fight_stats=fight_stats,
                ability_damages=ability_damages,
            )
        )
        is ResultProjection.LIGHT_TUPLE_LEDGER
    )
    ultimate_recasts = get_champion_ultimate_recasts(champion_data.get("name", ""))
    windup = champion_windup(champion_data)
    champion_name = champion_data.get("name")
    engine_config = (
        params
        if params.enforce_resource_limits
        and params.ultimate_recasts == ultimate_recasts
        and params.windup == windup
        and params.champion_name == champion_name
        else replace(params, enforce_resource_limits=True, ultimate_recasts=ultimate_recasts, windup=windup, champion_name=champion_name,)
    )
    result = calculate_fight_damage(
        fight_stats,
        ability_damages,
        items,
        engine_config,
        score_only=score_only,
        tuple_ledger=tuple_ledger,
        item_options=params.item_options,
        champion_options=params.champion_options,
    )
    if params.combat_events is not None:
        result["combat_events"] = [event_receipt(event) for event in params.combat_events if event.caster_id == params.event_actor_id]
        for cast in result_cast_timeline(result):
            authored = next(
                (
                    event
                    for event in params.combat_events
                    if event.caster_id == params.event_actor_id
                    and event.slot == cast["slot"]
                    and abs(event.time - cast["time"]) < 0.00051
                ),
                None,
            )
            if authored is not None:
                cast.update(authored_event_id=authored.id, caster_id=authored.caster_id, recipient_id=authored.recipient_id,)
    result["self_state_events"] = derive_self_state_effects(ability_damages, list(result_cast_timeline(result)),)
    keystone_state_events: list[dict[str, Any]] = []
    fleet_row = result_breakdown(result).get("keystone_Fleet Footwork")
    if isinstance(fleet_row, Mapping) and isinstance(fleet_row.get("movement_events"), list):
        keystone_state_events.extend(fleet_row["movement_events"])
    conqueror_row = result_breakdown(result).get("keystone_Conqueror")
    if isinstance(conqueror_row, Mapping) and isinstance(conqueror_row.get("stack_events"), list):
        keystone_state_events.extend(conqueror_row["stack_events"])
    result["keystone_state_events"] = keystone_state_events
    result["champion_stats"] = fight_stats
    if not score_only:
        result["rotation"] = build_rotation_receipt(
            cast_order=list(params.cast_order or []),
            cast_timeline=list(result_cast_timeline(result)),
            rule=resolved_rotation_rule,
            certified_order=(resolved_certified_order if resolved_rotation_rule is None else None),
            user_order=resolved_user_order,
        )
        _attach_engine_receipts(result, params, items, fight_stats, auto_attack_policy=auto_attack_policy)
    if tuple_ledger:
        result["damage_events_tuple"] = True
        result["self_healing_events"] = []
        return result
    champion_healing = derive_self_healing(
        champion_data,
        fight_stats,
        ability_damages,
        list(result_damage_events(result)),
        cast_timeline=list(result_cast_timeline(result)),
        fight_duration_seconds=params.fight_duration_seconds,
    )
    result["self_healing_events"] = sorted(
        champion_healing
        + _keystone_self_healing_events(result, params)
        + _item_self_healing_events(result, items, params.fight_duration_seconds)
        + _rune_self_healing_events(result, params.rune_page),
        key=lambda event: (
            float(_self_heal_field(event, "time")),
            str(_self_heal_field(event, "kind")),
            str(_self_heal_field(event, "source")),
            optional_field(event, "_trigger_sequence", int) or 0,
        ),
    )
    if score_only:
        return result
    _attach_display_splits(result)
    return result
