from __future__ import annotations

from typing import Any

from ..build import Program
from ..precision import round_field
from ..walk import WalkResult
from .leaf import LeafWriter

__all__ = ["breakdown", "breakdown_leaves"]

def breakdown_leaves(program: Program, result: WalkResult, writer: LeafWriter, prefix: str = "breakdown",) -> list[dict[str, Any]]:
    if len(result.outcomes) != len(program.actors):
        raise ValueError(
            "the walk folded "
            f"{len(result.outcomes)} outcomes for a program of "
            f"{len(program.actors)} participants; a breakdown row with no "
            "participant behind it is a number about nobody"
        )
    rows: list[dict[str, Any]] = []
    for index, outcome in enumerate(result.outcomes):
        row: dict[str, Any] = {}
        leaf = writer.block(row, f"{prefix}[{index}]")
        leaf.raw("participant_id", outcome.participant_id)
        leaf.raw("team", outcome.team)
        leaf.raw("champion", outcome.champion)
        leaf.measured("total_damage", round_field("total_damage", outcome.total_damage))
        leaf.structure("sources", list(outcome.sources))
        leaf.measured("outgoing_damage_before_death", round_field("outgoing_damage_before_death", outcome.total_damage),)
        leaf.measured("incoming_damage", round_field("incoming_damage", outcome.incoming_damage),)
        leaf.measured("health_damage", outcome.health_damage)
        leaf.measured("shield_absorbed", outcome.shield_absorbed)
        leaf.measured("effective_health", outcome.effective_health)
        leaf.measured("healing_received", outcome.healing_received)
        leaf.measured("healing_reduced", outcome.healing_reduced)
        leaf.measured("support_shield_received", outcome.support_shield_received)
        leaf.measured("support_value", round_field("support_value", outcome.support_value))
        leaf.measured("healing_output", round_field("healing_output", outcome.healing_output))
        if outcome.utility_outcomes is not None:
            leaf.structure("utility_outcomes", outcome.utility_outcomes)
        leaf.raw("survived_window", bool(outcome.survived_window))
        leaf.optional_measured("death_time", outcome.death_time)
        rows.append(row)
    return rows

def breakdown(program: Program, result: WalkResult) -> list[dict[str, Any]]:
    return breakdown_leaves(program, result, LeafWriter())
