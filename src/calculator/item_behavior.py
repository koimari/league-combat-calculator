from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from dataclasses import fields as dataclass_fields
from dataclasses import is_dataclass
from enum import Enum
from typing import ClassVar, NamedTuple, get_args

from .ability_spec import AttackClass, Authority, DamageClass, ZeroPolicy
from .reference_vocabulary import ValueRefError
from .value_ref import VALUE_REF_TYPES, AnyValueRef, LevelValueRef, resolve_flat
from .value_source_receipt import SourceReceipt


class EngineLane(Enum):

    PAIR_ENGINE = "pair_engine"
    RECEIPT_WALK = "receipt_walk"
    COMPILED_SCORE_WALK = "compiled_score_walk"
    DEFENSE_RESOLVER = "defense_resolver"
    STAT_RESOLVER = "stat_resolver"


class RuleFamily(Enum):

    ON_HIT_STRIKE = "on_hit_strike"
    CHARGED_STRIKE = "charged_strike"
    SPELLBLADE = "spellblade"
    CAST_PROC = "cast_proc"
    PERIODIC = "periodic"
    ACTIVE_CAST = "active_cast"
    SECONDARY_TARGET = "secondary_target"
    DELTA_AMP = "delta_amp"
    RESISTANCE_SHRED = "resistance_shred"
    CRIT_PROFILE = "crit_profile"
    DAMAGE_ROUTING = "damage_routing"
    OPENING_DEFENSE = "opening_defense"
    THRESHOLD_DEFENSE = "threshold_defense"
    COMBAT_STATE = "combat_state"
    REACTIVE = "reactive"
    SUSTAIN = "sustain"
    STAT_DERIVATION = "stat_derivation"
    ALLY_PACKET = "ally_packet"


RULE_FAMILY_COUNT = 18


class UtilityDimension(Enum):

    ALLY_SUPPORT = "ally_support"
    ATTACK_SPEED_REDUCTION = "attack_speed_reduction"
    CLEANSE = "cleanse"
    COPIED_ON_HIT = "copied_on_hit"
    CRITICAL_MITIGATION = "critical_mitigation"
    DAMAGE_AMPLIFICATION = "damage_amplification"
    DEFENSE = "defense"
    ECONOMY = "economy"
    ENERGIZED = "energized"
    EXECUTE = "execute"
    HEALTH_STATE = "health_state"
    MOVEMENT = "movement"
    MULTI_TARGET = "multi_target"
    ON_HIT = "on_hit"
    PROGRESSION = "progression"
    QUEST = "quest"
    RANGE = "range"
    RESOURCE = "resource"
    REVIVE = "revive"
    SHIELD = "shield"
    SLOW = "slow"
    SLOW_RESISTANCE = "slow_resistance"
    SPELL_PROTECTION = "spell_protection"
    STASIS = "stasis"
    STAT_BUFF = "stat_buff"
    STAT_CONVERSION = "stat_conversion"
    SUSTAIN = "sustain"
    TAKEDOWN_STATE = "takedown_state"
    VISION = "vision"


class ReceiptScope(Enum):

    SURVIVAL_LEDGER_TRANSITION = "survival_ledger_transition"
    SUPPORT_TEMPLATE_SHAPE = "support_template_shape"
    SCORE_KERNEL_DAMAGE_MODIFIER = "score_kernel_damage_modifier"


@dataclass(frozen=True, slots=True)
class Compilable:
    """The compiled score kernel can represent this rule."""


@dataclass(frozen=True, slots=True)
class ReceiptOnly:

    reason: str
    scope: ReceiptScope

    def __post_init__(self) -> None:
        if not self.reason.strip():
            raise ValueError("ReceiptOnly needs a reason")


Compilability = Compilable | ReceiptOnly

COMPILABILITY_TYPES: tuple[type, ...] = (Compilable, ReceiptOnly)


class TriggerEvent(Enum):

    IMMOBILIZE = "immobilize"
    ANY_CROWD_CONTROL = "any_crowd_control"
    CHAMPION_DAMAGE = "champion_damage"
    ABILITY_HIT = "ability_hit"
    BASIC_ATTACK_HIT = "basic_attack_hit"
    TAKEDOWN = "takedown"
    SUPPORT_TRIGGER = "support_trigger"


class WindowMerge(Enum):

    EXTEND = "extend"
    REFRESH = "refresh"
    INDEPENDENT = "independent"


class WindowBoundary(Enum):

    OPEN_CLOSED = "open_closed"
    CLOSED_CLOSED = "closed_closed"


class Isolation(Enum):

    TRIGGER_EVENT_ONLY = "trigger_event_only"
    TRIGGER_SEQUENCE = "trigger_sequence"


class Probe(Enum):

    TARGET_HEALTH_FRACTION = "target_health_fraction"
    HOLDER_HEALTH_FRACTION = "holder_health_fraction"


class Comparison(Enum):

    LT = "lt"
    LE = "le"
    GT = "gt"
    GE = "ge"


@dataclass(frozen=True, slots=True)
class Always:
    """The rule is armed for the whole fight."""


@dataclass(frozen=True, slots=True)
class AbsoluteWindow:

    start: AnyValueRef
    end: AnyValueRef


@dataclass(frozen=True, slots=True)
class TriggerWindow:

    trigger: TriggerEvent
    duration: AnyValueRef
    merge: WindowMerge
    boundary: WindowBoundary


@dataclass(frozen=True, slots=True)
class AfterTrigger:

    trigger: TriggerEvent
    strict: bool


@dataclass(frozen=True, slots=True)
class ExcludeTrigger:

    trigger: TriggerEvent
    isolation: Isolation


@dataclass(frozen=True, slots=True)
class LivePredicate:

    probe: Probe
    cmp: Comparison
    threshold: AnyValueRef


Activation = Always | AbsoluteWindow | TriggerWindow | AfterTrigger | ExcludeTrigger | LivePredicate

ACTIVATION_TYPES: tuple[type, ...] = (Always, AbsoluteWindow, TriggerWindow, AfterTrigger, ExcludeTrigger, LivePredicate)


@dataclass(frozen=True, slots=True)
class Persist:
    """The rule stays armed for its whole activation."""


@dataclass(frozen=True, slots=True)
class NextEventOnly:
    """The rule is spent by the first event it applies to.

    Dream Maker's Blue Dream Bubble is the reason this axis exists at all:
    it is expressible in no activation shape without it.
    """


@dataclass(frozen=True, slots=True)
class NEvents:

    count: AnyValueRef


Consumption = Persist | NextEventOnly | NEvents

CONSUMPTION_TYPES: tuple[type, ...] = (Persist, NextEventOnly, NEvents)


class RampModel(Enum):

    EXACT = "exact"
    CESARO_APPROX = "cesaro_approx"


@dataclass(frozen=True, slots=True)
class Fixed:

    value: AnyValueRef


@dataclass(frozen=True, slots=True)
class RampPerSecond:

    per_second: AnyValueRef
    maximum: AnyValueRef


@dataclass(frozen=True, slots=True)
class TargetBonusHealthScaled:

    maximum: AnyValueRef
    bonus_health_cap: AnyValueRef


@dataclass(frozen=True, slots=True)
class RampPerStack:

    per_stack: AnyValueRef
    max_stacks: AnyValueRef
    seconds_per_stack: AnyValueRef
    model: RampModel


@dataclass(frozen=True, slots=True)
class MeleeRangedSplit:

    melee: AnyValueRef
    ranged: AnyValueRef


class HolderStat(Enum):

    BONUS_MANA = "bonus_mana"


@dataclass(frozen=True, slots=True)
class StatScaled:

    base: AnyValueRef
    per_hundred: AnyValueRef
    stat: HolderStat


Magnitude = Fixed | RampPerSecond | TargetBonusHealthScaled | RampPerStack | MeleeRangedSplit | StatScaled

MAGNITUDE_TYPES: tuple[type, ...] = (Fixed, RampPerSecond, TargetBonusHealthScaled, RampPerStack, MeleeRangedSplit, StatScaled)


class Pool(Enum):

    ALL_EVENTS = "all_events"
    CERTIFIED_ONLY = "certified_only"
    COARSE_ROW = "coarse_row"


class BonusTyping(Enum):

    SAME_AS_SOURCE = "same_as_source"
    TRUE = "true"


class Subject(Enum):

    HOLDER = "holder"
    TARGET = "target"
    ALLY = "ally"
    ANY_ATTACKER = "any_attacker"


SUBJECT_AUTHORITY: dict[Subject, frozenset[Authority]] = {
    Subject.HOLDER: frozenset(Authority),
    Subject.TARGET: frozenset(Authority),
    Subject.ALLY: frozenset(Authority) - {Authority.PAIR_ONLY},
    Subject.ANY_ATTACKER: frozenset(Authority) - {Authority.PAIR_ONLY},
}


@dataclass(frozen=True, slots=True)
class Typing:

    damage_classes: frozenset[DamageClass]
    attack_classes: frozenset[AttackClass]

    def __post_init__(self) -> None:
        if not self.damage_classes:
            raise ValueError("Typing.damage_classes must name every class the rule applies " "to; empty-means-all is banned (D-04)")
        if not self.attack_classes:
            raise ValueError("Typing.attack_classes must name every class the rule applies " "to; empty-means-all is banned (D-04)")


class AmpChainSlot(Enum):

    CINDERBLOOM = "cinderbloom"
    EXPOSE_WEAKNESS = "expose_weakness"
    OPENING_WINDOW = "opening_window"
    LASTING_PROC_AMP = "lasting_proc_amp"
    WHOLE_TOTAL = "whole_total"
    POST_IMMOBILIZE = "post_immobilize"
    HYPERSHOT = "hypershot"
    TARGET_HEALTH_GATE = "target_health_gate"


AMP_CHAIN_ORDER: tuple[AmpChainSlot, ...] = (
    AmpChainSlot.CINDERBLOOM,
    AmpChainSlot.EXPOSE_WEAKNESS,
    AmpChainSlot.OPENING_WINDOW,
    AmpChainSlot.LASTING_PROC_AMP,
    AmpChainSlot.WHOLE_TOTAL,
    AmpChainSlot.POST_IMMOBILIZE,
    AmpChainSlot.HYPERSHOT,
    AmpChainSlot.TARGET_HEALTH_GATE,
)


def chain_rank(slot: AmpChainSlot) -> int:
    return AMP_CHAIN_ORDER.index(slot)


def _validate_amp_chain() -> None:
    if len(AMP_CHAIN_ORDER) != len(frozenset(AMP_CHAIN_ORDER)):
        raise ValueError("AMP_CHAIN_ORDER holds a slot twice")
    if frozenset(AMP_CHAIN_ORDER) != frozenset(AmpChainSlot):
        missing = sorted(slot.value for slot in frozenset(AmpChainSlot) - frozenset(AMP_CHAIN_ORDER))
        raise ValueError(f"AMP_CHAIN_ORDER omits chain slots: {missing}")


_validate_amp_chain()


