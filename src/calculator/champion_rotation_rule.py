from __future__ import annotations

from collections.abc import Callable, Collection, Mapping, Sequence
from typing import Any

from .ability_dps_matrix import _matrix_dps_rows, rank_ability_dps
from .cast_dependency import CastDependency, ResolvedCycleError
from .cast_edge_markers import _recast_parent, detect_aoe_cap
from .cast_edge_resolution import _kahn_order, resolved_edges
from .cast_order_overrides import ComboRule
from .champions import (get_champion_cast_dependencies, get_champion_option_rotation, get_champion_options_meta, parse_champion_abilities,)
from .data_registry import data_version
from .fight.cast_slots import DEFAULT_CAST_ORDER
from .stats import calculate_total_stats

_DERIVED_RULE_CACHE: dict[tuple[str, frozenset[tuple[str, Any]] | None, int], ComboRule] = {}

def _canonical_kit_parse(champion_data: Mapping[str, Any], champion_options: Mapping[str, Any] | None = None,) -> dict[str, dict[str, Any]]:

    data = dict(champion_data)
    stats = calculate_total_stats(data, 11, [])
    return parse_champion_abilities(
        data,
        11,
        stats["ability_power"],
        ability_ranks=None,
        champion_stats=stats,
        target_stats={"target_max_health": 2000.0, "target_current_health": 2000.0, "target_missing_health": 0.0},
        champion_options=champion_options,
    )

def _freeze_option_value(value: Any) -> Any:
    if isinstance(value, Mapping):
        return tuple(sorted((str(key), _freeze_option_value(item)) for key, item in value.items()))
    if isinstance(value, (list, tuple)):
        return tuple(_freeze_option_value(item) for item in value)
    return value

def _option_signature(champion_name: str, champion_options: Mapping[str, Any] | None) -> frozenset[tuple[str, Any]] | None:
    if not champion_options:
        return None

    declared = {str(opt["key"]) for opt in get_champion_options_meta(champion_name)["options"]}
    return frozenset((key, _freeze_option_value(champion_options[key])) for key in sorted(champion_options) if key in declared)

def _fit_rule_to_fight(
    cached: ComboRule,
    champion_name: str,
    fight_slots: Collection[str],
    certified_order: list[str] | None,
) -> ComboRule:
    available = [s for s in cached.order if s in fight_slots]
    base = [s for s in (certified_order or list(DEFAULT_CAST_ORDER)) if s in fight_slots]
    for slot in base:
        if slot not in available:
            available.append(slot)
    return ComboRule(
        champion=champion_name,
        order=tuple(available) if available else cached.order,
        rationale=cached.rationale,
        sources=cached.sources,
        setup=cached.setup,
        consume=cached.consume,
        aoe=dict(cached.aoe),
        derived=True,
    )

