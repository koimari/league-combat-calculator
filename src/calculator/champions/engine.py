from collections.abc import Callable, Mapping
from typing import Any

from .charge_cadence import ChargeRule, stamp_charge_cadence
from .entry_shape import EmittedSlot, certify_shared_instant, validate_entry_keys
from .inputs import declared_option_defaults
from .slot_cc import (_apply_module_cc, _refuse_undeclared_part_cc, _resolve_pending_control_events, _validate_cc_event_contract,)
from .slot_context import (AMP, BUFF, DAMAGE, DEBUFF, ONHIT, PHASE_ORDER, SlotCtx, SlotParser,)
from .slot_extract import build_stats_context, extract_cast_time, extract_resource_cost

__all__ = ["AMP", "BUFF", "DAMAGE", "DEBUFF", "ONHIT", "PHASE_ORDER", "SlotCtx", "SlotParser", "build_parser"]

_CAST_TIME_MEMO: dict[int, tuple[dict[str, Any], float]] = {}
_RESOURCE_COST_MEMO: dict[tuple[int, int, int], tuple[dict[str, Any], float]] = {}

def _stamp_cast_time(entry: dict[str, Any], ability_json: dict[str, Any] | None) -> None:
    if "cooldown" not in entry or "cast_time" in entry or ability_json is None:
        return
    memo = _CAST_TIME_MEMO.get(id(ability_json))
    if memo is not None and memo[0] is ability_json:
        cast_time = memo[1]
    else:
        cast_time = extract_cast_time(ability_json)
        _CAST_TIME_MEMO[id(ability_json)] = (ability_json, cast_time)
    if cast_time > 0:
        entry["cast_time"] = cast_time

def _is_free_recast(entry: Mapping[str, Any]) -> bool:
    return bool(entry.get("recast_of"))

def _stamp_resource_cost(entry: dict[str, Any], ability_json: dict[str, Any] | None, *, rank: int, level: int, resource_type: str,) -> None:
    if "resource_cost" in entry or ability_json is None:
        return
    if resource_type not in {"MANA", "ENERGY"} or "cooldown" not in entry:
        return
    entry["resource_type"] = resource_type
    if _is_free_recast(entry):
        entry["resource_cost"] = 0.0
        return
    memo_key = (id(ability_json), rank, level)
    memo = _RESOURCE_COST_MEMO.get(memo_key)
    if memo is not None and memo[0] is ability_json:
        entry["resource_cost"] = memo[1]
        return
    cost = extract_resource_cost(ability_json, rank, level)
    _RESOURCE_COST_MEMO[memo_key] = (ability_json, cost)
    entry["resource_cost"] = cost

def _stamp_slot_facts(
    entry: dict[str, Any],
    ctx: "SlotCtx",
    *,
    level: int,
    resource_type: str,
    charge_rule: ChargeRule | None = None,
) -> None:
    ability_json = ctx.ability()
    _stamp_cast_time(entry, ability_json)
    if ability_json is not None:
        if ability_json.get("projectile") not in (None, ""):
            entry.setdefault("skillshot", True)
        spell_effects = str(ability_json.get("spellEffects", "")).lower()
        if "aoe" in spell_effects or "area of effect" in spell_effects:
            entry.setdefault("area_damage", True)
    _stamp_resource_cost(entry, ability_json, rank=ctx.rank_for(), level=level, resource_type=resource_type,)
    stamp_charge_cadence(
        entry,
        ability_json,
        charge_rule,
        champion_name=ctx.champion_name,
        slot=ctx.slot,
        rank=ctx.rank_for(),
        level=level,
    )

def _result_key(slot: str) -> str:
    return "passive" if slot == "P" else slot

def build_parser(
    slot_map: dict[str, SlotParser],
    champion_name: str,
    *,
    cc_kinds: Mapping[str, str] | None = None,
    charge_rules: Mapping[str, ChargeRule] | None = None,
) -> Callable[..., dict[str, dict[str, Any]]]:
    ordered: list[tuple[str, SlotParser]] = []
    for phase in PHASE_ORDER:
        for slot, parser in slot_map.items():
            parser_phase = getattr(parser, "phase", DAMAGE)
            if parser_phase not in PHASE_ORDER:
                raise ValueError(f"{champion_name} slot {slot!r}: unknown phase " f"{parser_phase!r} (must be one of {PHASE_ORDER})")
            if parser_phase == phase:
                ordered.append((slot, parser))

    declared_options: dict[str, Any] | None = None
    declared_cc_kinds: Mapping[str, str] = dict(cc_kinds) if cc_kinds else {}
    declared_charge_rules: Mapping[str, ChargeRule] = (dict(charge_rules) if charge_rules else {})
    declared_result_keys = frozenset(_result_key(slot) for slot in declared_cc_kinds)

    def parse_abilities(
        champion_data: dict[str, Any],
        level: int,
        total_ability_power: float,
        ability_ranks: dict[str, int] | None = None,
        *,
        champion_options: dict[str, Any] | None = None,
        champion_stats: dict[str, float] | None = None,
        target_stats: dict[str, float] | None = None,
    ) -> dict[str, dict[str, Any]]:
        nonlocal declared_options
        if declared_options is None:
            declared_options = declared_option_defaults(champion_name)
        stats = build_stats_context(champion_stats, total_ability_power)
        target = dict(target_stats) if target_stats else {}
        resource_type = str(champion_data.get("resource", "NONE"))
        results: dict[str, dict[str, Any]] = {}

        for slot, parser in ordered:
            ctx = SlotCtx(
                slot=slot,
                champion_name=champion_name,
                abilities=champion_data.get("abilities", {}),
                level=level,
                stats=stats,
                target=target,
                options=champion_options or {},
                results=results,
                ability_ranks=ability_ranks,
                option_defaults=declared_options,
                champion_data=champion_data,
            )
            entry = parser(ctx)
            if entry is not None:
                _stamp_slot_facts(entry, ctx, level=level, resource_type=resource_type, charge_rule=declared_charge_rules.get(slot),)
                results[_result_key(slot)] = entry

        for slot, declared_cc in declared_cc_kinds.items():
            entry = results.get(_result_key(slot))
            if entry is not None:
                _apply_module_cc(entry, declared_cc, champion_name, slot)
        declared_by_key = {_result_key(s): k for s, k in declared_cc_kinds.items()}
        for result_key, entry in results.items():
            emitted = EmittedSlot(champion_name, result_key)
            _resolve_pending_control_events(emitted, entry)
            certify_shared_instant(emitted, entry)
            validate_entry_keys(emitted, entry)
            _refuse_undeclared_part_cc(emitted, entry, declared_result_keys)
            _validate_cc_event_contract(emitted, entry, declared_by_key.get(result_key))

        return results

    if cc_kinds is not None:
        parse_abilities.cc_kinds = declared_cc_kinds
    if charge_rules is not None:
        parse_abilities.charge_rules = declared_charge_rules
    return parse_abilities