class Basis(Enum):

    FLAT = "flat"
    ABILITY_POWER = "ability_power"
    BASE_ATTACK_DAMAGE = "base_attack_damage"
    BONUS_ATTACK_DAMAGE = "bonus_attack_damage"
    TOTAL_ATTACK_DAMAGE = "total_attack_damage"
    LETHALITY = "lethality"
    HOLDER_MAX_HEALTH = "holder_max_health"
    HOLDER_MAX_MANA = "holder_max_mana"
    HOLDER_CRIT_FRACTION = "holder_crit_fraction"
    HOLDER_BONUS_HEALTH = "holder_bonus_health"
    TARGET_MAX_HEALTH = "target_max_health"
    TARGET_CURRENT_HEALTH = "target_current_health"
    TARGET_MISSING_HEALTH = "target_missing_health"
    PER_LEVEL = "per_level"


@dataclass(frozen=True, slots=True)
class LevelSteppedRate:

    base: AnyValueRef | MeleeRangedSplit
    per_level: AnyValueRef | MeleeRangedSplit
    from_level: AnyValueRef


@dataclass(frozen=True, slots=True)
class Term:

    coefficient: AnyValueRef | MeleeRangedSplit | LevelSteppedRate
    basis: Basis


@dataclass(frozen=True, slots=True)
class NoFloor:
    """The formula's sum stands as computed."""


@dataclass(frozen=True, slots=True)
class AtLeast:

    value: AnyValueRef


Floor = NoFloor | AtLeast

FLOOR_TYPES: tuple[type, ...] = (NoFloor, AtLeast)


@dataclass(frozen=True, slots=True)
class NoScaling:
    """The formula's sum stands as summed."""


@dataclass(frozen=True, slots=True)
class TimesValue:

    factor: AnyValueRef


@dataclass(frozen=True, slots=True)
class TimesMissingHealth:

    bonus_at_full_missing: AnyValueRef


Scaling = NoScaling | TimesValue | TimesMissingHealth

SCALING_TYPES: tuple[type, ...] = (NoScaling, TimesValue, TimesMissingHealth)


@dataclass(frozen=True, slots=True)
class DamageFormula:

    terms: tuple[Term, ...]
    scaling: Scaling
    floor: Floor
    damage_class: DamageClass

    @property
    def damage_type(self) -> str:
        return self.damage_class.value

    def __post_init__(self) -> None:
        if not self.terms:
            raise ValueError("a DamageFormula names at least one term; a formula with no " "shares is an item that quietly deals nothing")
        if not isinstance(self.scaling, SCALING_TYPES):
            raise ValueError("a DamageFormula declares its scaling")
        if not isinstance(self.floor, FLOOR_TYPES):
            raise ValueError("a DamageFormula declares its floor")


@dataclass(frozen=True, slots=True)
class OnHitStrikeRule:

    formula: DamageFormula
    superseded_by_ability_proc: bool


class SecondaryDelivery(Enum):

    WINDS_FURY = ("winds_fury", "Wind's Fury bolt", "runaan_bolt")

    @property
    def row_words(self) -> str:
        return self.value[1]

    @property
    def targeting_kind(self) -> str:
        return self.value[2]

    @classmethod
    def for_tag(cls, tag: str) -> SecondaryDelivery:
        for member in cls:
            if member.value[0] == tag:
                return member
        raise ValueError(f"{tag!r} is not one of the declared secondary deliveries " f"{sorted(member.value[0] for member in cls)}")


@dataclass(frozen=True, slots=True)
class SecondaryTargetRule:

    max_targets: AnyValueRef
    damage_share: AnyValueRef
    applies_on_hit: bool
    delivery: SecondaryDelivery


@dataclass(frozen=True, slots=True)
class EnergizedCharge:

    max_stacks: AnyValueRef
    stacks_per_attack: AnyValueRef
    abilities_also_charge: bool


@dataclass(frozen=True, slots=True)
class TemporaryLethality:

    melee: AnyValueRef
    ranged: AnyValueRef
    duration: AnyValueRef


@dataclass(frozen=True, slots=True)
class ChainTargets:

    minimum: AnyValueRef
    maximum: AnyValueRef


@dataclass(frozen=True, slots=True)
class EmpoweredHitRule:

    formula: DamageFormula
    max_procs: AnyValueRef
    basic_damage: bool
    energized: EnergizedCharge | None
    temporary_lethality: TemporaryLethality | None
    chain_targets: ChainTargets | None


@dataclass(frozen=True, slots=True)
class RepeatingStrikeRule:

    formula: DamageFormula
    hits_required: AnyValueRef
    basic_damage: bool


@dataclass(frozen=True, slots=True)
class ShapedChargeRule:

    formula: DamageFormula
    cooldown: AnyValueRef


@dataclass(frozen=True, slots=True)
class EmpoweredAutoBuffRule:

    bonus_attack_speed_percent: AnyValueRef
    empowered_auto_count: AnyValueRef
    duration: AnyValueRef
    reduced_crit_ratio: AnyValueRef
    natural_crit_true_damage_ratio: AnyValueRef


@dataclass(frozen=True, slots=True)
class DecayingAttackStacks:

    per_stack: AnyValueRef
    max_stacks: AnyValueRef
    stack_duration: AnyValueRef


@dataclass(frozen=True, slots=True)
class RefundedAttackWindow:

    bonus_attack_speed_percent: AnyValueRef
    duration: AnyValueRef
    cooldown: AnyValueRef
    refund_per_attack: AnyValueRef
    refund_per_crit: AnyValueRef


@dataclass(frozen=True, slots=True)
class SwingScheduleRule:

    decaying_stacks: DecayingAttackStacks | None
    refunded_window: RefundedAttackWindow | None
    schedules_single_rotation: bool


class ProcTrigger(Enum):

    COARSE = "coarse"
    CHAMPION_DAMAGE = "champion_damage"
    ABILITY_DAMAGE = "ability_damage"
    DAMAGE_THRESHOLD = "damage_threshold"


@dataclass(frozen=True, slots=True)
class DamageThreshold:

    share_of_max_health: AnyValueRef
    window_seconds: AnyValueRef


@dataclass(frozen=True, slots=True)
class ChargedSplash:

    charges: AnyValueRef
    single_target_multiplier: AnyValueRef


@dataclass(frozen=True, slots=True)
class StackGate:

    required: AnyValueRef
    window_seconds: AnyValueRef


class ShieldStacking(Enum):

    ADDITIVE = "additive"


@dataclass(frozen=True, slots=True)
class SelfShield:

    melee_base: AnyValueRef
    ranged_base: AnyValueRef
    melee_bonus_ad_ratio: AnyValueRef
    ranged_bonus_ad_ratio: AnyValueRef
    duration: AnyValueRef
    stacking: ShieldStacking


@dataclass(frozen=True, slots=True)
class CooldownProcRule:

    formula: DamageFormula
    cooldown: AnyValueRef
    trigger: ProcTrigger
    repeat_on_cooldown: bool
    is_ability_damage: bool
    basic_damage: bool
    late_phase: bool
    threshold: DamageThreshold | None
    attack_cooldown_refund: AnyValueRef | None
    charged: ChargedSplash | None
    stacks: StackGate | None
    self_shield: SelfShield | None


@dataclass(frozen=True, slots=True)
class UltimateProcRule:

    formula: DamageFormula
    duration: AnyValueRef
    mr_reduction: AnyValueRef | None


@dataclass(frozen=True, slots=True)
class SpellbladeRule:

    formula: DamageFormula
    cooldown: AnyValueRef
    weave_delay: AnyValueRef
    double_on_hit: bool
    bonus_attack_speed_percent: AnyValueRef | None
    mana_restore_base_ad_ratio: AnyValueRef | None
    mana_restore_crit_ratio: AnyValueRef | None
    self_heal_ap_ratio: AnyValueRef | None
    self_heal_bonus_health_ratio: AnyValueRef | None


class PeriodicCadence(Enum):

    REFRESHED_BURN = "refreshed_burn"
    CONTINUOUS_AURA = "continuous_aura"
    FIXED_INTERVAL = "fixed_interval"


@dataclass(frozen=True, slots=True)
class PeriodicRule:

    formula: DamageFormula
    cadence: PeriodicCadence
    interval: AnyValueRef
    duration: AnyValueRef | None
    aoe_range_units: AnyValueRef | None
    self_heal_share: AnyValueRef | None


@dataclass(frozen=True, slots=True)
class ActiveCastRule:

    formula: DamageFormula
    cooldown: AnyValueRef
    lifesteal_effectiveness: AnyValueRef | None


class Resistance(Enum):

    ARMOR = "armor"
    MAGIC_RESIST = "magic_resist"


@dataclass(frozen=True, slots=True)
class StackRamp:

    per_stack: AnyValueRef
    max_stacks: AnyValueRef
    accrual: TriggerEvent
    leading_stacks: AnyValueRef
    model: RampModel


@dataclass(frozen=True, slots=True)
class ResistanceShredRule:

    resistance: Resistance
    ramp: StackRamp
    typing: Typing
    subject: Subject


@dataclass(frozen=True, slots=True)
class DeltaAmpRule:

    pool: Pool
    activation: Activation
    consumption: Consumption
    magnitude: Magnitude
    typing: Typing
    bonus_typing: BonusTyping
    subject: Subject
    lane_chain_rank: int


@dataclass(frozen=True, slots=True)
class PartAmpRule:

    pool: Pool
    activation: Activation
    consumption: Consumption
    magnitude: Magnitude
    typing: Typing
    bonus_typing: BonusTyping
    subject: Subject


class CritOccurrence(Enum):

    FIRST_ATTACK = "first_attack"


@dataclass(frozen=True, slots=True)
class ForcedCritHeal:

    base_ad_ratio: AnyValueRef
    base_ad_ratio_ranged: AnyValueRef
    missing_health_ratio: AnyValueRef
    temporary_health_duration: AnyValueRef


@dataclass(frozen=True, slots=True)
class CritDamageBonusRule:

    bonus: AnyValueRef
    typing: Typing
    subject: Subject


@dataclass(frozen=True, slots=True)
class ForcedCritRule:

    occurrence: CritOccurrence
    reduced_ratio: AnyValueRef
    cooldown: AnyValueRef
    heal: ForcedCritHeal | None
    typing: Typing
    subject: Subject


@dataclass(frozen=True, slots=True)
class AttackCooldownRefundRule:

    refund_fraction: AnyValueRef
    trigger: TriggerEvent
    subject: Subject


@dataclass(frozen=True, slots=True)
class ExecuteRule:

    threshold: AnyValueRef
    typing: Typing
    subject: Subject


@dataclass(frozen=True, slots=True)
class ShieldBypassRule:

    fraction: MeleeRangedSplit
    duration: AnyValueRef
    trigger: TriggerEvent
    typing: Typing
    subject: Subject


@dataclass(frozen=True, slots=True)
class DamageDeferralRule:

    mechanic: DefenseMechanic
    writes: tuple[DefenseField, ...]
    exclusivity: DefenseExclusivity
    values: tuple[AnyValueRef, ...]


