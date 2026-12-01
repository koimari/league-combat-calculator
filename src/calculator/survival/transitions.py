from __future__ import annotations

from ..event_row_field import build_stat_field, required_field
from ..heal_event_row import healed_source
import math
from collections.abc import Callable, Mapping, MutableMapping, Sequence
from dataclasses import dataclass, field
from functools import partial
from typing import Any, NamedTuple, Protocol

from ..state_machines import BonePlatingFSM, CelestialOppositionFSM, RegenWindowFSM, VenomWindowFSM
from .. import shield_ledger, shield_pools
from ..ability_spec import DamageClass
from ..cleanse_declarations import item_declaration, resolve_cleanse_item
from ..cleanse_eligibility import CAST_BLOCKING_CONTROL_KINDS, CleanseEligibility, resolve_excluded_kinds
from ..control_intervals import held_span, interval_active, movement_entry, truncate_intervals
from ..crowd_control_eligibility import (
    KNOWN_CONTROL_KINDS,
    CrowdControlDecision,
    CrowdControlEligibility,
    classify_control,
    immunity_holder,
)
from ..delivery_facts import CombatantFacts, DefenseWindow, stable_event_key
from ..healing_reduction import GRIEVOUS_WOUNDS_FACTOR, heal_and_shield_power_factor, matching_healing_reduction
from ..resistance import apply_armor_penetration, apply_magic_penetration, apply_resistance, reduce_resistance, rescale_mitigated
from ..spell_shield_eligibility import (
    SPELL_SHIELD_ONE_USE_RULE,
    SpellShieldComposition,
    SpellShieldEligibility,
    TriggeredHealRule,
    spell_shield_block_decision,
    spell_shield_group_key,
)
from ..state_timeline import SourceReceipt
from . import pricing
from .action_families import DamageAction
from .actions import action_key
from .classify import attack_class_of, damage_class_of, declared_modifier_classes
from .event_slots import EVENT_SLOTS, NO_SLOT
from .phases import TransitionRank
from .typed_action import ActionKind, LiveProbe, SurvivalAction

_DEFAULT_REVIVE_SOURCE = "Guardian Angel (Rebirth)"

_armed_field = partial(required_field, kind="armed kernel state entry", stamper="the transition in this module that armed it")


class SurvivalLedger(Protocol):
    records_annotations: bool
    records_event_fields: bool

    def write(self, action: SurvivalAction, **fields: Any) -> None: ...

    def annotate(self, action: SurvivalAction, **fields: Any) -> None: ...

    def restore(self, action: SurvivalAction, **fields: Any) -> None: ...

    def skip(self, action: SurvivalAction, reason: str, *, damage_phase: bool = False, preserve_reason: bool = False) -> None: ...

    def trigger_applied(self, action: SurvivalAction) -> bool: ...

    def mark_applied(self, action: SurvivalAction) -> None: ...

    def mark_blocked(self, action: SurvivalAction) -> None: ...

    def schedule_heal(self, heal_event: dict[str, Any], recipient_id: str) -> None: ...


_wound_profile_field = partial(required_field, kind="healing-reduction profile", stamper="healing_reduction.healing_reduction_profiles")


def resolve_grievous(profiles: tuple[dict[str, Any], ...], damage_type: str) -> tuple[float, float, tuple[str, ...]] | None:
    matching = matching_healing_reduction(profiles, damage_type) if profiles else ()
    if not matching:
        return None
    strongest = min(matching, key=lambda profile: float(_wound_profile_field(profile, "factor")))
    labels = tuple(f"{_wound_profile_field(profile, 'item')} · " f"{_wound_profile_field(profile, 'source')}" for profile in matching)
    return (float(_wound_profile_field(strongest, "factor")), float(_wound_profile_field(strongest, "duration")), labels)


def evaluate_live_raw_formula(raw_formula: Callable[..., float], missing_ratio: float, target_max_health: float) -> float:
    try:
        return max(0.0, float(raw_formula(missing_ratio, target_max_health)))
    except TypeError:
        return max(0.0, float(raw_formula(missing_ratio)))


def participant_pools(combatant: CombatantFacts) -> shield_pools.ShieldPools:
    defenses = combatant.defenses
    starting_health = getattr(getattr(combatant, "request", None), "current_health", None)
    return shield_pools.build_pools(
        max(0.0, float(build_stat_field(combatant.stats, "health"))),
        starting_health=(None if starting_health is None else max(0.0, float(starting_health))),
        magic_shield=float(defenses.magic_shield),
        physical_shield=float(defenses.physical_shield),
        general_shield=float(defenses.general_shield),
        threshold_shield_amount=max(0.0, float(defenses.threshold_shield_amount)),
        threshold_shield_health_ratio=max(0.0, float(defenses.threshold_shield_health_ratio)),
        threshold_shield_duration=max(0.0, float(defenses.threshold_shield_duration)),
        threshold_shield_damage_type=str(defenses.threshold_shield_damage_type),
        threshold_health_bonus=max(0.0, float(defenses.threshold_health_bonus)),
        threshold_health_heal=max(0.0, float(defenses.threshold_health_heal)),
        threshold_health_ratio=max(0.0, float(defenses.threshold_health_ratio)),
        threshold_health_duration=max(0.0, float(defenses.threshold_health_duration)),
    )


class RegenerationWindow(NamedTuple):
    owner: str
    total_melee: float
    total_reduced: float
    duration: float
    missing_health_cap: float
    tick_interval: float
    rune_owner: str = ""
    rune_missing_health_ratio: float = 0.0
    rune_duration: float = 0.0


class PlatingWindow(NamedTuple):
    owner: str
    flat: float
    hits: int
    window: float
    cooldown: float


class SubjectDefenseProfile(NamedTuple):
    jak_interval: float
    jak_max: int
    jak_bonus_multiplier: float
    force_interval: float
    force_duration: float
    force_max: int
    force_immobilize_stacks: int
    force_bonus_magic_resistance: float
    has_stack_items: bool
    regeneration: RegenerationWindow | None
    plating: PlatingWindow | None


def _subject_defense_profile(
    combatant: Any, regeneration: RegenerationWindow | None, plating: PlatingWindow | None = None
) -> SubjectDefenseProfile:
    defenses = combatant.defenses
    jak_interval = max(0.0, float(defenses.jaksho_stack_interval))
    jak_max = max(0, int(defenses.jaksho_max_stacks))
    force_interval = max(0.0, float(defenses.force_stack_interval))
    force_duration = max(0.0, float(defenses.force_stack_duration))
    force_max = max(0, int(defenses.force_max_stacks))
    return SubjectDefenseProfile(
        jak_interval=jak_interval,
        jak_max=jak_max,
        jak_bonus_multiplier=float(defenses.jaksho_bonus_resistance_multiplier),
        force_interval=force_interval,
        force_duration=force_duration,
        force_max=force_max,
        force_immobilize_stacks=int(defenses.force_immobilize_stacks),
        force_bonus_magic_resistance=float(defenses.force_bonus_magic_resistance),
        has_stack_items=bool((jak_interval > 0.0 and jak_max > 0) or (force_interval > 0.0 and force_max > 0)),
        regeneration=regeneration,
        plating=plating,
    )


@dataclass
class TransitionContext:
    duration: float
    states: list[dict[str, Any]]
    combatants: Sequence[CombatantFacts]
    index_of: Mapping[str, int]
    ledger: SurvivalLedger
    regeneration_windows: Sequence[RegenerationWindow | None]
    plating_windows: Sequence[PlatingWindow | None] = ()
    venom_profiles: list[tuple[float, float] | None] | None = None
    reduction_profiles: list[tuple[dict[str, Any], ...] | None] | None = None
    redirect_children: MutableMapping[int, Any] = field(default_factory=dict)
    redirect_gate_checked: set[int] = field(default_factory=set)
    redirect_cancelled: set[int] = field(default_factory=set)
    shield_presence_at_time: dict[tuple[int, float], bool] = field(default_factory=dict, repr=False)
    pending_self_shields: dict[int, list[SurvivalAction]] = field(default_factory=dict, repr=False)
    cast_delays: dict[tuple[int, tuple[float, float]], float] = field(default_factory=dict, repr=False)
    planned_cast_times: dict[int, tuple[float, ...]] = field(default_factory=dict, repr=False)
    pending_delays: dict[int, "PendingDelay"] = field(default_factory=dict, repr=False)
    records_annotations: bool = field(init=False)
    records_event_fields: bool = field(init=False)
    record_defy_damage: bool = field(init=False)
    stack_flags: list[bool] = field(init=False, repr=False)
    regeneration_flags: list[bool] = field(init=False, repr=False)
    plating_flags: list[bool] = field(init=False, repr=False)
    _defense_profiles: list[SubjectDefenseProfile] = field(init=False, repr=False)
    _heal_power: list[float] = field(init=False, repr=False)

    def __post_init__(self) -> None:
        self.records_annotations = bool(self.ledger.records_annotations)
        self.records_event_fields = bool(self.ledger.records_event_fields)
        self.record_defy_damage = any(float(combatant.defenses.defy_window) > 0.0 for combatant in self.combatants)
        if len(self.regeneration_windows) != len(self.combatants):
            raise ValueError(
                f"{len(self.regeneration_windows)} compiled regeneration "
                f"windows for {len(self.combatants)} participants; the "
                "sequence is participant-index-aligned, so a short one would "
                "give somebody else's window to the wrong subject"
            )
        if self.plating_windows and len(self.plating_windows) != len(self.combatants):
            raise ValueError(
                f"{len(self.plating_windows)} compiled plating windows for "
                f"{len(self.combatants)} participants; the sequence is "
                "participant-index-aligned, so a short one would give "
                "somebody else's reduction to the wrong subject"
            )
        plating = self.plating_windows or ((None,) * len(self.combatants))
        profiles = [
            _subject_defense_profile(combatant, window, armed)
            for combatant, window, armed in zip(self.combatants, self.regeneration_windows, plating, strict=False)
        ]
        self._defense_profiles = profiles
        self.stack_flags = [profile.has_stack_items for profile in profiles]
        self.regeneration_flags = [profile.regeneration is not None for profile in profiles]
        self.plating_flags = [profile.plating is not None for profile in profiles]
        self._heal_power = [heal_and_shield_power_factor(getattr(combatant, "stats", None)) for combatant in self.combatants]

    def defense_profile(self, subject: int) -> SubjectDefenseProfile:
        return self._defense_profiles[subject]

    def heal_power(self, caster: int) -> float:
        if not 0 <= caster < len(self._heal_power):
            return 1.0
        return self._heal_power[caster]

    def reductions_for(self, attacker: int) -> tuple[dict[str, Any], ...]:
        if self.reduction_profiles is None or not (0 <= attacker < len(self.reduction_profiles)):
            return ()
        profiles = self.reduction_profiles[attacker]
        return () if profiles is None else profiles


def grant_temporary_health(state: dict[str, Any], *, amount: float, until: float, source: str, refresh_source: bool = False) -> None:
    windows = state.setdefault("temporary_health_windows", [])
    if not windows and state["temporary_health_amount"] > 0.0:
        windows.append(
            {
                "amount": state["temporary_health_amount"],
                "until": state["temporary_health_until"],
                "source": state["temporary_health_source"],
                "refresh": True,
            }
        )
    existing = next((window for window in windows if refresh_source and window.get("refresh") and window["source"] == source), None)
    if existing is None:
        windows.append({"amount": amount, "until": until, "source": source, "refresh": refresh_source})
    else:
        existing["amount"] += amount
        existing["until"] = max(existing["until"], until)
    state["pools"].max_health += amount
    state["pools"].health += amount
    state["temporary_health_received"] += amount
    state["temporary_health_amount"] = sum(window["amount"] for window in windows)
    state["temporary_health_until"] = max(window["until"] for window in windows)
    state["temporary_health_source"] = source


def expire_support_buffs(state: Mapping[str, Any], event_time: float) -> None:
    buffs = state.get("support_buffs")
    if buffs:
        buffs[:] = [buff for buff in buffs if event_time < buff["until"]]


def expire_temporary_health(state: dict[str, Any], event_time: float) -> bool:
    windows = state.get("temporary_health_windows")
    if windows:
        expired = [window for window in windows if event_time >= window["until"]]
        if not expired:
            return False
        shield_pools.expire_temporary_max_health(state["pools"], sum(window["amount"] for window in expired))
        windows[:] = [window for window in windows if event_time < window["until"]]
        state["temporary_health_amount"] = sum(window["amount"] for window in windows)
        state["temporary_health_until"] = max((window["until"] for window in windows), default=0.0)
        state["temporary_health_expired_at"] = round(max(window["until"] for window in expired), 3)
        return True
    if state["temporary_health_amount"] <= 0.0 or state["temporary_health_until"] <= 0.0 or event_time < state["temporary_health_until"]:
        return False
    shield_pools.expire_temporary_max_health(state["pools"], state["temporary_health_amount"])
    state["temporary_health_amount"] = 0.0
    state["temporary_health_expired_at"] = round(state["temporary_health_until"], 3)
    state["temporary_health_until"] = 0.0
    return True


def update_combat_state(ctx: TransitionContext, action: SurvivalAction, state: dict[str, Any]) -> None:
    profile = ctx.defense_profile(action.subject)
    aftershock_active = state["aftershock_until"] > action.time
    if not profile.has_stack_items and not aftershock_active:
        state["dynamic_bonus_armor"] = 0.0
        state["dynamic_bonus_magic_resistance"] = 0.0
        return
    participant_id = ctx.combatants[action.subject].participant_id
    source_id = ctx.combatants[action.attacker].participant_id if 0 <= action.attacker < len(ctx.combatants) else ""
    if not source_id or source_id == participant_id:
        return
    if action.reactive or action.deferred:
        return
    if action.amount <= 0.0:
        return
    target_state = state

    jak_interval = profile.jak_interval
    jak_max = profile.jak_max
    if jak_interval > 0.0 and jak_max > 0:
        stacks = min(jak_max, max(0, math.floor(action.time / jak_interval)))
        if stacks != target_state["jaksho_stacks"]:
            target_state["jaksho_stacks"] = stacks
            target_state["jaksho_stack_events"].append({"time": round(action.time, 6), "stacks": stacks})
            ctx.ledger.write(action, jaksho_stacks=stacks)

    force_interval = profile.force_interval
    force_duration = profile.force_duration
    force_max = profile.force_max
    if action.damage_type == "magic" and force_interval > 0.0 and force_max > 0:
        last_time = target_state["force_last_stack_time"]
        if last_time is not None and force_duration > 0.0 and action.time - float(last_time) >= force_duration:
            target_state["force_stacks"] = 0
            target_state["force_last_stack_time"] = None
            target_state["force_cast_last_times"].clear()
        cast_key = str(action.ability_instance or f"{action.source_key}:{action.sequence or ''}")
        last_for_cast = target_state["force_cast_last_times"].get(cast_key)
        elapsed = float("inf") if last_for_cast is None else action.time - float(last_for_cast)
        if elapsed + 1e-9 >= force_interval:
            increment = max(1, profile.force_immobilize_stacks) if action.immobilized else 1
            target_state["force_stacks"] = min(force_max, target_state["force_stacks"] + increment)
            target_state["force_cast_last_times"][cast_key] = action.time
            target_state["force_last_stack_time"] = action.time
            target_state["force_stacks_until"] = action.time + force_duration
            target_state["force_stack_events"].append(
                {"time": round(action.time, 6), "stacks": target_state["force_stacks"], "immobilized": action.immobilized, "cast": cast_key}
            )
            ctx.ledger.write(action, force_stacks=target_state["force_stacks"])

    target_state["dynamic_bonus_armor"] = 0.0
    target_state["dynamic_bonus_magic_resistance"] = 0.0
    if jak_max > 0 and target_state["jaksho_stacks"] >= jak_max and profile.jak_bonus_multiplier > 0.0:
        multiplier = profile.jak_bonus_multiplier
        target_state["dynamic_bonus_armor"] += target_state["bonus_armor"] * multiplier
        target_state["dynamic_bonus_magic_resistance"] += target_state["bonus_magic_resistance"] * multiplier
    if force_max > 0 and target_state["force_stacks"] >= force_max and profile.force_bonus_magic_resistance > 0.0:
        target_state["dynamic_bonus_magic_resistance"] += profile.force_bonus_magic_resistance
    if aftershock_active:
        target_state["dynamic_bonus_armor"] += target_state["aftershock_bonus_armor"]
        target_state["dynamic_bonus_magic_resistance"] += target_state["aftershock_bonus_magic_resistance"]


