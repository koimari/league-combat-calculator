from __future__ import annotations

from collections.abc import Iterator, MutableMapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from ..delivery_facts import CombatantFacts
from ..shield_pools import ShieldPools
from ..state_machines import BonePlatingFSM, CelestialOppositionFSM, LifeStateMachine, RegenWindowFSM, VenomWindowFSM
from .defense_contracts import _resolved_defence_contracts
from .transitions import participant_pools


@dataclass(slots=True)
class ActorRuntimeState(MutableMapping[str, Any]):
    """Typed actor state for the discrete-event survival engine (strictly slotted; unknown keys raise KeyError)."""

    pools: ShieldPools
    life_fsm: LifeStateMachine
    starting_shield: float = 0.0
    last_damage_time: float = 0.0
    healing_received: float = 0.0
    overhealing: float = 0.0
    healing_reduced: float = 0.0
    support_shield_received: float = 0.0
    support_shield_expired: float = 0.0
    support_buffs: list[dict[str, Any]] = field(default_factory=list)
    active_damage_modifiers: list[dict[str, Any]] = field(default_factory=list)
    active_on_hit_magic: list[dict[str, Any]] = field(default_factory=list)
    timed_shields: list[dict[str, Any]] = field(default_factory=list)
    temporary_health_received: float = 0.0
    temporary_health_amount: float = 0.0
    temporary_health_until: float = 0.0
    temporary_health_expired_at: float | None = None
    temporary_health_source: str = ""
    temporary_health_windows: list[dict[str, Any]] = field(default_factory=list)
    permanent_bonus_health_received: float = 0.0
    permanent_bonus_health_events: list[dict[str, Any]] = field(default_factory=list)
    healing_reduction_until: float = 0.0
    healing_reduction_factor: float = 1.0
    healing_reduction_window_sources: set[str] = field(default_factory=set)
    healing_reduction_events: list[dict[str, Any]] = field(default_factory=list)
    venom_until: float = 0.0
    venom_factor: float = 1.0
    venom_events: list[dict[str, Any]] = field(default_factory=list)
    death_time: float | None = None
    action_downtime_intervals: list[dict[str, Any]] = field(default_factory=list)
    crowd_control_until: float = 0.0
    crowd_control_intervals: list[dict[str, Any]] = field(default_factory=list)
    crowd_control_immunity_until: float = 0.0
    crowd_control_immunity_source: str = ""
    crowd_control_immunity_grants: list[dict[str, Any]] = field(default_factory=list)
    crowd_control_immunity_blocked: list[dict[str, Any]] = field(default_factory=list)
    crowd_control_immunity_decisions: list[dict[str, Any]] = field(default_factory=list)
    crowd_control_immunity_eligibility: Any = None
    crowd_control_resisted: list[dict[str, Any]] = field(default_factory=list)
    cleanse_uses: dict[Any, Any] = field(default_factory=dict)
    cleanse_use: dict[str, Any] | None = None
    cleanse: dict[str, Any] | None = None
    cleanse_denied: list[dict[str, Any]] = field(default_factory=list)
    execute_time: float | None = None
    execute_source: str = ""
    stasis_until: float = 0.0
    stasis_started_at: float | None = None
    stasis_source: str = ""
    invulnerable_until: float = 0.0
    untargetable_until: float = 0.0
    spell_shield_until: float = 0.0
    spell_shield_source: str = ""
    spell_shield_used: bool = False
    spell_shield_blocked_cast: Any = None
    spell_shield_heal_amount: float = 0.0
    spell_shield_heal_delay: float = 0.0
    spell_shield_heal_source: str = ""
    spell_shield_heal_triggered: bool = False
    spell_shield_heal_time: float | None = None
    spell_shield_eligibility: Any = None
    spell_shield_composition: Any = None
    spell_shield_uses_remaining: int | None = None
    spell_shield_blocked_packets: list[dict[str, Any]] = field(default_factory=list)
    spell_shield_decisions: list[dict[str, Any]] = field(default_factory=list)
    spell_shield_cooldown_seconds: float | None = None
    spell_shield_cooldown_atom: dict[str, Any] | None = None
    spell_shield_rearm: Any = None
    spell_shield_consumed_at: float | None = None
    spell_shield_rearm_events: list[dict[str, Any]] = field(default_factory=list)
    projectile_defense: Any = None
    projectile_defense_eligibility: Any = None
    projectile_defense_composition: Any = None
    projectile_defense_uses_remaining: int | None = None
    projectile_defense_full_block_events: set[Any] = field(default_factory=set)
    projectile_defense_blocked: list[dict[str, Any]] = field(default_factory=list)
    projectile_defense_event_id_matches: set[Any] = field(default_factory=set)
    physical_damage_reduction: Any = None
    ichorshield_cap: float = 0.0
    ichorshield_current: float = 0.0
    reactive_shield_amount: float = 0.0
    reactive_shield_damage_type: str = ""
    reactive_shield_duration: float = 0.0
    reactive_shield_cooldown: float = 0.0
    reactive_shield_source: str = ""
    reactive_shield_cooldown_until: float = 0.0
    guardian_cooldown_until: float = 0.0
    guardian_damage_history: list[dict[str, Any]] = field(default_factory=list)
    guardian_pending_shields: dict[Any, Any] = field(default_factory=dict)
    guardian_trigger_events: list[dict[str, Any]] = field(default_factory=list)
    aftershock_bonus_armor: float = 0.0
    aftershock_bonus_magic_resistance: float = 0.0
    aftershock_until: float = 0.0
    aftershock_trigger_events: list[dict[str, Any]] = field(default_factory=list)
    incoming_damage_multiplier: float = 1.0
    incoming_damage_linger: float = 0.0
    incoming_damage_cooldown: float = 0.0
    incoming_damage_source: str = ""
    incoming_damage_until: float = 0.0
    incoming_damage_cooldown_until: float = 0.0
    healing_received_multiplier: float = 1.0
    maw_lifeline_omnivamp_percent: float = 0.0
    maw_lifeline_omnivamp_active: bool = False
    below_half_healing_bonus: float = 0.0
    first_death_time: float | None = None
    revive_time: float | None = None
    revive_source: str = ""
    revive_health_restored: float = 0.0
    revived: bool = False
    revive_used: bool = False
    revive_armed_amount: float = 0.0
    revive_delay: float = 0.0
    revive_cooldown: float = 0.0
    revive_armed_source: str = ""
    revive_ready_at: float = 0.0
    revive_stasis_until: float = 0.0
    revive_stasis_death: float = float("-inf")
    revive_stasis_windows: list[dict[str, Any]] = field(default_factory=list)
    terminal_phase: str = "alive"
    damage_deferral_pending: float = 0.0
    damage_deferral_cleared: float = 0.0
    deferred_batches: dict[Any, Any] = field(default_factory=dict)
    cleared_deferred_batches: set[Any] = field(default_factory=set)
    damage_records: list[dict[str, Any]] = field(default_factory=list)
    defy_triggered: bool = False
    defy_trigger_time: float | None = None
    defy_heal_received: float = 0.0
    defy_triggered_damage_ids: set[Any] = field(default_factory=set)
    force_stacks: int = 0
    force_stacks_until: float = 0.0
    force_cast_last_times: dict[Any, Any] = field(default_factory=dict)
    force_last_stack_time: float | None = None
    force_last_cast_key: Any = None
    force_stack_events: list[dict[str, Any]] = field(default_factory=list)
    jaksho_stacks: int = 0
    jaksho_stack_events: list[dict[str, Any]] = field(default_factory=list)
    base_armor: float = 0.0
    base_magic_resistance: float = 0.0
    bonus_armor: float = 0.0
    bonus_magic_resistance: float = 0.0
    dynamic_bonus_armor: float = 0.0
    dynamic_bonus_magic_resistance: float = 0.0
    mundo_p_resist: dict[str, Any] | None = None
    ragnarok_immunity: dict[str, Any] | None = None
    passive_cost: dict[str, Any] | None = None
    canister: dict[str, Any] | None = None
    pickup: dict[str, Any] | None = None
    passive_cooldown: dict[str, Any] | None = None
    passive_state: dict[str, Any] | None = None
    _celestial_fsm: CelestialOppositionFSM | None = None
    _bone_plating_fsm: BonePlatingFSM | None = None
    _dorans_regen_fsm: RegenWindowFSM | None = None
    _venom_fsm: VenomWindowFSM | None = None
    rune_regeneration_armed_until: float = 0.0

    def __getitem__(self, key: str) -> Any:
        if key not in _ACTOR_STATE_SLOTS:
            raise KeyError(key)
        return getattr(self, key)

    def __setitem__(self, key: str, value: Any) -> None:
        if key not in _ACTOR_STATE_SLOTS:
            raise KeyError(key)
        setattr(self, key, value)

    def __delitem__(self, key: str) -> None:
        raise TypeError("ActorRuntimeState fields are fixed slots and cannot be deleted")

    def __iter__(self) -> Iterator[str]:
        return iter(self.__slots__)

    def __len__(self) -> int:
        return len(_ACTOR_STATE_SLOTS)

    def __contains__(self, key: object) -> bool:
        return key in _ACTOR_STATE_SLOTS