class SustainStat(Enum):

    LIFESTEAL_PERCENT = "lifesteal_percent"
    OMNIVAMP_PERCENT = "omnivamp_percent"


@dataclass(frozen=True, slots=True)
class RampSaturation:

    per_second: AnyValueRef
    maximum: AnyValueRef


@dataclass(frozen=True, slots=True)
class SustainStatRule:

    stat: SustainStat
    percent: AnyValueRef | MeleeRangedSplit
    overrides_cached_stat: bool
    arms_at: RampSaturation | None
    subject: Subject


@dataclass(frozen=True, slots=True)
class PostMitigationHealRule:

    ratio: AnyValueRef
    area_effectiveness: AnyValueRef
    subject: Subject


@dataclass(frozen=True, slots=True)
class OnHitHealRule:

    amount: AnyValueRef
    trigger: TriggerEvent
    subject: Subject


@dataclass(frozen=True, slots=True)
class ResourceDrainRule:

    restoration_per_second: AnyValueRef
    combat_restoration_per_second: AnyValueRef
    combat_window: AnyValueRef
    health_conversion: AnyValueRef
    tick_interval: AnyValueRef
    subject: Subject


@dataclass(frozen=True, slots=True)
class ManaSpentHealRule:

    heal_ratio: AnyValueRef
    cap_per_cast: AnyValueRef
    cap_per_second: AnyValueRef
    damage_taken_to_mana_ratio: AnyValueRef
    subject: Subject


@dataclass(frozen=True, slots=True)
class RegenerationRule:

    total_melee: AnyValueRef
    total_reduced: AnyValueRef
    duration: AnyValueRef
    missing_health_cap: AnyValueRef
    tick_interval: AnyValueRef
    subject: Subject


@dataclass(frozen=True, slots=True)
class BelowHalfHealingRule:

    bonus: AnyValueRef
    subject: Subject


@dataclass(frozen=True, slots=True)
class ReceivedHealingRule:

    mechanic: DefenseMechanic
    writes: tuple[DefenseField, ...]
    exclusivity: DefenseExclusivity
    values: tuple[AnyValueRef, ...]


class DerivedStat(Enum):

    ABILITY_POWER = "ability_power"
    ATTACK_DAMAGE = "attack_damage"
    HEALTH = "health"
    HEALTH_REGEN = "health_regen"
    MANA = "mana"
    HEAL_AND_SHIELD_POWER = "heal_and_shield_power"
    ADAPTIVE_FORCE = "adaptive_force"
    ABILITY_HASTE = "ability_haste"
    ULTIMATE_HASTE = "ultimate_haste"
    ATTACK_SPEED_PERCENT = "attack_speed_percent"
    CRITICAL_STRIKE_CHANCE = "critical_strike_chance"
    OMNIVAMP_PERCENT = "omnivamp_percent"
    ARMOR_PENETRATION_PERCENT = "armor_penetration_percent"
    ARMOR_PENETRATION_BONUS_PERCENT = "armor_penetration_bonus_percent"


class StatBasis(Enum):

    BONUS_MANA = "bonus_mana"
    MAX_MANA = "max_mana"
    BONUS_HEALTH = "bonus_health"
    BASE_ATTACK_DAMAGE = "base_attack_damage"
    BONUS_ATTACK_DAMAGE = "bonus_attack_damage"
    BONUS_MANA_REGEN_PERCENT = "bonus_mana_regen_percent"
    TOTAL_MOVE_SPEED = "total_move_speed"


class StatAvailability(Enum):

    ALWAYS = "always"
    ASSUMED_ACTIVE = "assumed_active"
    BUILD_OPTION = "build_option"


@dataclass(frozen=True, slots=True)
class StatConversionRule:

    basis: StatBasis
    granted: DerivedStat
    ratio: AnyValueRef | MeleeRangedSplit
    basis_unit: AnyValueRef | None
    flat_base: AnyValueRef | None
    availability: StatAvailability
    subject: Subject


@dataclass(frozen=True, slots=True)
class StatMultiplierRule:

    granted: DerivedStat
    share: AnyValueRef
    availability: StatAvailability
    subject: Subject


@dataclass(frozen=True, slots=True)
class PenetrationChannelRule:

    granted: DerivedStat
    availability: StatAvailability
    subject: Subject


class RestrictedChannel(Enum):

    SUMMONER_SPELL_HASTE = "summoner_spell_haste"
    MINION_CLASS_ON_HIT = "minion_class_on_hit"


@dataclass(frozen=True, slots=True)
class RestrictedPacket:

    target_class: str
    damage_class: DamageClass
    mechanic: str


RESTRICTED_CHANNEL_PACKETS: dict[RestrictedChannel, RestrictedPacket | None] = {
    RestrictedChannel.SUMMONER_SPELL_HASTE: None,
    RestrictedChannel.MINION_CLASS_ON_HIT: RestrictedPacket(
        target_class="minion", damage_class=DamageClass.PHYSICAL, mechanic="Helping Hand"
    ),
}


@dataclass(frozen=True, slots=True)
class RestrictedChannelRule:

    channel: RestrictedChannel
    amount: AnyValueRef
    availability: StatAvailability
    subject: Subject


@dataclass(frozen=True, slots=True)
class ResourceRestoreRule:

    granted: DerivedStat
    share_of_maximum: AnyValueRef
    duration: AnyValueRef
    ticks: AnyValueRef
    availability: StatAvailability
    subject: Subject


@dataclass(frozen=True, slots=True)
class ManaflowRule:

    granted: DerivedStat
    charge_interval: AnyValueRef
    bonus_mana_per_trigger: AnyValueRef
    bonus_mana_per_champion: AnyValueRef
    bonus_mana_max: AnyValueRef
    max_charges: AnyValueRef | None
    transform_bonus_mana: AnyValueRef | None
    availability: StatAvailability
    subject: Subject


@dataclass(frozen=True, slots=True)
class StackedStatRule:

    granted: DerivedStat
    per_stack: AnyValueRef | MeleeRangedSplit
    max_stacks: AnyValueRef | MeleeRangedSplit | None
    cap: AnyValueRef | None
    flat_base: AnyValueRef | None
    duration: AnyValueRef | None
    grants_level_at_max: AnyValueRef | None
    availability: StatAvailability
    subject: Subject


@dataclass(frozen=True, slots=True)
class FlatStatGrantRule:

    granted: DerivedStat
    amount: AnyValueRef | MeleeRangedSplit
    duration: AnyValueRef | None
    cooldown: AnyValueRef | None
    trigger_window: AnyValueRef | None
    availability: StatAvailability
    subject: Subject


@dataclass(frozen=True, slots=True)
class StatAuraRule:

    granted: DerivedStat
    reduction: AnyValueRef
    radius: AnyValueRef
    availability: StatAvailability
    subject: Subject


@dataclass(frozen=True, slots=True)
class ThresholdRegenRule:

    granted: DerivedStat
    bonus_health_threshold: AnyValueRef
    share_of_max_health: AnyValueRef
    tick_interval: AnyValueRef
    champion_damage_cooldown: AnyValueRef
    nonchampion_damage_cooldown: AnyValueRef
    availability: StatAvailability
    subject: Subject


@dataclass(frozen=True, slots=True)
class UltimateRefundRule:

    base_ratio: AnyValueRef
    per_lethality_ratio: AnyValueRef
    trigger_window: AnyValueRef
    availability: StatAvailability
    subject: Subject


@dataclass(frozen=True, slots=True)
class ActiveWindowCastEconomyRule:

    resource_cost_multiplier: AnyValueRef
    basic_cooldown_progress_multiplier: AnyValueRef
    window: AnyValueRef
    availability: StatAvailability
    subject: Subject


DURABILITY_STATS: frozenset[DerivedStat] = frozenset({DerivedStat.HEALTH, DerivedStat.HEALTH_REGEN})


class DefenseMechanic(Enum):

    SHIELD_OF_DURAND = "shield_of_durand"
    NOXIAN_ENDURANCE = "noxian_endurance"
    NOXIAN_PERSISTENCE = "noxian_persistence"
    BLESSING_OF_THE_MOUNTAIN = "blessing_of_the_mountain"
    ICHORSHIELD = "ichorshield"
    EVERLASTING = "everlasting"
    ANNUL = "annul"
    MAGEBANE = "magebane"
    LIFELINE_SHIELDBOW = "lifeline_shieldbow"
    LIFELINE_HEXDRINKER = "lifeline_hexdrinker"
    LIFELINE_MAW = "lifeline_maw"
    LIFELINE_SERAPH = "lifeline_seraph"
    LIFELINE_STERAK = "lifeline_sterak"
    LIFELINE_PROTOPLASM = "lifeline_protoplasm"
    REBIRTH = "rebirth"
    IGNORE_PAIN = "ignore_pain"
    STEADFAST = "steadfast"
    VOIDBORN_RESILIENCE = "voidborn_resilience"
    TIME_STOP = "time_stop"
    BOUNDLESS_VITALITY = "boundless_vitality"
    PLATING = "plating"
    ROCK_SOLID = "rock_solid"
    UNDAUNTED = "undaunted"
    RESILIENCE = "resilience"
    THORNS = "thorns"