def apply_declared_price(ctx: TransitionContext, action: SurvivalAction, state: Mapping[str, Any]) -> float | None:
    packet = action.declared
    price = pricing.price_declared_packet(
        packet,
        baseline_effective_armor=action.baseline_effective_armor,
        baseline_effective_mr=action.baseline_effective_mr,
        dynamic_bonus_armor=state.get("dynamic_bonus_armor", 0.0),
        dynamic_bonus_magic_resistance=state.get("dynamic_bonus_magic_resistance", 0.0),
    )
    if price.amount is None:
        ctx.ledger.write(
            action, declared_price_unavailable={"rule": packet.rule_id, "reason": price.refusal, "damage_type": packet.damage_type}
        )
        return None
    ctx.ledger.write(
        action,
        declared_price={
            "rule": packet.rule_id,
            "raw": round(float(packet.raw_amount), 6),
            "holder_amp": float(packet.holder_amp),
            "resistance": (None if price.resistance is None else round(price.resistance, 6)),
            "amount": round(price.amount, 6),
            **(
                {}
                if packet.routing is None
                else {"routing": {"router": packet.routing.router_rule_id, "damage_share": float(packet.routing.damage_share)}}
            ),
        },
    )
    return price.amount


def reprice_dynamic_resistance(ctx: TransitionContext, action: SurvivalAction, state: Mapping[str, Any]) -> float | None:
    damage_class = DamageClass.named(action.damage_type)
    if damage_class is None or not damage_class.is_mitigable:
        return None
    term, label = damage_class.resistance_term, damage_class.resistance_name
    armed_armor = state.get("dynamic_bonus_armor", 0.0)
    armed_mr = state.get("dynamic_bonus_magic_resistance", 0.0)
    delta = float(term(armor=armed_armor, magic_resistance=armed_mr) or 0.0)
    base_armor, base_mr = action.baseline_effective_armor, action.baseline_effective_mr
    baseline = term(armor=base_armor, magic_resistance=base_mr)
    if delta <= 0.0:
        return None
    if baseline is None or not math.isfinite(baseline):
        ctx.ledger.write(action, dynamic_resistance_unavailable=label)
        return None
    repriced = rescale_mitigated(max(0.0, action.amount), baseline, baseline + delta)
    ctx.ledger.write(
        action,
        dynamic_resistance={
            "type": label,
            "baseline_effective": round(baseline, 6),
            "delta": round(delta, 6),
            "effective": round(baseline + delta, 6),
            "factor": round(rescale_mitigated(1.0, baseline, baseline + delta), 6),
        },
    )
    return repriced


def apply_ichorshield(ctx: TransitionContext, state: dict[str, Any], action: SurvivalAction, excess: float) -> float:
    if str(action.healing_category) != "vamp":
        return 0.0
    state["ichorshield_current"] = min(state["ichorshield_current"], max(0.0, state["pools"].general_shield))
    capacity = max(0.0, state["ichorshield_cap"] - state["ichorshield_current"])
    converted = min(max(0.0, float(excess)), capacity)
    if converted <= 0.0:
        return 0.0
    state["ichorshield_current"] += converted
    shield_pools.grant(state["pools"], converted)
    state["support_shield_received"] += converted
    ctx.ledger.write(action, ichorshield_generated=round(converted, 6), ichorshield_total=round(state["ichorshield_current"], 6))
    return converted


def apply_overheal_shield(
    ctx: TransitionContext, state: dict[str, Any], action: SurvivalAction, excess: float, *, event_time: float
) -> float:
    if not action.overheal_to_shield:
        return 0.0
    if action.overheal_shield_cap <= 0.0 or action.overheal_shield_duration <= 0.0:
        return 0.0
    live_general = max(0.0, state["pools"].general_shield)
    room = max(0.0, action.overheal_shield_cap - live_general)
    converted = min(max(0.0, float(excess)), room)
    if converted <= 0.0:
        return 0.0
    shield_pools.grant(state["pools"], converted, expires_at=event_time + action.overheal_shield_duration)
    state["support_shield_received"] += converted
    ctx.ledger.write(action, overheal_shield_generated=round(converted, 6), overheal_shield_total=round(state["pools"].general_shield, 6))
    return converted


def recovery_is_gated(state: Mapping[str, Any], action: SurvivalAction, event_time: float) -> bool:
    if action.requires_damage_free_seconds <= 0.0:
        return False
    last_damage = state.get("last_damage_time")
    if last_damage is None:
        return False
    return event_time - float(last_damage) < action.requires_damage_free_seconds - 1e-9


def live_healing_factor(state: Mapping[str, Any], event_time: float) -> float:
    if event_time >= state["healing_reduction_until"]:
        return 1.0
    return float(state["healing_reduction_factor"])


def recovery_multiplier(state: Mapping[str, Any], action: SurvivalAction) -> float:
    if str(action.healing_category) == "vamp":
        return 1.0
    multiplier = float(state["healing_received_multiplier"])
    below_half_bonus = float(state.get("below_half_healing_bonus", 0.0) or 0.0)
    if below_half_bonus > 0.0 and state["pools"].max_health > 0.0 and state["pools"].health <= state["pools"].max_health * 0.5 + 1e-9:
        multiplier *= 1.0 + below_half_bonus
    return multiplier


_RUNE_REGEN_ARMED_UNTIL = "rune_regeneration_armed_until"


def _schedule_rune_regeneration(
    ctx: TransitionContext, action: SurvivalAction, *, state: dict[str, Any], window: RegenerationWindow, combatant: Any
) -> None:
    duration_value = window.rune_duration
    ratio = window.rune_missing_health_ratio
    if duration_value <= 0.0 or ratio <= 0.0:
        return
    armed_until = state.get(_RUNE_REGEN_ARMED_UNTIL)
    if armed_until is not None and action.time < float(armed_until) - 1e-9:
        return
    state[_RUNE_REGEN_ARMED_UNTIL] = action.time + duration_value
    steps = max(1, round(duration_value))
    step_seconds = duration_value / steps
    trigger_id = EVENT_SLOTS.text(action.event_slot)
    for step_index in range(1, steps + 1):
        ctx.ledger.schedule_heal(
            {
                "time": round(action.time + step_seconds * step_index, 6),
                "amount": 0.0,
                "amount_formula": (
                    lambda current_health, maximum_health, ratio=ratio, steps=steps: (
                        max(0.0, maximum_health - current_health) * ratio / steps
                    )
                ),
                "source": window.rune_owner,
                "kind": "regen",
                "attacker": combatant.participant_id,
                "target": combatant.participant_id,
                "_event_id": f"{trigger_id}:rune-regeneration:{step_index}",
                "_trigger_event_id": trigger_id,
                "sequence": step_index - 1,
            },
            combatant.participant_id,
        )


def schedule_regeneration_recovery(ctx: TransitionContext, action: SurvivalAction, state: dict[str, Any]) -> None:
    window = ctx.defense_profile(action.subject).regeneration
    if window is None:
        return
    event = action.event
    applied_to_health = float(event.get("_applied_to_health", 0.0) or 0.0) if event is not None else 0.0
    if applied_to_health <= 0.0:
        return
    combatant = ctx.combatants[action.subject]
    if window.rune_owner:
        _schedule_rune_regeneration(ctx, action, state=state, window=window, combatant=combatant)
    total_melee = window.total_melee
    total_reduced = window.total_reduced
    missing_cap = window.missing_health_cap
    duration_value = window.duration
    tick = window.tick_interval
    if missing_cap <= 0.0 or duration_value <= 0.0 or tick <= 0.0:
        return
    current_state = state
    missing_ratio = (
        max(0.0, 1.0 - current_state["pools"].health / current_state["pools"].max_health)
        if current_state["pools"].max_health > 0.0
        else 0.0
    )
    if missing_ratio <= 0.0:
        return
    source_key = action.source_key
    is_basic_or_on_hit = action.basic_attack or source_key == "auto_attacks" or source_key.startswith(("on_hit_", "on_hit_once_"))
    ranged = str(combatant.champion_data.get("attackType", "MELEE")).upper() != "MELEE"
    total_cap = total_reduced if ranged or not is_basic_or_on_hit else total_melee
    total = total_cap * min(1.0, missing_ratio / missing_cap)
    if total <= 0.0:
        return
    trigger_id = EVENT_SLOTS.text(action.event_slot)
    ticks = max(1, round(duration_value / tick))
    regen_fsm = state.get("_dorans_regen_fsm")
    if regen_fsm is None:
        regen_fsm = RegenWindowFSM()
        state["_dorans_regen_fsm"] = regen_fsm
    scheduled_times = regen_fsm.schedule_ticks(action.time, duration_value, tick, float(ctx.duration) + duration_value)
    for tick_index, tick_time in enumerate(scheduled_times, 1):
        heal_event = {
            "time": round(tick_time, 6),
            "amount": 0.0,
            "amount_formula": (
                lambda current_health, maximum_health, total_cap=total_cap, missing_cap=missing_cap, ticks=ticks: (
                    total_cap
                    * min(1.0, max(0.0, (1.0 - current_health / maximum_health if maximum_health > 0.0 else 0.0)) / missing_cap)
                    / ticks
                )
            ),
            "source": f"{window.owner} (Enduring Focus)",
            "kind": "regen",
            "attacker": combatant.participant_id,
            "target": combatant.participant_id,
            "_event_id": f"{trigger_id}:doran-shield:{tick_index}",
            "_trigger_event_id": trigger_id,
            "sequence": tick_index - 1,
        }
        ctx.ledger.schedule_heal(heal_event, combatant.participant_id)


def trigger_defy(ctx: TransitionContext, target_id: str, event_time: float) -> None:
    target = next((combatant for combatant in ctx.combatants if combatant.participant_id == target_id), None)
    if target is None:
        return
    for holder_index, holder in enumerate(ctx.combatants):
        holder_state = ctx.states[holder_index]
        if holder.participant_id == target_id or holder.team == target.team:
            continue
        defenses = holder.defenses
        window = max(0.0, float(defenses.defy_window))
        if window <= 0.0 or holder_state["death_time"] is not None:
            continue
        matching = [
            record
            for record in holder_state["damage_records"]
            if record["target"] == target_id and event_time - record["time"] <= window + 1e-9 and event_time >= record["time"] - 1e-9
        ]
        if not matching or holder_state["defy_triggered"]:
            continue
        holder_state["defy_triggered"] = True
        holder_state["defy_trigger_time"] = float(event_time)
        holder_state["defy_triggered_damage_ids"].update(record["event_slot"] for record in matching)
        cleared = sum(holder_state["deferred_batches"].values())
        holder_state["damage_deferral_cleared"] += cleared
        holder_state["damage_deferral_pending"] = 0.0
        holder_state["cleared_deferred_batches"].update(holder_state["deferred_batches"])
        holder_state["deferred_batches"].clear()
        duration_value = max(0.0, float(defenses.defy_heal_duration))
        ticks = int(defenses.defy_heal_ticks)
        heal_ratio = max(0.0, float(defenses.defy_heal_bonus_ad_ratio))
        bonus_ad = max(0.0, float(build_stat_field(holder.stats, "bonus_attack_damage")))
        if duration_value <= 0.0 or ticks <= 0 or heal_ratio <= 0.0 or bonus_ad <= 0.0:
            continue
        total_heal = bonus_ad * heal_ratio
        trigger_slot = matching[-1]["event_slot"]
        for tick in range(1, ticks + 1):
            heal_event = {
                "time": float(event_time) + duration_value * tick / ticks,
                "kind": "heal",
                "amount": total_heal / ticks,
                "source": "Death's Dance (Defy)",
                "source_key": "heal_Death's Dance",
                "attacker": holder.participant_id,
                "target": holder.participant_id,
                "_event_id": (f"{holder.participant_id}:defy:{target_id}:" f"{round(float(event_time), 9)}:{tick}"),
                "_defy_trigger_slot": trigger_slot,
                "_defy_target_id": target_id,
                "_defy_window": window,
                "sequence": tick - 1,
            }
            ctx.ledger.schedule_heal(heal_event, holder.participant_id)


def schedule_maw_omnivamp_heal(ctx: TransitionContext, action: SurvivalAction, event_time: float, event_damage: float) -> None:
    if action.attacker < 0 or action.attacker == action.subject:
        return
    holder_state = ctx.states[action.attacker]
    if (
        not holder_state["maw_lifeline_omnivamp_active"]
        or action.reactive
        or action.deferred
        or action.damage_type not in {"physical", "magic", "true"}
        or event_damage <= 0.0
    ):
        return
    maw_heal = event_damage * (holder_state["maw_lifeline_omnivamp_percent"] / 100.0)
    if maw_heal <= 0.0:
        return
    attacker_id = ctx.combatants[action.attacker].participant_id
    heal_event = {
        "time": float(event_time),
        "amount": maw_heal,
        "source": "Maw of Malmortius (Lifeline omnivamp)",
        "kind": "heal",
        "healing_category": "vamp",
        "attacker": attacker_id,
        "target": attacker_id,
        "_event_id": f"{EVENT_SLOTS.text(action.event_slot)}:maw-omnivamp",
        "_trigger_event_id": EVENT_SLOTS.text(action.event_slot),
        "sequence": int(action.sequence or 0) + 1,
    }
    ctx.ledger.schedule_heal(heal_event, attacker_id)


def grant_reactive_shield(
    ctx: TransitionContext, action: SurvivalAction, state: dict[str, Any], event_time: float, *, event_damage: float
) -> None:
    if event_damage <= 0.0 or action.attacker < 0 or action.attacker == action.subject:
        return
    if action.reactive:
        return
    reactive_type = state["reactive_shield_damage_type"]
    if (
        reactive_type not in {"physical", "magic"}
        or action.damage_type != reactive_type
        or event_time < state["reactive_shield_cooldown_until"]
        or state["reactive_shield_amount"] <= 0.0
        or state["reactive_shield_duration"] <= 0.0
    ):
        return
    shield_amount = state["reactive_shield_amount"]
    if state["pools"].venom_factor < 1.0 and reactive_type != "magic":
        shield_amount *= state["pools"].venom_factor
    expires_at = event_time + state["reactive_shield_duration"]
    shield_pools.grant(state["pools"], shield_amount, pool=reactive_type, expires_at=expires_at, source=state["reactive_shield_source"])
    state["support_shield_received"] += shield_amount
    state["reactive_shield_cooldown_until"] = event_time + state["reactive_shield_cooldown"]
    if ctx.records_annotations:
        ctx.ledger.annotate(
            action,
            reactive_shield_triggered={
                "amount": round(shield_amount, 6),
                "damage_type": reactive_type,
                "source": state["reactive_shield_source"],
                "expires_at": round(expires_at, 3),
                "cooldown_until": round(state["reactive_shield_cooldown_until"], 3),
            },
        )


