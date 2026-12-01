from collections.abc import Collection, Iterable
from typing import Any

from . import build_evaluation
from .loadout_rules import ITEM_TO_EXCLUSIVITY_GROUPS
from .optimizer_candidates import _conflicts_with_build, _get_occupied_groups


def _batch_score(champion_data: dict[str, Any], level: int, trials: list[list[dict[str, Any]]], eval_kwargs: dict[str, Any]) -> list[float]:
    fe = eval_kwargs.get("fast_evaluator")
    if (
        fe is not None
        and eval_kwargs.get("combat_context") is None
        and eval_kwargs.get("gold_budget") is None
        and not eval_kwargs.get("require_complete_timeline")
        and eval_kwargs.get("objective", "total_damage") in {"total_damage", "dps", "damage_per_gold", "effective_health"}
        and trials
    ):
        scores = fe.eval_batch(trials)
        if scores is not None:
            wc = eval_kwargs.get("work_counters")
            if wc is not None:
                wc.measured_proposals += len(trials)
                wc.score_memo_misses += len(trials)
            ta = eval_kwargs.get("timeline_audit")
            if ta is not None:
                ex, co, _ = fe.coverage_for(trials[0])
                ta["evaluations"] += len(trials)
                ta["exact_sources"].update(ex)
                ta["coarse_sources"].update(co)
            return scores
    return [build_evaluation.evaluate_build(champion_data, level, t, **eval_kwargs) for t in trials]


def _greedy_fill(
    champion_data: dict[str, Any],
    level: int,
    locked_legendaries: list[dict[str, Any]],
    locked_boots: dict[str, Any] | None,
    *,
    slots_to_fill: int,
    fill_boots: bool,
    pool: Iterable[dict[str, Any]],
    boots_pool: list[dict[str, Any]],
    eval_kwargs: dict[str, Any],
    seed_item: dict[str, Any] | None = None,
) -> tuple[list[dict[str, Any]], dict[str, Any] | None, float]:
    current = list(locked_legendaries)
    boots = locked_boots
    pool_list = list(pool)

    if seed_item and slots_to_fill > 0 and seed_item["name"] not in {i["name"] for i in current}:
        occupied = _get_occupied_groups(current)
        if not _conflicts_with_build(seed_item["name"], occupied):
            current.append(seed_item)

    used_names = {i["name"] for i in current}
    build_groups = _get_occupied_groups(current)

    while len(current) < len(locked_legendaries) + slots_to_fill:
        cands: list[dict[str, Any]] = []
        trials: list[list[dict[str, Any]]] = []
        for candidate in pool_list:
            name = candidate["name"]
            if name in used_names or _conflicts_with_build(name, build_groups):
                continue
            trial_items = [boots, *current, candidate] if boots else [*current, candidate]
            cands.append(candidate)
            trials.append(trial_items)
        if not trials:
            break
        scores = _batch_score(champion_data, level, trials, eval_kwargs)
        best_score = -1.0
        best_item = None
        for candidate, score in zip(cands, scores):
            if score > best_score:
                best_score = score
                best_item = candidate
        if best_item is None:
            break
        current.append(best_item)
        used_names.add(best_item["name"])
        build_groups.update(ITEM_TO_EXCLUSIVITY_GROUPS.get(best_item["name"], ()))

    if fill_boots and boots_pool:
        trials = [[candidate, *current] for candidate in boots_pool]
        scores = _batch_score(champion_data, level, trials, eval_kwargs)
        best_score = -1.0
        best_boots = None
        for candidate, score in zip(boots_pool, scores):
            if score > best_score:
                best_score = score
                best_boots = candidate
        boots = best_boots

    final_items = ([boots] if boots else []) + current
    final_score = build_evaluation.evaluate_build(champion_data, level, final_items, **eval_kwargs)
    return current, boots, final_score


def _score_with_swap(
    champion_data: dict[str, Any],
    level: int,
    base: list[dict[str, Any]],
    index: int,
    *,
    candidate: dict[str, Any],
    boots: dict[str, Any] | None,
    eval_kwargs: dict[str, Any],
) -> tuple[list[dict[str, Any]], float]:
    trial = list(base)
    trial[index] = candidate
    trial_items = ([boots] if boots else []) + trial
    return trial, build_evaluation.evaluate_build(champion_data, level, trial_items, **eval_kwargs)


def _hill_climb(
    champion_data: dict[str, Any],
    level: int,
    legendaries: list[dict[str, Any]],
    boots: dict[str, Any] | None,
    *,
    locked_legendary_names: Collection[str],
    locked_boots: bool,
    pool: Iterable[dict[str, Any]],
    boots_pool: list[dict[str, Any]],
    eval_kwargs: dict[str, Any],
    max_iterations: int = 10,
    initial_score: float | None = None,
) -> tuple[list[dict[str, Any]], dict[str, Any] | None, float, int]:
    current = list(legendaries)
    current_boots = boots
    evals = 0

    all_items = ([current_boots] if current_boots else []) + current
    if initial_score is None:
        best_score = build_evaluation.evaluate_build(champion_data, level, all_items, **eval_kwargs)
        evals += 1
    else:
        best_score = initial_score

    for _ in range(max_iterations):
        improved = False

        for slot_idx in range(len(current)):
            if current[slot_idx]["name"] in locked_legendary_names:
                continue

            current_names = {i["name"] for j, i in enumerate(current) if j != slot_idx}
            other_items = [i for j, i in enumerate(current) if j != slot_idx]
            other_groups = _get_occupied_groups(other_items)

            cands = [
                candidate
                for candidate in pool
                if candidate["name"] not in current_names
                and candidate["name"] != current[slot_idx]["name"]
                and not _conflicts_with_build(candidate["name"], other_groups)
            ]
            if not cands:
                continue
            trials_leg = []
            trials_all = []
            for candidate in cands:
                trial = list(current)
                trial[slot_idx] = candidate
                trials_leg.append(trial)
                trials_all.append(([current_boots] if current_boots else []) + trial)
            scores = _batch_score(champion_data, level, trials_all, eval_kwargs)
            for trial, score in zip(trials_leg, scores):
                evals += 1
                if score > best_score:
                    best_score = score
                    current = trial
                    improved = True
                    break

            if improved:
                break

        if not locked_boots and boots_pool and not improved:
            bcands = [c for c in boots_pool if not (current_boots and c["name"] == current_boots["name"])]
            if bcands:
                scores = _batch_score(champion_data, level, [[c, *current] for c in bcands], eval_kwargs)
                for candidate, score in zip(bcands, scores):
                    evals += 1
                    if score > best_score:
                        best_score = score
                        current_boots = candidate
                        improved = True
                        break
                    break

        if not improved:
            break

    return current, current_boots, best_score, evals