class DefenseField(Enum):

    MAGIC_SHIELD = "magic_shield"
    PHYSICAL_SHIELD = "physical_shield"
    GENERAL_SHIELD = "general_shield"
    REACTIVE_SHIELD_AMOUNT = "reactive_shield_amount"
    REACTIVE_SHIELD_DAMAGE_TYPE = "reactive_shield_damage_type"
    REACTIVE_SHIELD_DURATION = "reactive_shield_duration"
    REACTIVE_SHIELD_COOLDOWN = "reactive_shield_cooldown"
    REACTIVE_SHIELD_SOURCE = "reactive_shield_source"
    BLOODTHIRSTER_SHIELD_CAP = "bloodthirster_shield_cap"
    BLOODTHIRSTER_STARTING_SHIELD = "bloodthirster_starting_shield"
    SPELL_SHIELD_READY = "spell_shield_ready"
    SPELL_SHIELD_SOURCE = "spell_shield_source"
    BASIC_DAMAGE_MULTIPLIER = "basic_damage_multiplier"
    INCOMING_DAMAGE_MULTIPLIER = "incoming_damage_multiplier"
    INCOMING_DAMAGE_LINGER = "incoming_damage_linger"
    INCOMING_DAMAGE_COOLDOWN = "incoming_damage_cooldown"
    INCOMING_DAMAGE_SOURCE = "incoming_damage_source"
    CHAMPION_DAMAGE_FLAT_REDUCTION = "champion_damage_flat_reduction"
    CHAMPION_DOT_DAMAGE_FLAT_REDUCTION = "champion_dot_damage_flat_reduction"
    CHAMPION_DAMAGE_FLAT_SOURCE = "champion_damage_flat_source"
    BASIC_DAMAGE_FLAT_REDUCTION = "basic_damage_flat_reduction"
    BASIC_DAMAGE_FLAT_REDUCTION_CAP = "basic_damage_flat_reduction_cap"
    CRITICAL_STRIKE_DAMAGE_MULTIPLIER = "critical_strike_damage_multiplier"
    HEALING_RECEIVED_MULTIPLIER = "healing_received_multiplier"
    MAW_LIFELINE_OMNIVAMP_PERCENT = "maw_lifeline_omnivamp_percent"
    THRESHOLD_SHIELD_AMOUNT = "threshold_shield_amount"
    THRESHOLD_SHIELD_HEALTH_RATIO = "threshold_shield_health_ratio"
    THRESHOLD_SHIELD_DURATION = "threshold_shield_duration"
    THRESHOLD_SHIELD_DAMAGE_TYPE = "threshold_shield_damage_type"
    THRESHOLD_HEALTH_BONUS = "threshold_health_bonus"
    THRESHOLD_HEALTH_HEAL = "threshold_health_heal"
    THRESHOLD_HEALTH_RATIO = "threshold_health_ratio"
    THRESHOLD_HEALTH_DURATION = "threshold_health_duration"
    REVIVE_HEALTH_AMOUNT = "revive_health_amount"
    REVIVE_DELAY = "revive_delay"
    REVIVE_COOLDOWN = "revive_cooldown"
    REVIVE_SOURCE = "revive_source"
    DAMAGE_DEFERRAL_FRACTION = "damage_deferral_fraction"
    DAMAGE_DEFERRAL_DURATION = "damage_deferral_duration"
    DAMAGE_DEFERRAL_TICKS = "damage_deferral_ticks"
    DEFY_WINDOW = "defy_window"
    DEFY_HEAL_BONUS_AD_RATIO = "defy_heal_bonus_ad_ratio"
    DEFY_HEAL_DURATION = "defy_heal_duration"
    DEFY_HEAL_TICKS = "defy_heal_ticks"
    FORCE_STACK_DURATION = "force_stack_duration"
    FORCE_MAX_STACKS = "force_max_stacks"
    FORCE_STACK_INTERVAL = "force_stack_interval"
    FORCE_IMMOBILIZE_STACKS = "force_immobilize_stacks"
    FORCE_BONUS_MAGIC_RESISTANCE = "force_bonus_magic_resistance"
    FORCE_BONUS_MOVE_SPEED_PERCENT = "force_bonus_move_speed_percent"
    JAKSHO_STACK_INTERVAL = "jaksho_stack_interval"
    JAKSHO_MAX_STACKS = "jaksho_max_stacks"
    JAKSHO_BONUS_RESISTANCE_MULTIPLIER = "jaksho_bonus_resistance_multiplier"
    STARTING_STASIS_DURATION = "starting_stasis_duration"
    STARTING_STASIS_SOURCE = "starting_stasis_source"


class DefenseCombine(Enum):

    SET = "set"
    ADD = "add"
    MULTIPLY = "multiply"
    FILL_IF_EMPTY = "fill_if_empty"


DEFENSE_FIELD_COMBINE: dict[DefenseField, DefenseCombine] = {
    DefenseField.MAGIC_SHIELD: DefenseCombine.ADD,
    DefenseField.PHYSICAL_SHIELD: DefenseCombine.ADD,
    DefenseField.GENERAL_SHIELD: DefenseCombine.ADD,
    DefenseField.REACTIVE_SHIELD_AMOUNT: DefenseCombine.SET,
    DefenseField.REACTIVE_SHIELD_DAMAGE_TYPE: DefenseCombine.SET,
    DefenseField.REACTIVE_SHIELD_DURATION: DefenseCombine.SET,
    DefenseField.REACTIVE_SHIELD_COOLDOWN: DefenseCombine.SET,
    DefenseField.REACTIVE_SHIELD_SOURCE: DefenseCombine.SET,
    DefenseField.BLOODTHIRSTER_SHIELD_CAP: DefenseCombine.SET,
    DefenseField.BLOODTHIRSTER_STARTING_SHIELD: DefenseCombine.SET,
    DefenseField.SPELL_SHIELD_READY: DefenseCombine.SET,
    DefenseField.SPELL_SHIELD_SOURCE: DefenseCombine.SET,
    DefenseField.BASIC_DAMAGE_MULTIPLIER: DefenseCombine.MULTIPLY,
    DefenseField.INCOMING_DAMAGE_MULTIPLIER: DefenseCombine.SET,
    DefenseField.INCOMING_DAMAGE_LINGER: DefenseCombine.SET,
    DefenseField.INCOMING_DAMAGE_COOLDOWN: DefenseCombine.SET,
    DefenseField.INCOMING_DAMAGE_SOURCE: DefenseCombine.SET,
    DefenseField.CHAMPION_DAMAGE_FLAT_REDUCTION: DefenseCombine.SET,
    DefenseField.CHAMPION_DOT_DAMAGE_FLAT_REDUCTION: DefenseCombine.SET,
    DefenseField.CHAMPION_DAMAGE_FLAT_SOURCE: DefenseCombine.SET,
    DefenseField.BASIC_DAMAGE_FLAT_REDUCTION: DefenseCombine.SET,
    DefenseField.BASIC_DAMAGE_FLAT_REDUCTION_CAP: DefenseCombine.SET,
    DefenseField.CRITICAL_STRIKE_DAMAGE_MULTIPLIER: DefenseCombine.MULTIPLY,
    DefenseField.HEALING_RECEIVED_MULTIPLIER: DefenseCombine.SET,
    DefenseField.MAW_LIFELINE_OMNIVAMP_PERCENT: DefenseCombine.SET,
    DefenseField.THRESHOLD_SHIELD_AMOUNT: DefenseCombine.SET,
    DefenseField.THRESHOLD_SHIELD_HEALTH_RATIO: DefenseCombine.SET,
    DefenseField.THRESHOLD_SHIELD_DURATION: DefenseCombine.SET,
    DefenseField.THRESHOLD_SHIELD_DAMAGE_TYPE: DefenseCombine.SET,
    DefenseField.THRESHOLD_HEALTH_BONUS: DefenseCombine.SET,
    DefenseField.THRESHOLD_HEALTH_HEAL: DefenseCombine.SET,
    DefenseField.THRESHOLD_HEALTH_RATIO: DefenseCombine.SET,
    DefenseField.THRESHOLD_HEALTH_DURATION: DefenseCombine.SET,
    DefenseField.REVIVE_HEALTH_AMOUNT: DefenseCombine.SET,
    DefenseField.REVIVE_DELAY: DefenseCombine.SET,
    DefenseField.REVIVE_COOLDOWN: DefenseCombine.SET,
    DefenseField.REVIVE_SOURCE: DefenseCombine.FILL_IF_EMPTY,
    DefenseField.DAMAGE_DEFERRAL_FRACTION: DefenseCombine.SET,
    DefenseField.DAMAGE_DEFERRAL_DURATION: DefenseCombine.SET,
    DefenseField.DAMAGE_DEFERRAL_TICKS: DefenseCombine.SET,
    DefenseField.DEFY_WINDOW: DefenseCombine.SET,
    DefenseField.DEFY_HEAL_BONUS_AD_RATIO: DefenseCombine.SET,
    DefenseField.DEFY_HEAL_DURATION: DefenseCombine.SET,
    DefenseField.DEFY_HEAL_TICKS: DefenseCombine.SET,
    DefenseField.FORCE_STACK_DURATION: DefenseCombine.SET,
    DefenseField.FORCE_MAX_STACKS: DefenseCombine.SET,
    DefenseField.FORCE_STACK_INTERVAL: DefenseCombine.SET,
    DefenseField.FORCE_IMMOBILIZE_STACKS: DefenseCombine.SET,
    DefenseField.FORCE_BONUS_MAGIC_RESISTANCE: DefenseCombine.SET,
    DefenseField.FORCE_BONUS_MOVE_SPEED_PERCENT: DefenseCombine.SET,
    DefenseField.JAKSHO_STACK_INTERVAL: DefenseCombine.SET,
    DefenseField.JAKSHO_MAX_STACKS: DefenseCombine.SET,
    DefenseField.JAKSHO_BONUS_RESISTANCE_MULTIPLIER: DefenseCombine.SET,
    DefenseField.STARTING_STASIS_DURATION: DefenseCombine.SET,
    DefenseField.STARTING_STASIS_SOURCE: DefenseCombine.SET,
}


class DefenseExclusivity(Enum):

    NONE = "none"
    LIFELINE = "lifeline"
    ANNUL = "annul"
    STASIS = "stasis"


class DefenseOption(Enum):

    STARTING_ICHORSHIELD = "starting_ichorshield"
    STASIS_ACTIVE_SECONDS = "stasis_active_seconds"


class ShieldAbsorbs(Enum):

    ALL = "all"
    MAGIC = "magic"
    PHYSICAL = "physical"


@dataclass(frozen=True, slots=True)
class OpeningDefenseRule:

    mechanic: DefenseMechanic
    writes: tuple[DefenseField, ...]
    exclusivity: DefenseExclusivity
    option: DefenseOption | None
    values: tuple[AnyValueRef, ...]


@dataclass(frozen=True, slots=True)
class ThresholdDefenseRule:

    mechanic: DefenseMechanic
    writes: tuple[DefenseField, ...]
    exclusivity: DefenseExclusivity
    threshold: AnyValueRef | None
    duration: AnyValueRef | None
    absorbs: ShieldAbsorbs | None
    values: tuple[AnyValueRef, ...]


@dataclass(frozen=True, slots=True)
class CombatStateRule:

    mechanic: DefenseMechanic
    writes: tuple[DefenseField, ...]
    exclusivity: DefenseExclusivity
    option: DefenseOption | None
    values: tuple[AnyValueRef, ...]


@dataclass(frozen=True, slots=True)
class ReactiveRule:

    mechanic: DefenseMechanic
    writes: tuple[DefenseField, ...]
    exclusivity: DefenseExclusivity
    trigger: TriggerEvent
    absorbs: ShieldAbsorbs | None
    damage_class: DamageClass | None
    values: tuple[AnyValueRef, ...]


class AllyProducer(Enum):

    EVERLASTING = "everlasting"
    LIFE_FROM_DEATH = "life_from_death"
    STARLIT_GRACE = "starlit_grace"
    SOUL_SIPHON = "soul_siphon"
    CONSONANCE = "consonance"
    GOING_SLEDDING = "going_sledding"
    SACRIFICE = "sacrifice"
    SANCTIFY = "sanctify"
    RAPIDS = "rapids"
    FANFARE = "fanfare"
    UNMAKE = "unmake"
    EXPOSE_WEAKNESS = "expose_weakness"
    CARVE = "carve"
    VILE_DECAY = "vile_decay"
    BLUE_BUBBLE = "blue_bubble"
    PURPLE_BUBBLE = "purple_bubble"
    COMMAND = "command"
    REAP = "reap"
    RAGE = "rage"
    SHARED_RICHES = "shared_riches"
    WARD = "ward"
    NIGHTSTALKER = "nightstalker"
    DEVOTION = "devotion"
    PURIFY = "purify"
    INTERVENTION = "intervention"
    INSPIRING_SPEECH = "inspiring_speech"
    BREAKING_SHOCKWAVE = "breaking_shockwave"