def _actor_stasis_blocks(state: Mapping[str, Any], event_time: float) -> bool:
    stasis_until = float(state["stasis_until"])
    if stasis_until <= event_time:
        return False
    revive_stasis_until = float(state["revive_stasis_until"])
    return not (state["death_time"] is not None and revive_stasis_until > event_time and revive_stasis_until >= stasis_until - 1e-09)


def arm_revive_stasis(state: dict[str, Any], event_time: float) -> bool:
    amount = float(state["revive_armed_amount"])
    delay = float(state["revive_delay"])
    if amount <= 0.0 or delay <= 0.0:
        return False
    if state["revive_used"]:
        cooldown = float(state["revive_cooldown"])
        if cooldown <= 0.0:
            return False
        if float(event_time) < float(state["revive_ready_at"]) - 1e-9:
            return False
    source = state["revive_armed_source"] or _DEFAULT_REVIVE_SOURCE
    until = float(event_time) + delay
    state["revive_stasis_until"] = until
    state["revive_stasis_death"] = float(event_time)
    state["stasis_until"] = max(float(state["stasis_until"]), until)
    state["stasis_started_at"] = float(event_time)
    state["stasis_source"] = source
    state["revive_stasis_windows"].append(
        {
            "start": round(float(event_time), 3),
            "end": round(until, 3),
            "duration": round(delay, 3),
            "source": source,
            "cooldown": round(float(state["revive_cooldown"]), 3),
            "resolved": False,
        }
    )
    return True


def _apply_revive(ctx: TransitionContext, action: SurvivalAction, state: dict[str, Any]) -> None:
    if state["death_time"] is None:
        ctx.ledger.skip(action, "revive_not_available")
        return
    delay = max(0.0, float(getattr(action, "delay", 0.0) or 0.0))
    if float(action.time) < float(state["death_time"]) + delay - 1e-9:
        ctx.ledger.skip(action, "revive_window_not_elapsed")
        return
    if float(state["revive_armed_amount"]) > 0.0 and float(state["revive_delay"]) > 0.0:
        if float(state["revive_stasis_death"]) < float(state["death_time"]) - 1e-9:
            ctx.ledger.skip(
                action, ("revive_on_cooldown" if state["revive_used"] and float(state["revive_cooldown"]) > 0.0 else "revive_not_available")
            )
            return
    elif state["revive_used"]:
        ctx.ledger.skip(action, "revive_not_available")
        return
    ratio = max(0.0, min(1.0, action.health_ratio))
    amount = max(0.0, action.amount)
    restore = amount if amount > 0.0 else state["pools"].max_health * ratio
    state["pools"].health = min(state["pools"].max_health, restore)
    state["death_time"] = None
    state["revive_time"] = float(action.time)
    state["revive_source"] = str(action.source or action.source_key or "Revive")
    state["revive_health_restored"] = float(state["pools"].health)
    state["revived"] = True
    state["revive_used"] = True
    cooldown = float(state["revive_cooldown"])
    state["revive_ready_at"] = float(action.time) + cooldown if cooldown > 0.0 else float("inf")
    state["terminal_phase"] = "revived"
    if state["revive_stasis_windows"]:
        state["revive_stasis_windows"][-1]["resolved"] = True
        state["revive_stasis_windows"][-1]["ready_at"] = round(state["revive_ready_at"], 3) if cooldown > 0.0 else state["revive_ready_at"]
    for interval in reversed(state["action_downtime_intervals"]):
        if _armed_field(interval, "kind") == "death" and float(_armed_field(interval, "end")) >= ctx.duration - 1e-9:
            interval["end"] = float(action.time)
            break
    ctx.ledger.write(action, applied_amount=round(state["pools"].health, 6))


def _apply_combat_state_transition(ctx: TransitionContext, action: SurvivalAction, state: dict[str, Any]) -> None:
    duration_value = max(0.0, action.duration)
    until_key = {
        ActionKind.STASIS: "stasis_until",
        ActionKind.INVULNERABLE: "invulnerable_until",
        ActionKind.UNTARGETABLE: "untargetable_until",
    }[action.kind]
    state[until_key] = max(state[until_key], action.time + duration_value)
    if action.kind is ActionKind.STASIS:
        state["stasis_started_at"] = float(action.time)
        state["stasis_source"] = str(action.source or action.source_key or "Stasis")
    if duration_value > 0.0:
        state["action_downtime_intervals"].append(
            {
                "kind": action.kind.value,
                "start": float(action.time),
                "end": float(action.time + duration_value),
                "source": str(action.source or action.source_key or action.kind.value),
            }
        )
    ctx.ledger.write(action, applied_amount=round(duration_value, 6))


def _apply_spell_shield(ctx: TransitionContext, action: SurvivalAction, state: dict[str, Any]) -> None:
    duration_value = max(0.0, action.duration)
    if duration_value <= 0.0 or state["spell_shield_used"]:
        ctx.ledger.skip(action, "spell_shield_not_available")
        return
    state["spell_shield_until"] = max(state["spell_shield_until"], action.time + duration_value)
    state["spell_shield_source"] = str(action.source or action.source_key or "Spell Shield")
    state["spell_shield_heal_amount"] = max(0.0, action.on_block_heal_amount)
    state["spell_shield_heal_delay"] = max(0.0, action.on_block_heal_delay)
    state["spell_shield_heal_source"] = str(action.on_block_heal_source or action.source or action.source_key or "Spell Shield")
    state["spell_shield_heal_triggered"] = False
    source_atoms = tuple(dict(atom) for atom in ((action.event or {}).get("source_atoms") or ()))
    triggered_heal = (
        TriggeredHealRule(
            amount=state["spell_shield_heal_amount"],
            delay=state["spell_shield_heal_delay"],
            source=state["spell_shield_heal_source"],
            source_atoms=source_atoms,
        )
        if state["spell_shield_heal_amount"] > 0.0
        else None
    )
    state["spell_shield_eligibility"] = SpellShieldEligibility(
        name="spell_shield",
        window=DefenseWindow(start=float(action.time), until=float(action.time + duration_value), source_atoms=source_atoms),
        block_rule=SPELL_SHIELD_ONE_USE_RULE,
        source=SourceReceipt(label=str(action.source or action.source_key or "Spell Shield"), url="https://wiki.leagueoflegends.com"),
    )
    state["spell_shield_composition"] = SpellShieldComposition(triggered_heal=triggered_heal)
    state["spell_shield_uses_remaining"] = 1
    ctx.ledger.write(action, applied_amount=round(duration_value, 6))


def _rearm_spell_shield(state: dict[str, Any], event_time: float) -> None:
    clock = state["spell_shield_rearm"]
    consumed_at = state["spell_shield_consumed_at"]
    composition = state["spell_shield_composition"]
    spent_cast = state["spell_shield_blocked_cast"]
    state["spell_shield_rearm_events"].append(
        {
            "time": round(float(event_time), 3),
            "consumed_at": round(float(consumed_at), 3),
            "cooldown": round(float(clock.cooldown), 3),
            "restarts_on_champion_damage": bool(clock.restarts_on_champion_damage),
            "timer_started_at": round(clock.anchor(consumed_at, state["last_damage_time"]), 3),
            "ready_at": round(clock.ready_at(consumed_at, state["last_damage_time"]), 3),
            "spent_cast": (str(spent_cast[-1]) if spent_cast else None),
        }
    )
    state["spell_shield_used"] = False
    state["spell_shield_blocked_cast"] = None
    state["spell_shield_consumed_at"] = None
    state["spell_shield_uses_remaining"] = composition.uses.initial_remaining() if composition is not None else None


def _write_spell_shield_reduction_receipt(
    ctx: TransitionContext, action: SurvivalAction, state: Mapping[str, Any], attacker: CombatantFacts | None
) -> None:
    defense = state.get("projectile_defense")
    pdef_eligibility = state.get("projectile_defense_eligibility")
    pdef_composition = state.get("projectile_defense_composition")
    if (
        defense is None
        or pdef_eligibility is None
        or pdef_composition is None
        or pdef_composition.destroy.enabled
        or stable_event_key(action) in state.get("projectile_defense_full_block_events", set())
        or (action.damage_type == "true" and not pdef_composition.reduction.applies_to_true_damage)
    ):
        return
    pdef_decision = pdef_eligibility.decide(action, attacker)
    if not pdef_decision.eligible:
        return
    before = max(0.0, float(action.amount))
    reduction = pdef_composition.reduction.reduction_for(action)
    after = before * max(0.0, 1.0 - reduction)
    ctx.ledger.write(
        action,
        projectile_defense={
            "source": defense.source,
            "mode": "reduced",
            "reduction": round(reduction, 6),
            "mitigated": round(before - after, 6),
            "delivery": pdef_decision.delivery.public_receipt(),
            "eligible": True,
            "remaining_uses": state["projectile_defense_uses_remaining"],
        },
    )


def _schedule_spell_shield_heal(ctx: TransitionContext, action: SurvivalAction, state: dict[str, Any]) -> None:
    amount = max(0.0, state["spell_shield_heal_amount"])
    if amount <= 0.0 or state["spell_shield_heal_triggered"]:
        return
    state["spell_shield_heal_triggered"] = True
    event_time = action.time + max(0.0, state["spell_shield_heal_delay"])
    state["spell_shield_heal_time"] = event_time
    heal_event = {
        "time": event_time,
        "kind": "heal",
        "amount": amount,
        "attacker": ctx.combatants[action.subject].participant_id,
        "target": ctx.combatants[action.subject].participant_id,
        "source": state["spell_shield_heal_source"],
        "source_key": action.source_key,
        "healing_category": "champion",
        "_event_id": f"{EVENT_SLOTS.text(action.event_slot) or action.source_key}" f":spell_shield_heal",
        "spell_shield_triggered": True,
    }
    ctx.ledger.schedule_heal(heal_event, ctx.combatants[action.subject].participant_id)
    ctx.ledger.write(action, spell_shield_heal_scheduled=round(event_time, 3))


def _guardian_skip(ctx: TransitionContext, action: SurvivalAction, reason: str) -> None:
    ctx.ledger.skip(action, reason)


_guardian_field = partial(required_field, kind="Guardian candidate packet", stamper="participant_timeline._schedule_guardian_events")


def _apply_guardian_shield(ctx: TransitionContext, action: SurvivalAction, state: dict[str, Any]) -> bool:
    event = action.event or {}
    owner_id = str(_guardian_field(event, "_guardian_owner_id"))
    owner_index = ctx.index_of.get(owner_id)
    if owner_index is None:
        _guardian_skip(ctx, action, "guardian_owner_unavailable")
        return False
    owner_state = ctx.states[owner_index]
    if owner_state["death_time"] is not None:
        _guardian_skip(ctx, action, "guardian_owner_dead")
        return False

    activation_id = str(_guardian_field(event, "_guardian_activation_id"))
    if not activation_id:
        _guardian_skip(ctx, action, "guardian_activation_unavailable")
        return False
    recipient_id = ctx.combatants[action.subject].participant_id
    pending = owner_state["guardian_pending_shields"].get(activation_id)
    if pending is not None:
        applied_targets = pending["applied_targets"]
        if recipient_id in applied_targets:
            _guardian_skip(ctx, action, "guardian_peer_already_shielded")
            return False
    else:
        if action.time < owner_state["guardian_cooldown_until"] - 1e-9:
            _guardian_skip(ctx, action, "guardian_cooldown")
            return False
        threshold = max(0.0, float(_guardian_field(event, "_guardian_threshold")))
        current_damage = max(0.0, float(_guardian_field(event, "_guardian_trigger_amount")))
        window = max(0.0, float(_guardian_field(event, "_guardian_window_seconds")))
        cutoff = action.time - window
        prior_damage = sum(
            float(_armed_field(record, "amount"))
            for record in owner_state["guardian_damage_history"]
            if cutoff - 1e-9 <= float(_armed_field(record, "time")) <= action.time + 1e-9
        )
        target_pools = state["pools"]
        current_shields = sum((target_pools.magic_shield, target_pools.physical_shield, target_pools.general_shield))
        lethal = current_damage >= target_pools.health + current_shields - 1e-9
        if prior_damage + current_damage < threshold - 1e-9 and not lethal:
            _guardian_skip(ctx, action, "guardian_threshold_not_met")
            return False
        pending = {
            "applied_targets": set(),
            "trigger_time": float(action.time),
            "trigger_event_id": str(_guardian_field(event, "_guardian_trigger_event_id")),
        }
        owner_state["guardian_pending_shields"][activation_id] = pending
        cooldown = max(0.0, float(_guardian_field(event, "_guardian_cooldown_seconds")))
        owner_state["guardian_cooldown_until"] = action.time + cooldown
        owner_state["guardian_trigger_events"].append(
            {
                "time": round(float(action.time), 3),
                "trigger_event_id": str(_guardian_field(event, "_guardian_trigger_event_id")),
                "trigger_target": str(_guardian_field(event, "_guardian_trigger_target")),
                "damage_window": round(prior_damage + current_damage, 6),
                "threshold": round(threshold, 6),
                "lethal": bool(lethal),
                "cooldown_until": round(owner_state["guardian_cooldown_until"], 3),
            }
        )
    amount = max(0.0, action.amount) * ctx.heal_power(action.attacker) * state["healing_received_multiplier"]
    if state["pools"].venom_factor < 1.0:
        amount *= state["pools"].venom_factor
        ctx.ledger.annotate(action, venom={"factor": round(state["pools"].venom_factor, 6), "until": round(state["venom_until"], 6)})
    if amount <= 0.0:
        _guardian_skip(ctx, action, "guardian_shield_not_available")
        return False
    expires_at = action.time + max(0.0, action.duration)
    shield_pools.grant(state["pools"], amount, expires_at=expires_at)
    state["support_shield_received"] += amount
    pending["applied_targets"].add(recipient_id)
    ctx.ledger.write(
        action,
        applied_amount=round(amount, 6),
        expires_at=round(expires_at, 3),
        guardian_triggered={
            "owner": owner_id,
            "trigger_event_id": str(_guardian_field(event, "_guardian_trigger_event_id")),
            "activation_id": activation_id,
            "cooldown_until": round(owner_state["guardian_cooldown_until"], 3),
        },
    )
    ctx.ledger.mark_applied(action)
    return True


def _record_guardian_damage(ctx: TransitionContext, action: SurvivalAction, event_time: float, event_damage: float) -> None:
    if event_damage <= 0.0 or action.event is None:
        return
    owners = action.event.get("_guardian_owner_ids")
    if not isinstance(owners, list):
        return
    for owner_id in owners:
        owner_index = ctx.index_of.get(str(owner_id))
        if owner_index is None:
            continue
        ctx.states[owner_index]["guardian_damage_history"].append(
            {
                "time": float(event_time),
                "amount": max(0.0, float(action.amount)),
                "target": ctx.combatants[action.subject].participant_id,
                "event_id": EVENT_SLOTS.text(action.event_slot),
            }
        )


