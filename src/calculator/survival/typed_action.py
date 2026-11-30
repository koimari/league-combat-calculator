from __future__ import annotations

import inspect
from enum import Enum
from typing import Any, NamedTuple

from ..ability_spec import AttackClass, DamageClass
from .event_slots import EVENT_SLOTS, NO_SLOT
from .phases import TransitionRank
from .pricing import DeclaredPacket


class ActionKind(Enum):
    PLAIN_DAMAGE = "plain_damage"
    DAMAGE = "damage"
    EXECUTE = "execute"
    DEFER = "defer"
    REDIRECT = "redirect"
    HEAL = "heal"
    OVERHEAL_SHIELD = "overheal_shield"
    ICHOR_CONVERT = "ichor_convert"
    SHIELD = "shield"
    TEMP_HEALTH = "temporary_health"
    REVIVE = "revive"
    STASIS = "stasis"
    INVULNERABLE = "invulnerable"
    UNTARGETABLE = "untargetable"
    SPELL_SHIELD = "spell_shield"
    CROWD_CONTROL = "crowd_control"
    CROWD_CONTROL_RESIST = "crowd_control_resist"
    STAT_BUFF = "stat_buff"
    DAMAGE_MODIFIER = "damage_modifier"
    ON_HIT_MAGIC = "on_hit_magic"
    UTILITY = "utility"


class LiveProbe(Enum):
    HEALTH_BELOW_RATIO = "health_below_ratio"


class LiveAmp(NamedTuple):
    probe: LiveProbe
    threshold: float
    fraction: float
    mechanic: str


class SurvivalAction:
    __slots__ = ()

    sort_key: tuple = ()
    time: float = 0.0
    phase: TransitionRank = TransitionRank.DAMAGE
    kind: ActionKind = ActionKind.DAMAGE
    subject: int = -1
    attacker: int = -1
    aidx: int = -1
    trigger: int = -1
    trigger_slot: int = NO_SLOT
    event: dict | None = None
    event_slot: int = NO_SLOT
    source_key: str = ""
    source: str = ""
    sequence: Any = None
    amount: float = 0.0
    redirected: bool = False
    rebinds_on_ability_hit: bool = False
    damage_type: str = ""
    declared: DeclaredPacket | None = None
    raw_formula: Any = None
    raw_damage: float = 0.0
    grievous: Any = None
    wound: tuple | None = None
    reactive: bool = False
    live_amp: LiveAmp | None = None
    execute_threshold_ratio: float = 0.0
    execute_source: str = ""
    deferred: bool = False
    deferred_batch_slot: int = NO_SLOT
    redirect_holder_health_ratio: float = 0.0
    redirect_original_damage: float = 0.0
    is_ability: bool = False
    basic_attack: bool = False
    ability_instance: Any = None
    cast_time: float | None = None
    immobilized: bool = False
    cc_kind: str = ""
    cc_duration: float = 0.0
    skillshot: bool = False
    area_damage: bool = False
    damage_over_time: bool = False
    baseline_effective_armor: float | None = None
    baseline_effective_mr: float | None = None
    healing_category: str = ""
    amplified_recovery: bool = True
    amount_formula: Any = None
    requires_existing_shield: bool = False
    cast_while_disabled: bool = False
    cast_blocked_by_attacker_control: bool = False
    cleanse_group: str = ""
    requires_maw_lifeline_omnivamp: bool = False
    shield_gate_subject: int = -1
    shield_gate_time: float | None = None
    requires_holder_health_ratio: float = 0.0
    requires_damage_free_seconds: float = 0.0
    overheal_to_temporary_health: bool = False
    temporary_health_duration: float = 0.0
    overheal_to_shield: bool = False
    overheal_shield_cap: float = 0.0
    overheal_shield_duration: float = 0.0
    defy_trigger_slot: int = NO_SLOT
    duration: float = 0.0
    delay: float = 0.0
    health_ratio: float = 0.0
    on_block_heal_amount: float = 0.0
    on_block_heal_delay: float = 0.0
    on_block_heal_source: str = ""
    bonus_attack_speed_percent: float = 0.0
    bonus_move_speed_percent: float = 0.0
    bonus_armor: float = 0.0
    bonus_magic_resistance: float = 0.0
    bonus_health: float = 0.0
    ability_power: float = 0.0
    ability_haste: float = 0.0
    on_hit_magic_damage: float = 0.0
    shield_pool: str = ""
    crowd_control_immunity_while_shield: bool = False
    crowd_control_immunity_source: str = ""
    persistent: bool = False
    multiplier: float = 1.0
    damage_reduction: bool = False
    next_event_only: bool = False
    all_sources: bool = False
    armor_reduction_percent: float = 0.0
    mr_reduction_percent: float = 0.0
    armor_reduction_flat: float = 0.0
    mr_reduction_flat: float = 0.0
    resistance_type: str = ""
    holder: int = -1
    damage_classes: frozenset[DamageClass] = frozenset()
    attack_classes: frozenset[AttackClass] = frozenset()
    source_participant: str = ""
    utility_kind: str = ""
    duration_set: bool = False
    cleanse: bool = False
    cleanse_item: str = ""

    @property
    def event_id(self) -> str:
        return EVENT_SLOTS.text(self.event_slot)


ACTION_FIELDS: tuple[str, ...] = tuple(inspect.get_annotations(SurvivalAction))


class TriggerLinkage:
    __slots__ = ()
    trigger_status: dict[int, str]

    def trigger_applied(self, action: SurvivalAction) -> bool:
        if action.trigger_slot == NO_SLOT:
            return True
        return self.trigger_status.get(action.trigger_slot) == "applied"

    def mark_applied(self, action: SurvivalAction) -> None:
        self._mark(action, "applied")

    def mark_blocked(self, action: SurvivalAction) -> None:
        self._mark(action, "blocked")

    def _mark(self, action: SurvivalAction, status: str) -> None:
        if action.event_slot != NO_SLOT:
            self.trigger_status[action.event_slot] = status
