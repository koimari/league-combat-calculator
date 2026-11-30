from __future__ import annotations

from typing import Any

from ..build import Program
from ..walk import WalkResult
from .breakdown import breakdown_leaves
from .leaf import LeafWriter
from .survival import participant_paths, survival_leaves

__all__ = ["score", "score_leaves"]


def score_leaves(program: Program, result: WalkResult, writer: LeafWriter) -> dict[str, Any]:
    payload: dict[str, Any] = {}
    root = writer.block(payload, "")
    rows = survival_leaves(program, result, writer, participant_paths(program))
    root.measured("duration", float(result.duration))
    root.raw(
        "participants",
        [
            {
                "participant_id": actor.participant_id,
                "team": actor.team,
                "champion": actor.champion_data["name"],
                "level": actor.level,
                "survival": rows[actor.participant_id],
            }
            for actor in program.actors
        ],
    )
    root.raw("breakdown", breakdown_leaves(program, result, writer))
    root.structure("timeline_coverage", result.timeline_coverage)
    if writer.records:
        payload["dispositions"] = writer.entries()
    return payload


def score(program: Program, result: WalkResult) -> dict[str, Any]:
    return score_leaves(program, result, LeafWriter())