def _apply_shield(ctx: TransitionContext, action: SurvivalAction, state: dict[str, Any]) -> None:
    if action.event is not None and action.event.get("_guardian_reactive"):
        _apply_guardian_shield(ctx, action, state)
        return
    amount = max(0.0, action.amount)
    if callable(action.amount_formula):
        amount = max(0.0, float(action.amount_formula(state["pools"].health, state["pools"].max_health)))
    amount *= ctx.heal_power(action.attacker) * state["healing_received_multiplier"]
    if state["pools"].venom_factor < 1.0:
        amount *= state["pools"].venom_factor
        ctx.ledger.annotate(action, venom={"factor": round(state["pools"].venom_factor, 6), "until": round(state["venom_until"], 6)})
    if amount <= 0.0:
        ctx.ledger.skip(action, "shield_not_available")
        return
    pool = action.shield_pool or shield_pools.GENERAL
    if pool not in {shield_pools.GENERAL, shield_pools.MAGIC, shield_pools.PHYSICAL}:
        ctx.ledger.skip(action, "unsupported_shield_pool")
        return
    expires_at = action.time + action.duration if action.duration > 0.0 else None
    source = str(action.source or action.source_key or "Shield")
    shield_source = str(
        action.crowd_control_immunity_source
        if action.crowd_control_immunity_while_shield and action.crowd_control_immunity_source
        else source
    )
    shield_pools.grant(state["pools"], amount, pool=pool, expires_at=expires_at, source=shield_source)
    state["support_shield_received"] += amount
    if expires_at is not None:
        ctx.ledger.write(action, expires_at=round(expires_at, 3))
    ctx.ledger.write(action, shield_pool=pool)
    if action.crowd_control_immunity_while_shield and expires_at is not None:
        state["crowd_control_immunity_until"] = max(state["crowd_control_immunity_until"], expires_at)
        state["crowd_control_immunity_source"] = shield_source
        source_atoms = tuple(
            dict(atom) for atom in ((action.event or {}).get("source_atom"), (action.event or {}).get("duration_atom")) if atom is not None
        )
        state["crowd_control_immunity_grants"].append(
            {
                "source": shield_source,
                "granted_at": float(action.time),
                "expires_at": float(expires_at),
                "amount": float(amount),
                "source_atoms": source_atoms,
                "ended_reason": None,
            }
        )
        state["crowd_control_immunity_eligibility"] = CrowdControlEligibility(
            name="crowd_control_immunity",
            window=DefenseWindow(start=float(action.time), until=float(expires_at), source_atoms=source_atoms),
            holder_source=shield_source,
            source=SourceReceipt(label=str(action.source or action.source_key or "Black Shield"), url="https://wiki.leagueoflegends.com"),
        )
        ctx.ledger.write(action, crowd_control_immunity={"source": shield_source, "until": round(expires_at, 3)})
    ctx.ledger.write(action, applied_amount=round(amount, 6))
    ctx.ledger.mark_applied(action)


def _apply_stat_buff(ctx: TransitionContext, action: SurvivalAction, state: dict[str, Any]) -> None:
    permanent_health = max(0.0, action.bonus_health)
    if action.duration <= 0.0 and permanent_health <= 0.0:
        ctx.ledger.skip(action, "stat_buff_not_available")
        return
    if permanent_health > 0.0:
        state["pools"].max_health += permanent_health
        state["permanent_bonus_health_received"] += permanent_health
        state["permanent_bonus_health_events"].append(
            {
                "time": round(action.time, 3),
                "amount": round(permanent_health, 3),
                "source": str(action.source or action.source_key),
                "trigger_event_id": EVENT_SLOTS.text(action.trigger_slot),
            }
        )
    buff = {
        "source": str(action.source or "Ally stat buff"),
        "until": (action.time + action.duration if action.duration > 0.0 else float("inf")),
        "from": action.time,
        "bonus_attack_speed_percent": action.bonus_attack_speed_percent,
        "bonus_move_speed_percent": action.bonus_move_speed_percent,
        "bonus_armor": action.bonus_armor,
        "bonus_magic_resistance": action.bonus_magic_resistance,
        "bonus_health": permanent_health,
        "ability_power": action.ability_power,
        "ability_haste": action.ability_haste,
        "on_hit_magic_damage": action.on_hit_magic_damage,
    }
    state["support_buffs"].append(buff)
    if buff["on_hit_magic_damage"] > 0.0:
        state["active_on_hit_magic"].append({"source": buff["source"], "amount": buff["on_hit_magic_damage"], "until": buff["until"]})
    if action.event is not None and action.event.get("_aftershock"):
        state["aftershock_bonus_armor"] = max(0.0, action.bonus_armor)
        state["aftershock_bonus_magic_resistance"] = max(0.0, action.bonus_magic_resistance)
        state["aftershock_until"] = action.time + action.duration
        trigger_event = {
            "time": round(action.time, 3),
            "until": round(action.time + action.duration, 3),
            "bonus_armor": round(action.bonus_armor, 3),
            "bonus_magic_resistance": round(action.bonus_magic_resistance, 3),
            "trigger_event_id": EVENT_SLOTS.text(action.trigger_slot),
            "source": str(action.source or action.source_key),
        }
        state["aftershock_trigger_events"].append(trigger_event)
        ctx.ledger.write(action, aftershock=trigger_event)
    fields: dict[str, Any] = {"applied_amount": round(action.amount, 6)}
    if action.duration > 0.0:
        fields["expires_at"] = round(action.time + action.duration, 3)
    if permanent_health > 0.0:
        fields["permanent_bonus_health"] = round(permanent_health, 6)
    ctx.ledger.write(action, **fields)
    ctx.ledger.mark_applied(action)


def _apply_damage_modifier(ctx: TransitionContext, action: SurvivalAction, state: Mapping[str, Any]) -> None:
    damage_classes, attack_classes = declared_modifier_classes(action)
    persistent = action.persistent
    if action.duration <= 0.0 and not persistent:
        ctx.ledger.skip(action, "damage_modifier_not_available")
        return
    modifier = {
        "source": str(action.source or "Damage modifier"),
        "until": float("inf") if persistent else action.time + action.duration,
        "multiplier": action.multiplier,
        "reduction": action.amount if action.damage_reduction else 0.0,
        "damage_reduction": action.damage_reduction,
        "next_event_only": action.next_event_only,
        "all_sources": action.all_sources,
        "armor_reduction_percent": action.armor_reduction_percent,
        "mr_reduction_percent": action.mr_reduction_percent,
        "armor_reduction_flat": action.armor_reduction_flat,
        "mr_reduction_flat": action.mr_reduction_flat,
        "resistance_type": action.resistance_type,
        "holder": action.holder,
        "armed_by": action.attacker,
        "damage_classes": damage_classes,
        "attack_classes": attack_classes,
        "source_participant": action.source_participant,
    }
    replaced = _refresh_live_modifier(state["active_damage_modifiers"], modifier)
    if replaced is None:
        state["active_damage_modifiers"].append(modifier)
    else:
        ctx.ledger.write(action, refresh=replaced)
    if not persistent:
        ctx.ledger.write(action, expires_at=round(action.time + action.duration, 3))
    ctx.ledger.write(action, applied_amount=round(action.amount, 6))


def _refresh_live_modifier(armed: list[dict[str, Any]], modifier: Mapping[str, Any]) -> dict[str, Any] | None:
    for index, live in enumerate(armed):
        if live["source"] != modifier["source"] or live["armed_by"] != modifier["armed_by"]:
            continue
        previous = float(live["until"])
        armed[index] = {**modifier, "until": max(previous, float(modifier["until"]))}
        return {
            "reason": "refresh",
            "source": str(modifier["source"]),
            "previous_expires_at": previous if math.isfinite(previous) else None,
        }
    return None


def _apply_utility(ctx: TransitionContext, action: SurvivalAction, state: dict[str, Any]) -> None:
    if action.kind is ActionKind.ON_HIT_MAGIC:
        state["active_on_hit_magic"].append(
            {
                "source": str(action.source or "On-hit magic"),
                "amount": action.amount,
                "until": action.time + action.duration,
                "next_event_only": action.next_event_only,
            }
        )
    ctx.ledger.write(action, applied_amount=round(action.amount, 6))
    if action.duration_set:
        ctx.ledger.write(action, expires_at=round(action.time + action.duration, 3))
    if action.utility_kind == "cleanse":
        _apply_cleanse(ctx, action, state)


def _apply_cleanse(ctx: TransitionContext, action: SurvivalAction, state: dict[str, Any]) -> None:
    item = resolve_cleanse_item(action.cleanse_item or action.source_key)
    declaration = item_declaration(item)
    holder_index = action.attacker if 0 <= action.attacker < len(ctx.states) else action.subject
    holder_state = ctx.states[holder_index]
    holder_id = ctx.combatants[holder_index].participant_id
    target_id = ctx.combatants[action.subject].participant_id
    use = holder_state.setdefault("cleanse_uses", {}).setdefault(
        item, {"uses_remaining": 1, "activations": 0, "last_activation": None, "last_cleanse_group": None}
    )
    eligibility = CleanseEligibility(
        declaration=declaration, source=SourceReceipt(label="Local League Wiki cache — " + item, url="https://wiki.leagueoflegends.com")
    )
    group = str(action.cleanse_group or "")
    same_group = bool(group) and group == use.get("last_cleanse_group")
    decision = eligibility.decide(
        _cleanse_action_view(action, item, target_id, holder_id, state=state),
        holder={"uses_remaining": 1 if same_group else int(use["uses_remaining"]), "item_held": True},
    )
    if not same_group:
        use["activations"] += 1
        if decision.use_consumed:
            use["uses_remaining"] = max(0, int(use["uses_remaining"]) - 1)
            use["last_activation"] = float(action.time)
            use["last_cleanse_group"] = group
    fired_while_cc = float(holder_state.get("crowd_control_until", 0.0) or 0.0) > float(action.time) + 1e-9
    holder_state["cleanse_use"] = _cleanse_use_receipt(item, declaration, use, fired_while_crowd_controlled=fired_while_cc)
    if decision.reason == "use_spent":
        state.setdefault("cleanse_denied", []).append({"time": round(float(action.time), 6), "reason": "use_spent"})
        return
    if not decision.eligible:
        state["cleanse"] = {
            **decision.public_receipt(),
            "decision": decision.public_receipt(),
            "heal": _cleanse_heal_entry(action, declaration),
            "movement": movement_entry(declaration),
        }
        return
    eligible_kinds = frozenset(KNOWN_CONTROL_KINDS) - resolve_excluded_kinds(declaration.get("excluded_control_kinds", ()))
    kept_downtime, _ = truncate_intervals(state["action_downtime_intervals"], float(action.time), eligible_kinds)
    state["action_downtime_intervals"] = kept_downtime
    kept_cc, _removed_cc = truncate_intervals(state["crowd_control_intervals"], float(action.time), eligible_kinds)
    state["crowd_control_intervals"] = kept_cc
    state["crowd_control_until"] = max((float(_armed_field(interval, "end")) for interval in kept_cc), default=0.0)
    heal_entry = _cleanse_heal_entry(action, declaration)
    movement_receipt = movement_entry(declaration)
    state["cleanse"] = {
        **decision.public_receipt(),
        "decision": decision.public_receipt(),
        "heal": heal_entry,
        "movement": movement_receipt,
    }


def _write_gated_cleanse_use(_ctx: TransitionContext, action: SurvivalAction, holder_state: dict[str, Any]) -> None:
    try:
        item = resolve_cleanse_item(action.cleanse_item or action.source_key)
        declaration = item_declaration(item)
    except KeyError:
        return
    use = holder_state.setdefault("cleanse_uses", {}).setdefault(
        item, {"uses_remaining": 1, "activations": 0, "last_activation": None, "last_cleanse_group": None}
    )
    group = str(action.cleanse_group or "")
    if bool(group) and group == use.get("last_cleanse_group"):
        return
    use["activations"] += 1
    use["last_cleanse_group"] = group
    holder_state["cleanse_use"] = _cleanse_use_receipt(item, declaration, use, fired_while_crowd_controlled=False)


def _cast_blocking_downtime(state: Mapping[str, Any], activation: float) -> list[dict[str, Any]]:
    return [
        row
        for row in state["action_downtime_intervals"]
        if str(_armed_field(row, "kind")) in CAST_BLOCKING_CONTROL_KINDS
        and interval_active(row, activation)
        and row not in state["crowd_control_intervals"]
    ]


def _cleanse_action_view(action: SurvivalAction, item: str, target_id: str, holder_id: str, *, state: Mapping[str, Any]) -> Any:
    from types import SimpleNamespace

    return SimpleNamespace(
        time=action.time,
        source_key=action.source_key,
        sequence=action.sequence,
        event_id=EVENT_SLOTS.text(action.event_slot),
        item=item,
        target=target_id,
        holder=holder_id,
        cleanse_group=action.cleanse_group,
        active_controls=list(state["crowd_control_intervals"]) + _cast_blocking_downtime(state, float(action.time)),
    )


def _cleanse_use_receipt(
    item: str, declaration: Mapping[str, Any], use: Mapping[str, Any], *, fired_while_crowd_controlled: bool
) -> dict[str, Any]:
    return {
        "item": item,
        "uses_before": 1,
        "uses_after": int(use["uses_remaining"]),
        "cooldown_seconds": declaration.get("cooldown_seconds"),
        "cooldown_source_gap": bool(declaration.get("cooldown_source_gap", False)),
        "activations": int(use["activations"]),
        "fired_while_crowd_controlled": fired_while_crowd_controlled,
    }


def _cleanse_heal_entry(action: SurvivalAction, declaration: Mapping[str, Any]) -> dict[str, Any] | None:
    heal = declaration.get("heal")
    if heal is None:
        return None
    return {
        "amount": max(0.0, float(action.amount)),
        "source": str(action.source or healed_source(heal)),
        "source_atoms": [dict(atom) for atom in heal.get("source_atoms", ())],
    }


def _apply_temp_health(ctx: TransitionContext, action: SurvivalAction, state: dict[str, Any]) -> None:
    amount = max(0.0, action.amount)
    if amount <= 0.0 or action.duration <= 0.0:
        ctx.ledger.skip(action, "temporary_health_not_available")
        return
    grant_temporary_health(
        state, amount=amount, until=action.time + action.duration, source=str(action.source or action.source_key or "Temporary Health")
    )
    ctx.ledger.write(action, expires_at=round(action.time + action.duration, 3), applied_amount=round(amount, 6))


def _apply_heal(ctx: TransitionContext, action: SurvivalAction, state: dict[str, Any]) -> None:
    event_time = action.time
    pools = state["pools"]
    if action.requires_maw_lifeline_omnivamp and not state["maw_lifeline_omnivamp_active"]:
        ctx.ledger.skip(action, "maw_lifeline_not_active")
        return
    if (
        action.requires_holder_health_ratio > 0.0
        and pools.max_health > 0.0
        and pools.health <= pools.max_health * action.requires_holder_health_ratio + 1e-9
    ):
        ctx.ledger.skip(action, "holder_health_gate")
        return
    if action.requires_damage_free_seconds > 0.0 and recovery_is_gated(state, action, event_time):
        ctx.ledger.skip(action, "damage_free_window_not_ready")
        return
    if action.requires_existing_shield:
        gate_subject = action.shield_gate_subject
        gate_time = action.shield_gate_time if action.shield_gate_time is not None else event_time
        shield_present = gate_subject >= 0 and ctx.shield_presence_at_time.get((gate_subject, round(float(gate_time), 9)), False)
        if not shield_present:
            ctx.ledger.skip(action, "existing_shield_required")
            return
    amount = max(0.0, action.amount)
    amount_formula = action.amount_formula
    if callable(amount_formula):
        amount = max(0.0, float(amount_formula(pools.health, pools.max_health)))
    if action.amplified_recovery:
        amount *= ctx.heal_power(action.attacker)
    if state["healing_received_multiplier"] != 1.0 or state["below_half_healing_bonus"]:
        amount *= recovery_multiplier(state, action)
    reduction_factor = live_healing_factor(state, event_time)
    reduced_amount = amount * reduction_factor
    state["healing_reduced"] += max(0.0, amount - reduced_amount)
    received = min(reduced_amount, max(0.0, pools.max_health - pools.health))
    excess = max(0.0, reduced_amount - received)
    temporary_duration = max(0.0, action.temporary_health_duration)
    temporary_health = excess if action.overheal_to_temporary_health and temporary_duration > 0.0 and excess > 0.0 else 0.0
    leftover_excess = excess - temporary_health
    if leftover_excess > 0.0:
        ichor_converted = apply_ichorshield(ctx, state, action, leftover_excess)
        shield_converted = apply_overheal_shield(ctx, state, action, leftover_excess - ichor_converted, event_time=event_time)
    else:
        ichor_converted = 0.0
        shield_converted = 0.0
    state["overhealing"] += excess - temporary_health - ichor_converted - shield_converted
    pools.health += received
    state["healing_received"] += received
    if temporary_health > 0.0:
        grant_temporary_health(
            state,
            amount=temporary_health,
            until=event_time + temporary_duration,
            source=str(action.source or action.source_key or "Temporary Health"),
            refresh_source=True,
        )
        ctx.ledger.write(
            action, temporary_health=round(temporary_health, 6), temporary_health_expires_at=round(event_time + temporary_duration, 3)
        )
    if ctx.records_annotations:
        ctx.ledger.annotate(
            action,
            raw_amount=round(amount, 6),
            reduced_amount=round(reduced_amount, 6),
            healing_reduction_factor=round(reduction_factor, 6),
            overheal=round(excess - temporary_health - ichor_converted - shield_converted, 6),
            **({"overheal_shield": round(shield_converted, 6)} if shield_converted > 0.0 else {}),
        )
    ctx.ledger.write(action, applied_amount=round(received, 6))
    ctx.ledger.mark_applied(action)
    if action.defy_trigger_slot != NO_SLOT:
        state["defy_heal_received"] += received


