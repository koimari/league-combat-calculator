from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from ..build import Program
from ..precision import round_field
from ..walk import WalkResult
from .leaf import DISCARD, LeafWriter
from .survival import participant_paths, survival_leaves
from .view_tag import ViewTag

__all__ = ["tdd", "tdd_leaves"]

def tdd_leaves(program: Program, result: WalkResult, writer: LeafWriter, rows: Mapping[str, dict[str, Any]],) -> dict[str, Any]:
    fold = result.objective
    block: dict[str, Any] = {}
    leaf = writer.block(block, "objective", ViewTag.APPLIED)
    leaf.measured(
        "main_team_damage_before_death",
        round_field("objective.main_team_damage_before_death", fold.main_team_damage_before_death,),
    )
    leaf.measured(
        "enemy_team_damage_before_death",
        round_field("objective.enemy_team_damage_before_death", fold.enemy_team_damage_before_death,),
    )
    leaf.raw("surviving_main_team", int(fold.surviving_main_team))
    leaf.raw("focus_participant_id", program.focus)
    leaf.measured("focus_damage_before_death", round_field("objective.focus_damage_before_death", fold.focus_damage_before_death),)
    leaf.structure("focus_survival", rows.get(program.focus))
    leaf.measured("focus_support_value", round_field("objective.focus_support_value", fold.focus_support_value),)
    leaf.structure("focus_utility_outcomes", result.utility_by_actor.get(program.focus, {}))
    leaf.measured("focus_healing", round_field("objective.focus_healing", fold.focus_healing),)
    leaf.measured("main_team_effective_health", round_field("objective.main_team_effective_health", fold.main_team_effective_health),)
    leaf.measured("enemy_team_effective_health", round_field("objective.enemy_team_effective_health", fold.enemy_team_effective_health),)
    leaf.measured("total_support_value", round_field("objective.total_support_value", fold.total_support_value),)
    leaf.measured("total_healing_reduced", round_field("objective.total_healing_reduced", fold.total_healing_reduced),)
    return block

def tdd(program: Program, result: WalkResult) -> dict[str, Any]:
    writer = LeafWriter()
    rows = survival_leaves(program, result, DISCARD, participant_paths(program))
    block = tdd_leaves(program, result, writer, rows)
    return {**block, "dispositions": writer.entries()}