_ACTOR_STATE_SLOTS: frozenset[str] = frozenset(ActorRuntimeState.__slots__)


def build_state(combatant: CombatantFacts, below_half_healing_bonus: float) -> ActorRuntimeState:
    defenses = combatant.defenses
    pools = participant_pools(combatant)
    starting_stasis_duration = max(0.0, float(defenses.starting_stasis_duration))
    revive_armed_amount = max(0.0, float(defenses.revive_health_amount or 0.0))
    revive_delay = max(0.0, float(defenses.revive_delay or 0.0))
    contracts = _resolved_defence_contracts(combatant)
    downtime = (
        [{"kind": "stasis", "start": 0.0, "end": starting_stasis_duration, "source": str(defenses.starting_stasis_source or "")}]
        if starting_stasis_duration > 0.0
        else []
    )
    stats = combatant.stats
    return ActorRuntimeState(
        pools=pools,
        life_fsm=LifeStateMachine(revive_available=bool(revive_armed_amount > 0.0 and revive_delay > 0.0)),
        starting_shield=sum((pools.magic_shield, pools.physical_shield, pools.general_shield)),
        action_downtime_intervals=downtime,
        stasis_until=starting_stasis_duration,
        stasis_started_at=0.0 if starting_stasis_duration > 0.0 else None,
        stasis_source=str(defenses.starting_stasis_source),
        spell_shield_until=float("inf") if bool(defenses.spell_shield_ready) else 0.0,
        spell_shield_source=str(defenses.spell_shield_source),
        ichorshield_cap=max(0.0, float(defenses.bloodthirster_shield_cap)),
        ichorshield_current=max(0.0, float(defenses.bloodthirster_starting_shield)),
        reactive_shield_amount=max(0.0, float(defenses.reactive_shield_amount)),
        reactive_shield_damage_type=str(defenses.reactive_shield_damage_type),
        reactive_shield_duration=max(0.0, float(defenses.reactive_shield_duration)),
        reactive_shield_cooldown=max(0.0, float(defenses.reactive_shield_cooldown)),
        reactive_shield_source=str(defenses.reactive_shield_source),
        incoming_damage_multiplier=max(0.0, float(defenses.incoming_damage_multiplier)),
        incoming_damage_linger=max(0.0, float(defenses.incoming_damage_linger)),
        incoming_damage_cooldown=max(0.0, float(defenses.incoming_damage_cooldown)),
        incoming_damage_source=str(defenses.incoming_damage_source),
        incoming_damage_until=float("inf") if float(defenses.incoming_damage_multiplier) < 1.0 else 0.0,
        healing_received_multiplier=max(1.0, float(defenses.healing_received_multiplier)),
        maw_lifeline_omnivamp_percent=max(0.0, float(defenses.maw_lifeline_omnivamp_percent)),
        below_half_healing_bonus=below_half_healing_bonus,
        revive_armed_amount=revive_armed_amount,
        revive_delay=revive_delay,
        revive_cooldown=max(0.0, float(defenses.revive_cooldown or 0.0)),
        revive_armed_source=str(defenses.revive_source or ""),
        base_armor=max(0.0, float(stats.get("armor", 0.0) or 0.0)),
        base_magic_resistance=max(0.0, float(stats.get("magic_resistance", 0.0) or 0.0)),
        bonus_armor=max(0.0, float(stats.get("bonus_armor", 0.0) or 0.0)),
        bonus_magic_resistance=max(0.0, float(stats.get("bonus_magic_resistance", 0.0) or 0.0)),
        **contracts,
    )


def build_states(combatants: Sequence[CombatantFacts], below_half_healing_bonuses: Sequence[float]) -> list[ActorRuntimeState]:
    if len(below_half_healing_bonuses) != len(combatants):
        raise ValueError(
            f"{len(below_half_healing_bonuses)} compiled below-half healing "
            f"bonuses for {len(combatants)} participants; the sequence is "
            "participant-index-aligned, so a short one would give somebody "
            "else's bonus to the wrong subject"
        )
    return [build_state(combatant, bonus) for combatant, bonus in zip(combatants, below_half_healing_bonuses, strict=False)]


__all__ = ["ActorRuntimeState", "build_state", "build_states"]
