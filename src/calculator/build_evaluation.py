from collections.abc import Iterable, Mapping
from typing import Any

from .build_receipts import _public_build_receipt
from .defensive_effects import resolve_starting_defenses
from .fight_params import FightParams
from .optimizer_candidates import _build_gold
from .participant_timeline import build_participant_timeline
from .pipeline import run_fight

_DEFAULT_RUN_FIGHT = run_fight
from .timeline_coverage import aggregate_timeline_coverage, applicability_exclusion_sources
from .work_counters import WorkCounterSink


def evaluate_build(
    champion_data: dict[str, Any],
    level: int,
    items: list[dict[str, Any]],
    fight_params: FightParams | tuple[FightParams, ...],
    *,
    objective: str,
    gold_budget: int | None = None,
    timeline_audit: dict[str, Any] | None = None,
    require_complete_timeline: bool = False,
    combat_context: dict[str, Any] | None = None,
    work_counters: WorkCounterSink | None = None,
    fast_evaluator: Any = None,
    include_tiebreakers: bool = False,
) -> float:
    if work_counters is not None:
        work_counters.measured_proposals += 1
    if (
        fast_evaluator is not None
        and run_fight is _DEFAULT_RUN_FIGHT
        and combat_context is None
        and objective in {"total_damage", "dps", "damage_per_gold", "effective_health"}
        and not require_complete_timeline
    ):
        if gold_budget is not None and _build_gold(items) > gold_budget:
            return float("-inf")
        fast_score = fast_evaluator.eval_items(items)
        if fast_score is not None:
            if work_counters is not None:
                work_counters.score_memo_misses += 1
            if timeline_audit is not None:
                exact_sources, coarse_sources, complete = fast_evaluator.coverage_for(items)
                timeline_audit["evaluations"] += 1
                timeline_audit["exact_sources"].update(exact_sources)
                timeline_audit["coarse_sources"].update(coarse_sources)
                if not complete:
                    timeline_audit["partial_evaluations"] += 1
                    cov_receipt = {"complete": False, "exact_sources": sorted(exact_sources), "coarse_sources": sorted(coarse_sources)}
                    timeline_audit.setdefault("withheld_builds", {})[_build_receipt_key(items)] = _public_build_receipt(
                        items, cov_receipt, "partial_event_order"
                    )
            return fast_score
    score_memo = combat_context.get("score_memo") if combat_context else None
    if score_memo is None:
        return _evaluate_build_uncached(
            champion_data,
            level,
            items,
            fight_params,
            objective=objective,
            gold_budget=gold_budget,
            timeline_audit=timeline_audit,
            require_complete_timeline=require_complete_timeline,
            combat_context=combat_context,
            work_counters=work_counters,
            include_tiebreakers=include_tiebreakers,
        )
    memo_key = (tuple(item["name"] for item in items), include_tiebreakers)
    hit = score_memo.get(memo_key)
    # An entry cached without a timeline_audit (e.g. purchase baseline outside
    # the candidate audit) carries no audit delta or withheld-build receipt;
    # serving it to an audited caller would silently omit it from receipts.
    if hit is not None and timeline_audit is not None and hit[1] is None:
        hit = None
    if hit is not None:
        score, audit_delta = hit
        if timeline_audit is not None and audit_delta is not None:
            timeline_audit["evaluations"] += audit_delta["evaluations"]
            timeline_audit["partial_evaluations"] += audit_delta["partial_evaluations"]
            timeline_audit["excluded_evaluations"] += audit_delta["excluded_evaluations"]
            timeline_audit["exact_sources"].update(audit_delta["exact_sources"])
            timeline_audit["coarse_sources"].update(audit_delta["coarse_sources"])
            timeline_audit["excluded_sources"].update(audit_delta["excluded_sources"])
        return score
    audit_before = (
        None
        if timeline_audit is None
        else (
            timeline_audit["evaluations"],
            timeline_audit["partial_evaluations"],
            timeline_audit["excluded_evaluations"],
            set(timeline_audit["exact_sources"]),
            set(timeline_audit["coarse_sources"]),
            set(timeline_audit["excluded_sources"]),
        )
    )
    score = _evaluate_build_uncached(
        champion_data,
        level,
        items,
        fight_params,
        objective=objective,
        gold_budget=gold_budget,
        timeline_audit=timeline_audit,
        require_complete_timeline=require_complete_timeline,
        combat_context=combat_context,
        work_counters=work_counters,
        include_tiebreakers=include_tiebreakers,
    )
    audit_delta = None
    if audit_before is not None:
        audit_delta = {
            "evaluations": timeline_audit["evaluations"] - audit_before[0],
            "partial_evaluations": (timeline_audit["partial_evaluations"] - audit_before[1]),
            "excluded_evaluations": (timeline_audit["excluded_evaluations"] - audit_before[2]),
            "exact_sources": timeline_audit["exact_sources"] - audit_before[3],
            "coarse_sources": timeline_audit["coarse_sources"] - audit_before[4],
            "excluded_sources": (timeline_audit["excluded_sources"] - audit_before[5]),
        }
    score_memo[memo_key] = (score, audit_delta)
    return score


