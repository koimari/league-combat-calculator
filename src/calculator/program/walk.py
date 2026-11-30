from __future__ import annotations

import itertools
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, fields, replace
from types import MappingProxyType
from typing import Any

from ..control_intervals import merged_interval_duration
from ..delivery_classes import delivery_declarations_receipt
from ..projectile_defense import public_defense
from ..spell_shield_eligibility import spell_shield_rules_receipt
from ..survival.transitions import TransitionContext, finalize_states, run_survival_walk
from ..survival.typed_action import SurvivalAction
from ..work_counters import WorkCounterSink, record_walk
from .precision import round_field
from .rung import CompiledFast, Rung


@dataclass(frozen=True, slots=True)
class AttackerOutcome:
    participant_id: str
    team: str
    champion: str
    total_damage: float
    incoming_damage: float
    health_damage: float
    shield_absorbed: float
    effective_health: float
    healing_received: float
    healing_reduced: float
    support_shield_received: float
    support_value: float
    healing_output: float
    survived_window: bool
    death_time: float | None
    sources: tuple[Mapping[str, Any], ...] = ()
    utility_outcomes: Mapping[str, Any] | None = None


def _crowd_control_immunity(state: Mapping[str, Any]) -> dict[str, Any] | None:
    grants = state.get("crowd_control_immunity_grants") or ()
    if not grants:
        return None
    latest = grants[-1]
    eligibility = state.get("crowd_control_immunity_eligibility")
    return {
        "shield_source": latest["source"],
        "source_atoms": [dict(atom) for atom in latest.get("source_atoms", ())],
        "window": (eligibility.window.public_receipt() if eligibility is not None else None),
        "active_until": round_field("crowd_control_immunity.active_until", float(latest["expires_at"])),
        "reason_immunity_ended": latest.get("ended_reason"),
        "eligibility": (eligibility.public_receipt() if eligibility is not None else None),
        "blocked": [dict(entry) for entry in state.get("crowd_control_immunity_blocked", [])],
        "decisions": [dict(entry) for entry in state.get("crowd_control_immunity_decisions", [])],
    }


def _spell_shield(state: Mapping[str, Any]) -> dict[str, Any] | None:
    eligibility = state.get("spell_shield_eligibility")
    if eligibility is None:
        return None
    window = eligibility.window.public_receipt()
    if window["until"] == float("inf"):
        window["until"] = None
    blocked_cast = state["spell_shield_blocked_cast"]
    return {
        "source": state["spell_shield_source"],
        "window": window,
        "acceptance": eligibility.acceptance.public_receipt(),
        "block_rule": eligibility.block_rule,
        "rules": spell_shield_rules_receipt(),
        "uses_before": 1,
        "uses_after": state.get("spell_shield_uses_remaining"),
        "selected_cast_identity": (str(blocked_cast[-1]) if blocked_cast else None),
        "blocked_packets": [dict(entry) for entry in state.get("spell_shield_blocked_packets", [])],
        "decisions": [dict(entry) for entry in state.get("spell_shield_decisions", [])],
        "triggered_heal": (
            {
                "time": round_field("spell_shield.triggered_heal.time", float(state["spell_shield_heal_time"])),
                "amount": round_field("spell_shield.triggered_heal.amount", float(state["spell_shield_heal_amount"])),
                "delay": round_field("spell_shield.triggered_heal.delay", float(state["spell_shield_heal_delay"])),
                "source": state["spell_shield_heal_source"],
            }
            if state.get("spell_shield_heal_time") is not None
            else None
        ),
        "cooldown_seconds": state.get("spell_shield_cooldown_seconds"),
        "cooldown_atom": (dict(state["spell_shield_cooldown_atom"]) if state.get("spell_shield_cooldown_atom") is not None else None),
        "rearm": (state["spell_shield_rearm"].public_receipt() if state.get("spell_shield_rearm") is not None else None),
        "rearms": [dict(entry) for entry in state.get("spell_shield_rearm_events", [])],
    }


def _projectile_defense(state: Mapping[str, Any]) -> dict[str, Any] | None:
    base = public_defense(state["projectile_defense"])
    if base is None:
        return None
    base["remaining_uses"] = state.get("projectile_defense_uses_remaining")
    base["delivery_declarations"] = delivery_declarations_receipt()
    eligibility = state.get("projectile_defense_eligibility")
    if eligibility is not None and eligibility.selection.blocked_event_ids:
        matched = state.get("projectile_defense_event_id_matches", set())
        base["blocked_event_ids_unmatched"] = [event_id for event_id in eligibility.selection.blocked_event_ids if event_id not in matched]
    return base


