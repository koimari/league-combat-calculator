from collections.abc import Mapping
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Any

from .. import item_effects, rune_effects
from .. import attack_cadence
from ..attack_cadence import Windup
from ..attack_windows import AttackSpeedWindow
from ..combat_events import CombatEvent
from ..interpreters import crit_profile
from . import authorship
from .config import BASE_CRIT_MULTIPLIER
from .declarations import BuildDeclarations
from .empower_declaration import BurstSwingSchedule
from .resists import Resists
from .results import FerocityTimeline, ShredDeclaration, StackTimeline

_LANDING_EPSILON = 1e-9

@dataclass
class FightState:
    champion_stats: dict[str, float]
    ability_damages: dict[str, dict[str, Any]]
    items: list[dict[str, Any]]
    damage_effects: item_effects.BuildDamageEffects
    per_hit_strikes: tuple[item_effects.PerHitEffect, ...]
    class_restricted_strikes: tuple[item_effects.PerHitEffect, ...]
    item_actives: tuple[item_effects.DamageSource, ...]
    declared: BuildDeclarations
    item_spellblade: "item_effects.SpellbladeEffect | None"
    cast_order: list[str]
    combat_events: tuple[CombatEvent, ...] | None
    event_actor_id: str
    event_target_id: str
    event_attack_speed_windows: tuple[AttackSpeedWindow, ...]
    support_attack_times: tuple[float, ...] | None
    target_health: float
    target_bonus_health: float
    fight_duration_seconds: float
    auto_attack_uptime: float
    item_options: Mapping[str, Mapping[str, int | float]] | None
    champion_options: Mapping[str, Any]
    champion_name: str | None
    actualizer_active_until: float
    actualizer_basic_cooldown_multiplier: float
    actualizer_resource_cost_multiplier: float
    ability_haste: float
    item_haste: float
    one_rotation: bool
    include_actives: bool
    clip_to_window: bool
    auto_attacks_only: bool
    ultimate_recasts: bool
    deterministic: bool
    is_melee: bool
    level: int
    enforce_resource_limits: bool
    resource_restore_events: tuple[tuple[float, float], ...]
    resource_ledger_owner: str
    target_basic_damage_multiplier: float
    target_basic_damage_flat_reduction: float
    target_basic_damage_flat_reduction_cap: float
    target_champion_damage_flat_reduction: float
    target_champion_dot_damage_flat_reduction: float
    target_critical_strike_damage_multiplier: float
    roster_target_index: int
    roster_target_count: int
    target_class: str
    resists: Resists
    magic_amp: float
    ability_amp: float
    ability_amp_owner: str
    basic_amp: float
    basic_amp_owner: str
    attack_speed: float
    attack_speed_ratio: float
    windup: Windup | None
    num_auto_attacks: int
    empowered_autos: int
    as_window_slot: str = ""
    as_window_autos: int = 0
    as_window_pre_autos: int = 0
    as_window_start: float = 0.0
    as_window_end: float = 0.0
    as_window_base_rate: float = 0.0
    crit_chance: float = 0.0
    crit_multiplier: float = BASE_CRIT_MULTIPLIER
    spellblade_proc_times: tuple[float, ...] = ()
    spellblade_attack_speed_percent: float = 0.0
    lockout_windows: tuple[tuple[float, float], ...] = ()
    shred_declarations: list[ShredDeclaration] = field(default_factory=list)
    ability_cast_times: tuple[tuple[str, float], ...] = ()
    runes: "tuple[rune_effects.RuneEffect, ...]" = ()
    rune_options: "Mapping[str, Mapping[str, float]]" = MappingProxyType({})
    keystone_effect: "rune_effects.RuneEffect | None" = None
    keystone_options: Mapping[str, int | float] = field(default_factory=dict)
    hail_attack_times: tuple[float, ...] = ()
    hail_active_attack_indices: tuple[int, ...] = ()
    hail_activation_times: tuple[float, ...] = ()
    lethal_attack_times: tuple[float, ...] = ()
    lethal_bolt_attack_indices: tuple[int, ...] = ()
    lethal_stack_counts: tuple[int, ...] = ()
    lethal_activation_times: tuple[float, ...] = ()
    stack_timeline: "StackTimeline | None" = None
    burst_swings: "BurstSwingSchedule | None" = None
    empowered_ride_times: dict[str, tuple[float, ...]] = field(default_factory=dict)
    ferocity_timeline: "FerocityTimeline | None" = None
    breakdown: dict[str, Any] = field(default_factory=authorship.new_breakdown)
    total_damage: float = 0.0
    notes: list[str] = field(default_factory=list)
    basic_amp_ability_bonus: float = 0.0

    score_only: bool = False

    def impact_phase(self, attack_speed: float) -> float:
        return 0.0 if self.windup is None else self.windup.phase(attack_speed)

    def ambient_impacts(self) -> tuple[float, ...]:
        return attack_cadence.stream_impacts(
            self.attack_speed * self.auto_attack_uptime,
            self.fight_duration_seconds,
            self.impact_phase(self.attack_speed),
        )

    def as_window_impacts(self) -> tuple[float, ...]:
        base_rate = self.as_window_base_rate * self.auto_attack_uptime
        end = self.fight_duration_seconds
        opens, closes = min(self.as_window_start, end), min(self.as_window_end, end)
        return attack_cadence.impact_times(
            ((0.0, opens, base_rate), (opens, closes, self.attack_speed * self.auto_attack_uptime), (closes, end, base_rate),),
            self.impact_phase(self.as_window_base_rate),
        )

    def lands_in_window(self, time: float) -> bool:
        return (not self.clip_to_window or time <= self.fight_duration_seconds + _LANDING_EPSILON)

    @property
    def ledger_target_index(self) -> int:
        return 0 if self.combat_events is not None else self.roster_target_index

def _damage_inputs(state: FightState, target_current_health: float | None = None,) -> item_effects.DamageInputs:
    return item_effects.DamageInputs(
        champion_stats=state.champion_stats,
        level=state.level,
        is_melee=state.is_melee,
        target_max_health=state.target_health,
        target_current_health=(state.target_health if target_current_health is None else target_current_health),
    )

def _held_owners(state: FightState) -> list[str]:
    return [item_effects.resolved_item_name(item) for item in state.items]

def _crit_profile(state: FightState) -> "crit_profile.CritProfile":
    return crit_profile.declared_crit_profile(_held_owners(state))