def _apply_live_packet_chain(ctx: TransitionContext, action: SurvivalAction, state: dict[str, Any]) -> float:
    event = action.event
    raw_amount = action.amount if event is None else event.get("damage", action.amount)
    amount = max(0.0, float(raw_amount or 0.0))
    if action.kind in DamageAction.kinds and (ctx.stack_flags[action.subject] or state.get("aftershock_until", 0.0) > action.time):
        update_combat_state(ctx, action, state)
    if action.declared is not None:
        priced = apply_declared_price(ctx, action, state)
        if priced is not None:
            amount = priced
    elif (
        state.get("dynamic_bonus_armor") or state.get("dynamic_bonus_magic_resistance") or state.get("aftershock_until", 0.0) > action.time
    ):
        repriced = reprice_dynamic_resistance(ctx, action, state)
        if repriced is not None:
            amount = repriced
    if state["active_damage_modifiers"]:
        amount = _apply_cross_participant_modifiers(ctx, action, state, amount)
    attacker = action.attacker
    states = ctx.states
    source_state = states[attacker] if 0 <= attacker < len(states) else None
    if source_state is not None and source_state["active_on_hit_magic"]:
        amount = _apply_source_on_hit_magic(action, source_state, amount)
    amount = _apply_projectile_damage_defense(ctx, action, state, amount)
    if (
        state["incoming_damage_multiplier"] < 1.0
        and action.phase >= TransitionRank.DAMAGE
        and 0 <= attacker < len(ctx.combatants)
        and attacker != action.subject
        and not action.reactive
        and action.damage_type in {"physical", "magic", "true"}
    ):
        celestial = state.get("_celestial_fsm")
        if celestial is None:
            celestial = CelestialOppositionFSM(
                multiplier=float(state["incoming_damage_multiplier"]),
                linger=float(state["incoming_damage_linger"]),
                cooldown=float(state["incoming_damage_cooldown"]),
            )
            state["_celestial_fsm"] = celestial
        reduction = celestial.on_damage_received(float(action.time))
        if reduction < 1.0:
            original_incoming = max(0.0, amount)
            amount = original_incoming * reduction
            state["incoming_damage_until"] = celestial.linger_until
            state["incoming_damage_cooldown_until"] = celestial.ready_at
            if ctx.records_annotations:
                ctx.ledger.annotate(
                    action,
                    incoming_damage_multiplier=round(reduction, 6),
                    incoming_damage_source=state["incoming_damage_source"],
                    incoming_damage_reduction=round(original_incoming - amount, 6),
                )
    if action.live_amp is not None and action.kind in DamageAction.kinds:
        amount = _apply_live_amp(ctx, action, state, amount)
    return amount


def _record_event_id_match(state: dict[str, Any], action: SurvivalAction) -> None:
    eligibility = state.get("projectile_defense_eligibility")
    if eligibility is None or not eligibility.selection.blocked_event_ids:
        return
    event_id = EVENT_SLOTS.text(action.event_slot)
    if event_id in eligibility.selection.blocked_event_ids:
        state.setdefault("projectile_defense_event_id_matches", set()).add(event_id)


def _prepare_full_block(ctx: TransitionContext, action: SurvivalAction, state: dict[str, Any]) -> None:
    defense = state.get("projectile_defense")
    eligibility = state.get("projectile_defense_eligibility")
    composition = state.get("projectile_defense_composition")
    attacker = ctx.combatants[action.attacker] if 0 <= action.attacker < len(ctx.combatants) else None
    if (
        defense is None
        or eligibility is None
        or composition is None
        or composition.full_block.mode == "none"
        or (action.damage_type == "true" and not composition.full_block.blocks_true_damage)
        or (action.amount <= 0.0 and action.kind is not ActionKind.CROWD_CONTROL)
        or not eligibility.decide(action, attacker).eligible
        or (bool(getattr(action, "area_damage", False)) and composition.reduction.area_damage_reduction > 0.0)
        or (
            composition.full_block.mode == "first"
            and (state["projectile_defense_uses_remaining"] is None or state["projectile_defense_uses_remaining"] <= 0)
        )
    ):
        return
    key = stable_event_key(action)
    if composition.full_block.mode == "first":
        remaining = state["projectile_defense_uses_remaining"]
        if remaining is not None:
            state["projectile_defense_uses_remaining"] = remaining - 1
    state["projectile_defense_full_block_events"].add(key)
    state["projectile_defense_blocked"].append({"time": round(float(action.time), 3), "source": action.source_key, "mode": "full_block"})
    _record_event_id_match(state, action)
    decision = eligibility.decide(action, attacker)
    ctx.ledger.write(
        action,
        projectile_defense={
            "source": defense.source,
            "mode": "full_block",
            "delivery": decision.delivery.public_receipt(),
            "eligible": True,
            "remaining_uses": state["projectile_defense_uses_remaining"],
        },
    )


def _apply_projectile_damage_defense(ctx: TransitionContext, action: SurvivalAction, state: dict[str, Any], amount: float) -> float:
    defense = state.get("projectile_defense")
    eligibility = state.get("projectile_defense_eligibility")
    composition = state.get("projectile_defense_composition")
    attacker = ctx.combatants[action.attacker] if 0 <= action.attacker < len(ctx.combatants) else None
    if (
        defense is None
        or eligibility is None
        or composition is None
        or (action.damage_type == "true" and not composition.reduction.applies_to_true_damage)
        or not eligibility.decide(action, attacker).eligible
    ):
        return amount
    key = stable_event_key(action)
    if key in state["projectile_defense_full_block_events"]:
        return 0.0
    before = max(0.0, amount)
    reduction = composition.reduction.reduction_for(action)
    after = before * max(0.0, 1.0 - reduction)
    _record_event_id_match(state, action)
    ctx.ledger.write(
        action,
        projectile_defense={
            "source": defense.source,
            "mode": "reduced",
            "reduction": round(reduction, 6),
            "mitigated": round(before - after, 6),
            "delivery": eligibility.decide(action, attacker).delivery.public_receipt(),
            "eligible": True,
            "remaining_uses": state["projectile_defense_uses_remaining"],
        },
    )
    return after


def _sync_crowd_control_immunity(state: dict[str, Any], event_time: float) -> None:
    grants = state.get("crowd_control_immunity_grants", ())
    if grants:
        latest = grants[-1]
        if latest.get("ended_reason") is None:
            holder = immunity_holder(state["pools"], latest["source"], event_time)
            if holder is None:
                latest["ended_reason"] = "expired" if float(latest["expires_at"]) <= event_time + 1e-9 else "drained"
        holder = immunity_holder(state["pools"], latest["source"], event_time)
        if holder is None:
            state["crowd_control_immunity_until"] = 0.0
            state["crowd_control_immunity_source"] = ""
        else:
            state["crowd_control_immunity_until"] = max(state["crowd_control_immunity_until"], float(holder.expires_at))
            state["crowd_control_immunity_source"] = latest["source"]
        return
    state["crowd_control_immunity_until"] = 0.0
    state["crowd_control_immunity_source"] = ""


_MUNDO_P_ITEM = "Dr. Mundo P"
_MUNDO_P_HEALTH_COST_RATIO = 0.04
_MUNDO_P_PICKUP_HEAL_RATIO = 0.04
_MUNDO_P_COOLDOWN_REFUND_SECONDS = 15.0
_MUNDO_P_CANISTER_RANGE = 525.0
_MUNDO_P_CANISTER_LIFETIME = 7.0
_MUNDO_P_COOLDOWN_ROW = (60.0, 15.0)


def _record_death(ctx: Any, action: SurvivalAction, state: dict, event_time: float) -> None:
    if state["first_death_time"] is None:
        state["first_death_time"] = float(event_time)
    trigger_defy(ctx, ctx.combatants[action.subject].participant_id, float(event_time))
    state["death_time"] = min(float(ctx.duration), event_time)
    state["terminal_phase"] = "dead"
    state["action_downtime_intervals"].append(
        {
            "kind": "death",
            "start": float(event_time),
            "end": float(ctx.duration),
            "source": str(action.source or action.source_key or "Death"),
        }
    )


def _hostile(ctx: Any, action: SurvivalAction) -> bool:
    attacker_team = ""
    subject_team = ""
    if 0 <= action.attacker < len(ctx.combatants):
        attacker_team = str(getattr(ctx.combatants[action.attacker], "team", ""))
    if 0 <= action.subject < len(ctx.combatants):
        subject_team = str(getattr(ctx.combatants[action.subject], "team", ""))
    return bool(attacker_team) and attacker_team != subject_team


def _apply_mundo_p_resist(ctx: TransitionContext, action: SurvivalAction, state: dict[str, Any], profile: Any) -> None:
    pools = state["pools"]
    current_health = max(0.0, float(pools.health))
    cost = min(current_health, _MUNDO_P_HEALTH_COST_RATIO * current_health)
    pools.health = max(0.0, float(pools.health) - cost)
    event_time = float(action.time)
    if pools.health <= 0.0 and state["death_time"] is None:
        _record_death(ctx, action, state, event_time)
        arm_revive_stasis(state, float(event_time))
    resist = state["mundo_p_resist"]
    resist["armed"] = False
    resist["last_ability_instance"] = action.ability_instance
    resist["activated"] = True
    subject_name = ctx.combatants[action.subject].participant_id if 0 <= action.subject < len(ctx.combatants) else ""
    attacker_name = ctx.combatants[action.attacker].participant_id if 0 <= action.attacker < len(ctx.combatants) else ""
    max_health = max(0.0, float(pools.max_health))
    decision = {
        "eligible": True,
        "reason": "",
        "item": _MUNDO_P_ITEM,
        "activation_time": round(event_time, 3),
        "target": subject_name,
        "active_controls_before": [],
        "removed_controls": [],
        "rejected_controls": [],
        "intervals_after": [dict(i) for i in state["crowd_control_intervals"]],
        "downtime_before": 0.0,
        "downtime_after": 0.0,
        "use_consumed": True,
    }
    state["cleanse"] = {**decision, "decision": decision, "heal": None, "movement": None}
    state["cleanse_use"] = {
        "item": _MUNDO_P_ITEM,
        "uses_before": 1,
        "uses_after": 0,
        "cooldown_seconds": list(_MUNDO_P_COOLDOWN_ROW),
        "cooldown_source_gap": False,
        "activations": 1,
        "fired_while_crowd_controlled": False,
    }
    state["passive_cost"] = {
        "percent": _MUNDO_P_HEALTH_COST_RATIO * 100.0,
        "amount": round(cost, 6),
        "health_before": round(current_health, 6),
        "health_after": round(max(0.0, float(pools.health)), 6),
    }
    state["canister"] = {
        "time": round(event_time, 3),
        "distance": _MUNDO_P_CANISTER_RANGE,
        "lifetime": _MUNDO_P_CANISTER_LIFETIME,
        "source": _MUNDO_P_ITEM,
        "destruction": {"supported": False, "reason": "enemy movement not modeled"},
    }
    state["pickup"] = {
        "supported": False,
        "reason": ("the canister pickup needs Mundo's movement (no auto-pickup, " "no user toggle)"),
        "heal_percent": _MUNDO_P_PICKUP_HEAL_RATIO * 100.0,
        "heal_amount": round(_MUNDO_P_PICKUP_HEAL_RATIO * max_health, 6),
        "cooldown_refund": _MUNDO_P_COOLDOWN_REFUND_SECONDS,
    }
    resisted_row = {
        "time": round(event_time, 3),
        "attacker": attacker_name,
        "source_key": str(action.source_key or ""),
        "control_kind": str(profile.kind),
        "health_cost": round(cost, 6),
        "canister": dict(state["canister"]),
    }
    state.setdefault("crowd_control_resisted", []).append(resisted_row)
    ctx.ledger.write(
        action,
        crowd_control_resisted=dict(resisted_row),
        health_cost=round(cost, 6),
        canister=dict(state["canister"]),
        pickup=dict(state["pickup"]),
    )


def _apply_crowd_control_resist(ctx: TransitionContext, action: SurvivalAction, state: dict[str, Any]) -> None:
    duration = max(0.0, float(action.duration or 0.0))
    if duration > 0.0:
        event_time = float(action.time)
        state["ragnarok_immunity"] = {
            "source": "Olaf R — Ragnarok",
            "start": round(event_time, 6),
            "until": round(event_time + duration, 6),
            "blocked": [],
            "decisions": [],
            "ended_reason": None,
        }
        ctx.ledger.write(action, ragnarok_immunity_armed=True, until=round(event_time + duration, 6))
        return
    resist = state.get("mundo_p_resist")
    if resist is not None:
        ctx.ledger.write(action, crowd_control_resist_armed=False, reason="already_armed_or_spent")
        return
    level = 1
    if 0 <= action.subject < len(ctx.combatants):
        level = max(1, int(getattr(ctx.combatants[action.subject], "level", 1) or 1))
    clamped_lvl = max(1, min(18, level))
    if len(_MUNDO_P_COOLDOWN_ROW) == 2:
        lo, hi = _MUNDO_P_COOLDOWN_ROW
        cooldown_seconds = lo + (hi - lo) * ((clamped_lvl - 1) / 17.0)
    elif 0 <= clamped_lvl - 1 < len(_MUNDO_P_COOLDOWN_ROW):
        cooldown_seconds = _MUNDO_P_COOLDOWN_ROW[clamped_lvl - 1]
    else:
        cooldown_seconds = _MUNDO_P_COOLDOWN_ROW[-1]
    state["mundo_p_resist"] = {"armed": True, "activated": False, "last_ability_instance": None, "cooldown_seconds": cooldown_seconds}
    state["passive_state"] = {"armed": True}
    state["passive_cooldown"] = {
        "seconds": cooldown_seconds,
        "affected_by_cdr": False,
        "refund_on_pickup": _MUNDO_P_COOLDOWN_REFUND_SECONDS,
        "row": list(_MUNDO_P_COOLDOWN_ROW),
        "note": "the wiki row interpolates 60 -> 15 linearly; the game "
        "step function (60/51/42/33/24/15 by level 1/4/7/10/13/16) "
        "agrees at levels 1 and 18 — receipted, never enforced",
    }
    ctx.ledger.write(action, crowd_control_resist_armed=True, passive_cooldown=dict(state["passive_cooldown"]))