@dataclass(frozen=True, slots=True)
class SurvivalFold:
    remaining_shield: float
    ending_health_ratio: float
    effective_health: float
    action_downtime: float
    crowd_control_downtime: float
    crowd_control_immunity: Mapping[str, Any] | None
    spell_shield: Mapping[str, Any] | None
    projectile_defense: Mapping[str, Any] | None


def survival_folds(states: Sequence[Mapping[str, Any]]) -> tuple[SurvivalFold, ...]:
    folds: list[SurvivalFold] = []
    for state in states:
        pools = state["pools"]
        folds.append(
            SurvivalFold(
                remaining_shield=sum((pools.magic_shield, pools.physical_shield, pools.general_shield)),
                ending_health_ratio=(pools.health / pools.max_health if pools.max_health > 0.0 else 0.0),
                effective_health=(
                    pools.max_health
                    + state["starting_shield"]
                    + state["support_shield_received"]
                    - pools.shield_expired
                    + state["healing_received"]
                ),
                action_downtime=merged_interval_duration(state["action_downtime_intervals"]),
                crowd_control_downtime=merged_interval_duration(state["crowd_control_intervals"]),
                crowd_control_immunity=_crowd_control_immunity(state),
                spell_shield=_spell_shield(state),
                projectile_defense=_projectile_defense(state),
            )
        )
    return tuple(folds)


@dataclass(frozen=True, slots=True)
class ObjectiveFold:
    main_team_damage_before_death: float
    enemy_team_damage_before_death: float
    surviving_main_team: int
    focus_damage_before_death: float
    focus_support_value: float
    focus_healing: float
    main_team_effective_health: float
    enemy_team_effective_health: float
    total_support_value: float
    total_healing_reduced: float


_WALK_SEQUENCE = itertools.count(1)


@dataclass(frozen=True, slots=True, eq=False)
class WalkOrigin:
    sequence: int = field(default_factory=lambda: next(_WALK_SEQUENCE))


@dataclass(frozen=True, slots=True)
class WalkResult:
    actions: tuple[SurvivalAction, ...]
    states: tuple
    coverage: tuple
    rung: Rung
    origin: WalkOrigin = field(default_factory=WalkOrigin, compare=False)
    duration: float = 0.0
    survival: tuple[SurvivalFold, ...] = ()
    outcomes: tuple[AttackerOutcome, ...] = ()
    grey_health: Mapping[str, Any] | None = None
    timeline_coverage: Mapping[str, Any] | None = None
    damage_events: tuple[Mapping[str, Any], ...] = ()
    healing_events: tuple[Mapping[str, Any], ...] = ()
    support_events: tuple[Mapping[str, Any], ...] = ()
    utility_by_actor: Mapping[str, Any] = MappingProxyType({})
    target_allocation: Mapping[str, Any] | None = None
    item_denial_receipts: tuple[Mapping[str, Any], ...] = ()
    objective: ObjectiveFold | None = None

    def projected(self, **folds: Any) -> WalkResult:
        unknown = sorted(set(folds) - _FOLD_FIELDS)
        if unknown:
            raise TypeError("the walk result declares no fold named " + ", ".join(unknown))
        return replace(self, **{name: tuple(value) if name in _SEQUENCE_FOLDS else value for name, value in folds.items()})


def walk(
    actions: list[SurvivalAction],
    ctx: TransitionContext,
    *,
    coverage: Sequence[Mapping[str, Any]] = (),
    rung: Rung = CompiledFast(),
    counters: WorkCounterSink | None = None,
) -> WalkResult:
    record_walk(counters)
    run_survival_walk(actions, ctx)
    finalize_states(ctx.states, ctx.duration)
    return WalkResult(
        actions=tuple(actions),
        states=tuple(ctx.states),
        coverage=tuple(coverage),
        rung=rung,
        duration=float(ctx.duration),
        survival=survival_folds(ctx.states),
    )


_FOLD_FIELDS = frozenset(
    record_field.name
    for record_field in fields(WalkResult)
    if record_field.name not in {"actions", "states", "coverage", "rung", "origin", "duration", "survival"}
)

_SEQUENCE_FOLDS = frozenset({"outcomes", "damage_events", "healing_events", "support_events", "item_denial_receipts"})

__all__ = ["AttackerOutcome", "ObjectiveFold", "SurvivalFold", "WalkResult", "survival_folds", "walk"]