class PacketKind(Enum):

    HEAL = "heal"
    SHIELD = "shield"
    TEMPORARY_HEALTH = "temporary_health"
    STAT_BUFF = "stat_buff"
    MOVEMENT = "movement"
    ECONOMY = "economy"
    VISION = "vision"
    SLOW = "slow"
    DAMAGE = "damage"
    DAMAGE_MODIFIER = "damage_modifier"
    ON_HIT_MAGIC = "on_hit_magic"
    CLEANSE = "cleanse"
    RESOURCE = "resource"
    ITEM_DENIAL = "item_denial"


def is_packet_kind(packet: Mapping[str, object], kind: PacketKind) -> bool:
    return packet.get("kind") == kind.value


def is_denial_receipt(packet: Mapping[str, object]) -> bool:
    return is_packet_kind(packet, PacketKind.ITEM_DENIAL)


class PacketTrigger(Enum):

    FIGHT_START = "fight_start"
    BASIC_ATTACK = "basic_attack"
    CROWD_CONTROL = "crowd_control"
    DAMAGE_DEALT = "damage_dealt"
    TAKEDOWN = "takedown"
    ALLY_HEAL_OR_SHIELD = "ally_heal_or_shield"
    ALLY_DAMAGE_DEALT = "ally_damage_dealt"
    ITEM_ACTIVE = "item_active"


class Recipients(Enum):

    SELF = "self"
    SELECTED_ALLY = "selected_ally"
    OTHER_ALLY = "other_ally"
    TRIGGERING_ALLY = "triggering_ally"
    HOLDER_AND_ALLIES = "holder_and_allies"
    HOLDER_AND_SELECTED_ALLY = "holder_and_selected_ally"
    HOLDER_AND_TRIGGERING_ALLY = "holder_and_triggering_ally"
    ENEMIES = "enemies"
    TRIGGERING_ENEMY = "triggering_enemy"


class Persistence(Enum):

    SINGLE_MOMENT = "single_moment"
    TIMED_WINDOW = "timed_window"
    PERSISTENT_AURA = "persistent_aura"


@dataclass(frozen=True, slots=True)
class PacketSpec:

    kind: PacketKind
    recipients: Recipients


class LevelSubject(Enum):

    HOLDER = "your level"
    RECIPIENT = "target's level"


@dataclass(frozen=True, slots=True)
class DeclaredRamp:

    min_key: str
    max_key: str
    subject: LevelSubject


@dataclass(frozen=True, slots=True)
class LevelRamp:

    reference: LevelValueRef
    subject: LevelSubject

    @property
    def min_key(self) -> str:
        return self.reference.min_key


@dataclass(frozen=True, slots=True)
class AllyPacketRule:

    producer: AllyProducer
    trigger: PacketTrigger
    packets: tuple[PacketSpec, ...]
    secondary_target: Recipients | None
    persistence: Persistence
    redirects_incoming_damage: bool
    values: tuple[AnyValueRef, ...]
    ramps: tuple[LevelRamp, ...]


RulePayload = (
    ActiveCastRule
    | EmpoweredAutoBuffRule
    | EmpoweredHitRule
    | SwingScheduleRule
    | RepeatingStrikeRule
    | ShapedChargeRule
    | CooldownProcRule
    | UltimateProcRule
    | PeriodicRule
    | SpellbladeRule
    | AllyPacketRule
    | DeltaAmpRule
    | PartAmpRule
    | OnHitStrikeRule
    | ResistanceShredRule
    | SecondaryTargetRule
    | CritDamageBonusRule
    | ForcedCritRule
    | AttackCooldownRefundRule
    | ExecuteRule
    | ShieldBypassRule
    | DamageDeferralRule
    | SustainStatRule
    | OnHitHealRule
    | PostMitigationHealRule
    | ResourceDrainRule
    | ManaSpentHealRule
    | RegenerationRule
    | ReceivedHealingRule
    | BelowHalfHealingRule
    | StatConversionRule
    | StatMultiplierRule
    | PenetrationChannelRule
    | RestrictedChannelRule
    | ResourceRestoreRule
    | ManaflowRule
    | StackedStatRule
    | FlatStatGrantRule
    | StatAuraRule
    | ThresholdRegenRule
    | UltimateRefundRule
    | ActiveWindowCastEconomyRule
    | OpeningDefenseRule
    | ThresholdDefenseRule
    | CombatStateRule
    | ReactiveRule
)

PAYLOAD_FAMILY: dict[type, RuleFamily] = {
    ActiveCastRule: RuleFamily.ACTIVE_CAST,
    EmpoweredAutoBuffRule: RuleFamily.CHARGED_STRIKE,
    EmpoweredHitRule: RuleFamily.CHARGED_STRIKE,
    RepeatingStrikeRule: RuleFamily.CHARGED_STRIKE,
    ShapedChargeRule: RuleFamily.CHARGED_STRIKE,
    SwingScheduleRule: RuleFamily.CHARGED_STRIKE,
    CooldownProcRule: RuleFamily.CAST_PROC,
    UltimateProcRule: RuleFamily.CAST_PROC,
    PeriodicRule: RuleFamily.PERIODIC,
    SpellbladeRule: RuleFamily.SPELLBLADE,
    AllyPacketRule: RuleFamily.ALLY_PACKET,
    DeltaAmpRule: RuleFamily.DELTA_AMP,
    PartAmpRule: RuleFamily.DELTA_AMP,
    OnHitStrikeRule: RuleFamily.ON_HIT_STRIKE,
    ResistanceShredRule: RuleFamily.RESISTANCE_SHRED,
    SecondaryTargetRule: RuleFamily.SECONDARY_TARGET,
    CritDamageBonusRule: RuleFamily.CRIT_PROFILE,
    ForcedCritRule: RuleFamily.CRIT_PROFILE,
    AttackCooldownRefundRule: RuleFamily.CRIT_PROFILE,
    ExecuteRule: RuleFamily.DAMAGE_ROUTING,
    ShieldBypassRule: RuleFamily.DAMAGE_ROUTING,
    DamageDeferralRule: RuleFamily.DAMAGE_ROUTING,
    SustainStatRule: RuleFamily.SUSTAIN,
    OnHitHealRule: RuleFamily.SUSTAIN,
    PostMitigationHealRule: RuleFamily.SUSTAIN,
    ResourceDrainRule: RuleFamily.SUSTAIN,
    ManaSpentHealRule: RuleFamily.SUSTAIN,
    RegenerationRule: RuleFamily.SUSTAIN,
    BelowHalfHealingRule: RuleFamily.SUSTAIN,
    ReceivedHealingRule: RuleFamily.SUSTAIN,
    StatConversionRule: RuleFamily.STAT_DERIVATION,
    StatMultiplierRule: RuleFamily.STAT_DERIVATION,
    PenetrationChannelRule: RuleFamily.STAT_DERIVATION,
    RestrictedChannelRule: RuleFamily.STAT_DERIVATION,
    ResourceRestoreRule: RuleFamily.STAT_DERIVATION,
    ManaflowRule: RuleFamily.STAT_DERIVATION,
    StackedStatRule: RuleFamily.STAT_DERIVATION,
    FlatStatGrantRule: RuleFamily.STAT_DERIVATION,
    StatAuraRule: RuleFamily.STAT_DERIVATION,
    ThresholdRegenRule: RuleFamily.STAT_DERIVATION,
    UltimateRefundRule: RuleFamily.STAT_DERIVATION,
    ActiveWindowCastEconomyRule: RuleFamily.STAT_DERIVATION,
    OpeningDefenseRule: RuleFamily.OPENING_DEFENSE,
    ThresholdDefenseRule: RuleFamily.THRESHOLD_DEFENSE,
    CombatStateRule: RuleFamily.COMBAT_STATE,
    ReactiveRule: RuleFamily.REACTIVE,
}

DefensePayload = OpeningDefenseRule | ThresholdDefenseRule | CombatStateRule | ReactiveRule | DamageDeferralRule | ReceivedHealingRule
DEFENSE_PAYLOAD_TYPES: tuple[type[DefensePayload], ...] = get_args(DefensePayload)


@dataclass(frozen=True, slots=True)
class BehaviorRule:

    family: RuleFamily
    owner: str
    mechanic_id: str
    payload: RulePayload
    compilability: Compilability
    receipt: SourceReceipt
    zero_policy: ZeroPolicy


def validate_rule(rule: BehaviorRule) -> None:
    if not rule.owner.strip():
        raise ValueError("a BehaviorRule names an owner")
    if not rule.mechanic_id.strip():
        raise ValueError(f"{rule.owner!r}: a BehaviorRule names a mechanic_id")
    declared = PAYLOAD_FAMILY.get(type(rule.payload))
    if declared is None:
        raise ValueError(
            f"{rule.mechanic_id}: {type(rule.payload).__name__} is not a declared "
            "payload type; add it to PAYLOAD_FAMILY in the slice that migrates "
            "its family"
        )
    if declared is not rule.family:
        raise ValueError(
            f"{rule.mechanic_id}: payload {type(rule.payload).__name__} belongs to " f"{declared.value}, not {rule.family.value}"
        )
    if not isinstance(rule.compilability, COMPILABILITY_TYPES):
        raise ValueError(f"{rule.mechanic_id}: compilability is not declared")
    _validate_policy_types(rule)
    _validate_payload(rule)


def _validate_payload(rule: BehaviorRule) -> None:
    payload = rule.payload
    validate = PAYLOAD_VALIDATORS.get(type(payload))
    if validate is None:
        raise ValueError(
            f"{rule.mechanic_id}: {type(payload).__name__} has no structural "
            "reading; add it to PAYLOAD_VALIDATORS beside its PAYLOAD_FAMILY row"
        )
    validate(rule, payload)


@dataclass(frozen=True, slots=True)
class PayloadStructure:

    formula: bool = False
    required: tuple[str, ...] = ()
    optional: tuple[str, ...] = ()


STRIKE_PAYLOAD_STRUCTURE: dict[type, PayloadStructure] = {
    OnHitStrikeRule: PayloadStructure(formula=True),
    EmpoweredHitRule: PayloadStructure(formula=True, required=("max_procs",)),
    RepeatingStrikeRule: PayloadStructure(formula=True, required=("hits_required",)),
    ShapedChargeRule: PayloadStructure(formula=True, required=("cooldown",)),
    UltimateProcRule: PayloadStructure(formula=True, required=("duration",), optional=("mr_reduction",)),
    ActiveCastRule: PayloadStructure(formula=True, required=("cooldown",), optional=("lifesteal_effectiveness",)),
    EmpoweredAutoBuffRule: PayloadStructure(
        required=("bonus_attack_speed_percent", "empowered_auto_count", "duration", "reduced_crit_ratio", "natural_crit_true_damage_ratio")
    ),
}


def _validate_structure(rule: BehaviorRule, payload: RulePayload) -> None:
    structure = STRIKE_PAYLOAD_STRUCTURE[type(payload)]
    if structure.formula:
        _validate_formula(rule, payload.formula)
    for names, optional in ((structure.required, False), (structure.optional, True)):
        if names:
            _validate_refs(rule, {name: getattr(payload, name) for name in names}, optional=optional)