def _evaluate_build_uncached(
    champion_data: dict[str, Any],
    level: int,
    items: list[dict[str, Any]],
    fight_params: FightParams | tuple[FightParams, ...],
    *,
    objective: str,
    gold_budget: int | None = None,
    timeline_audit: dict[str, Any] | None = None,
    require_complete_timeline: bool = False,
    combat_context: dict[str, Any] | None = None,
    work_counters: WorkCounterSink | None = None,
    include_tiebreakers: bool = False,
) -> float:
    if work_counters is not None:
        work_counters.score_memo_misses += 1
    if gold_budget is not None and _build_gold(items) > gold_budget:
        return float("-inf")
    targets = fight_params if isinstance(fight_params, tuple) else (fight_params,)
    if combat_context is not None and (combat_context.get("enemies") or combat_context.get("allies")):
        base_params = targets[0]
        stats = base_params.pre_combat_stats(champion_data, level, items)
        defenses = resolve_starting_defenses(champion_data["name"], level, stats, items, item_options=base_params.item_options)
        combat = build_participant_timeline(
            champion_data,
            level,
            items,
            base_params,
            main_stats=stats,
            main_defenses=defenses,
            enemies=list(combat_context.get("enemies", [])),
            allies=list(combat_context.get("allies", [])),
            pair_result_cache=combat_context.get("pair_result_cache"),
            search_context=combat_context.get("search_context"),
            include_receipt=objective in ("physical_damage", "magic_damage"),
            published=False,
            reuse_main_stats=not base_params.ally_stat_bonuses,
        )
        coverage = combat.get("timeline_coverage", {})
        excluded_sources = applicability_exclusion_sources(coverage) if require_complete_timeline else []
        if timeline_audit is not None:
            timeline_audit["evaluations"] += 1
            timeline_audit["exact_sources"].update(coverage.get("exact_sources", []))
            timeline_audit.setdefault("build_coverages", {})[_build_receipt_key(items)] = dict(coverage)
            if excluded_sources:
                timeline_audit["excluded_evaluations"] += 1
                timeline_audit["excluded_sources"].update(excluded_sources)
                timeline_audit.setdefault("withheld_builds", {})[_build_receipt_key(items)] = _public_build_receipt(
                    items, coverage, "candidate_excluded_unresolved_timing", exclusion_type="applicability"
                )
            else:
                timeline_audit["coarse_sources"].update(coverage.get("coarse_sources", []))
            if not coverage.get("complete", False) and not excluded_sources:
                timeline_audit["partial_evaluations"] += 1
                timeline_audit.setdefault("withheld_builds", {})[_build_receipt_key(items)] = _public_build_receipt(
                    items, coverage, ("candidate_withheld_partial_event_order" if require_complete_timeline else "partial_event_order")
                )
        if require_complete_timeline and not coverage.get("complete", False):
            return float("-inf")
        main_row = next((row for row in combat.get("breakdown", []) if row.get("participant_id") == "main"), None)
        if main_row is None:
            return float("-inf")
        if objective == "physical_damage":
            death_time = next(
                row["survival"]["death_time"] for row in combat.get("participants", []) if row.get("participant_id") == "main"
            )
            cutoff = base_params.fight_duration_seconds if death_time is None else death_time
            return sum(
                float(event["damage"])
                for event in combat.get("events", [])
                if event.get("attacker") == "main" and event.get("damage_type") == "physical" and float(event["time"]) <= cutoff
            )
        if objective == "magic_damage":
            death_time = next(
                row["survival"]["death_time"] for row in combat.get("participants", []) if row.get("participant_id") == "main"
            )
            cutoff = base_params.fight_duration_seconds if death_time is None else death_time
            return sum(
                float(event["damage"])
                for event in combat.get("events", [])
                if event.get("attacker") == "main" and event.get("damage_type") == "magic" and float(event["time"]) <= cutoff
            )
        if objective == "team_outcome":
            ally_damage = sum(float(row["total_damage"]) for row in combat.get("breakdown", []) if row.get("team") in ("main", "ally"))
            enemy_damage = sum(float(row["total_damage"]) for row in combat.get("breakdown", []) if row.get("team") == "enemy")
            primary_score = ally_damage - enemy_damage
        elif objective == "total_damage":
            primary_score = float(main_row["total_damage"])
        else:
            primary_score = float(main_row["total_damage"])

        if include_tiebreakers:
            main_survival = next((row["survival"] for row in combat.get("participants", []) if row.get("participant_id") == "main"), {})
            effective_health = max(0.0, float(main_survival.get("effective_health", 0.0)))
            duration = base_params.fight_duration_seconds
            kill_margin = sum(
                duration - float(row["survival"]["death_time"])
                for row in combat.get("participants", [])
                if row.get("team") == "enemy" and row["survival"]["death_time"] is not None
            )
            return primary_score + kill_margin * 1e-4 + effective_health * 1e-9
        return primary_score
    results: list[dict[str, Any]] = []
    for target_params in targets:
        if run_fight is _DEFAULT_RUN_FIGHT:
            result = run_fight(champion_data, level, items, target_params, score_only=True)
        else:
            result = run_fight(champion_data, level, items, target_params)
        results.append(result)
    coverage = aggregate_timeline_coverage(results)
    excluded_sources = applicability_exclusion_sources(coverage) if require_complete_timeline else []
    if timeline_audit is not None:
        timeline_audit["evaluations"] += 1
        timeline_audit["exact_sources"].update(coverage["exact_sources"])
        if excluded_sources:
            timeline_audit["excluded_evaluations"] += 1
            timeline_audit["excluded_sources"].update(excluded_sources)
            timeline_audit.setdefault("withheld_builds", {})[_build_receipt_key(items)] = _public_build_receipt(
                items, coverage, "candidate_excluded_unresolved_timing", exclusion_type="applicability"
            )
        else:
            timeline_audit["coarse_sources"].update(coverage["coarse_sources"])
        if not coverage["complete"] and not excluded_sources:
            timeline_audit["partial_evaluations"] += 1
            timeline_audit.setdefault("withheld_builds", {})[_build_receipt_key(items)] = _public_build_receipt(
                items, coverage, ("candidate_withheld_partial_event_order" if require_complete_timeline else "partial_event_order")
            )
    if require_complete_timeline and not coverage["complete"]:
        return float("-inf")

    def included(entry: Mapping[str, Any]) -> bool:
        if objective == "physical_damage":
            return entry.get("damage_type") == "physical"
        if objective == "magic_damage":
            return entry.get("damage_type") == "magic"
        return True

    total = sum(entry.get("total_damage", 0.0) for result in results for entry in result.get("breakdown", {}).values() if included(entry))
    if objective == "total_damage":
        total = sum(result.get("total_damage", 0.0) for result in results)

    return total


def build_timeline_coverage(
    champion_data: dict[str, Any], level: int, items: list[dict[str, Any]], fight_params: FightParams | tuple[FightParams, ...]
) -> dict[str, Any]:
    targets = fight_params if isinstance(fight_params, tuple) else (fight_params,)
    results = [run_fight(champion_data, level, items, target_params) for target_params in targets]
    return aggregate_timeline_coverage(results)


def _build_receipt_key(items: Iterable[dict[str, Any]]) -> tuple[str, ...]:
    return tuple(str(item.get("name", "")) for item in items)