def derive_champion_rule(
    champion_name: str,
    ability_damages: Mapping[str, Any],
    champion_data: Mapping[str, Any],
    certified_order: list[str] | None = None,
    champion_options: Mapping[str, Any] | None = None,
    *,
    declarations: Sequence[CastDependency] | None = None,
) -> ComboRule:
    fight_slots = {s for s in ability_damages if isinstance(ability_damages.get(s), Mapping)}
    signature = _option_signature(champion_name, champion_options)
    cache_key = (champion_name, signature, data_version())
    memoised = declarations is None
    cached = _DERIVED_RULE_CACHE.get(cache_key) if memoised else None
    if cached is not None:
        return _fit_rule_to_fight(cached, champion_name, fight_slots, certified_order)

    def remember(rule: ComboRule) -> ComboRule:
        if memoised:
            _DERIVED_RULE_CACHE[cache_key] = rule
        return _fit_rule_to_fight(rule, champion_name, fight_slots, certified_order)

    ability_damages = _canonical_kit_parse(champion_data, champion_options)

    base = [s for s in (certified_order or list(DEFAULT_CAST_ORDER)) if isinstance(ability_damages.get(s), Mapping)]
    aoe = {
        s: detect_aoe_cap(champion_data, s, recast_of=_recast_parent(ability_damages[s]))
        for s in ability_damages
        if isinstance(ability_damages[s], Mapping)
    }

    meta = get_champion_options_meta(champion_name)
    rotations = get_champion_option_rotation(champion_name)
    slot_options: dict[str, list[str]] = {}
    option_receipts: list[str] = []
    for opt in meta["options"]:
        key = str(opt["key"])
        decl = rotations.get(key)
        if not decl:
            option_receipts.append(f"option {key} (unclassified rotation semantics)")
            continue
        role = str(decl["role"])
        slot = decl.get("slot")
        if role in ("setup", "consume", "execute"):
            if slot:
                slot_options.setdefault(slot, []).append(key)
            else:
                slot_options.setdefault("__all__", []).append(key)
            option_receipts.append(
                f"option {key} ({role}"
                + (f", slot {slot}" if slot else "")
                + (f", consumes {decl['setup_slot']}" if decl.get("setup_slot") else "")
                + ")"
            )
        elif role in ("self_state", "irrelevant"):
            option_receipts.append(f"option {key} ({role}" + (f", slot {slot}" if slot else "") + ")")
        elif role == "unsupported":
            option_receipts.append(f"option {key} (unsupported rotation semantics)")

    if declarations is None:
        declarations = get_champion_cast_dependencies(champion_name)
    merged, _receipt = resolved_edges(champion_name, ability_damages, champion_data, slot_options, declarations=declarations,)
    edges = list(merged)

    if not edges:
        unclassified = [line for line in option_receipts if "unclassified" in line or "unsupported" in line]
        if unclassified:
            rationale = (
                f"{champion_name} has option(s) not yet classified for "
                "rotation semantics: "
                + "; ".join(unclassified)
                + ". The certified module order"
                + (" " + " → ".join(certified_order) if certified_order else " (engine default Q → Q2 → W → E → R)")
                + " is kept exactly as reviewed."
            )
        else:
            rationale = (
                f"{champion_name} has no detectable setup/consume signal in the "
                "atomized ability data — no DoT/poison/mark/stack consumer, no "
                "resistance shred, no damage-amplifying buff, no missing-health "
                "execute. The certified module order"
                + (" " + " → ".join(certified_order) if certified_order else " (engine default Q → Q2 → W → E → R)")
                + " is kept exactly as reviewed; the flat kit derives no reorder."
            )
            if option_receipts:
                rationale += (" Declared options classified for rotation: " + ", ".join(option_receipts) + ".")
        rule = ComboRule(
            champion=champion_name,
            order=tuple(base),
            rationale=rationale,
            sources=("no setup/consume atoms detected (flat kit)", *tuple(option_receipts),),
            setup=(),
            consume=(),
            aoe=aoe,
            derived=True,
        )
        return remember(rule)

    base_idx = {s: i for i, s in enumerate(base)}
    outgoing = {s: any(e.setup == s for e in edges) for s in base}

    def tie_base(s: str) -> tuple[int, int]:
        return (0 if outgoing.get(s) else 1, base_idx.get(s, 99))

    stable = _kahn_order(base, edges, tie_base)
    if stable is None and declarations:
        raise ResolvedCycleError(
            f"{champion_name}: the declared and inferred edges form a cycle "
            "in this parse — "
            + "; ".join(f"{e.setup}->{e.consume} ({e.origin} {e.kind})" for e in edges)
            + ". A declaration and the detector disagree about the kit's "
            "order; settle it in the module rather than falling back."
        )
    if stable is None:
        rationale = (
            f"{champion_name}'s detected setup/consume edges form a cycle "
            "(conflicting atoms) — the certified module order "
            + (" ".join(certified_order) if certified_order else "Q → Q2 → W → E → R")
            + " is kept; the ambiguous atoms are listed for the F4 swarm."
        )
        sources = tuple(e.sentence() for e in edges) + tuple(option_receipts)
        rule = ComboRule(
            champion=champion_name,
            order=tuple(base),
            rationale=rationale,
            sources=sources,
            setup=tuple(sorted({e.setup for e in edges})),
            consume=tuple(sorted({e.consume for e in edges})),
            aoe=aoe,
            derived=True,
        )
        return remember(rule)

    fight_dps = rank_ability_dps(ability_damages, target_count=1, aoe=aoe)
    dps_idx = {s: i for i, (s, *_) in enumerate(fight_dps)}

    def tie_by(idx: Mapping[str, int]) -> Callable[[str], tuple[Any, ...]]:
        return lambda s: (idx.get(s, 10**9), 0 if outgoing.get(s) else 1, base_idx.get(s, 99),)

    fight_order = _kahn_order(base, edges, tie_by(dps_idx))
    use_dps_order = fight_order is not None
    if fight_order is not None:
        for point_rows in _matrix_dps_rows(champion_name, champion_data, aoe):
            idx = {s: i for i, (s, *_) in enumerate(point_rows)}
            if _kahn_order(base, edges, tie_by(idx)) != fight_order:
                use_dps_order = False
                break

    order = fight_order if use_dps_order else stable

    setup = tuple(sorted({e.setup for e in edges}))
    consume = tuple(sorted({e.consume for e in edges}))
    source_lines = [e.sentence() for e in edges] + list(option_receipts)
    if use_dps_order:
        source_lines.append(
            "free slots ranked by per-rank DPS (total_raw / effective cooldown) — "
            "consistent across the L1/L18 x no-items/magic/physical/spellblade matrix"
        )
    else:
        source_lines.append(
            "DPS ranking is build-sensitive across the reference matrix — free slots "
            "keep their certified/base relative order (deterministic)"
        )
    rationale_lines = [e.sentence() for e in edges]
    if use_dps_order:
        rationale_lines.append(
            "Remaining abilities are ranked by per-rank DPS at the fight's stats "
            "(total_raw / effective cooldown, AoE-weighted) — the ranking is "
            "consistent across the level/build reference matrix."
        )
    else:
        rationale_lines.append(
            "The DPS ranking between the unconstrained abilities is build-sensitive "
            "across the reference matrix, so they keep their certified/base relative "
            "order — the derivation is deterministic across levels and items."
        )
    rationale_lines.append(f"Derived order: {' → '.join(order)}.")
    rule = ComboRule(
        champion=champion_name,
        order=tuple(order),
        rationale=" ".join(rationale_lines),
        sources=tuple(source_lines),
        setup=setup,
        consume=consume,
        aoe=aoe,
        derived=True,
    )
    return remember(rule)