PERIODIC_CADENCE_FIELDS: dict[PeriodicCadence, frozenset[str]] = {
    PeriodicCadence.REFRESHED_BURN: frozenset({"duration"}),
    PeriodicCadence.CONTINUOUS_AURA: frozenset(),
    PeriodicCadence.FIXED_INTERVAL: frozenset({"aoe_range_units", "self_heal_share"}),
}


def _validate_cooldown_proc(rule: BehaviorRule, payload: CooldownProcRule) -> None:
    _validate_formula(rule, payload.formula)
    _validate_refs(rule, {"cooldown": payload.cooldown})
    _validate_refs(rule, {"attack_cooldown_refund": payload.attack_cooldown_refund}, optional=True)
    for name in ("repeat_on_cooldown", "is_ability_damage", "basic_damage", "late_phase"):
        if not isinstance(getattr(payload, name), bool):
            raise ValueError(f"{rule.mechanic_id}: {name} is a declared bool with no default")
    if (payload.threshold is not None) != (payload.trigger is ProcTrigger.DAMAGE_THRESHOLD):
        raise ValueError(
            f"{rule.mechanic_id}: a damage-threshold trigger carries its share "
            "and window, and no other trigger may; the two are one statement"
        )


def _validate_spellblade(rule: BehaviorRule, payload: SpellbladeRule) -> None:
    _validate_formula(rule, payload.formula)
    _validate_refs(rule, {"cooldown": payload.cooldown, "weave_delay": payload.weave_delay})
    _validate_refs(
        rule,
        {
            "bonus_attack_speed_percent": payload.bonus_attack_speed_percent,
            "mana_restore_base_ad_ratio": payload.mana_restore_base_ad_ratio,
            "mana_restore_crit_ratio": payload.mana_restore_crit_ratio,
            "self_heal_ap_ratio": payload.self_heal_ap_ratio,
            "self_heal_bonus_health_ratio": payload.self_heal_bonus_health_ratio,
        },
        optional=True,
    )
    for pair in (
        (payload.mana_restore_base_ad_ratio, payload.mana_restore_crit_ratio),
        (payload.self_heal_ap_ratio, payload.self_heal_bonus_health_ratio),
    ):
        if (pair[0] is None) != (pair[1] is None):
            raise ValueError(
                f"{rule.mechanic_id}: a sibling mechanic is declared whole or " "not at all; half of one is a parse that dropped a number"
            )


def _validate_periodic(rule: BehaviorRule, payload: PeriodicRule) -> None:
    _validate_formula(rule, payload.formula)
    _validate_refs(rule, {"interval": payload.interval})
    allowed = PERIODIC_CADENCE_FIELDS[payload.cadence]
    optional = {"duration": payload.duration, "aoe_range_units": payload.aoe_range_units, "self_heal_share": payload.self_heal_share}
    _validate_refs(rule, optional, optional=True)
    for name, value in optional.items():
        if value is not None and name not in allowed:
            raise ValueError(
                f"{rule.mechanic_id}: a {payload.cadence.value} strike declares " f"{name}, which belongs to a different cadence"
            )
    if payload.cadence is PeriodicCadence.REFRESHED_BURN and payload.duration is None:
        raise ValueError(f"{rule.mechanic_id}: a burn is a window one hit re-arms and has to " "say how long that window is")


def _validate_refs(rule: BehaviorRule, fields: Mapping[str, object], *, optional: bool = False) -> None:
    for name, value in fields.items():
        if optional and value is None:
            continue
        if not isinstance(value, VALUE_REF_TYPES):
            raise ValueError(
                f"{rule.mechanic_id}: {name} is a sourced reference, never a "
                "number in the declaration" + (" (or None where the mechanic has none)" if optional else "")
            )


def _validate_swing_schedule(rule: BehaviorRule, payload: SwingScheduleRule) -> None:
    stacks, window = payload.decaying_stacks, payload.refunded_window
    if stacks is None and window is None:
        raise ValueError(
            f"{rule.mechanic_id}: a swing schedule declares a ramp, a re-armed "
            "window or both; one that schedules neither is a dropped key group "
            "rather than an item whose attacks land at the ordinary rate"
        )
    if stacks is not None:
        _validate_refs(rule, {"per_stack": stacks.per_stack, "max_stacks": stacks.max_stacks, "stack_duration": stacks.stack_duration})
    if window is not None:
        _validate_refs(
            rule,
            {
                "bonus_attack_speed_percent": window.bonus_attack_speed_percent,
                "duration": window.duration,
                "cooldown": window.cooldown,
                "refund_per_attack": window.refund_per_attack,
                "refund_per_crit": window.refund_per_crit,
            },
        )


def _validate_formula(rule: BehaviorRule, formula: DamageFormula) -> None:
    for term in formula.terms:
        if not isinstance(term, Term):
            raise ValueError(f"{rule.mechanic_id}: a formula holds Terms")
        if not isinstance(term.basis, Basis):
            raise ValueError(f"{rule.mechanic_id}: a term says what it is a share of")
        if not isinstance(term.coefficient, (*VALUE_REF_TYPES, MeleeRangedSplit, LevelSteppedRate)):
            raise ValueError(f"{rule.mechanic_id}: a term's coefficient is a sourced " "reference, never a number in the declaration")


def _validate_secondary_target(rule: BehaviorRule, payload: SecondaryTargetRule) -> None:
    for field_name in ("max_targets", "damage_share"):
        if not isinstance(getattr(payload, field_name), VALUE_REF_TYPES):
            raise ValueError(f"{rule.mechanic_id}: {field_name} is a sourced reference")


def _validate_defense(rule: BehaviorRule, payload: RulePayload) -> None:
    if not isinstance(payload.mechanic, DefenseMechanic):
        raise ValueError(f"{rule.mechanic_id}: a defence names one DefenseMechanic")
    for field in payload.writes:
        if field not in DEFENSE_FIELD_COMBINE:
            raise ValueError(f"{rule.mechanic_id}: {field!r} is not a defensive field with a " "declared combine rule")
    for index, reference in enumerate(payload.values):
        if not isinstance(reference, VALUE_REF_TYPES):
            raise ValueError(f"{rule.mechanic_id}: value {index} is a sourced reference, " "never a number in the declaration")
    if isinstance(payload, ThresholdDefenseRule):
        _validate_refs(rule, {"threshold": payload.threshold, "duration": payload.duration}, optional=True)
    if isinstance(payload, ReactiveRule) and not isinstance(payload.trigger, TriggerEvent):
        raise ValueError(f"{rule.mechanic_id}: a reactive defence says what arms it")


def _validate_ally_packet(rule: BehaviorRule, payload: AllyPacketRule) -> None:
    if not payload.packets:
        raise ValueError(f"{rule.mechanic_id}: a producer that emits no packet is an item " "that quietly does nothing")
    kinds: list[PacketKind] = []
    for spec in payload.packets:
        if not isinstance(spec, PacketSpec):
            raise ValueError(f"{rule.mechanic_id}: packets holds PacketSpecs")
        if not isinstance(spec.kind, PacketKind) or not isinstance(spec.recipients, Recipients):
            raise ValueError(f"{rule.mechanic_id}: a packet names a kind and its recipients")
        if spec.kind in kinds:
            raise ValueError(f"{rule.mechanic_id}: declares {spec.kind.value} twice; one kind " "is one declared packet")
        kinds.append(spec.kind)
    _validate_secondary_recipients(rule, payload)
    if not payload.values:
        raise ValueError(f"{rule.mechanic_id}: a producer declares the numbers it reads")
    for reference in payload.values:
        if not isinstance(reference, VALUE_REF_TYPES):
            raise ValueError(f"{rule.mechanic_id}: values holds sourced references, never " "numbers in the declaration")
    _validate_ramp_subjects(rule, payload)


def _validate_ramp_subjects(rule: BehaviorRule, payload: AllyPacketRule) -> None:
    for ramp in payload.ramps:
        if not isinstance(ramp, LevelRamp) or not isinstance(ramp.subject, LevelSubject):
            raise ValueError(f"{rule.mechanic_id}: a level ramp names its two ends and " "whose level reads it")
    declared = sorted((ramp.reference.min_key, ramp.reference.max_key) for ramp in payload.ramps)
    scaled = sorted((reference.min_key, reference.max_key) for reference in payload.values if isinstance(reference, LevelValueRef))
    if declared != scaled:
        raise ValueError(
            f"{rule.mechanic_id}: level ramps {declared} and level-scaled "
            f"values {scaled} disagree; a ramp with no declared subject is a "
            "number read at a guessed level"
        )


def _validate_secondary_recipients(rule: BehaviorRule, payload: AllyPacketRule) -> None:
    primary = payload.packets[0].recipients
    others = {spec.recipients for spec in payload.packets if spec.recipients is not primary}
    if len(others) > 1:
        raise ValueError(
            f"{rule.mechanic_id}: reaches {len(others) + 1} recipient classes and "
            "secondary_target names one; a third class needs its own declared axis"
        )
    if not others:
        if payload.secondary_target is not None:
            raise ValueError(f"{rule.mechanic_id}: every packet lands on {primary.value} and " "the rule still declares a secondary_target")
        return
    (second,) = others
    if payload.secondary_target is not second:
        raise ValueError(
            f"{rule.mechanic_id}: emits to {second.value} beside {primary.value} "
            f"and declares secondary_target={payload.secondary_target}; the "
            "second class a producer reaches is declared, never inferred (D-50)"
        )


def _validate_shred_payload(rule: BehaviorRule, payload: ResistanceShredRule) -> None:
    if payload.subject is not Subject.TARGET:
        raise ValueError(f"{rule.mechanic_id}: a resistance shred acts on the target's " "resistances; no other subject has any to reduce")


SUSTAIN_PAYLOAD_REFERENCES: dict[type, tuple[str, ...]] = {
    SustainStatRule: ("percent",),
    OnHitHealRule: ("amount",),
    PostMitigationHealRule: ("ratio", "area_effectiveness"),
    ResourceDrainRule: ("restoration_per_second", "combat_restoration_per_second", "combat_window", "health_conversion", "tick_interval"),
    ManaSpentHealRule: ("heal_ratio", "cap_per_cast", "cap_per_second", "damage_taken_to_mana_ratio"),
    RegenerationRule: ("total_melee", "total_reduced", "duration", "missing_health_cap", "tick_interval"),
    BelowHalfHealingRule: ("bonus",),
}

SUSTAIN_VALUE_PAYLOADS: tuple[type, ...] = tuple(SUSTAIN_PAYLOAD_REFERENCES)


