from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from ...interaction_effects import public_physical_damage_reduction
from ..build import Program
from ..precision import round_field
from ..walk import WalkResult
from .leaf import LeafWriter
from .survival_blocks import (_CONDITIONAL_STATE_BLOCKS, _cleanse_receipt, _combat_state_blocks, _optional_time, _rune_state_blocks,)

__all__ = ["participant_paths", "survival", "survival_leaves"]

def participant_paths(program: Program) -> tuple[str, ...]:
    return tuple(f"participants[{index}].survival" for index in range(len(program.actors)))

def survival_leaves(program: Program, result: WalkResult, writer: LeafWriter, prefixes: Sequence[str],) -> dict[str, dict[str, Any]]:
    if len(prefixes) != len(program.actors):
        raise ValueError(
            f"{len(prefixes)} leaf paths for {len(program.actors)} participants; "
            "a row published at a path nobody named is a leaf with no entry"
        )
    states = result.states
    combatants = program.actors
    folds = result.survival
    if len(folds) != len(states):
        raise ValueError(
            f"the walk settled {len(states)} states and folded {len(folds)} "
            "survival rows; a published row whose numbers the walk did not "
            "fold is a number this projection would have to invent"
        )
    rows: dict[str, dict[str, Any]] = {}
    grey = result.grey_health
    for index, state in enumerate(states):
        participant_id = combatants[index].participant_id
        pools = state["pools"]
        fold = folds[index]
        threshold_shield = pools.threshold_shield
        threshold_health = pools.threshold_health
        row: dict[str, Any] = {}
        rows[participant_id] = row
        leaf = writer.block(row, prefixes[index])
        leaf.measured("max_health", round_field("max_health", pools.max_health))
        leaf.measured("ending_health", round_field("ending_health", pools.health))
        leaf.measured("ending_health_ratio", round_field("ending_health_ratio", fold.ending_health_ratio),)
        leaf.measured("damage_taken", round_field("damage_taken", pools.damage_taken))
        leaf.measured("overkill", round_field("overkill", pools.overkill))
        leaf.measured("health_damage", round_field("health_damage", pools.health_damage))
        leaf.measured("shield_absorbed", round_field("shield_absorbed", pools.shield_absorbed))
        leaf.measured("healing_received", round_field("healing_received", state["healing_received"]),)
        leaf.measured("overhealing", round_field("overhealing", state["overhealing"]))
        leaf.measured("healing_reduced", round_field("healing_reduced", state["healing_reduced"]))
        leaf.measured("support_shield_received", round_field("support_shield_received", state["support_shield_received"]),)
        leaf.measured("support_shield_expired", round_field("support_shield_expired", pools.shield_expired),)
        leaf.measured("temporary_health_received", round_field("temporary_health_received", state["temporary_health_received"]),)
        leaf.measured("temporary_health_until", round_field("temporary_health_until", state["temporary_health_until"]),)
        leaf.raw("temporary_health_expired_at", state["temporary_health_expired_at"])
        leaf.raw("temporary_health_source", state["temporary_health_source"])
        leaf.measured(
            "permanent_bonus_health_received",
            round_field("permanent_bonus_health_received", state["permanent_bonus_health_received"],),
        )
        leaf.structure(
            "permanent_bonus_health_events",
            [{"recipient": participant_id, **event} for event in state["permanent_bonus_health_events"]],
        )
        leaf.measured("effective_health", round_field("effective_health", fold.effective_health),)
        leaf.measured("remaining_shield", round_field("remaining_shield", fold.remaining_shield),)
        leaf.measured("starting_shield", round_field("starting_shield", state["starting_shield"]))
        leaf.measured("healing_reduction_until", round_field("healing_reduction_until", state["healing_reduction_until"]),)
        leaf.raw("healing_reduction_window_sources", sorted(state["healing_reduction_window_sources"]),)
        leaf.structure("healing_reduction_events", [{"recipient": participant_id, **event} for event in state["healing_reduction_events"]],)
        leaf.measured("venom_until", round_field("venom_until", state["venom_until"]))
        leaf.measured("venom_factor", round_field("venom_factor", pools.venom_factor))
        leaf.structure("venom_events", [{"recipient": participant_id, **event} for event in state["venom_events"]],)
        leaf.raw("survived_window", state["death_time"] is None)
        leaf.optional_measured("death_time", _optional_time("death_time", state["death_time"]))
        leaf.optional_measured("first_death_time", _optional_time("first_death_time", state["first_death_time"]),)
        leaf.raw("revived", bool(state["revived"]))
        leaf.optional_measured("revive_time", _optional_time("revive_time", state["revive_time"]))
        leaf.measured("revive_health_restored", round_field("revive_health_restored", state["revive_health_restored"]),)
        leaf.raw("revive_source", state["revive_source"])
        if state["revive_stasis_windows"]:
            leaf.structure("revive_stasis", [dict(window) for window in state["revive_stasis_windows"]],)
        leaf.raw("terminal_phase", state["terminal_phase"])
        leaf.optional_measured("execute_time", _optional_time("execute_time", state["execute_time"]))
        leaf.raw("execute_source", state["execute_source"])
        leaf.measured("stasis_until", round_field("stasis_until", state["stasis_until"]))
        leaf.raw("stasis_started_at", state["stasis_started_at"])
        leaf.raw("stasis_source", state["stasis_source"])
        leaf.measured("crowd_control_until", round_field("crowd_control_until", state["crowd_control_until"]),)
        leaf.measured("crowd_control_immunity_until", round_field("crowd_control_immunity_until", state["crowd_control_immunity_until"]),)
        leaf.raw("crowd_control_immunity_source", state["crowd_control_immunity_source"])
        if fold.crowd_control_immunity is not None:
            leaf.structure("crowd_control_immunity", {"recipient": participant_id, **fold.crowd_control_immunity},)
        leaf.structure("crowd_control_intervals", [{"recipient": participant_id, **event} for event in state["crowd_control_intervals"]],)
        if state.get("cleanse") is not None:
            leaf.structure("cleanse", _cleanse_receipt(state, fold, participant_id))
        if state.get("cleanse_use") is not None:
            leaf.structure("cleanse_use", dict(state["cleanse_use"]))
        if state.get("cleanse_denied"):
            leaf.structure("cleanse_denied", [dict(entry) for entry in state["cleanse_denied"]])
        if state.get("crowd_control_resisted"):
            leaf.structure("crowd_control_resisted", [dict(entry) for entry in state["crowd_control_resisted"]],)
        for block in _CONDITIONAL_STATE_BLOCKS:
            if state.get(block) is not None:
                leaf.structure(block, dict(state[block]))
        leaf.measured("action_downtime", round_field("action_downtime", fold.action_downtime))
        leaf.structure(
            "action_downtime_intervals",
            [
                {
                    "recipient": participant_id,
                    **event,
                    "start": round_field("action_downtime_intervals.start", event["start"]),
                    "end": round_field("action_downtime_intervals.end", event["end"]),
                }
                for event in state["action_downtime_intervals"]
            ],
        )
        leaf.structure("projectile_defense", fold.projectile_defense)
        leaf.raw("projectile_defense_blocked", list(state["projectile_defense_blocked"]))
        leaf.measured("invulnerable_until", round_field("invulnerable_until", state["invulnerable_until"]),)
        leaf.measured("untargetable_until", round_field("untargetable_until", state["untargetable_until"]),)
        leaf.raw("spell_shield_used", bool(state["spell_shield_used"]))
        leaf.raw("spell_shield_source", state["spell_shield_source"])
        leaf.raw("spell_shield_heal_triggered", bool(state["spell_shield_heal_triggered"]))
        leaf.optional_measured(
            "spell_shield_until",
            (None if state["spell_shield_until"] == float("inf") else round_field("spell_shield_until", state["spell_shield_until"])),
        )
        if fold.spell_shield is not None:
            leaf.structure("spell_shield", fold.spell_shield)
        _rune_state_blocks(state, row, leaf)
        _combat_state_blocks(state, row, leaf)
        leaf.raw("threshold_shield_triggered", bool(threshold_shield is not None and threshold_shield.triggered),)
        leaf.raw("threshold_shield_expired_at", (threshold_shield.expired_at if threshold_shield is not None else None),)
        leaf.raw("threshold_health_triggered", bool(threshold_health is not None and threshold_health.triggered),)
        leaf.measured(
            "damage_deferral_fraction",
            round_field("damage_deferral_fraction", float(combatants[index].defenses.damage_deferral_fraction),),
        )
        leaf.measured("damage_deferral_pending", round_field("damage_deferral_pending", state["damage_deferral_pending"]),)
        leaf.measured("damage_deferral_cleared", round_field("damage_deferral_cleared", state["damage_deferral_cleared"]),)
        leaf.raw("defy_triggered", bool(state["defy_triggered"]))
        leaf.optional_measured("defy_trigger_time", _optional_time("defy_trigger_time", state["defy_trigger_time"]),)
        leaf.measured("defy_heal_received", round_field("defy_heal_received", state["defy_heal_received"]),)
        physical_damage_reduction = state.get("physical_damage_reduction")
        if physical_damage_reduction is not None:
            leaf.structure("physical_damage_reduction", public_physical_damage_reduction(physical_damage_reduction),)
        if index == 0 and grey is not None and grey.get("source"):
            leaf.measured("grey_health_stored", round_field("grey_health_stored", float(grey["grey_health_stored"])),)
            leaf.measured("grey_health_consumed", round_field("grey_health_consumed", float(grey["grey_health_consumed"])),)
            leaf.raw("grey_health_source", str(grey["source"]))
    return rows

def survival(program: Program, result: WalkResult) -> dict[str, dict[str, Any]]:
    return survival_leaves(program, result, LeafWriter(), participant_paths(program))