def _apply_crowd_control(ctx: TransitionContext, action: SurvivalAction, state: dict[str, Any], applied_amount: float) -> None:
    profile = classify_control(action)
    if not profile.kind:
        return
    duration = max(0.0, float(action.cc_duration))
    if duration <= 0.0:
        return
    if applied_amount <= 0.0 and action.amount > 0.0:
        return
    if not profile.hard and not profile.unknown:
        return
    grants = state.get("crowd_control_immunity_grants", ())
    if grants:
        grant = grants[-1]
        eligibility = state.get("crowd_control_immunity_eligibility")
        holder = immunity_holder(state["pools"], grant["source"], action.time)
        decision = (
            eligibility.decide(action, holder=holder)
            if eligibility is not None
            else CrowdControlDecision(
                eligible=False, reason="shield_not_held", control=profile, shield_source=grant["source"], event_key=stable_event_key(action)
            )
        )
        state.setdefault("crowd_control_immunity_decisions", []).append(decision.public_receipt())
        _sync_crowd_control_immunity(state, action.time)
        if decision.eligible:
            state.setdefault("crowd_control_immunity_blocked", []).append(
                {
                    "time": round(float(action.time), 3),
                    "source": action.source_key,
                    "control_kind": profile.kind,
                    "shield_amount_before": decision.public_receipt()["shield_amount_before"],
                    "shield_amount_after": (decision.public_receipt()["shield_amount_before"] if action.amount <= 0.0 else None),
                    "active_until": round(decision.active_until, 6),
                    "event_key": decision.event_key,
                }
            )
            ctx.ledger.write(
                action,
                crowd_control_blocked={
                    "source": grant["source"],
                    "until": round(decision.active_until, 6),
                    "decision": decision.public_receipt(),
                    "shield_amount_after": (decision.public_receipt()["shield_amount_before"] if action.amount <= 0.0 else None),
                },
            )
            ctx.ledger.mark_applied(action)
            return
        ctx.ledger.annotate(action, crowd_control_immunity_decision=decision.public_receipt())
        if decision.reason == "unknown_control":
            return
    ragnarok = state.get("ragnarok_immunity")
    if (
        ragnarok
        and profile.hard
        and not profile.unknown
        and float(action.time) < float(_armed_field(ragnarok, "until"))
        and _hostile(ctx, action)
    ):
        blocked_row = {"time": round(float(action.time), 3), "source_key": str(action.source_key or ""), "control_kind": str(profile.kind)}
        ragnarok.setdefault("blocked", []).append(blocked_row)
        ctx.ledger.write(action, ragnarok_blocked=dict(blocked_row))
        ctx.ledger.mark_applied(action)
        return
    resist = state.get("mundo_p_resist")
    if (
        resist
        and profile.hard
        and not profile.unknown
        and _hostile(ctx, action)
        and (
            resist.get("armed")
            or (
                resist.get("last_ability_instance") is not None
                and resist.get("last_ability_instance") == (action.attacker, action.source_key, round(float(action.time), 6))
            )
        )
    ):
        _apply_mundo_p_resist(ctx, action, state, profile)
        ctx.ledger.mark_applied(action)
        return
    until = float(action.time + duration)
    state["crowd_control_until"] = max(state["crowd_control_until"], until)
    state["crowd_control_intervals"].append(
        {
            "kind": action.cc_kind or "crowd_control",
            "start": float(action.time),
            "end": until,
            "source": str(action.source or action.source_key or "Crowd control"),
        }
    )
    if profile.blocking:
        state["action_downtime_intervals"].append(
            {
                "kind": action.cc_kind or "crowd_control",
                "start": float(action.time),
                "end": until,
                "source": str(action.source or action.source_key or "Crowd control"),
            }
        )
    ctx.ledger.write(
        action, crowd_control={"kind": action.cc_kind or "crowd_control", "duration": round(duration, 6), "until": round(until, 6)}
    )
    ctx.ledger.mark_applied(action)


def _apply_live_amp(ctx: TransitionContext, action: SurvivalAction, state: Mapping[str, Any], amount: float) -> float:
    live = action.live_amp
    if live.probe is not LiveProbe.HEALTH_BELOW_RATIO:
        raise ValueError(
            f"{live.mechanic} rides a {live.probe!r} the walk cannot read; "
            "the kernel evaluates a live amplifier by tag and a tag it does "
            "not know is a rule that did not run, never a bonus of zero"
        )
    pools = state["pools"]
    if not pools.health < pools.max_health * live.threshold:
        return amount
    bonus = amount * live.fraction
    ctx.ledger.write(action, live_amp_bonus=bonus, live_amp_source=live.mechanic)
    if ctx.records_annotations:
        ctx.ledger.annotate(
            action,
            live_amp={
                "mechanic": live.mechanic,
                "fraction": live.fraction,
                "threshold": live.threshold,
                "health_ratio": (pools.health / pools.max_health if pools.max_health else 0.0),
                "bonus": bonus,
            },
        )
    return amount + bonus


def _modifier_applies(modifier: Mapping[str, Any], action: SurvivalAction, source_id: str) -> bool:
    holder = modifier["holder"]
    if holder >= 0 and holder == action.attacker:
        return False
    source_participant = modifier.get("source_participant")
    if source_participant and source_participant != source_id:
        return False
    if damage_class_of(action) not in modifier["damage_classes"]:
        return False
    if not modifier.get("all_sources") and not (action.is_ability or action.basic_attack or action.source_key == "auto_attacks"):
        return False
    return attack_class_of(action) in modifier["attack_classes"]


_UNIQUE_SHRED_SOURCES = frozenset({"Black Cleaver — Carve", "Bloodletter's Curse — Vile Decay"})
_UNIQUE_MULTIPLIER_SOURCES = frozenset({"Bloodsong — Expose Weakness"})


def _apply_cross_participant_modifiers(ctx: TransitionContext, action: SurvivalAction, state: dict[str, Any], amount: float) -> float:
    active_modifiers = [modifier for modifier in state["active_damage_modifiers"] if float(_armed_field(modifier, "until")) > action.time]
    state["active_damage_modifiers"] = active_modifiers
    source_id = (
        ctx.combatants[action.attacker].participant_id
        if any(modifier.get("source_participant") for modifier in active_modifiers) and 0 <= action.attacker < len(ctx.combatants)
        else ""
    )
    attacker_unique_shreds = {
        modifier["source"]
        for modifier in active_modifiers
        if modifier["source"] in _UNIQUE_SHRED_SOURCES and modifier["holder"] >= 0 and modifier["holder"] == action.attacker
    }

    applicable: list[dict[str, Any]] = []
    unique_shred_best: dict[str, dict[str, Any]] = {}
    unique_mult_best: dict[str, dict[str, Any]] = {}
    for modifier in list(active_modifiers):
        if not _modifier_applies(modifier, action, source_id):
            continue
        mod_source = modifier["source"]
        if mod_source in _UNIQUE_SHRED_SOURCES:
            if mod_source in attacker_unique_shreds:
                continue
            prev = unique_shred_best.get(mod_source)
            cur_mag = max(
                float(modifier.get("armor_reduction_percent", 0.0) or 0.0), float(modifier.get("mr_reduction_percent", 0.0) or 0.0)
            )
            prev_mag = (
                -1.0
                if prev is None
                else max(float(prev.get("armor_reduction_percent", 0.0) or 0.0), float(prev.get("mr_reduction_percent", 0.0) or 0.0))
            )
            if cur_mag > prev_mag:
                unique_shred_best[mod_source] = modifier
            continue
        if mod_source in _UNIQUE_MULTIPLIER_SOURCES:
            prev = unique_mult_best.get(mod_source)
            cur_mult = float(_armed_field(modifier, "multiplier") or 1.0)
            prev_mult = -1.0 if prev is None else float(_armed_field(prev, "multiplier") or 1.0)
            if cur_mult > prev_mult:
                unique_mult_best[mod_source] = modifier
            continue
        applicable.append(modifier)
    applicable.extend(unique_shred_best.values())
    applicable.extend(unique_mult_best.values())

    flat_shreds: list[tuple[dict[str, Any], str, float]] = []
    pct_shreds: list[tuple[dict[str, Any], str, float]] = []
    other_modifiers: list[dict[str, Any]] = []
    for modifier in applicable:
        resistance_key = str(_armed_field(modifier, "resistance_type"))
        if resistance_key == "armor":
            if action.damage_type != "physical":
                continue
            flat_val = max(0.0, float(modifier.get("armor_reduction_flat", 0.0) or 0.0))
            pct_val = max(0.0, min(1.0, float(modifier.get("armor_reduction_percent", 0.0) or 0.0)))
            if flat_val > 0.0:
                flat_shreds.append((modifier, "armor_reduction_flat", flat_val))
            if pct_val > 0.0 or flat_val == 0.0:
                pct_shreds.append((modifier, "armor_reduction_percent", pct_val))
        elif resistance_key in {"mr", "magic_resistance"}:
            if action.damage_type != "magic":
                continue
            flat_val = max(0.0, float(modifier.get("mr_reduction_flat", 0.0) or 0.0))
            pct_val = max(0.0, min(1.0, float(modifier.get("mr_reduction_percent", 0.0) or 0.0)))
            if flat_val > 0.0:
                flat_shreds.append((modifier, "mr_reduction_flat", flat_val))
            if pct_val > 0.0 or flat_val == 0.0:
                pct_shreds.append((modifier, "mr_reduction_percent", pct_val))
        else:
            other_modifiers.append(modifier)

    if flat_shreds or pct_shreds:
        baseline = action.baseline_effective_armor if action.damage_type == "physical" else action.baseline_effective_mr
        if baseline is None or not math.isfinite(baseline):
            first_key = (flat_shreds or pct_shreds)[0][1]
            ctx.ledger.write(action, support_resistance_reduction_unavailable=first_key)
        else:
            is_phys = action.damage_type == "physical"
            combatants = ctx.combatants if hasattr(ctx, "combatants") else ()
            attacker_stats = combatants[action.attacker].stats if 0 <= action.attacker < len(combatants) else {}
            subject_stats = combatants[action.subject].stats if 0 <= action.subject < len(combatants) else {}
            if is_phys:
                raw_target_res = float(subject_stats["armor"]) if "armor" in subject_stats else baseline
                raw_bonus_armor = float(subject_stats["bonus_armor"]) if "bonus_armor" in subject_stats else None
                flat_pen = float(attacker_stats["flat_armor_penetration"]) if "flat_armor_penetration" in attacker_stats else 0.0
                pct_pen = (
                    (float(attacker_stats["armor_penetration_percent"]) / 100.0) if "armor_penetration_percent" in attacker_stats else 0.0
                )
                bonus_pen = (
                    (float(attacker_stats["armor_penetration_bonus_percent"]) / 100.0)
                    if "armor_penetration_bonus_percent" in attacker_stats
                    else 0.0
                )

                def _pen(pre_res: float) -> float:
                    scaled_bonus = (
                        None
                        if raw_bonus_armor is None
                        else (
                            0.0
                            if pre_res <= 0.0
                            else (raw_bonus_armor * (pre_res / raw_target_res) if raw_target_res > 0.0 else raw_bonus_armor)
                        )
                    )
                    return apply_armor_penetration(pre_res, flat_pen, pct_pen, bonus_pen, bonus_armor=scaled_bonus)

            else:
                raw_target_res = float(subject_stats["magic_resistance"]) if "magic_resistance" in subject_stats else baseline
                flat_pen = float(attacker_stats["magic_penetration_flat"]) if "magic_penetration_flat" in attacker_stats else 0.0
                pct_pen = (
                    (float(attacker_stats["magic_penetration_percent"]) / 100.0) if "magic_penetration_percent" in attacker_stats else 0.0
                )
                bonus_pen = 0.0

                def _pen(pre_res: float) -> float:
                    return apply_magic_penetration(pre_res, flat_pen, pct_pen)

            # Recover pre-penetration target resistance so cross-ally flat/% shreds
            # strictly precede attacker %pen and flat pen / lethality (League Wiki order).
            if flat_pen == 0.0 and pct_pen == 0.0 and bonus_pen == 0.0:
                pre_pen_res = baseline
            elif abs(_pen(raw_target_res) - baseline) <= 1e-6:
                pre_pen_res = raw_target_res
            elif baseline > 0.0 and bonus_pen == 0.0 and pct_pen < 1.0:
                pre_pen_res = (baseline + flat_pen) / (1.0 - pct_pen)
            else:
                pre_pen_res = raw_target_res if baseline >= 0.0 else baseline

            current_eff = baseline
            for modifier, reduction_key, flat_val in flat_shreds:
                pre_pen_res = reduce_resistance(pre_pen_res, 0.0, flat_val)
                next_eff = _pen(pre_pen_res)
                step_factor = rescale_mitigated(1.0, current_eff, next_eff)
                amount = rescale_mitigated(max(0.0, amount), current_eff, next_eff)
                if action.event is not None:
                    action.event.setdefault("support_resistance_reduction", []).append(
                        {"source": modifier["source"], "type": reduction_key, "flat": round(flat_val, 6), "factor": round(step_factor, 6)}
                    )
                current_eff = next_eff
            for modifier, reduction_key, percentage in pct_shreds:
                pre_pen_res = reduce_resistance(pre_pen_res, percentage * 100.0)
                next_eff = _pen(pre_pen_res)
                step_factor = rescale_mitigated(1.0, current_eff, next_eff)
                amount = rescale_mitigated(max(0.0, amount), current_eff, next_eff)
                if action.event is not None:
                    action.event.setdefault("support_resistance_reduction", []).append(
                        {
                            "source": modifier["source"],
                            "type": reduction_key,
                            "fraction": round(percentage, 6),
                            "factor": round(step_factor, 6),
                        }
                    )
                current_eff = next_eff

    for modifier in other_modifiers:
        if modifier.get("damage_reduction"):
            before = max(0.0, amount)
            reduction = min(before, max(0.0, float(_armed_field(modifier, "reduction"))))
            amount = before - reduction
            ctx.ledger.write(action, support_damage_reduction={"source": modifier["source"], "amount": round(reduction, 6)})
            if modifier.get("next_event_only"):
                active_modifiers.remove(modifier)
        else:
            declared = _armed_field(modifier, "multiplier")
            factor = max(0.0, float(1.0 if declared is None else declared))
            before = max(0.0, amount)
            amount = before * factor
            ctx.ledger.write(action, support_damage_multiplier={"source": modifier["source"], "multiplier": round(factor, 6)})
            if modifier.get("next_event_only"):
                active_modifiers.remove(modifier)
    return amount


def _apply_source_on_hit_magic(action: SurvivalAction, source_state: dict[str, Any], amount: float) -> float:
    active_on_hit = [bonus for bonus in source_state["active_on_hit_magic"] if float(_armed_field(bonus, "until")) > action.time]
    source_state["active_on_hit_magic"] = active_on_hit
    if action.basic_attack or action.source_key == "auto_attacks" or action.is_ability:
        for bonus in list(active_on_hit):
            raw_bonus = max(0.0, float(_armed_field(bonus, "amount")))
            if raw_bonus <= 0.0:
                continue
            effective_mr = action.baseline_effective_mr or 0.0
            bonus_damage = apply_resistance(raw_bonus, effective_mr)
            amount = max(0.0, amount) + bonus_damage
            if action.event is not None:
                action.event.setdefault("support_on_hit_magic", []).append(
                    {"source": bonus["source"], "raw": round(raw_bonus, 6), "mitigated": round(bonus_damage, 6)}
                )
            if bonus.get("next_event_only"):
                active_on_hit.remove(bonus)
    return amount