STAT_DERIVATION_REQUIRED_REFERENCES: dict[type, tuple[str, ...]] = {
    StatConversionRule: ("ratio",),
    StatMultiplierRule: ("share",),
    PenetrationChannelRule: (),
    RestrictedChannelRule: ("amount",),
    ResourceRestoreRule: ("share_of_maximum", "duration", "ticks"),
    ManaflowRule: ("charge_interval", "bonus_mana_per_trigger", "bonus_mana_per_champion", "bonus_mana_max"),
    StackedStatRule: ("per_stack",),
    FlatStatGrantRule: ("amount",),
    StatAuraRule: ("reduction", "radius"),
    ThresholdRegenRule: (
        "bonus_health_threshold",
        "share_of_max_health",
        "tick_interval",
        "champion_damage_cooldown",
        "nonchampion_damage_cooldown",
    ),
    UltimateRefundRule: ("base_ratio", "per_lethality_ratio", "trigger_window"),
    ActiveWindowCastEconomyRule: ("resource_cost_multiplier", "basic_cooldown_progress_multiplier", "window"),
}

STAT_DERIVATION_OPTIONAL_REFERENCES: dict[type, tuple[str, ...]] = {
    StatConversionRule: ("basis_unit", "flat_base"),
    StatMultiplierRule: (),
    PenetrationChannelRule: (),
    RestrictedChannelRule: (),
    ResourceRestoreRule: (),
    ManaflowRule: ("max_charges", "transform_bonus_mana"),
    StackedStatRule: ("max_stacks", "cap", "flat_base", "duration", "grants_level_at_max"),
    FlatStatGrantRule: ("duration", "cooldown", "trigger_window"),
    StatAuraRule: (),
    ThresholdRegenRule: (),
    UltimateRefundRule: (),
    ActiveWindowCastEconomyRule: (),
}

STAT_DERIVATION_PAYLOADS: tuple[type, ...] = tuple(STAT_DERIVATION_REQUIRED_REFERENCES)

STAT_DERIVATION_TARGET_PAYLOADS: tuple[type, ...] = (StatAuraRule,)

STAT_DERIVATION_UNGRANTED_PAYLOADS: tuple[type, ...] = (UltimateRefundRule, ActiveWindowCastEconomyRule, RestrictedChannelRule)

STAT_CHANNEL_PAYLOADS: tuple[type, ...] = (PenetrationChannelRule, RestrictedChannelRule)


def _validate_stat_reference(rule: BehaviorRule, name: str, value: object, *, optional: bool) -> None:
    if optional and value is None:
        return
    if isinstance(value, MeleeRangedSplit):
        _validate_refs(rule, {f"{name}.melee": value.melee, f"{name}.ranged": value.ranged})
        return
    _validate_refs(rule, {name: value}, optional=optional)


def _validate_stat_derivation(rule: BehaviorRule, payload: RulePayload) -> None:
    if not isinstance(payload.availability, StatAvailability):
        raise ValueError(
            f"{rule.mechanic_id}: a stat derivation declares when the stat is "
            "in the block the engines read; an undeclared availability is the "
            "assumed-active claim this family exists to make visible"
        )
    expected = Subject.TARGET if isinstance(payload, STAT_DERIVATION_TARGET_PAYLOADS) else Subject.HOLDER
    if payload.subject is not expected:
        raise ValueError(f"{rule.mechanic_id}: a stat derivation acts on {expected.value}; " "only an aura reduces a stat on somebody else")
    if isinstance(payload, StatConversionRule) and not isinstance(payload.basis, StatBasis):
        raise ValueError(f"{rule.mechanic_id}: a conversion names the stat it reads")
    if isinstance(payload, RestrictedChannelRule) and not isinstance(payload.channel, RestrictedChannel):
        raise ValueError(
            f"{rule.mechanic_id}: a restricted channel names the channel its "
            "number reaches; an unnamed one is the mis-channelling the "
            "declaration exists to refuse"
        )
    if not isinstance(payload, STAT_DERIVATION_UNGRANTED_PAYLOADS) and not isinstance(getattr(payload, "granted", None), DerivedStat):
        raise ValueError(f"{rule.mechanic_id}: a stat derivation names the stat it grants")
    if isinstance(payload, ManaflowRule) and payload.transform_bonus_mana is not None and payload.max_charges is None:
        raise ValueError(
            f"{rule.mechanic_id}: a manaflow ledger that transforms declares "
            "the charge ceiling it transforms at; a transform with no ceiling "
            "is a parse that dropped a key"
        )
    for name in STAT_DERIVATION_REQUIRED_REFERENCES[type(payload)]:
        _validate_stat_reference(rule, name, getattr(payload, name), optional=False)
    for name in STAT_DERIVATION_OPTIONAL_REFERENCES[type(payload)]:
        _validate_stat_reference(rule, name, getattr(payload, name), optional=True)


def _validate_sustain(rule: BehaviorRule, payload: RulePayload) -> None:
    if payload.subject is not Subject.HOLDER:
        raise ValueError(
            f"{rule.mechanic_id}: a sustain rule puts health back on the holder "
            "and declares no other subject; a heal aimed elsewhere is an ally "
            "packet"
        )
    if isinstance(payload, SustainStatRule):
        if not isinstance(payload.stat, SustainStat):
            raise ValueError(f"{rule.mechanic_id}: a stat grant says which vampirism stat it feeds")
        _validate_saturating_grant(rule, payload)
        return
    _validate_refs(rule, {name: getattr(payload, name) for name in SUSTAIN_PAYLOAD_REFERENCES[type(payload)]})


def _validate_saturating_grant(rule: BehaviorRule, payload: SustainStatRule) -> None:
    if isinstance(payload.percent, MeleeRangedSplit):
        _validate_refs(rule, {"percent.melee": payload.percent.melee, "percent.ranged": payload.percent.ranged})
    else:
        _validate_refs(rule, {"percent": payload.percent})
    if payload.arms_at is not None:
        _validate_refs(rule, {"arms_at.per_second": payload.arms_at.per_second, "arms_at.maximum": payload.arms_at.maximum})


def _validate_damage_routing(rule: BehaviorRule, payload: ExecuteRule | ShieldBypassRule) -> None:
    if not isinstance(payload.typing, Typing):
        raise ValueError(f"{rule.mechanic_id}: typing is not declared (D-04)")
    if payload.subject is not Subject.TARGET:
        raise ValueError(f"{rule.mechanic_id}: a routing rule changes where damage lands on " "the target and has no other subject")


def _validate_crit_profile(rule: BehaviorRule, payload: CritDamageBonusRule | ForcedCritRule) -> None:
    if not isinstance(payload.typing, Typing):
        raise ValueError(f"{rule.mechanic_id}: typing is not declared (D-04)")
    if payload.subject is not Subject.HOLDER:
        raise ValueError(f"{rule.mechanic_id}: a crit profile changes the holder's own " "critical strikes and has no other subject")
    if isinstance(payload, CritDamageBonusRule):
        _validate_refs(rule, {"bonus": payload.bonus})
        return
    if not isinstance(payload.occurrence, CritOccurrence):
        raise ValueError(f"{rule.mechanic_id}: a forced crit says which strike it lands on")
    _validate_refs(rule, {"reduced_ratio": payload.reduced_ratio, "cooldown": payload.cooldown})
    if payload.heal is None:
        return
    if not isinstance(payload.heal, ForcedCritHeal):
        raise ValueError(f"{rule.mechanic_id}: heal is not a ForcedCritHeal")
    _validate_refs(
        rule,
        {
            "heal.base_ad_ratio": payload.heal.base_ad_ratio,
            "heal.base_ad_ratio_ranged": payload.heal.base_ad_ratio_ranged,
            "heal.missing_health_ratio": payload.heal.missing_health_ratio,
            "heal.temporary_health_duration": payload.heal.temporary_health_duration,
        },
    )


def _validate_execute(rule: BehaviorRule, payload: ExecuteRule) -> None:
    _validate_damage_routing(rule, payload)
    _validate_refs(rule, {"threshold": payload.threshold})


def _validate_shield_bypass(rule: BehaviorRule, payload: RulePayload) -> None:
    _validate_damage_routing(rule, payload)
    if not isinstance(payload.fraction, MeleeRangedSplit):
        raise ValueError(f"{rule.mechanic_id}: a shield bypass pays melee and ranged " "holders differently and declares both")
    _validate_refs(
        rule, {"fraction.melee": payload.fraction.melee, "fraction.ranged": payload.fraction.ranged, "duration": payload.duration}
    )
    if not isinstance(payload.trigger, TriggerEvent):
        raise ValueError(f"{rule.mechanic_id}: a shield bypass says what opens its window")


def _validate_cooldown_refund(rule: BehaviorRule, payload: RulePayload) -> None:
    _validate_refs(rule, {"refund_fraction": payload.refund_fraction})
    if not isinstance(payload.trigger, TriggerEvent):
        raise ValueError(f"{rule.mechanic_id}: a cooldown refund names the event that refunds it")


def _validate_amp_axes(rule: BehaviorRule, payload: RulePayload) -> None:
    if not isinstance(payload.activation, ACTIVATION_TYPES):
        raise ValueError(f"{rule.mechanic_id}: activation is not in the union")
    if not isinstance(payload.consumption, CONSUMPTION_TYPES):
        raise ValueError(f"{rule.mechanic_id}: consumption is not in the union")
    if not isinstance(payload.magnitude, MAGNITUDE_TYPES):
        raise ValueError(f"{rule.mechanic_id}: magnitude is not in the union")
    if not isinstance(payload.typing, Typing):
        raise ValueError(f"{rule.mechanic_id}: typing is not declared (D-04)")
    if not isinstance(payload.bonus_typing, BonusTyping):
        raise ValueError(f"{rule.mechanic_id}: bonus_typing must say what the bonus lands as")


def _validate_delta_amp(rule: BehaviorRule, payload: RulePayload) -> None:
    _validate_amp_axes(rule, payload)
    if isinstance(payload.lane_chain_rank, bool) or not isinstance(payload.lane_chain_rank, int):
        raise ValueError(f"{rule.mechanic_id}: lane_chain_rank must be an int")
    if not 0 <= payload.lane_chain_rank < len(AMP_CHAIN_ORDER):
        raise ValueError(f"{rule.mechanic_id}: lane_chain_rank {payload.lane_chain_rank} names no " "slot in AMP_CHAIN_ORDER")


PayloadValidator = Callable[[BehaviorRule, RulePayload], None]

PAYLOAD_VALIDATORS: dict[type, PayloadValidator] = {
    **dict.fromkeys(DEFENSE_PAYLOAD_TYPES, _validate_defense),
    **dict.fromkeys(STRIKE_PAYLOAD_STRUCTURE, _validate_structure),
    **dict.fromkeys(SUSTAIN_VALUE_PAYLOADS, _validate_sustain),
    **dict.fromkeys(STAT_DERIVATION_PAYLOADS, _validate_stat_derivation),
    **dict.fromkeys((CritDamageBonusRule, ForcedCritRule), _validate_crit_profile),
    AllyPacketRule: _validate_ally_packet,
    SwingScheduleRule: _validate_swing_schedule,
    CooldownProcRule: _validate_cooldown_proc,
    SpellbladeRule: _validate_spellblade,
    PeriodicRule: _validate_periodic,
    SecondaryTargetRule: _validate_secondary_target,
    ResistanceShredRule: _validate_shred_payload,
    ExecuteRule: _validate_execute,
    ShieldBypassRule: _validate_shield_bypass,
    AttackCooldownRefundRule: _validate_cooldown_refund,
    DeltaAmpRule: _validate_delta_amp,
    PartAmpRule: _validate_amp_axes,
}

