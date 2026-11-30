import math
import time
from dataclasses import replace
from typing import Any

from . import build_evaluation, build_receipts, fast_eval, item_coverage, optimizer_candidates
from .application_errors import NoCompleteEventOrder
from .build_evaluation import _build_receipt_key
from .build_search import _greedy_fill, _hill_climb, _score_with_swap
from .champion_loadout import ResolvedLoadout
from .data_fetcher import get_item_by_name
from .fight_params import FightParams
from .item_coverage import require_optimizer_item_coverage
from .loadout_rules import role_quest_legal_items, role_scoped_shop_items, validate_resolved_loadout
from .optimizer_candidates import _build_gold, _conflicts_with_build, _get_occupied_groups, _legal_locked_shop_item, item_gold
from .participant_timeline import CoupledSearchContext
from .program.views.leaf import RankingWriter, name_every_number
from .work_counters import WorkCounterSink

def _optimize_dispositions(payload: dict[str, Any]) -> dict[str, dict[str, object]]:
    return name_every_number(payload, RankingWriter())

def optimize_build(
    champion_data: dict[str, Any],
    level: int,
    *,
    fight_params: FightParams | None = None,
    objective: str = "total_damage",
    locked_items: list[str] | None = None,
    locked_boots: str | None = None,
    max_legendary_slots: int = 5,
    target_fight_params: tuple[FightParams, ...] | None = None,
    boots_tier: int = 2,
    gold_budget: int | None = None,
    require_complete_timeline: bool = False,
    enemy_loadouts: list[ResolvedLoadout] | None = None,
    ally_loadouts: list[ResolvedLoadout] | None = None,
    include_boots: bool = True,
    work_counters: WorkCounterSink | None = None,
    use_compiled_walk: bool = True,
) -> dict[str, Any]:
    start_time = time.perf_counter()

    if fight_params is None:
        fight_params = FightParams.from_request({}, deterministic=True)
    elif not fight_params.deterministic:
        fight_params = replace(fight_params, deterministic=True)

    if target_fight_params:
        target_count = len(target_fight_params)
        fight_params = tuple(
            replace(
                params,
                deterministic=True,
                roster_target_index=target_index,
                roster_target_count=target_count,
            )
            for target_index, params in enumerate(target_fight_params)
        )

    timeline_audit = {
        "evaluations": 0,
        "partial_evaluations": 0,
        "excluded_evaluations": 0,
        "exact_sources": set(),
        "coarse_sources": set(),
        "excluded_sources": set(),
        "build_coverages": {},
        "withheld_builds": {},
    }
    eval_kwargs = {
        "fight_params": fight_params,
        "objective": objective,
        "gold_budget": gold_budget,
        "timeline_audit": timeline_audit,
        "require_complete_timeline": require_complete_timeline,
        "combat_context": (
            {"enemies": list(enemy_loadouts or ()), "allies": list(ally_loadouts or ())}
            if enemy_loadouts or ally_loadouts
            else None
        ),
        "work_counters": work_counters,
    }
    if eval_kwargs["combat_context"] is not None:
        eval_kwargs["combat_context"]["pair_result_cache"] = {}
        eval_kwargs["combat_context"]["score_memo"] = {}
        eval_kwargs["combat_context"]["search_context"] = CoupledSearchContext(
            work_counters=work_counters,
            compiled_walk_enabled=use_compiled_walk,
        )
    coupled_objective = bool(enemy_loadouts or ally_loadouts)

    legal_legendaries = optimizer_candidates.get_eligible_legendaries()
    legal_boots = optimizer_candidates.get_eligible_boots(tier=boots_tier)
    base_params = fight_params[0] if isinstance(fight_params, tuple) else fight_params
    all_legendaries = role_quest_legal_items(
        role_scoped_shop_items(
            item_coverage.optimizer_supported_items(legal_legendaries), base_params.role
        ),
        base_params.role,
        base_params.role_quest_complete,
    )
    all_boots = item_coverage.optimizer_supported_items(legal_boots)

    resolved_locked = []
    locked_names = set()
    if locked_items:
        for name in locked_items:
            if name:
                item = get_item_by_name(name)
                if not _legal_locked_shop_item(item):
                    raise ValueError(f"{name} is not an ordinary non-boots shop item")
                require_optimizer_item_coverage(item)
                item_gold(item)
                resolved_locked.append(item)
                locked_names.add(name)

    resolved_locked_boots = None
    boots_locked = False
    if locked_boots:
        if not include_boots:
            raise ValueError("locked_boots cannot be used when include_boots is false")
        resolved_locked_boots = get_item_by_name(locked_boots)
        require_optimizer_item_coverage(resolved_locked_boots)
        boots_locked = True

    validate_resolved_loadout(
        resolved_locked,
        boots=resolved_locked_boots,
        role=(
            fight_params[0].role
            if isinstance(fight_params, tuple)
            else fight_params.role
        ),
        role_quest_complete=(
            fight_params[0].role_quest_complete
            if isinstance(fight_params, tuple)
            else fight_params.role_quest_complete
        ),
    )
    if (
        not coupled_objective
        and not isinstance(fight_params, tuple)
        and objective == "total_damage"
        and not require_complete_timeline
    ):
        eval_pool = [*all_legendaries, *all_boots, *resolved_locked]
        if resolved_locked_boots is not None:
            eval_pool.append(resolved_locked_boots)
        eval_kwargs["fast_evaluator"] = fast_eval.compile_one_rot_evaluator(
            champion_data, level, fight_params, eval_pool
        )
    locked_gold = _build_gold(
        ([resolved_locked_boots] if resolved_locked_boots else []) + resolved_locked
    )
    if gold_budget is not None and locked_gold > gold_budget:
        raise ValueError(
            f"Locked items cost {locked_gold:,} gold, above the {gold_budget:,} budget"
        )

    slots_to_fill = max(0, max_legendary_slots - len(resolved_locked))
    fill_boots = include_boots and not boots_locked

    pool = [i for i in all_legendaries if i["name"] not in locked_names]
    boots_pool = all_boots if fill_boots else []

    total_evals = 0

    seeds: list[dict[str, Any] | None] = [None]

    if slots_to_fill > 0 and not coupled_objective:
        ad_items = sorted(
            pool,
            key=lambda i: i.get("stats", {}).get("attackDamage", {}).get("flat", 0),
            reverse=True,
        )
        if ad_items:
            seeds.append(ad_items[0])

        ap_items = sorted(
            pool,
            key=lambda i: i.get("stats", {}).get("abilityPower", {}).get("flat", 0),
            reverse=True,
        )
        if ap_items and (not ad_items or ap_items[0]["name"] != ad_items[0]["name"]):
            seeds.append(ap_items[0])

    best_legendaries = None
    best_boots = None
    best_score = -1.0
    ranked_candidates: dict[
        tuple[tuple[str, ...], str | None],
        tuple[list[dict[str, Any]], dict[str, Any] | None, float],
    ] = {}

    def remember_candidate(
        legendaries: list[dict[str, Any]],
        boots: dict[str, Any] | None,
        score: float,
    ) -> None:
        if not math.isfinite(score):
            return
        key = (
            tuple(sorted(item["name"] for item in legendaries)),
            boots["name"] if boots else None,
        )
        previous = ranked_candidates.get(key)
        if previous is None or score > previous[2]:
            ranked_candidates[key] = (list(legendaries), boots, score)

    exact_mode = slots_to_fill <= 1
    if exact_mode:
        legendary_options = [list(resolved_locked)]
        if slots_to_fill == 1:
            occupied = _get_occupied_groups(resolved_locked)
            legendary_options = [
                [*resolved_locked, candidate]
                for candidate in pool
                if not _conflicts_with_build(candidate["name"], occupied)
            ]
        boot_options = (
            [resolved_locked_boots]
            if resolved_locked_boots is not None
            else list(boots_pool)
        )
        if not boot_options:
            boot_options = [None]
        for legendaries in legendary_options:
            for boots in boot_options:
                score = build_evaluation.evaluate_build(
                    champion_data,
                    level,
                    ([boots] if boots else []) + legendaries,
                    **eval_kwargs,
                )
                total_evals += 1
                remember_candidate(legendaries, boots, score)
                if score > best_score:
                    best_score = score
                    best_legendaries = legendaries
                    best_boots = boots
        seeds = []

    for seed in seeds:
        legendaries, boots, greedy_score = _greedy_fill(
            champion_data,
            level,
            resolved_locked,
            resolved_locked_boots,
            slots_to_fill=slots_to_fill,
            fill_boots=fill_boots,
            pool=pool,
            boots_pool=boots_pool,
            eval_kwargs=eval_kwargs,
            seed_item=seed,
        )
        total_evals += len(pool) * slots_to_fill + len(boots_pool)

        legendaries, boots, hc_score, hc_evals = _hill_climb(
            champion_data,
            level,
            legendaries,
            boots,
            locked_legendary_names=locked_names,
            locked_boots=boots_locked,
            pool=pool,
            boots_pool=boots_pool,
            eval_kwargs=eval_kwargs,
            max_iterations=3 if coupled_objective else 10,
            initial_score=greedy_score,
        )
        total_evals += hc_evals
        remember_candidate(legendaries, boots, hc_score)

        if hc_score > best_score:
            best_score = hc_score
            best_legendaries = legendaries
            best_boots = boots

    if best_legendaries is not None and not exact_mode and not coupled_objective:
        for slot_index, current_item in enumerate(best_legendaries):
            if current_item["name"] in locked_names:
                continue
            other_items = [
                item
                for index, item in enumerate(best_legendaries)
                if index != slot_index
            ]
            other_names = {item["name"] for item in other_items}
            other_groups = _get_occupied_groups(other_items)
            for candidate in pool:
                if candidate["name"] in other_names:
                    continue
                if _conflicts_with_build(candidate["name"], other_groups):
                    continue
                trial, score = _score_with_swap(
                    champion_data,
                    level,
                    best_legendaries,
                    slot_index,
                    candidate=candidate,
                    boots=best_boots,
                    eval_kwargs=eval_kwargs,
                )
                total_evals += 1
                remember_candidate(trial, best_boots, score)

        if not boots_locked:
            for candidate in boots_pool:
                if best_boots and candidate["name"] == best_boots["name"]:
                    continue
                score = build_evaluation.evaluate_build(
                    champion_data,
                    level,
                    [candidate, *best_legendaries],
                    **eval_kwargs,
                )
                total_evals += 1
                remember_candidate(best_legendaries, candidate, score)

    elapsed = time.perf_counter() - start_time

    legendary_names = [i["name"] for i in best_legendaries] if best_legendaries else []
    boots_name = best_boots["name"] if best_boots else None
    ranked = sorted(
        ranked_candidates.values(), key=lambda value: value[2], reverse=True
    )
    if not ranked:
        constraint = f" within {gold_budget:,} gold" if gold_budget is not None else ""
        qualifier = " event-ordered" if require_complete_timeline else ""
        message = (
            f"No complete legal{qualifier} build fits the selected "
            f"constraints{constraint} for "
            f"{champion_data.get('name', 'the selected champion')}; this champion's "
            "current event package has no complete candidate timeline"
        )
        if require_complete_timeline:
            raise NoCompleteEventOrder(message, champion=champion_data["name"])
        raise ValueError(message)
    duration = (
        fight_params[0].fight_duration_seconds
        if isinstance(fight_params, tuple)
        else fight_params.fight_duration_seconds
    )
    public_ranked = []
    for rank, (legendaries, boots, score) in enumerate(ranked[:2], start=1):
        build_items = ([boots] if boots else []) + legendaries
        coupled_receipt = (
            timeline_audit.get("build_coverages", {}).get(
                _build_receipt_key(build_items)
            )
            if coupled_objective
            else None
        )
        public_ranked.append(
            {
                "rank": rank,
                "items": [item["name"] for item in legendaries],
                "boots": boots["name"] if boots else None,
                "total_damage": round(score, 1),
                "team_fight_value": round(score, 1) if coupled_objective else None,
                "dps": round(score / duration, 1),
                "gold": _build_gold(build_items),
                "timeline_coverage": coupled_receipt
                or build_evaluation.build_timeline_coverage(
                    champion_data,
                    level,
                    build_items,
                    fight_params,
                ),
            }
        )

    coverage_candidates = list(legal_legendaries)
    if not boots_locked:
        coverage_candidates.extend(legal_boots)
    candidate_coverage = item_coverage.optimizer_candidate_coverage(coverage_candidates)
    search_timeline_coverage = build_receipts.public_search_timeline_coverage(
        timeline_audit
    )
    timeline_withheld_candidates = sorted(
        timeline_audit.get("withheld_builds", {}).values(),
        key=lambda row: (tuple(row.get("items", [])), row.get("boots") or ""),
    )
    certified_best = (
        exact_mode
        and candidate_coverage["complete"]
        and search_timeline_coverage["complete"]
    )
    if coupled_objective and require_complete_timeline and ranked:
        certified_best = True

    payload = {
        "items": legendary_names,
        "boots": boots_name,
        "total_damage": round(ranked[0][2], 1),
        "team_fight_value": round(ranked[0][2], 1) if coupled_objective else None,
        "objective": objective,
        "max_legendary_slots": max_legendary_slots,
        "optimization_time_ms": round(elapsed * 1000, 1),
        "evaluations": total_evals,
        "target_count": len(fight_params) if isinstance(fight_params, tuple) else 1,
        "ranked_builds": public_ranked,
        "timeline_coverage": public_ranked[0]["timeline_coverage"],
        "search_timeline_coverage": search_timeline_coverage,
        "search_guarantee": (
            (
                (
                    "event_ordered_candidates_with_explicit_exclusions"
                    if require_complete_timeline
                    and timeline_audit["excluded_evaluations"] > 0
                    else (
                        "exhaustive_event_ordered_candidates"
                        if require_complete_timeline
                        and timeline_audit["partial_evaluations"] > 0
                        else "exhaustive_legal_candidates"
                    )
                )
                if candidate_coverage["complete"]
                else "exhaustive_modeled_candidates"
            )
            if exact_mode
            else "local_search"
        ),
        "is_certified_best": certified_best,
        "selection_certification": (
            "event_ordered_local_search"
            if coupled_objective and require_complete_timeline and ranked
            else (
                "exhaustive_event_ordered"
                if certified_best
                else (
                    "event_ordered_item_scope_gap"
                    if search_timeline_coverage["complete"]
                    else "partial_or_unexhaustive"
                )
            )
        ),
        "candidate_coverage": candidate_coverage,
        "timeline_withheld_evaluations": (
            timeline_audit["partial_evaluations"] if require_complete_timeline else 0
        ),
        "timeline_excluded_evaluations": (
            timeline_audit["excluded_evaluations"] if require_complete_timeline else 0
        ),
        "timeline_excluded_sources": sorted(timeline_audit["excluded_sources"]),
        "timeline_withheld_candidate_count": len(timeline_withheld_candidates),
        "timeline_withheld_candidates": timeline_withheld_candidates,
        "gold_budget": gold_budget,
    }
    payload["dispositions"] = _optimize_dispositions(payload)
    return payload