_PLATING_FSM_KEY = "_bone_plating_fsm"


def _apply_plating(ctx: TransitionContext, action: SurvivalAction, state: dict[str, Any], amount: float) -> float:
    if amount <= 0.0 or not ctx.plating_flags[action.subject]:
        return amount
    plating = ctx.defense_profile(action.subject).plating
    if plating is None:
        return amount
    fsm = state.get(_PLATING_FSM_KEY)
    if fsm is None:
        fsm = BonePlatingFSM(flat_reduction=plating.flat, hits_max=plating.hits, window=plating.window, cooldown=plating.cooldown)
        state[_PLATING_FSM_KEY] = fsm
    reduced, flat = fsm.on_hit(float(action.time))
    return max(0.0, amount - flat) if reduced else amount


def _apply_damage(ctx: TransitionContext, action: SurvivalAction, state: dict[str, Any]) -> None:
    event_time = action.time
    event_slot = action.event_slot
    ledger = ctx.ledger
    pools = state["pools"]
    amount = _apply_live_packet_chain(ctx, action, state)
    ledger.mark_applied(action)
    _apply_crowd_control(ctx, action, state, amount)
    if action.deferred:
        batch_slot = action.deferred_batch_slot
        if batch_slot in state["deferred_batches"]:
            state["deferred_batches"][batch_slot] = max(0.0, state["deferred_batches"][batch_slot] - amount)
            state["damage_deferral_pending"] = max(0.0, state["damage_deferral_pending"] - amount)
            if state["deferred_batches"][batch_slot] <= 1e-9:
                del state["deferred_batches"][batch_slot]
    original_amount = amount
    if action.kind is not ActionKind.PLAIN_DAMAGE:
        raw_formula = action.raw_formula
        raw_damage = action.raw_damage
        if callable(raw_formula) and raw_damage > 0 and pools.max_health > 0:
            missing_ratio = max(0.0, min(1.0, 1.0 - pools.health / pools.max_health))
            try:
                live_raw = evaluate_live_raw_formula(raw_formula, missing_ratio, pools.max_health)
            except (TypeError, ValueError):
                live_raw = raw_damage
            amount *= live_raw / raw_damage
    if ctx.records_annotations:
        ctx.ledger.annotate(action, pair_damage=round(original_amount, 6), live_damage=round(amount, 6))
    venom_profiles = ctx.venom_profiles
    venom_profile = venom_profiles[action.attacker] if venom_profiles is not None and 0 <= action.attacker < len(venom_profiles) else None
    venom_fsm = state.get("_venom_fsm")
    if venom_fsm is not None:
        pools.venom_factor = venom_fsm.factor_at(float(event_time))
    if venom_profile is not None and amount > 0.0:
        venom_keep, venom_duration = venom_profile
        if venom_fsm is None:
            venom_fsm = VenomWindowFSM()
            state["_venom_fsm"] = venom_fsm
        newly_applied, active_keep = venom_fsm.on_hit(float(event_time), venom_keep, venom_duration)
        state["venom_until"] = venom_fsm.active_until
        pools.venom_factor = active_keep
        if newly_applied and active_keep < 1.0:
            if pools.general_shield > 0.0:
                pools.general_shield *= active_keep
            if pools.physical_shield > 0.0:
                pools.physical_shield *= active_keep
            for entry in pools.timed:
                if entry.pool != shield_pools.MAGIC:
                    entry.amount *= active_keep
        state["venom_events"].append(
            {"time": round(float(event_time), 3), "until": round(state["venom_until"], 3), "factor": round(pools.venom_factor, 6)}
        )
        if ctx.records_annotations:
            ctx.ledger.annotate(action, venom={"factor": round(pools.venom_factor, 6), "until": round(state["venom_until"], 6)})
    if ctx.plating_flags[action.subject]:
        amount = _apply_plating(ctx, action, state, amount)
    damage_type = action.damage_type
    outcome = shield_ledger.absorb(pools, amount, damage_type, event_time, healing_factor=live_healing_factor(state, event_time))
    if state.get("crowd_control_immunity_grants"):
        _sync_crowd_control_immunity(state, event_time)
        _fill_blocked_shield_after(state, action, outcome.absorbed)
    event_absorbed = outcome.absorbed
    applied_to_health = outcome.applied_to_health
    if outcome.threshold_shield_triggered:
        ctx.ledger.write(action, threshold_shield_triggered=True)
        expires_at = outcome.threshold_shield_expires_at
        if expires_at is not None and math.isfinite(expires_at):
            ctx.ledger.write(action, threshold_shield_expires_at=round(expires_at, 3))
        if state["maw_lifeline_omnivamp_percent"] > 0.0:
            state["maw_lifeline_omnivamp_active"] = True
            ctx.ledger.write(action, maw_lifeline_omnivamp_activated=round(state["maw_lifeline_omnivamp_percent"], 6))
    if outcome.threshold_health_triggered:
        state["healing_received"] += outcome.threshold_health_healed
        state["healing_reduced"] += outcome.threshold_health_reduced
        ctx.ledger.write(action, threshold_health_triggered=True)
    if ctx.records_annotations:
        ctx.ledger.annotate(action, overkill=round(outcome.overkill, 6))
    event_damage = round(event_absorbed + applied_to_health, 6)
    if ctx.records_event_fields:
        ledger.write(action, damage=event_damage, _applied_to_health=round(applied_to_health, 6))
    else:
        ledger.write(action, damage=event_damage)
    if event_damage > 0.0:
        state["last_damage_time"] = float(event_time)
        _record_guardian_damage(ctx, action, event_time, event_damage)
        if ctx.regeneration_flags[action.subject]:
            schedule_regeneration_recovery(ctx, action, state)
        if action.attacker >= 0 and ctx.states[action.attacker]["maw_lifeline_omnivamp_active"]:
            schedule_maw_omnivamp_heal(ctx, action, event_time, event_damage)
        if state["reactive_shield_amount"] > 0.0:
            grant_reactive_shield(ctx, action, state, event_time, event_damage=event_damage)
    if (
        ctx.record_defy_damage
        and 0 <= action.attacker < len(ctx.combatants)
        and action.attacker != action.subject
        and not action.deferred
        and event_damage > 0.0
    ):
        ctx.states[action.attacker]["damage_records"].append(
            {"target": ctx.combatants[action.subject].participant_id, "time": float(event_time), "event_slot": event_slot}
        )
    if (
        action.execute_threshold_ratio > 0.0
        and applied_to_health > 0.0
        and pools.health > 0.0
        and pools.health <= pools.max_health * action.execute_threshold_ratio
    ):
        executed_hp = pools.health
        pools.health = 0.0
        pools.health_damage += executed_hp
        pools.damage_taken += executed_hp
        state["execute_time"] = float(event_time)
        state["execute_source"] = str(action.execute_source)
        state["death_time"] = min(float(ctx.duration), float(event_time))
        state["terminal_phase"] = "dead"
        state["action_downtime_intervals"].append(
            {
                "kind": "death",
                "start": float(event_time),
                "end": float(ctx.duration),
                "source": str(action.source or action.source_key or "Death"),
            }
        )
        ctx.ledger.write(action, execute_triggered=True, execute_threshold=round(pools.max_health * action.execute_threshold_ratio, 6))
        if state["first_death_time"] is None:
            state["first_death_time"] = float(event_time)
        trigger_defy(ctx, ctx.combatants[action.subject].participant_id, float(event_time))
        arm_revive_stasis(state, float(event_time))
    if ctx.reduction_profiles is not None:
        attacker_profiles = ctx.reductions_for(action.attacker)
        pack = resolve_grievous(attacker_profiles, damage_type) if attacker_profiles else None
    else:
        pack = action.grievous
    if pack is not None and event_damage > 0:
        strongest_factor, strongest_duration, labels = pack
        state["healing_reduction_until"] = max(state["healing_reduction_until"], event_time + strongest_duration)
        state["healing_reduction_factor"] = min(state["healing_reduction_factor"], strongest_factor)
        for label in labels:
            state["healing_reduction_window_sources"].add(label)
        if ctx.records_annotations:
            ctx.ledger.annotate(
                action,
                healing_reduction={
                    "factor": round(state["healing_reduction_factor"], 6),
                    "until": round(state["healing_reduction_until"], 6),
                    "sources": sorted(state["healing_reduction_window_sources"]),
                },
            )
        state["healing_reduction_events"].append(
            {
                "time": round(event_time, 3),
                "until": round(state["healing_reduction_until"], 3),
                "factor": round(state["healing_reduction_factor"], 6),
                "sources": sorted(state["healing_reduction_window_sources"]),
            }
        )
    if action.wound is not None:
        wound_duration, wound_label = action.wound
        state["healing_reduction_until"] = max(state["healing_reduction_until"], event_time + wound_duration)
        state["healing_reduction_factor"] = min(state["healing_reduction_factor"], GRIEVOUS_WOUNDS_FACTOR)
        state["healing_reduction_window_sources"].add(wound_label)
        if ctx.records_annotations:
            ctx.ledger.annotate(
                action,
                healing_reduction={
                    "factor": round(state["healing_reduction_factor"], 6),
                    "until": round(state["healing_reduction_until"], 6),
                    "sources": sorted(state["healing_reduction_window_sources"]),
                },
            )
        state["healing_reduction_events"].append(
            {
                "time": round(event_time, 3),
                "until": round(state["healing_reduction_until"], 3),
                "factor": round(state["healing_reduction_factor"], 6),
                "sources": sorted(state["healing_reduction_window_sources"]),
            }
        )
    if pools.health <= 0.0 and state["death_time"] is None:
        _record_death(ctx, action, state, event_time)
        arm_revive_stasis(state, float(event_time))


def _rebind_self_shields(ctx: TransitionContext, actions: list[SurvivalAction], carrier: SurvivalAction, after: int) -> None:
    riders = ctx.pending_self_shields.pop(carrier.attacker, None)
    if not riders:
        return
    carrier_id = EVENT_SLOTS.text(carrier.event_slot)
    for rider in riders:
        event = rider.event
        if event is not None:
            event["time"] = carrier.time
            event["_trigger_event_id"] = carrier_id
        moved = rider._replace(
            time=carrier.time,
            trigger_slot=carrier.event_slot,
            sort_key=action_key(carrier.time, rider.phase, ctx.combatants[rider.subject].participant_id, event or {}),
        )
        insertion = after
        while insertion < len(actions) and actions[insertion].sort_key <= moved.sort_key:
            insertion += 1
        actions.insert(insertion, moved)


def _hold(state: Mapping[str, Any], at: float, *, began_before: bool = False) -> tuple[float, float] | None:
    downtime = state["action_downtime_intervals"]
    if not downtime:
        return None
    controls = state["crowd_control_intervals"]
    return held_span([row for row in downtime if row in controls], at, began_before=began_before)


def _held_until(state: Mapping[str, Any], at: float) -> float | None:
    span = _hold(state, at)
    return None if span is None else span[1]


@dataclass(frozen=True, slots=True)
class PendingDelay:
    original: SurvivalAction
    first_blocked: float
    hold_end: float


def _first_blocked(ctx: TransitionContext, attacker: int, span: tuple[float, float]) -> float:
    start, end = span
    return min(cast_time for cast_time in ctx.planned_cast_times.get(attacker, ()) if start < cast_time < end)


def _cast_delay(ctx: TransitionContext, action: SurvivalAction, caster: Mapping[str, Any]) -> tuple[float, float, float]:
    cast_time = float(action.cast_time)
    span = _hold(caster, cast_time, began_before=True)
    if span is None:
        return 0.0, cast_time, cast_time
    key = (action.attacker, span)
    if key not in ctx.cast_delays:
        ctx.cast_delays[key] = span[1] - _first_blocked(ctx, action.attacker, span)
    shift = ctx.cast_delays[key]
    return shift, span[1] - shift, span[1]


def _delay_packet(actions: list[SurvivalAction], action: SurvivalAction, after: int, delay: float) -> SurvivalAction:
    time = float(action.time) + delay
    sort_key = (time, *action.sort_key[1:])
    event = action.event
    if event is not None:
        event["time"] = time
        event["_delayed_by_control"] = round(delay, 6)
        if "_sk" in event:
            event["_sk"] = sort_key
    moved = action._replace(time=time, cast_time=float(action.cast_time) + delay, sort_key=sort_key)
    insertion = after
    while insertion < len(actions) and actions[insertion].sort_key <= moved.sort_key:
        insertion += 1
    actions.insert(insertion, moved)
    return moved


def _rebase_cut_holds(ctx: TransitionContext, actions: list[SurvivalAction], after: int, now: float) -> None:
    for key, pending in list(ctx.pending_delays.items()):
        original = pending.original
        caster = ctx.states[original.attacker]
        span = _hold(caster, float(original.cast_time), began_before=True)
        free = now if span is None else span[1]
        if free >= pending.hold_end - 1e-9:
            continue
        index = next((i for i in range(after, len(actions)) if id(actions[i]) == key), None)
        if index is None:
            continue
        del actions[index]
        del ctx.pending_delays[key]
        moved = _delay_packet(actions, original, after, max(free - pending.first_blocked, 0.0))
        ctx.pending_delays[id(moved)] = PendingDelay(original, pending.first_blocked, free)