POLICY_IDENTIFIER_FIELDS: frozenset[str] = frozenset({"owner", "mechanic_id", "reason", "url", "revision_id", "revision_timestamp"})


class PolicyWalk(NamedTuple):

    sites: tuple[tuple[str, object], ...]
    identifiers: tuple[tuple[str, str], ...]


def _walk_policy(value: object, path: str, sites: list[tuple[str, object]], identifiers: list[tuple[str, str]]) -> None:
    if is_value_reference(value):
        return
    if isinstance(value, (tuple, list, frozenset, set)):
        for member in value:
            sites.append((f"{path}[]", member))
            _walk_policy(member, f"{path}[]", sites, identifiers)
        return
    if not is_dataclass(value) or isinstance(value, type):
        return
    for spec in dataclass_fields(value):
        child = getattr(value, spec.name)
        site = f"{path}.{spec.name}" if path else spec.name
        if spec.name in POLICY_IDENTIFIER_FIELDS:
            identifiers.append((type(value).__name__, spec.name))
            continue
        sites.append((site, child))
        _walk_policy(child, site, sites, identifiers)


def policy_walk(rule: BehaviorRule) -> PolicyWalk:
    sites: list[tuple[str, object]] = []
    identifiers: list[tuple[str, str]] = []
    _walk_policy(rule, "", sites, identifiers)
    return PolicyWalk(tuple(sites), tuple(identifiers))


def _validate_policy_types(rule: BehaviorRule) -> None:
    for site, value in policy_walk(rule).sites:
        if callable(value) or isinstance(value, (dict, str)):
            raise ValueError(
                f"{rule.mechanic_id}: policy field {site} holds a "
                f"{type(value).__name__}; every policy axis is a closed union "
                "or a ValueRef, and the identifier and citation fields are the "
                f"named exceptions {sorted(POLICY_IDENTIFIER_FIELDS)}"
            )


def is_value_reference(value: object) -> bool:
    return isinstance(value, VALUE_REF_TYPES)


class KernelField(NamedTuple):

    name: str
    value: float | int | bool | str
    lane: EngineLane
    rule_id: str


@dataclass(frozen=True, slots=True)
class FightFacts:

    level: int
    fight_duration_seconds: float
    target_bonus_health: float
    holder_is_melee: bool


@dataclass(frozen=True, slots=True)
class BuildContext:

    level: int
    owner: str
    data_version: int
    fight_duration_seconds: float
    target_bonus_health: float
    holder_is_melee: bool


@dataclass(frozen=True, slots=True)
class DefenseSubject:

    level: int
    stats: Mapping[str, float]
    options: Mapping[str, Mapping[str, int | float]]
    option_value: Callable[[str, str], float] | None = None

    def stat(self, name: str) -> float:
        return float(self.stats.get(name, 0.0))

    def max_health(self) -> float:
        return float(self.stats["health"])

    @property
    def is_melee(self) -> bool:
        return bool(self.stats["is_melee"])

    def option(self, owner: str, option: DefenseOption) -> float:
        supplied = self.options.get(owner) or {}
        if option.value not in supplied:
            return 0.0
        if self.option_value is None:
            raise ValueError(f"{owner} option {option.value!r} was supplied but the subject " "carries no typed option reader")
        return self.option_value(owner, option.value)


@dataclass(frozen=True, slots=True)
class DefenseOutcome:

    fields: tuple[KernelField, ...]
    notes: tuple[str, ...]


def compiled_value(fields: Iterable[KernelField], name: str, stop: type[Exception], missing: str) -> float:
    for field in fields:
        if field.name == name:
            return float(field.value)
    raise stop(missing)


def sole_declaration[T](items: Sequence[T], owners: Sequence[str], payload_type: type, stop: type[Exception]) -> T | None:
    if not items:
        return None
    if len(items) > 1:
        raise stop(
            f"{owners} all declare {payload_type.__name__} and no rule declares "
            "how two of them compose; the slice that declares a second one owns "
            "the fold"
        )
    return items[0]


def sole_declared[T](
    lookup: Callable[[Sequence[str], type], Sequence[T]], owners: Sequence[str], payload_type: type, stop: type[Exception]
) -> T | None:
    declared = lookup(owners, payload_type)
    return sole_declaration(declared, [item.owner for item in declared], payload_type, stop)


def flat_fields(
    rule: BehaviorRule, references: Sequence[tuple[str, AnyValueRef]], lane: EngineLane, stop: type[Exception], *, reader: str
) -> tuple[KernelField, ...]:
    try:
        values = resolve_flat([reference for _, reference in references])
    except ValueRefError as exc:
        raise stop(
            f"{rule.mechanic_id} declares a reference that needs a level or a "
            f"fight fact, and this accessor has neither; read it through {reader}, "
            "which is handed the context it resolves against"
        ) from exc
    return tuple(
        KernelField(name=name, value=value, lane=lane, rule_id=rule.mechanic_id)
        for (name, _), value in zip(references, values, strict=False)
    )


class CompiledSlot:

    __slots__ = ()
    rule: BehaviorRule
    fields: tuple[KernelField, ...]
    stop: ClassVar[type[Exception]]
    missing: ClassVar[str]

    def value(self, name: str) -> float:
        return compiled_value(self.fields, name, self.stop, self.missing.format(mechanic_id=self.rule.mechanic_id, name=name))


__all__ = [
    "ACTIVATION_TYPES",
    "AMP_CHAIN_ORDER",
    "COMPILABILITY_TYPES",
    "CONSUMPTION_TYPES",
    "DEFENSE_FIELD_COMBINE",
    "DEFENSE_PAYLOAD_TYPES",
    "DURABILITY_STATS",
    "FLOOR_TYPES",
    "MAGNITUDE_TYPES",
    "PAYLOAD_FAMILY",
    "PAYLOAD_VALIDATORS",
    "PERIODIC_CADENCE_FIELDS",
    "POLICY_IDENTIFIER_FIELDS",
    "RESTRICTED_CHANNEL_PACKETS",
    "RULE_FAMILY_COUNT",
    "SCALING_TYPES",
    "STAT_CHANNEL_PAYLOADS",
    "STAT_DERIVATION_OPTIONAL_REFERENCES",
    "STAT_DERIVATION_PAYLOADS",
    "STAT_DERIVATION_REQUIRED_REFERENCES",
    "STAT_DERIVATION_TARGET_PAYLOADS",
    "STAT_DERIVATION_UNGRANTED_PAYLOADS",
    "SUBJECT_AUTHORITY",
    "SUSTAIN_PAYLOAD_REFERENCES",
    "SUSTAIN_VALUE_PAYLOADS",
    "AbsoluteWindow",
    "Activation",
    "ActiveCastRule",
    "ActiveWindowCastEconomyRule",
    "AfterTrigger",
    "AllyPacketRule",
    "AllyProducer",
    "Always",
    "AmpChainSlot",
    "AtLeast",
    "AttackCooldownRefundRule",
    "Basis",
    "BehaviorRule",
    "BelowHalfHealingRule",
    "BonusTyping",
    "BuildContext",
    "ChainTargets",
    "ChargedSplash",
    "CombatStateRule",
    "Comparison",
    "Compilability",
    "Compilable",
    "CompiledSlot",
    "Consumption",
    "CooldownProcRule",
    "CritDamageBonusRule",
    "CritOccurrence",
    "DamageDeferralRule",
    "DamageFormula",
    "DamageThreshold",
    "DecayingAttackStacks",
    "DeclaredRamp",
    "DefenseCombine",
    "DefenseExclusivity",
    "DefenseField",
    "DefenseMechanic",
    "DefenseOption",
    "DefenseOutcome",
    "DefensePayload",
    "DefenseSubject",
    "DeltaAmpRule",
    "DerivedStat",
    "EmpoweredAutoBuffRule",
    "EmpoweredHitRule",
    "EnergizedCharge",
    "EngineLane",
    "ExcludeTrigger",
    "ExecuteRule",
    "Fixed",
    "FlatStatGrantRule",
    "Floor",
    "ForcedCritHeal",
    "ForcedCritRule",
    "HolderStat",
    "Isolation",
    "KernelField",
    "LevelRamp",
    "LevelSteppedRate",
    "LevelSubject",
    "LivePredicate",
    "Magnitude",
    "ManaSpentHealRule",
    "ManaflowRule",
    "MeleeRangedSplit",
    "NEvents",
    "NextEventOnly",
    "NoFloor",
    "NoScaling",
    "OnHitHealRule",
    "OnHitStrikeRule",
    "OpeningDefenseRule",
    "PacketKind",
    "PacketSpec",
    "PacketTrigger",
    "PartAmpRule",
    "PenetrationChannelRule",
    "PeriodicCadence",
    "PeriodicRule",
    "Persist",
    "Persistence",
    "PolicyWalk",
    "Pool",
    "PostMitigationHealRule",
    "Probe",
    "ProcTrigger",
    "RampModel",
    "RampPerSecond",
    "RampPerStack",
    "RampSaturation",
    "ReactiveRule",
    "ReceiptOnly",
    "ReceiptScope",
    "ReceivedHealingRule",
    "Recipients",
    "RefundedAttackWindow",
    "RegenerationRule",
    "RepeatingStrikeRule",
    "Resistance",
    "ResistanceShredRule",
    "ResourceDrainRule",
    "ResourceRestoreRule",
    "RestrictedChannel",
    "RestrictedChannelRule",
    "RestrictedPacket",
    "RuleFamily",
    "RulePayload",
    "Scaling",
    "SecondaryTargetRule",
    "SelfShield",
    "ShieldStacking",
    "ShapedChargeRule",
    "ShieldAbsorbs",
    "ShieldBypassRule",
    "SpellbladeRule",
    "StackGate",
    "StackRamp",
    "StackedStatRule",
    "StatAuraRule",
    "StatAvailability",
    "StatBasis",
    "StatConversionRule",
    "StatMultiplierRule",
    "StatScaled",
    "Subject",
    "SustainStat",
    "SustainStatRule",
    "SwingScheduleRule",
    "TargetBonusHealthScaled",
    "TemporaryLethality",
    "Term",
    "ThresholdDefenseRule",
    "ThresholdRegenRule",
    "TimesMissingHealth",
    "TimesValue",
    "TriggerEvent",
    "TriggerWindow",
    "Typing",
    "UltimateProcRule",
    "UltimateRefundRule",
    "UtilityDimension",
    "WindowBoundary",
    "WindowMerge",
    "ZeroPolicy",
    "chain_rank",
    "compiled_value",
    "flat_fields",
    "is_denial_receipt",
    "is_packet_kind",
    "is_value_reference",
    "policy_walk",
    "sole_declaration",
    "sole_declared",
    "validate_rule",
]
