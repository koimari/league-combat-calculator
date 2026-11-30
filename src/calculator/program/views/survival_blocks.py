from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from ...event_row_field import optional_field
from ..precision import round_field
from ..walk import SurvivalFold
from .leaf import LeafBlock

def _optional_time(field: str, value: float | None) -> float | None:
    return None if value is None else round_field(field, value)

def _combat_state_blocks(state: Mapping[str, Any], row: dict[str, Any], leaf: LeafBlock) -> None:
    force: dict[str, Any] = {}
    row["force_of_nature"] = force
    inner = leaf.nested(force, "force_of_nature")
    inner.raw("stacks", int(state["force_stacks"]))
    inner.measured("stacks_until", round_field("force_of_nature.stacks_until", state["force_stacks_until"]),)
    inner.structure("events", list(state["force_stack_events"]))
    inner.measured(
        "dynamic_bonus_magic_resistance",
        round_field(
            "force_of_nature.dynamic_bonus_magic_resistance",
            optional_field(state, "dynamic_bonus_magic_resistance", float) or 0.0,
        ),
    )
    jaksho: dict[str, Any] = {}
    row["jaksho"] = jaksho
    inner = leaf.nested(jaksho, "jaksho")
    inner.raw("stacks", int(state["jaksho_stacks"]))
    inner.structure("events", list(state["jaksho_stack_events"]))
    inner.measured(
        "dynamic_bonus_armor",
        round_field("jaksho.dynamic_bonus_armor", optional_field(state, "dynamic_bonus_armor", float) or 0.0,),
    )
    inner.measured(
        "dynamic_bonus_magic_resistance",
        round_field("jaksho.dynamic_bonus_magic_resistance", optional_field(state, "dynamic_bonus_magic_resistance", float) or 0.0,),
    )

def _rune_state_blocks(state: Mapping[str, Any], row: dict[str, Any], leaf: LeafBlock) -> None:
    guardian: dict[str, Any] = {}
    row["guardian"] = guardian
    inner = leaf.nested(guardian, "guardian")
    inner.measured("cooldown_until", round_field("guardian.cooldown_until", state["guardian_cooldown_until"]),)
    inner.structure("trigger_events", list(state["guardian_trigger_events"]))
    aftershock: dict[str, Any] = {}
    row["aftershock"] = aftershock
    inner = leaf.nested(aftershock, "aftershock")
    inner.measured("until", round_field("aftershock.until", state["aftershock_until"]))
    inner.measured("bonus_armor", round_field("aftershock.bonus_armor", float(state["aftershock_bonus_armor"])),)
    inner.measured(
        "bonus_magic_resistance",
        round_field("aftershock.bonus_magic_resistance", float(state["aftershock_bonus_magic_resistance"]),),
    )
    inner.structure("trigger_events", list(state["aftershock_trigger_events"]))

def _cleanse_receipt(state: Mapping[str, Any], fold: SurvivalFold, participant_id: str) -> dict[str, Any]:
    receipt = dict(state["cleanse"])
    receipt["intervals_after"] = [{"recipient": participant_id, **event} for event in state["crowd_control_intervals"]]
    receipt["downtime_after"] = round_field("cleanse.downtime_after", fold.crowd_control_downtime)
    return receipt

_CONDITIONAL_STATE_BLOCKS = ("passive_cost", "canister", "pickup", "passive_cooldown", "passive_state", "ragnarok_immunity",)