def run_survival_walk(actions: list[SurvivalAction], ctx: TransitionContext) -> None:
    states = ctx.states
    ledger = ctx.ledger
    duration = ctx.duration
    tracks_index = hasattr(ledger, "current_index")
    action_index = 0
    last_snapshot_time: float | None = None
    planned: dict[int, set[float]] = {}
    for planned_action in actions:
        if planned_action.cast_time is not None:
            planned.setdefault(planned_action.attacker, set()).add(float(planned_action.cast_time))
    ctx.planned_cast_times = {attacker: tuple(sorted(times)) for attacker, times in planned.items()}
    cleansed_at: float | None = None
    while action_index < len(actions):
        if cleansed_at is not None and ctx.pending_delays:
            _rebase_cut_holds(ctx, actions, action_index, cleansed_at)
        action = actions[action_index]
        action_index += 1
        cleansed_at = float(action.time) if action.cleanse or action.cleanse_item or action.kind is ActionKind.UTILITY else None
        if tracks_index:
            ledger.current_index = action_index - 1
        event_time = action.time
        phase = action.phase
        subject = action.subject
        state = states[subject]

        if event_time > duration:
            ledger.skip(action, "outside_window", damage_phase=phase >= TransitionRank.DAMAGE)
            continue

        snapshot_time = round(float(event_time), 9)
        if last_snapshot_time != snapshot_time:
            for snapshot_index, snapshot_state in enumerate(states):
                snapshot_pools = snapshot_state["pools"]
                expire_support_buffs(snapshot_state, event_time)
                if snapshot_state.get("temporary_health_windows"):
                    expire_temporary_health(snapshot_state, event_time)
                if snapshot_pools.timed:
                    shield_pools.expire_timed(snapshot_pools, event_time)
                ctx.shield_presence_at_time[(snapshot_index, snapshot_time)] = (
                    snapshot_pools.magic_shield + snapshot_pools.physical_shield + snapshot_pools.general_shield > 1e-9
                )
            last_snapshot_time = snapshot_time

        pools = state["pools"]
        if pools.timed:
            shield_pools.expire_timed(pools, event_time)
        if state["healing_reduction_until"] > 0.0 and event_time >= state["healing_reduction_until"]:
            state["healing_reduction_factor"] = 1.0
            state["healing_reduction_window_sources"].clear()
        if state["venom_until"] > 0.0 and event_time >= state["venom_until"]:
            pools.venom_factor = 1.0
        if state["temporary_health_amount"] > 0.0:
            expire_temporary_health(state, event_time)
        if pools.threshold_health is not None:
            shield_pools.expire_threshold_health(pools, event_time)

        kind = action.kind
        pending = ctx.pending_delays.pop(id(action), None)
        made_while_free = pending is not None
        if pending is not None:
            span = _hold(states[action.attacker], float(action.cast_time), began_before=True)
            if span is not None and span[1] > pending.hold_end + 1e-9:
                moved = _delay_packet(actions, action, action_index, span[1] - pending.hold_end)
                ctx.pending_delays[id(moved)] = PendingDelay(pending.original, pending.first_blocked, span[1])
                continue
        if (
            not made_while_free
            and 0 <= action.attacker < len(states)
            and not action.reactive
            and not action.cast_while_disabled
            and action.cast_time is not None
        ):
            delay, first, hold_end = _cast_delay(ctx, action, states[action.attacker])
            if delay > 0.0:
                moved = _delay_packet(actions, action, action_index, delay)
                ctx.pending_delays[id(moved)] = PendingDelay(action, first, hold_end)
                continue
            made_while_free = True
        if kind is ActionKind.REVIVE:
            _apply_revive(ctx, action, state)
            continue
        if kind in (ActionKind.STASIS, ActionKind.INVULNERABLE, ActionKind.UNTARGETABLE):
            _apply_combat_state_transition(ctx, action, state)
            continue
        if kind is ActionKind.SPELL_SHIELD:
            _apply_spell_shield(ctx, action, state)
            continue
        if action.defy_trigger_slot != NO_SLOT and action.defy_trigger_slot not in state["defy_triggered_damage_ids"]:
            ledger.skip(action, "defy_not_triggered")
            continue
        guardian_reactive = bool(action.event is not None and action.event.get("_guardian_reactive"))
        if (not guardian_reactive and (action.trigger >= 0 or action.trigger_slot != NO_SLOT)) and not ledger.trigger_applied(action):
            if action.rebinds_on_ability_hit:
                ctx.pending_self_shields.setdefault(action.attacker, []).append(action)
                continue
            ledger.skip(action, "trigger_event_skipped", damage_phase=phase < TransitionRank.DEBUFF_ARM, preserve_reason=True)
            continue
        if action.event_slot != NO_SLOT and action.event_slot in ctx.redirect_cancelled:
            ledger.skip(action, "redirect_gate", damage_phase=phase < TransitionRank.DEBUFF_ARM, preserve_reason=True)
            continue
        if ctx.redirect_children and not action.redirected:
            child = ctx.redirect_children.get(action.event_slot)
            if child is not None and (action.event_slot == NO_SLOT or action.event_slot not in ctx.redirect_gate_checked):
                holder_state = states[child.subject]
                holder_ready = bool(holder_state) and (
                    holder_state["death_time"] is None
                    and (
                        action.redirect_holder_health_ratio <= 0.0
                        or holder_state["pools"].max_health <= 0.0
                        or holder_state["pools"].health > holder_state["pools"].max_health * action.redirect_holder_health_ratio + 1e-9
                    )
                )
                if action.event_slot != NO_SLOT:
                    ctx.redirect_gate_checked.add(action.event_slot)
                    ctx.redirect_gate_checked.add(child.event_slot)
                if not holder_ready:
                    if child.event_slot != NO_SLOT:
                        ctx.redirect_cancelled.add(child.event_slot)
                    ctx.ledger.write(child, damage=0.0)
                    ctx.ledger.write(child, skipped_reason="holder_health_gate")
                    restored = max(0.0, action.redirect_original_damage)
                    ctx.ledger.restore(
                        action,
                        damage=restored,
                        _redirected_amount=0.0,
                        _redirect_fraction=0.0,
                        redirect_skipped_reason="holder_health_gate",
                    )
                    action = action._replace(amount=restored, declared=pricing.unroute_declared_packet(action.declared))
        if state["death_time"] is not None:
            ledger.skip(action, "target_dead", damage_phase=True)
            continue
        if (
            action.cast_blocked_by_attacker_control
            and kind in {ActionKind.SHIELD, ActionKind.STAT_BUFF, ActionKind.TEMP_HEALTH}
            and 0 <= action.attacker < len(states)
        ):
            caster = states[action.attacker]
            if caster["death_time"] is not None:
                ledger.skip(action, "attacker_dead")
                continue
            if _actor_stasis_blocks(caster, event_time) or (_held_until(caster, event_time) is not None and not action.cast_while_disabled):
                ledger.mark_blocked(action)
                ledger.skip(action, "attacker_state_blocked")
                continue
        if kind is ActionKind.SHIELD:
            _apply_shield(ctx, action, state)
            continue
        if kind is ActionKind.STAT_BUFF:
            _apply_stat_buff(ctx, action, state)
            continue
        if kind is ActionKind.DAMAGE_MODIFIER:
            _apply_damage_modifier(ctx, action, state)
            continue
        if (
            kind is ActionKind.UTILITY
            and (action.cleanse or action.cleanse_item)
            and action.cast_blocked_by_attacker_control
            and 0 <= action.attacker < len(states)
            and _held_until(states[action.attacker], event_time) is not None
        ):
            _write_gated_cleanse_use(ctx, action, states[action.attacker])
            ledger.mark_blocked(action)
            ledger.skip(action, "attacker_state_blocked", damage_phase=True)
            continue
        if kind in (ActionKind.ON_HIT_MAGIC, ActionKind.UTILITY):
            _apply_utility(ctx, action, state)
            continue
        if action.deferred and action.deferred_batch_slot != NO_SLOT and action.deferred_batch_slot in state["cleared_deferred_batches"]:
            ledger.skip(action, "defy_cleared_deferred_damage", damage_phase=True)
            continue
        if phase >= TransitionRank.DAMAGE and (
            state["stasis_until"] > event_time or state["invulnerable_until"] > event_time or state["untargetable_until"] > event_time
        ):
            ledger.skip(action, "target_state_blocked", damage_phase=True)
            continue
        if phase >= TransitionRank.DAMAGE and state.get("projectile_defense_eligibility") is not None:
            defense = state.get("projectile_defense")
            eligibility = state.get("projectile_defense_eligibility")
            composition = state.get("projectile_defense_composition")
            attacker = ctx.combatants[action.attacker] if 0 <= action.attacker < len(ctx.combatants) else None
            decision = eligibility.decide(action, attacker)
            if defense is not None and composition is not None and composition.destroy.enabled and decision.eligible:
                state["projectile_defense_blocked"].append(
                    {"time": round(float(event_time), 3), "source": action.source_key, "mode": "destroyed"}
                )
                ledger.mark_blocked(action)
                _record_event_id_match(state, action)
                ctx.ledger.write(
                    action,
                    projectile_defense={
                        "source": defense.source,
                        "mode": "destroyed",
                        "delivery": decision.delivery.public_receipt(),
                        "eligible": True,
                        "remaining_uses": state["projectile_defense_uses_remaining"],
                    },
                )
                ledger.skip(action, defense.kind, damage_phase=True)
                continue
            elif composition is not None and composition.full_block.mode != "none":
                _prepare_full_block(ctx, action, state)
        if phase >= TransitionRank.DAMAGE and state.get("spell_shield_eligibility") is not None:
            eligibility = state.get("spell_shield_eligibility")
            composition = state.get("spell_shield_composition")
            attacker = ctx.combatants[action.attacker] if 0 <= action.attacker < len(ctx.combatants) else None
            event_key = stable_event_key(action)
            if event_key in state.get("projectile_defense_full_block_events", set()):
                ctx.ledger.write(
                    action,
                    spell_shield={
                        "source": state["spell_shield_source"],
                        "decision": "prior_defense_fully_blocked",
                        "event_key": event_key,
                    },
                )
            else:
                decision = eligibility.decide(action, attacker)
                state["spell_shield_decisions"].append(decision.public_receipt())
                if decision.eligible:
                    block, block_reason = spell_shield_block_decision(
                        state["spell_shield_used"],
                        state["spell_shield_blocked_cast"],
                        decision.cast_identity,
                        attacker,
                        rearm=state["spell_shield_rearm"],
                        event_time=float(event_time),
                        consumed_at=state["spell_shield_consumed_at"],
                        last_champion_damage_at=state["last_damage_time"],
                    )
                    if block_reason == "rearmed":
                        _rearm_spell_shield(state, event_time)
                    if block:
                        uses_before = state["spell_shield_uses_remaining"]
                        if not state["spell_shield_used"]:
                            state["spell_shield_used"] = True
                            state["spell_shield_consumed_at"] = float(event_time)
                            state["spell_shield_blocked_cast"] = spell_shield_group_key(attacker, decision.cast_identity)
                            remaining = state["spell_shield_uses_remaining"]
                            if remaining is not None and remaining > 0:
                                state["spell_shield_uses_remaining"] = remaining - 1
                        state["spell_shield_blocked_packets"].append(
                            {
                                "event_key": event_key,
                                "time": round(float(event_time), 3),
                                "source": action.source_key,
                                "cast_identity": decision.cast_identity,
                                "cast_identity_kind": decision.cast_identity_kind,
                            }
                        )
                        ledger.mark_blocked(action)
                        _write_spell_shield_reduction_receipt(ctx, action, state, attacker)
                        ctx.ledger.write(
                            action,
                            spell_shield={
                                "source": state["spell_shield_source"],
                                "cast_identity": decision.cast_identity,
                                "cast_identity_kind": decision.cast_identity_kind,
                                "eligible": True,
                                "blocked": True,
                                "grouping": block_reason,
                                "use_before": uses_before,
                                "use_after": state["spell_shield_uses_remaining"],
                            },
                        )
                        ctx.ledger.annotate(action, spell_shield_source=state["spell_shield_source"])
                        _schedule_spell_shield_heal(ctx, action, state)
                        ledger.skip(action, "spell_shield", damage_phase=True)
                        continue
                    ctx.ledger.write(action, spell_shield={**decision.public_receipt(), "blocked": False, "reason": block_reason})
                else:
                    ctx.ledger.write(action, spell_shield=decision.public_receipt())
        heal_carry_exempt = kind in (ActionKind.HEAL, ActionKind.OVERHEAL_SHIELD, ActionKind.ICHOR_CONVERT) and (
            ((action.trigger >= 0 or action.trigger_slot != NO_SLOT) and ledger.trigger_applied(action)) or bool(action.cast_while_disabled)
        )
        is_ongoing_item_dot = action.cast_time is None and action.source_key.startswith(("burn_", "periodic_", "aura_"))
        control_exempt = heal_carry_exempt or bool(action.cast_while_disabled) or made_while_free or is_ongoing_item_dot
        if (
            phase >= TransitionRank.DAMAGE
            and 0 <= action.attacker < len(states)
            and not action.reactive
            and (
                _actor_stasis_blocks(states[action.attacker], event_time)
                or states[action.attacker]["invulnerable_until"] > event_time
                or states[action.attacker]["untargetable_until"] > event_time
                or (_held_until(states[action.attacker], event_time) is not None and not control_exempt)
            )
        ):
            if action.cleanse or action.cleanse_item:
                _write_gated_cleanse_use(ctx, action, states[action.attacker])
            ledger.mark_blocked(action)
            ledger.skip(action, "attacker_state_blocked", damage_phase=True)
            continue
        if (
            0 <= action.attacker < len(states)
            and states[action.attacker]["death_time"] is not None
            and not action.reactive
            and not action.deferred
        ):
            ledger.skip(action, "attacker_dead", damage_phase=True)
            continue
        if kind is ActionKind.CROWD_CONTROL:
            if stable_event_key(action) in state["projectile_defense_full_block_events"]:
                defense = state.get("projectile_defense")
                ledger.skip(action, defense.kind if defense is not None else "projectile_defense", damage_phase=True)
            else:
                _apply_crowd_control(ctx, action, state, 1.0)
            continue
        if kind is ActionKind.CROWD_CONTROL_RESIST:
            _apply_crowd_control_resist(ctx, action, state)
            continue
        if kind is ActionKind.TEMP_HEALTH:
            _apply_live_packet_chain(ctx, action, state)
            _apply_temp_health(ctx, action, state)
            continue
        if kind in (ActionKind.HEAL, ActionKind.OVERHEAL_SHIELD, ActionKind.ICHOR_CONVERT):
            _apply_live_packet_chain(ctx, action, state)
            _apply_heal(ctx, action, state)
            if action.cleanse or action.cleanse_item:
                _apply_cleanse(ctx, action, state)
            continue
        if phase < TransitionRank.DAMAGE:
            continue
        if stable_event_key(action) in state.get("projectile_defense_full_block_events", set()):
            defense = state.get("projectile_defense")
            ledger.skip(action, defense.kind if defense is not None else "projectile_defense", damage_phase=True)
            continue
        _apply_damage(ctx, action, state)
        if ctx.pending_self_shields and action.is_ability and action.event_slot != NO_SLOT:
            _rebind_self_shields(ctx, actions, action, action_index)
    for riders in ctx.pending_self_shields.values():
        for rider in riders:
            ledger.skip(rider, "trigger_event_skipped", damage_phase=rider.phase < TransitionRank.DEBUFF_ARM, preserve_reason=True)
    ctx.pending_self_shields.clear()


def _fill_blocked_shield_after(state: Mapping[str, Any], action: SurvivalAction, absorbed: float) -> None:
    grants = state.get("crowd_control_immunity_grants", ())
    if not grants:
        return
    before: float | None = None
    if action.event is not None:
        blocked = action.event.get("crowd_control_blocked")
        if isinstance(blocked, dict) and isinstance(blocked.get("decision"), dict):
            before = max(0.0, float(blocked["decision"].get("shield_amount_before", 0.0)))
            after = max(0.0, round(before - round(absorbed, 1), 6))
            blocked["shield_amount_after"] = after
    key = stable_event_key(action)
    for entry in state.get("crowd_control_immunity_blocked", ()):
        if entry.get("event_key") != key:
            continue
        if before is None:
            before = max(0.0, float(entry.get("shield_amount_before", 0.0) or 0.0))
            after = max(0.0, round(before - round(absorbed, 1), 6))
        entry["shield_amount_after"] = after
        break


def _finalize_crowd_control_immunity(state: dict[str, Any], duration: float) -> None:
    grants = state.get("crowd_control_immunity_grants", ())
    if grants:
        latest = grants[-1]
        if latest.get("ended_reason") is None:
            latest["ended_reason"] = "expired" if float(latest["expires_at"]) <= duration + 1e-9 else "fight_end"
        holder = immunity_holder(state["pools"], latest["source"], duration)
        if holder is None:
            state["crowd_control_immunity_until"] = 0.0
            state["crowd_control_immunity_source"] = ""
        else:
            state["crowd_control_immunity_until"] = max(state["crowd_control_immunity_until"], float(holder.expires_at))
            state["crowd_control_immunity_source"] = latest["source"]
    else:
        state["crowd_control_immunity_until"] = 0.0
        state["crowd_control_immunity_source"] = ""


def finalize_states(states: Sequence[dict[str, Any]], duration: float) -> None:
    for state in states:
        shield_pools.expire_timed(state["pools"], float(duration))
        _finalize_crowd_control_immunity(state, float(duration))
        expire_temporary_health(state, float(duration))
        expire_support_buffs(state, float(duration))
        shield_pools.expire_threshold_health(state["pools"], float(duration))


__all__ = [
    "TransitionContext",
    "apply_declared_price",
    "evaluate_live_raw_formula",
    "expire_temporary_health",
    "finalize_states",
    "participant_pools",
    "resolve_grievous",
    "run_survival_walk",
]
