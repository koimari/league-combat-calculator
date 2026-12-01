from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from functools import cache
from typing import Any, NamedTuple
from urllib.parse import quote

from . import data_registry, item_effects, rune_effects, trigger_stream
from .ability_spec import AttackClass, DamageClass, Disposition
from .item_behavior import (
    DEFENSE_FIELD_COMBINE,
    RULE_FAMILY_COUNT,
    STAT_CHANNEL_PAYLOADS,
    AbsoluteWindow,
    ActiveCastRule,
    ActiveWindowCastEconomyRule,
    AfterTrigger,
    AllyPacketRule,
    AllyProducer,
    Always,
    AmpChainSlot,
    AtLeast,
    AttackCooldownRefundRule,
    Basis,
    BehaviorRule,
    BelowHalfHealingRule,
    BonusTyping,
    BuildContext,
    ChainTargets,
    ChargedSplash,
    CombatStateRule,
    Comparison,
    Compilability,
    Compilable,
    CooldownProcRule,
    CritDamageBonusRule,
    CritOccurrence,
    DamageDeferralRule,
    DamageFormula,
    DamageThreshold,
    DecayingAttackStacks,
    DeclaredRamp,
    DefenseExclusivity,
    DefenseField,
    DefenseMechanic,
    DefenseOption,
    DeltaAmpRule,
    DerivedStat,
    EmpoweredAutoBuffRule,
    EmpoweredHitRule,
    EnergizedCharge,
    ExcludeTrigger,
    ExecuteRule,
    FightFacts,
    Fixed,
    FlatStatGrantRule,
    ForcedCritHeal,
    ForcedCritRule,
    HolderStat,
    Isolation,
    LevelRamp,
    LevelSteppedRate,
    LevelSubject,
    LivePredicate,
    Magnitude,
    ManaflowRule,
    ManaSpentHealRule,
    MeleeRangedSplit,
    NoFloor,
    NoScaling,
    OnHitHealRule,
    OnHitStrikeRule,
    OpeningDefenseRule,
    PacketKind,
    PacketSpec,
    PacketTrigger,
    PartAmpRule,
    PenetrationChannelRule,
    PeriodicCadence,
    PeriodicRule,
    Persist,
    Persistence,
    Pool,
    PostMitigationHealRule,
    Probe,
    ProcTrigger,
    RampModel,
    RampPerSecond,
    RampPerStack,
    RampSaturation,
    ReactiveRule,
    ReceiptOnly,
    ReceiptScope,
    ReceivedHealingRule,
    Recipients,
    RefundedAttackWindow,
    RegenerationRule,
    RepeatingStrikeRule,
    Resistance,
    ResistanceShredRule,
    ResourceDrainRule,
    ResourceRestoreRule,
    RestrictedChannel,
    RestrictedChannelRule,
    RuleFamily,
    Scaling,
    SecondaryDelivery,
    SecondaryTargetRule,
    SelfShield,
    ShapedChargeRule,
    ShieldAbsorbs,
    ShieldBypassRule,
    ShieldStacking,
    SpellbladeRule,
    StackedStatRule,
    StackGate,
    StackRamp,
    StatAuraRule,
    StatAvailability,
    StatBasis,
    StatConversionRule,
    StatMultiplierRule,
    StatScaled,
    Subject,
    SustainStat,
    SustainStatRule,
    SwingScheduleRule,
    TargetBonusHealthScaled,
    TemporaryLethality,
    Term,
    ThresholdDefenseRule,
    ThresholdRegenRule,
    TimesMissingHealth,
    TimesValue,
    TriggerEvent,
    TriggerWindow,
    Typing,
    UltimateProcRule,
    UltimateRefundRule,
    WindowBoundary,
    WindowMerge,
    ZeroPolicy,
    chain_rank,
    validate_rule,
)
from .reference_vocabulary import LevelScale, ValueRegistry
from .survival.typed_action import ActionKind
from .value_ref import Const, DerivedValueRef, LateLevelValueRef, LevelValueRef, ValueRef, ValueSource
from .value_source_receipt import SourceReceipt

TAG_FAMILY: Mapping[str, RuleFamily] = {
    "on_hit": RuleFamily.ON_HIT_STRIKE,
    "on_hit_once": RuleFamily.CHARGED_STRIKE,
    "on_hit_stacking": RuleFamily.CHARGED_STRIKE,
    "shaped_charge": RuleFamily.CHARGED_STRIKE,
    "ult_empowered_autos": RuleFamily.CHARGED_STRIKE,
    "spellblade": RuleFamily.SPELLBLADE,
    "proc": RuleFamily.CAST_PROC,
    "ult_proc": RuleFamily.CAST_PROC,
    "max_hp_proc": RuleFamily.CAST_PROC,
    "burn": RuleFamily.PERIODIC,
    "immolate": RuleFamily.PERIODIC,
    "periodic_aoe": RuleFamily.PERIODIC,
    "active": RuleFamily.ACTIVE_CAST,
    "secondary_target": RuleFamily.SECONDARY_TARGET,
    "ability_damage_amp": RuleFamily.DELTA_AMP,
    "basic_damage_amp": RuleFamily.DELTA_AMP,
    "damage_amp": RuleFamily.DELTA_AMP,
    "magic_damage_amp": RuleFamily.DELTA_AMP,
    "hypershot_amp": RuleFamily.DELTA_AMP,
    "magic_true_crit": RuleFamily.DELTA_AMP,
    "armor_reduction": RuleFamily.RESISTANCE_SHRED,
    "mr_reduction_stacking": RuleFamily.RESISTANCE_SHRED,
    "crit_modifier": RuleFamily.CRIT_PROFILE,
    "first_auto_crit": RuleFamily.CRIT_PROFILE,
    "execute": RuleFamily.DAMAGE_ROUTING,
    "shield_reduction": RuleFamily.DAMAGE_ROUTING,
    "defensive_start": RuleFamily.OPENING_DEFENSE,
    "target_mitigation": RuleFamily.OPENING_DEFENSE,
    "target_threshold_health": RuleFamily.THRESHOLD_DEFENSE,
    "target_threshold_shield": RuleFamily.THRESHOLD_DEFENSE,
    "target_state": RuleFamily.COMBAT_STATE,
    "thorns": RuleFamily.REACTIVE,
    "sustain": RuleFamily.SUSTAIN,
    "on_hit_heal": RuleFamily.SUSTAIN,
    "stat_conversion": RuleFamily.STAT_DERIVATION,
    "armor_penetration_channel": RuleFamily.STAT_DERIVATION,
    "conditional_attack_speed": RuleFamily.STAT_DERIVATION,
    "target_attack_speed_aura": RuleFamily.STAT_DERIVATION,
    "ult_attack_speed_buff": RuleFamily.STAT_DERIVATION,
}

H4_DEAD_TAGS: frozenset[str] = frozenset({"conditional_attack_speed", "shield_reduction", "target_state", "target_attack_speed_aura"})

H4_SELF_REFERENTIAL_TAGS: frozenset[str] = frozenset(
    {"defensive_start", "stat_conversion", "sustain", "target_mitigation", "target_threshold_health", "target_threshold_shield"}
)

H4_TAG_REASONS: Mapping[str, str] = {
    "conditional_attack_speed": (
        "was dead — read nowhere in src/ — until the stat-derivation "
        "migration declared Yun Tal Wildarrows' crit stacks and its "
        "assumed-active attack speed as STAT_DERIVATION, which is the family "
        "this tag always named. H4's decision on the tag stands"
    ),
    "shield_reduction": (
        "was dead — read nowhere in src/ — until 3.7 declared Serpent's Fang's "
        "venom as DAMAGE_ROUTING: the share of the target's shielding a strike "
        "passes through is a routing rule and not a defence the holder owns, "
        "and it now reaches a real dispatch. H4's decision on the tag stands"
    ),
    "target_state": (
        "was dead — read nowhere in src/ — until 3.5 gave Force of Nature's "
        "and Jak'Sho's stack ledgers a COMBAT_STATE declaration, which is the "
        "family this tag always named. Whether the *tag* is then deleted or "
        "kept is still H4's, the human's"
    ),
    "target_attack_speed_aura": (
        "was dead — read nowhere in src/ — until the stat-derivation "
        "migration gave Winter's Caress a STAT_DERIVATION aura declaration, "
        "which is the family this tag always named. H4's decision on the tag "
        "stands"
    ),
    "defensive_start": (
        "was self-referential — read only by item_coverage's own claim while "
        "the behaviour was reached by item name in defensive_effects — until "
        "3.5 made it a real dispatch: every entry carrying it now compiles an "
        "OPENING_DEFENSE declaration. H4's decision on the tag stands"
    ),
    "stat_conversion": (
        "was self-referential — read only by item_coverage's own claim while "
        "the behaviour was reached by item name in item_effects' stat fold — "
        "until the stat-derivation migration gave every entry carrying it a "
        "STAT_DERIVATION declaration. H4's decision on the tag stands"
    ),
    "sustain": (
        "was self-referential — read only by item_coverage's own claim while "
        "the behaviour was reached by item name — until 3.7 gave every entry "
        "carrying it a SUSTAIN declaration, which is the family this tag "
        "always named. H4's decision on the tag stands"
    ),
    "target_mitigation": (
        "was self-referential — read only by item_coverage's own claim while "
        "the behaviour was reached by item name — until 3.5 declared "
        "Plated Steelcaps-class mitigation as OPENING_DEFENSE. H4's decision "
        "on the tag stands"
    ),
    "target_threshold_health": (
        "was self-referential — read only by item_coverage's own claim — "
        "until 3.5 declared Protoplasm Harness's temporary health as "
        "THRESHOLD_DEFENSE. H4's decision on the tag stands"
    ),
    "target_threshold_shield": (
        "was self-referential — read only by item_coverage's own claim — "
        "until 3.5 declared the Lifeline shields as THRESHOLD_DEFENSE. H4's "
        "decision on the tag stands"
    ),
}


ACTION_KIND_FAMILY: Mapping[ActionKind, RuleFamily] = {
    ActionKind.PLAIN_DAMAGE: RuleFamily.DAMAGE_ROUTING,
    ActionKind.DAMAGE: RuleFamily.DAMAGE_ROUTING,
    ActionKind.EXECUTE: RuleFamily.DAMAGE_ROUTING,
    ActionKind.DEFER: RuleFamily.DAMAGE_ROUTING,
    ActionKind.REDIRECT: RuleFamily.DAMAGE_ROUTING,
    ActionKind.HEAL: RuleFamily.SUSTAIN,
    ActionKind.OVERHEAL_SHIELD: RuleFamily.SUSTAIN,
    ActionKind.ICHOR_CONVERT: RuleFamily.SUSTAIN,
    ActionKind.SHIELD: RuleFamily.OPENING_DEFENSE,
    ActionKind.TEMP_HEALTH: RuleFamily.THRESHOLD_DEFENSE,
    ActionKind.REVIVE: RuleFamily.THRESHOLD_DEFENSE,
    ActionKind.STASIS: RuleFamily.COMBAT_STATE,
    ActionKind.INVULNERABLE: RuleFamily.COMBAT_STATE,
    ActionKind.UNTARGETABLE: RuleFamily.COMBAT_STATE,
    ActionKind.SPELL_SHIELD: RuleFamily.COMBAT_STATE,
    ActionKind.CROWD_CONTROL: RuleFamily.COMBAT_STATE,
    ActionKind.CROWD_CONTROL_RESIST: RuleFamily.COMBAT_STATE,
    ActionKind.STAT_BUFF: RuleFamily.STAT_DERIVATION,
    ActionKind.DAMAGE_MODIFIER: RuleFamily.DELTA_AMP,
    ActionKind.ON_HIT_MAGIC: RuleFamily.ON_HIT_STRIKE,
    ActionKind.UTILITY: RuleFamily.ALLY_PACKET,
}


DEFENSE_SOURCE_FAMILY: Mapping[DefenseMechanic, RuleFamily] = {
    DefenseMechanic.SHIELD_OF_DURAND: RuleFamily.OPENING_DEFENSE,
    DefenseMechanic.NOXIAN_ENDURANCE: RuleFamily.REACTIVE,
    DefenseMechanic.NOXIAN_PERSISTENCE: RuleFamily.REACTIVE,
    DefenseMechanic.BLESSING_OF_THE_MOUNTAIN: RuleFamily.OPENING_DEFENSE,
    DefenseMechanic.ICHORSHIELD: RuleFamily.OPENING_DEFENSE,
    DefenseMechanic.EVERLASTING: RuleFamily.OPENING_DEFENSE,
    DefenseMechanic.ANNUL: RuleFamily.COMBAT_STATE,
    DefenseMechanic.MAGEBANE: RuleFamily.OPENING_DEFENSE,
    DefenseMechanic.LIFELINE_SHIELDBOW: RuleFamily.THRESHOLD_DEFENSE,
    DefenseMechanic.LIFELINE_HEXDRINKER: RuleFamily.THRESHOLD_DEFENSE,
    DefenseMechanic.LIFELINE_MAW: RuleFamily.THRESHOLD_DEFENSE,
    DefenseMechanic.LIFELINE_SERAPH: RuleFamily.THRESHOLD_DEFENSE,
    DefenseMechanic.LIFELINE_STERAK: RuleFamily.THRESHOLD_DEFENSE,
    DefenseMechanic.LIFELINE_PROTOPLASM: RuleFamily.THRESHOLD_DEFENSE,
    DefenseMechanic.REBIRTH: RuleFamily.THRESHOLD_DEFENSE,
    DefenseMechanic.IGNORE_PAIN: RuleFamily.DAMAGE_ROUTING,
    DefenseMechanic.STEADFAST: RuleFamily.COMBAT_STATE,
    DefenseMechanic.VOIDBORN_RESILIENCE: RuleFamily.COMBAT_STATE,
    DefenseMechanic.TIME_STOP: RuleFamily.COMBAT_STATE,
    DefenseMechanic.BOUNDLESS_VITALITY: RuleFamily.SUSTAIN,
    DefenseMechanic.PLATING: RuleFamily.OPENING_DEFENSE,
    DefenseMechanic.ROCK_SOLID: RuleFamily.OPENING_DEFENSE,
    DefenseMechanic.UNDAUNTED: RuleFamily.OPENING_DEFENSE,
    DefenseMechanic.RESILIENCE: RuleFamily.OPENING_DEFENSE,
    DefenseMechanic.THORNS: RuleFamily.REACTIVE,
}

UNDECLARED_DEFENSE_MECHANICS: Mapping[DefenseMechanic, str] = {
    DefenseMechanic.SHIELD_OF_DURAND: (
        "champion-owned: Galio's W has no registry entry, so there is no " "entry for a declaration to be compiled from"
    ),
    DefenseMechanic.EVERLASTING: (
        "declared once already, as the ally packet that grants the shield; "
        "the opening resolver cites that mechanic to disclose that its "
        "trigger needs authored crowd-control metadata this model will not "
        "infer, and a second declaration would be two homes for one mechanic"
    ),
}

EVENT_CERTIFIED_MECHANICS: Mapping[DefenseMechanic, str] = {
    DefenseMechanic.LIFELINE_PROTOPLASM: (
        "the Lifeline fires on a health threshold the ordered ledger has to " "cross, and its temporary health expires on a sourced window"
    ),
    DefenseMechanic.LIFELINE_HEXDRINKER: ("the Lifeline fires on a health threshold the ordered ledger has to " "cross"),
    DefenseMechanic.LIFELINE_SHIELDBOW: ("the Lifeline fires on a health threshold the ordered ledger has to " "cross"),
    DefenseMechanic.LIFELINE_MAW: (
        "the Lifeline fires on a health threshold the ordered ledger has to " "cross, and its omnivamp runs for a sourced window afterwards"
    ),
    DefenseMechanic.LIFELINE_SERAPH: ("the Lifeline fires on a health threshold the ordered ledger has to " "cross"),
    DefenseMechanic.LIFELINE_STERAK: ("the Lifeline fires on a health threshold the ordered ledger has to " "cross"),
    DefenseMechanic.EVERLASTING: (
        "the shield is scheduled after an authored immobilize, or a slow for a "
        "melee holder, so the moment it arrives is an event and not a fight "
        "constant"
    ),
    DefenseMechanic.STEADFAST: (
        "stacks accrue from exact incoming champion magic-damage events and "
        "expire on their own window, so the resistance at any instant is a "
        "function of when the damage landed"
    ),
    DefenseMechanic.VOIDBORN_RESILIENCE: (
        "one stack per second of combat, multiplying bonus resistances at the "
        "maximum, so the multiplier at any instant is a function of the clock"
    ),
}


CACHED_ITEM_SOURCE = "cached data/items.json (patch 16.15)"
CACHED_RUNE_SOURCE = "cached data/runes.json (patch 16.15)"

_WIKI = "https://wiki.leagueoflegends.com/en-us"


@cache
def cached_source_receipt(owner: str, stamp: str) -> SourceReceipt:
    return SourceReceipt(url=f"{_WIKI}/{quote(owner.replace(' ', '_'))}", revision_id=0, revision_timestamp=stamp)


_WIKI_MODULE = f"{_WIKI}/Module:ItemData/data"


@dataclass(frozen=True, slots=True)
class DefenseShape:

    requires: tuple[str, ...]
    excludes: frozenset[str] = frozenset()
    signature: tuple[str, ...] = ()

    @property
    def signature_keys(self) -> tuple[str, ...]:
        return self.signature or self.requires[:1]

    def claims(self, entry: Mapping[str, Any]) -> bool:
        if any(key in entry for key in self.excludes):
            return False
        return all(key in entry for key in self.signature_keys)


@dataclass(frozen=True, slots=True)
class DefenseDeclaration:

    shape: DefenseShape
    writes: tuple[DefenseField, ...]
    exclusivity: DefenseExclusivity
    zero_policy: ZeroPolicy
    option: DefenseOption | None = None
    trigger: TriggerEvent | None = None
    threshold_key: str | None = None
    duration_key: str | None = None
    absorbs_key: str | None = None
    damage_class_key: str | None = None
    reads: tuple[str, ...] = ()
    ramps: tuple[tuple[str, str], ...] = ()
    late_ramps: tuple[tuple[str, str, str, str], ...] = ()


_REACTIVE_SHIELD_KEYS: tuple[str, ...] = (
    "reactive_shield_base",
    "reactive_shield_max",
    "reactive_shield_scale_start_level",
    "reactive_shield_scale_end_level",
    "reactive_shield_bonus_health_ratio",
    "reactive_shield_duration",
    "reactive_shield_cooldown",
    "reactive_shield_damage_type",
)

_REACTIVE_SHIELD_RAMP: tuple[str, str, str, str] = (
    "reactive_shield_base",
    "reactive_shield_max",
    "reactive_shield_scale_start_level",
    "reactive_shield_scale_end_level",
)

_REACTIVE_SHIELD_WRITES: tuple[DefenseField, ...] = (
    DefenseField.REACTIVE_SHIELD_AMOUNT,
    DefenseField.REACTIVE_SHIELD_DAMAGE_TYPE,
    DefenseField.REACTIVE_SHIELD_DURATION,
    DefenseField.REACTIVE_SHIELD_COOLDOWN,
    DefenseField.REACTIVE_SHIELD_SOURCE,
)

_REACTIVE_SHIELD_READS: tuple[str, ...] = ("reactive_shield_bonus_health_ratio", "reactive_shield_duration", "reactive_shield_cooldown")

_REACTIVE_SHIELD_ZERO = ZeroPolicy(
    Disposition.MEASURED,
    "the shield is a sourced level ramp plus a share of the subject's bonus "
    "health; a zero means both resolved to zero, which the rule measured",
)

_THRESHOLD_SHIELD_WRITES: tuple[DefenseField, ...] = (
    DefenseField.THRESHOLD_SHIELD_AMOUNT,
    DefenseField.THRESHOLD_SHIELD_HEALTH_RATIO,
    DefenseField.THRESHOLD_SHIELD_DURATION,
    DefenseField.THRESHOLD_SHIELD_DAMAGE_TYPE,
)

_LIFELINE_POLICY_KEYS: tuple[str, ...] = ("health_threshold", "duration", "damage_type")

_LIFELINE_ZERO = ZeroPolicy(
    Disposition.MEASURED,
    "the Lifeline is a sum of sourced shares of the subject's own stats at "
    "the level the build is priced at; a zero means every share resolved to "
    "zero, which the rule measured",
)

_SOURCED_MULTIPLIER_ZERO = ZeroPolicy(
    Disposition.MEASURED,
    "the reduction is a sourced multiplier read live from the registry; a "
    "zero would mean the registry holds zero, which is a measurement",
)

DEFENSE_DECLARATIONS: Mapping[DefenseMechanic, DefenseDeclaration] = {
    DefenseMechanic.NOXIAN_ENDURANCE: DefenseDeclaration(
        shape=DefenseShape(
            (*_REACTIVE_SHIELD_KEYS, "basic_damage_multiplier"), signature=("reactive_shield_base", "basic_damage_multiplier")
        ),
        writes=(*_REACTIVE_SHIELD_WRITES, DefenseField.BASIC_DAMAGE_MULTIPLIER),
        exclusivity=DefenseExclusivity.NONE,
        trigger=TriggerEvent.CHAMPION_DAMAGE,
        absorbs_key="reactive_shield_damage_type",
        reads=(*_REACTIVE_SHIELD_READS, "basic_damage_multiplier"),
        late_ramps=(_REACTIVE_SHIELD_RAMP,),
        zero_policy=_REACTIVE_SHIELD_ZERO,
    ),
    DefenseMechanic.NOXIAN_PERSISTENCE: DefenseDeclaration(
        shape=DefenseShape(_REACTIVE_SHIELD_KEYS, frozenset({"basic_damage_multiplier"})),
        writes=_REACTIVE_SHIELD_WRITES,
        exclusivity=DefenseExclusivity.NONE,
        trigger=TriggerEvent.CHAMPION_DAMAGE,
        absorbs_key="reactive_shield_damage_type",
        reads=_REACTIVE_SHIELD_READS,
        late_ramps=(_REACTIVE_SHIELD_RAMP,),
        zero_policy=_REACTIVE_SHIELD_ZERO,
    ),
    DefenseMechanic.BLESSING_OF_THE_MOUNTAIN: DefenseDeclaration(
        shape=DefenseShape(("incoming_damage_multiplier", "incoming_damage_linger", "incoming_damage_cooldown")),
        writes=(
            DefenseField.INCOMING_DAMAGE_MULTIPLIER,
            DefenseField.INCOMING_DAMAGE_LINGER,
            DefenseField.INCOMING_DAMAGE_COOLDOWN,
            DefenseField.INCOMING_DAMAGE_SOURCE,
        ),
        exclusivity=DefenseExclusivity.NONE,
        reads=("incoming_damage_multiplier", "incoming_damage_linger", "incoming_damage_cooldown"),
        zero_policy=_SOURCED_MULTIPLIER_ZERO,
    ),
    DefenseMechanic.ICHORSHIELD: DefenseDeclaration(
        shape=DefenseShape(("ichorshield_min", "ichorshield_max", "ichorshield_scale_start_level", "ichorshield_scale_end_level")),
        writes=(DefenseField.BLOODTHIRSTER_SHIELD_CAP, DefenseField.BLOODTHIRSTER_STARTING_SHIELD, DefenseField.GENERAL_SHIELD),
        exclusivity=DefenseExclusivity.NONE,
        option=DefenseOption.STARTING_ICHORSHIELD,
        late_ramps=(("ichorshield_min", "ichorshield_max", "ichorshield_scale_start_level", "ichorshield_scale_end_level"),),
        zero_policy=ZeroPolicy(
            Disposition.STRUCTURAL_ZERO,
            "the Ichorshield starts empty unless the scenario supplies one — "
            "excess life-steal healing before the modeled exchange is not "
            "guessed — so a zero starting shield is the declared absence of an "
            "input rather than a shield that resolved to nothing",
        ),
    ),
    DefenseMechanic.ANNUL: DefenseDeclaration(
        shape=DefenseShape(("spell_shield_ready", "spell_shield_cooldown")),
        writes=(DefenseField.SPELL_SHIELD_READY, DefenseField.SPELL_SHIELD_SOURCE),
        exclusivity=DefenseExclusivity.ANNUL,
        reads=("spell_shield_cooldown",),
        zero_policy=ZeroPolicy(
            Disposition.STRUCTURAL_ZERO,
            "a spell shield is a state rather than a quantity: it consumes one "
            "hostile ability and grants no number, so it has no measured value "
            "that could be zero",
        ),
    ),
    DefenseMechanic.MAGEBANE: DefenseDeclaration(
        shape=DefenseShape(("magic_shield_max_health_ratio",)),
        writes=(DefenseField.MAGIC_SHIELD,),
        exclusivity=DefenseExclusivity.NONE,
        reads=("magic_shield_max_health_ratio",),
        zero_policy=ZeroPolicy(
            Disposition.MEASURED,
            "the shield is a sourced share of the subject's own maximum "
            "health; a zero means the subject has none, which the rule "
            "measured",
        ),
    ),
    DefenseMechanic.LIFELINE_SHIELDBOW: DefenseDeclaration(
        shape=DefenseShape(("shield_base", "shield_max", "shield_scale_start_level", "shield_scale_end_level", *_LIFELINE_POLICY_KEYS)),
        writes=_THRESHOLD_SHIELD_WRITES,
        exclusivity=DefenseExclusivity.LIFELINE,
        threshold_key="health_threshold",
        duration_key="duration",
        absorbs_key="damage_type",
        late_ramps=(("shield_base", "shield_max", "shield_scale_start_level", "shield_scale_end_level"),),
        zero_policy=_LIFELINE_ZERO,
    ),
    DefenseMechanic.LIFELINE_HEXDRINKER: DefenseDeclaration(
        shape=DefenseShape(("shield_melee_min", "shield_melee_max", "shield_ranged_min", "shield_ranged_max", *_LIFELINE_POLICY_KEYS)),
        writes=_THRESHOLD_SHIELD_WRITES,
        exclusivity=DefenseExclusivity.LIFELINE,
        threshold_key="health_threshold",
        duration_key="duration",
        absorbs_key="damage_type",
        ramps=(("shield_melee_min", "shield_melee_max"), ("shield_ranged_min", "shield_ranged_max")),
        zero_policy=_LIFELINE_ZERO,
    ),
    DefenseMechanic.LIFELINE_MAW: DefenseDeclaration(
        shape=DefenseShape(
            (
                "shield_melee_base",
                "shield_melee_bonus_ad_ratio",
                "shield_ranged_base",
                "shield_ranged_bonus_ad_ratio",
                "lifeline_omnivamp_percent",
                *_LIFELINE_POLICY_KEYS,
            )
        ),
        writes=(*_THRESHOLD_SHIELD_WRITES, DefenseField.MAW_LIFELINE_OMNIVAMP_PERCENT),
        exclusivity=DefenseExclusivity.LIFELINE,
        threshold_key="health_threshold",
        duration_key="duration",
        absorbs_key="damage_type",
        reads=(
            "shield_melee_base",
            "shield_melee_bonus_ad_ratio",
            "shield_ranged_base",
            "shield_ranged_bonus_ad_ratio",
            "lifeline_omnivamp_percent",
        ),
        zero_policy=_LIFELINE_ZERO,
    ),
    DefenseMechanic.LIFELINE_SERAPH: DefenseDeclaration(
        shape=DefenseShape(("shield_max_mana_ratio", *_LIFELINE_POLICY_KEYS)),
        writes=_THRESHOLD_SHIELD_WRITES,
        exclusivity=DefenseExclusivity.LIFELINE,
        threshold_key="health_threshold",
        duration_key="duration",
        absorbs_key="damage_type",
        reads=("shield_max_mana_ratio",),
        zero_policy=_LIFELINE_ZERO,
    ),
    DefenseMechanic.LIFELINE_STERAK: DefenseDeclaration(
        shape=DefenseShape(("shield_bonus_health_ratio", *_LIFELINE_POLICY_KEYS)),
        writes=_THRESHOLD_SHIELD_WRITES,
        exclusivity=DefenseExclusivity.LIFELINE,
        threshold_key="health_threshold",
        duration_key="duration",
        absorbs_key="damage_type",
        reads=("shield_bonus_health_ratio",),
        zero_policy=_LIFELINE_ZERO,
    ),
    DefenseMechanic.LIFELINE_PROTOPLASM: DefenseDeclaration(
        shape=DefenseShape(
            (
                "bonus_health_min",
                "bonus_health_max",
                "heal_min",
                "heal_max",
                "heal_bonus_armor_ratio",
                "heal_bonus_mr_ratio",
                "health_threshold",
                "duration",
                "heal_tick_interval",
            )
        ),
        writes=(
            DefenseField.THRESHOLD_HEALTH_BONUS,
            DefenseField.THRESHOLD_HEALTH_HEAL,
            DefenseField.THRESHOLD_HEALTH_RATIO,
            DefenseField.THRESHOLD_HEALTH_DURATION,
        ),
        exclusivity=DefenseExclusivity.NONE,
        threshold_key="health_threshold",
        duration_key="duration",
        reads=("heal_bonus_armor_ratio", "heal_bonus_mr_ratio", "heal_tick_interval"),
        ramps=(("bonus_health_min", "bonus_health_max"), ("heal_min", "heal_max")),
        zero_policy=_LIFELINE_ZERO,
    ),
    DefenseMechanic.REBIRTH: DefenseDeclaration(
        shape=DefenseShape(("revive_health_ratio", "revive_delay", "revive_cooldown")),
        writes=(DefenseField.REVIVE_HEALTH_AMOUNT, DefenseField.REVIVE_DELAY, DefenseField.REVIVE_COOLDOWN, DefenseField.REVIVE_SOURCE),
        exclusivity=DefenseExclusivity.NONE,
        reads=("revive_health_ratio", "revive_delay", "revive_cooldown"),
        zero_policy=ZeroPolicy(
            Disposition.MEASURED,
            "the resurrection restores a sourced share of the subject's own "
            "base health; a zero means the subject has none, which the rule "
            "measured",
        ),
    ),
    DefenseMechanic.IGNORE_PAIN: DefenseDeclaration(
        shape=DefenseShape(
            (
                "damage_deferral_melee",
                "damage_deferral_ranged",
                "damage_deferral_duration",
                "damage_deferral_ticks",
                "defy_window",
                "defy_heal_bonus_ad_ratio",
                "defy_heal_duration",
                "defy_heal_ticks",
            )
        ),
        writes=(
            DefenseField.DAMAGE_DEFERRAL_FRACTION,
            DefenseField.DAMAGE_DEFERRAL_DURATION,
            DefenseField.DAMAGE_DEFERRAL_TICKS,
            DefenseField.DEFY_WINDOW,
            DefenseField.DEFY_HEAL_BONUS_AD_RATIO,
            DefenseField.DEFY_HEAL_DURATION,
            DefenseField.DEFY_HEAL_TICKS,
        ),
        exclusivity=DefenseExclusivity.NONE,
        reads=(
            "damage_deferral_melee",
            "damage_deferral_ranged",
            "damage_deferral_duration",
            "damage_deferral_ticks",
            "defy_window",
            "defy_heal_bonus_ad_ratio",
            "defy_heal_duration",
            "defy_heal_ticks",
        ),
        zero_policy=ZeroPolicy(
            Disposition.MEASURED,
            "the deferral is a sourced fraction of each post-mitigation "
            "packet; a zero would mean the registry holds zero, which is a "
            "measurement",
        ),
    ),
    DefenseMechanic.STEADFAST: DefenseDeclaration(
        shape=DefenseShape(
            (
                "steadfast_stack_duration",
                "steadfast_max_stacks",
                "steadfast_stack_interval",
                "steadfast_immobilize_stacks",
                "steadfast_bonus_magic_resistance",
                "steadfast_bonus_move_speed_percent",
            )
        ),
        writes=(
            DefenseField.FORCE_STACK_DURATION,
            DefenseField.FORCE_MAX_STACKS,
            DefenseField.FORCE_STACK_INTERVAL,
            DefenseField.FORCE_IMMOBILIZE_STACKS,
            DefenseField.FORCE_BONUS_MAGIC_RESISTANCE,
            DefenseField.FORCE_BONUS_MOVE_SPEED_PERCENT,
        ),
        exclusivity=DefenseExclusivity.NONE,
        reads=(
            "steadfast_stack_duration",
            "steadfast_max_stacks",
            "steadfast_stack_interval",
            "steadfast_immobilize_stacks",
            "steadfast_bonus_magic_resistance",
            "steadfast_bonus_move_speed_percent",
        ),
        zero_policy=ZeroPolicy(
            Disposition.STRUCTURAL_ZERO,
            "Steadfast starts at zero stacks and the ordered ledger arms them "
            "one per eligible cast instance: the resolver publishes the "
            "schedule, so a zero here is the declared opening state rather "
            "than a resistance bonus that resolved to nothing",
        ),
    ),
    DefenseMechanic.VOIDBORN_RESILIENCE: DefenseDeclaration(
        shape=DefenseShape(("voidborn_stack_interval", "voidborn_max_stacks", "voidborn_bonus_resistance_multiplier")),
        writes=(DefenseField.JAKSHO_STACK_INTERVAL, DefenseField.JAKSHO_MAX_STACKS, DefenseField.JAKSHO_BONUS_RESISTANCE_MULTIPLIER),
        exclusivity=DefenseExclusivity.NONE,
        reads=("voidborn_stack_interval", "voidborn_max_stacks", "voidborn_bonus_resistance_multiplier"),
        zero_policy=ZeroPolicy(
            Disposition.STRUCTURAL_ZERO,
            "Voidborn Resilience starts at zero combat seconds and the ordered "
            "ledger counts them: the resolver publishes the schedule, so a "
            "zero here is the declared opening state",
        ),
    ),
    DefenseMechanic.TIME_STOP: DefenseDeclaration(
        shape=DefenseShape(("stasis_duration",)),
        writes=(DefenseField.STARTING_STASIS_DURATION, DefenseField.STARTING_STASIS_SOURCE),
        exclusivity=DefenseExclusivity.STASIS,
        option=DefenseOption.STASIS_ACTIVE_SECONDS,
        reads=("stasis_duration",),
        zero_policy=ZeroPolicy(
            Disposition.STRUCTURAL_ZERO,
            "stasis is never assumed active by item presence alone: without "
            "the scenario's own active-seconds input the mechanic does not "
            "apply, which is what a zero here says",
        ),
    ),
    DefenseMechanic.BOUNDLESS_VITALITY: DefenseDeclaration(
        shape=DefenseShape(("shield_received_multiplier",)),
        writes=(DefenseField.HEALING_RECEIVED_MULTIPLIER,),
        exclusivity=DefenseExclusivity.NONE,
        reads=("shield_received_multiplier",),
        zero_policy=_SOURCED_MULTIPLIER_ZERO,
    ),
    DefenseMechanic.PLATING: DefenseDeclaration(
        shape=DefenseShape(("basic_damage_multiplier",), frozenset({"reactive_shield_base"})),
        writes=(DefenseField.BASIC_DAMAGE_MULTIPLIER,),
        exclusivity=DefenseExclusivity.NONE,
        reads=("basic_damage_multiplier",),
        zero_policy=_SOURCED_MULTIPLIER_ZERO,
    ),
    DefenseMechanic.ROCK_SOLID: DefenseDeclaration(
        shape=DefenseShape(("basic_damage_flat_reduction", "basic_damage_flat_reduction_cap")),
        writes=(DefenseField.BASIC_DAMAGE_FLAT_REDUCTION, DefenseField.BASIC_DAMAGE_FLAT_REDUCTION_CAP),
        exclusivity=DefenseExclusivity.NONE,
        reads=("basic_damage_flat_reduction", "basic_damage_flat_reduction_cap"),
        zero_policy=ZeroPolicy(
            Disposition.MEASURED,
            "the reduction is a sourced flat amount capped at a sourced share "
            "of the packet; a zero would mean the registry holds zero, which "
            "is a measurement",
        ),
    ),
    DefenseMechanic.UNDAUNTED: DefenseDeclaration(
        shape=DefenseShape(("champion_damage_flat_reduction", "champion_dot_damage_flat_reduction")),
        writes=(
            DefenseField.CHAMPION_DAMAGE_FLAT_REDUCTION,
            DefenseField.CHAMPION_DOT_DAMAGE_FLAT_REDUCTION,
            DefenseField.CHAMPION_DAMAGE_FLAT_SOURCE,
        ),
        exclusivity=DefenseExclusivity.NONE,
        reads=("champion_damage_flat_reduction", "champion_dot_damage_flat_reduction"),
        zero_policy=ZeroPolicy(
            Disposition.MEASURED,
            "both reductions are sourced flat amounts; a zero would mean the " "registry holds zero, which is a measurement",
        ),
    ),
    DefenseMechanic.RESILIENCE: DefenseDeclaration(
        shape=DefenseShape(("critical_strike_damage_multiplier",)),
        writes=(DefenseField.CRITICAL_STRIKE_DAMAGE_MULTIPLIER,),
        exclusivity=DefenseExclusivity.NONE,
        reads=("critical_strike_damage_multiplier",),
        zero_policy=_SOURCED_MULTIPLIER_ZERO,
    ),
    DefenseMechanic.THORNS: DefenseDeclaration(
        shape=DefenseShape(("base", "bonus_armor_ratio", "grievous_duration", "damage_type")),
        writes=(),
        exclusivity=DefenseExclusivity.NONE,
        trigger=TriggerEvent.BASIC_ATTACK_HIT,
        damage_class_key="damage_type",
        reads=("base", "bonus_armor_ratio", "grievous_duration"),
        zero_policy=ZeroPolicy(
            Disposition.MEASURED,
            "the strike-back is a sourced flat amount plus a share of the "
            "holder's bonus armour; a zero means both resolved to zero, which "
            "the rule measured",
        ),
    ),
}

COMPILED_KERNEL_CANNOT_STAGE: Mapping[DefenseMechanic, ReceiptOnly] = {
    DefenseMechanic.IGNORE_PAIN: ReceiptOnly(
        "the compiled score kernel cannot stage deferred damage: Ignore Pain's "
        "ticks and Defy's clearance are authored inside the event walk",
        scope=ReceiptScope.SURVIVAL_LEDGER_TRANSITION,
    )
}

DEFENSE_RECEIPTS: Mapping[DefenseMechanic, SourceReceipt] = {
    DefenseMechanic.SHIELD_OF_DURAND: SourceReceipt(
        url=f"{_WIKI}/Template:Data_Galio/Shield_of_Durand", revision_id=3990299, revision_timestamp="2026-02-07T07:08:21Z"
    ),
    DefenseMechanic.NOXIAN_ENDURANCE: SourceReceipt(
        url=f"{_WIKI}/Armored_Advance", revision_id=4013702, revision_timestamp="2026-04-29T23:40:53Z"
    ),
    DefenseMechanic.NOXIAN_PERSISTENCE: SourceReceipt(
        url=f"{_WIKI}/Chainlaced_Crushers", revision_id=4013705, revision_timestamp="2026-04-29T23:41:11Z"
    ),
    DefenseMechanic.BLESSING_OF_THE_MOUNTAIN: SourceReceipt(
        url=f"{_WIKI}/Celestial_Opposition", revision_id=4028004, revision_timestamp="2026-06-13T11:27:01Z"
    ),
    DefenseMechanic.ICHORSHIELD: SourceReceipt(
        url=f"{_WIKI}/Bloodthirster", revision_id=4025103, revision_timestamp="2026-06-04T21:03:44Z"
    ),
    DefenseMechanic.EVERLASTING: SourceReceipt(url=f"{_WIKI}/Fimbulwinter", revision_id=3984419, revision_timestamp="2026-01-14T22:19:05Z"),
    DefenseMechanic.MAGEBANE: SourceReceipt(url=f"{_WIKI}/Kaenic_Rookern", revision_id=3984971, revision_timestamp="2026-01-17T16:04:29Z"),
    DefenseMechanic.LIFELINE_SHIELDBOW: SourceReceipt(
        url=f"{_WIKI}/Immortal_Shieldbow", revision_id=4030401, revision_timestamp="2026-06-15T20:45:46Z"
    ),
    DefenseMechanic.LIFELINE_HEXDRINKER: SourceReceipt(
        url=f"{_WIKI_MODULE}/Hexdrinker", revision_id=3905721, revision_timestamp="2025-06-04T01:19:48Z"
    ),
    DefenseMechanic.LIFELINE_MAW: SourceReceipt(
        url=f"{_WIKI}/Maw_of_Malmortius", revision_id=3984424, revision_timestamp="2026-01-14T23:08:00Z"
    ),
    DefenseMechanic.LIFELINE_SERAPH: SourceReceipt(
        url=f"{_WIKI_MODULE}/Seraph%27s_Embrace", revision_id=3905841, revision_timestamp="2025-06-04T02:29:36Z"
    ),
    DefenseMechanic.LIFELINE_STERAK: SourceReceipt(
        url=f"{_WIKI_MODULE}/Sterak%27s_Gage", revision_id=3905864, revision_timestamp="2025-06-04T02:46:55Z"
    ),
    DefenseMechanic.LIFELINE_PROTOPLASM: SourceReceipt(url=_WIKI_MODULE, revision_id=4046863, revision_timestamp="2026-07-28T22:43:08Z"),
    DefenseMechanic.REBIRTH: SourceReceipt(url=f"{_WIKI}/Guardian_Angel", revision_id=4046863, revision_timestamp="2026-07-28T22:43:08Z"),
    DefenseMechanic.IGNORE_PAIN: SourceReceipt(url=f"{_WIKI}/Death%27s_Dance", revision_id=0, revision_timestamp=CACHED_ITEM_SOURCE),
    DefenseMechanic.STEADFAST: SourceReceipt(
        url=f"{_WIKI}/Force_of_Nature", revision_id=4016272, revision_timestamp="2026-05-10T11:45:30Z"
    ),
    DefenseMechanic.VOIDBORN_RESILIENCE: SourceReceipt(
        url=f"{_WIKI}/Jak%27Sho,_The_Protean", revision_id=3984950, revision_timestamp="2026-01-17T15:12:22Z"
    ),
    DefenseMechanic.TIME_STOP: SourceReceipt(
        url=f"{_WIKI}/Zhonya%27s_Hourglass", revision_id=3902922, revision_timestamp="2025-05-29T13:29:45Z"
    ),
    DefenseMechanic.BOUNDLESS_VITALITY: SourceReceipt(
        url=f"{_WIKI}/Spirit_Visage", revision_id=4016166, revision_timestamp="2026-05-09T17:09:08Z"
    ),
    DefenseMechanic.PLATING: SourceReceipt(url=f"{_WIKI}/Plated_Steelcaps", revision_id=4022248, revision_timestamp="2026-05-24T02:13:22Z"),
    DefenseMechanic.ROCK_SOLID: SourceReceipt(
        url=f"{_WIKI}/Warden%27s_Mail", revision_id=3987228, revision_timestamp="2026-01-25T05:28:19Z"
    ),
    DefenseMechanic.UNDAUNTED: SourceReceipt(
        url=f"{_WIKI}/Guardian%27s_Horn", revision_id=0, revision_timestamp="cached data/items.json (patch 16.16.1)"
    ),
    DefenseMechanic.RESILIENCE: SourceReceipt(
        url=f"{_WIKI}/Randuin%27s_Omen", revision_id=4021798, revision_timestamp="2026-05-21T14:21:13Z"
    ),
    DefenseMechanic.THORNS: SourceReceipt(url=_WIKI_MODULE, revision_id=0, revision_timestamp=CACHED_ITEM_SOURCE),
}


LEDGER_UNSTAGEABLE_SUSTAIN: Mapping[type, ReceiptOnly] = {
    ManaSpentHealRule: ReceiptOnly(
        "the compiled score kernel cannot stage a mana-spent heal: the "
        "restore is credited by a second pass over the receipt walk's own "
        "ledger, and the score ledger runs no second pass",
        scope=ReceiptScope.SURVIVAL_LEDGER_TRANSITION,
    ),
    PostMitigationHealRule: ReceiptOnly(
        "the compiled score kernel cannot stage a post-mitigation heal: the "
        "share is taken from damage the walk has already resolved, which is a "
        "hook the score ledger's damage rows do not carry",
        scope=ReceiptScope.SURVIVAL_LEDGER_TRANSITION,
    ),
    ResourceDrainRule: ReceiptOnly(
        "the compiled score kernel cannot stage a resource drain: the "
        "restoration is a tick cadence over a combat window, and the score "
        "ledger holds no per-second schedule to tick it on",
        scope=ReceiptScope.SURVIVAL_LEDGER_TRANSITION,
    ),
    RegenerationRule: ReceiptOnly(
        "the compiled score kernel cannot stage a regeneration window: the "
        "ticks are authored inside the event walk once the window opens, "
        "after the score ledger has been built",
        scope=ReceiptScope.SURVIVAL_LEDGER_TRANSITION,
    ),
    BelowHalfHealingRule: ReceiptOnly(
        "the compiled score kernel cannot stage a below-half healing bonus: "
        "the bonus applies only while the walk has already taken the holder "
        "under the boundary, which is live health state the score ledger "
        "carries no crossing for",
        scope=ReceiptScope.SURVIVAL_LEDGER_TRANSITION,
    ),
}

COMPILED_KERNEL_CANNOT_SELF_SHIELD = ReceiptOnly(
    "the compiled score kernel cannot stage a self-shield: the receipt path "
    "attaches it to the holder's own damage rows, which is what "
    "survival/compile.unrepresentable_damage_receipt refuses as "
    "self_shield_payload",
    scope=ReceiptScope.SURVIVAL_LEDGER_TRANSITION,
)


COMPILED_KERNEL_CANNOT_AMP = ReceiptOnly(
    "the compiled score kernel cannot represent a timed, typed damage "
    "modifier: unrepresentable_template_receipt returns support_kind=<kind> "
    "for anything but shield/heal and add_support_templates raises on it",
    scope=ReceiptScope.SCORE_KERNEL_DAMAGE_MODIFIER,
)

COMPILED_KERNEL_CAN_AMP = Compilable()

AMP_COMPILABILITY: Compilability = COMPILED_KERNEL_CAN_AMP


Compiler = Callable[[RuleFamily, ValueSource, Mapping[str, Any]], tuple[BehaviorRule, ...]]

MIGRATED_DELTA_AMP_TAGS: frozenset[str] = frozenset(
    {"ability_damage_amp", "basic_damage_amp", "damage_amp", "hypershot_amp", "magic_damage_amp", "magic_true_crit"}
)

DELTA_AMP_UNMIGRATED_TAGS: Mapping[str, str] = {}

MAGIC_AMP_KEY = "magic_amp"


ACKNOWLEDGED_READING_DIVERGENCES: Mapping[str, str] = {
    "imperial_mandate.command": (
        "Merge policy, ruled REFRESH against the Wiki's wording. The League "
        "Wiki's Imperial Mandate page says 'Subsequent immobilizes against a "
        "target extend the duration of the effect', which admits an additive "
        "reading — a second immobilize adding its own 4 s to whatever is "
        "left. Riot's own sources do not: the in-client tooltip "
        "(CommunityDragon items.json id 4005) says only 'mark them as 7% "
        "Vulnerable for 4 seconds', and items.cdtb.bin.json Items/4005 "
        "carries DamageAmp 0.07 and DamageAmpDuration 4.0 with no merge "
        "script at all. So the sources settle that the amp never stacks and "
        "leave refresh-versus-additive open. Both engines have always "
        "computed refresh — delta_amp.trigger_windows moves the window's end "
        "to trigger + duration, and survival.transitions._refresh_live_modifier "
        "keeps one modifier at the later expiry — so REFRESH is the shipped "
        "reading and the conservative one. WindowMerge.EXTEND stays in the "
        "enum, unreached, as the additive answer a source could still "
        "settle. tests/test_command_amp_roster.py prices what the additive "
        "reading would add, over the champions who author two immobilizes "
        "inside one window."
    )
}


ALLY_DELTA_AMP_SLOTS: Mapping[AmpChainSlot, tuple[str, ...]] = {
    AmpChainSlot.EXPOSE_WEAKNESS: ("expose_weakness_melee", "expose_weakness_ranged"),
    AmpChainSlot.POST_IMMOBILIZE: ("command_damage_amp", "command_duration"),
}

ALLY_DELTA_AMP_KEYS: frozenset[str] = frozenset(key for keys in ALLY_DELTA_AMP_SLOTS.values() for key in keys)

ARMOR_PENETRATION_CHANNEL_KEY = "armor_penetration_bonus_only"
ARMOR_PENETRATION_CHANNEL_TAG = "armor_penetration_channel"

STAT_CHANNEL_TAGS: frozenset[str] = frozenset({ARMOR_PENETRATION_CHANNEL_TAG})

SECONDARY_KEY_FAMILY: Mapping[ValueRegistry, Mapping[str, RuleFamily]] = {
    "ITEM_EFFECTS": {
        "damage_amp_per_second": RuleFamily.DELTA_AMP,
        "everlasting_base_shield": RuleFamily.ALLY_PACKET,
        "reap_gold_per_minion": RuleFamily.ALLY_PACKET,
        "rage_duration": RuleFamily.ALLY_PACKET,
        "support_quest_threshold": RuleFamily.ALLY_PACKET,
        "front_offset": RuleFamily.ALLY_PACKET,
        "nightstalker_unseen_seconds": RuleFamily.ALLY_PACKET,
        "health_threshold": RuleFamily.THRESHOLD_DEFENSE,
        "revive_health_ratio": RuleFamily.THRESHOLD_DEFENSE,
        "damage_deferral_melee": RuleFamily.DAMAGE_ROUTING,
        "shield_received_multiplier": RuleFamily.SUSTAIN,
        "spell_shield_ready": RuleFamily.COMBAT_STATE,
        "stasis_duration": RuleFamily.COMBAT_STATE,
        "reactive_shield_base": RuleFamily.REACTIVE,
        "health_state_healing_multiplier_below_half": RuleFamily.SUSTAIN,
        "seething_attack_speed_per_stack": RuleFamily.CHARGED_STRIKE,
        "attack_refund_base": RuleFamily.CHARGED_STRIKE,
        "max_stack_omnivamp": RuleFamily.SUSTAIN,
        "max_mana_to_ad_ratio": RuleFamily.STAT_DERIVATION,
        "ultimate_haste": RuleFamily.STAT_DERIVATION,
        "slay_omnivamp_per_takedown": RuleFamily.STAT_DERIVATION,
        ARMOR_PENETRATION_CHANNEL_KEY: RuleFamily.STAT_DERIVATION,
        "mana_cost_multiplier": RuleFamily.STAT_DERIVATION,
    },
    "ALLY_ITEM_EFFECTS": dict.fromkeys(sorted(ALLY_DELTA_AMP_KEYS), RuleFamily.DELTA_AMP),
    "RUNE_EFFECTS": {},
}

RUNE_AMP_SLOTS: Mapping[str, AmpChainSlot] = {
    "First Strike": AmpChainSlot.OPENING_WINDOW,
    "Press the Attack": AmpChainSlot.LASTING_PROC_AMP,
    "Coup de Grace": AmpChainSlot.TARGET_HEALTH_GATE,
    "Cut Down": AmpChainSlot.TARGET_HEALTH_GATE,
}

TARGET_HEALTH_GATE_DIRECTIONS: Mapping[str, Comparison] = {"Coup de Grace": Comparison.LT, "Cut Down": Comparison.GT}

CACHED_HEALTH_GATE_WORDS: Mapping[str, Comparison] = {"target_below": Comparison.LT, "target_above": Comparison.GT}


class LevelRampKeys(NamedTuple):

    min_key: str
    max_key: str
    scale: LevelScale


class LevelSteppedKeys(NamedTuple):

    base: str | tuple[str, str]
    per_level: str | tuple[str, str]
    from_level_key: str


TermSchema = tuple[Basis, "str | tuple[str, str] | LevelRampKeys | LevelSteppedKeys"]

ON_HIT_FORMULA_TERMS: Mapping[str, tuple[TermSchema, ...]] = {
    "flat": ((Basis.FLAT, "base"),),
    "flat_ap": ((Basis.FLAT, "base"), (Basis.ABILITY_POWER, "ap_ratio")),
    "flat_bonus_ad_ap": ((Basis.FLAT, "base"), (Basis.BONUS_ATTACK_DAMAGE, "bonus_ad_ratio"), (Basis.ABILITY_POWER, "ap_ratio")),
    "current_hp": ((Basis.TARGET_CURRENT_HEALTH, ("current_hp_ratio_melee", "current_hp_ratio_ranged")),),
    "max_hp": ((Basis.HOLDER_MAX_HEALTH, ("max_hp_ratio_melee", "max_hp_ratio_ranged")),),
    "max_mana": ((Basis.HOLDER_MAX_MANA, "max_mana_ratio_on_hit"),),
}

ON_HIT_FORMULA_FLOORS: Mapping[str, str] = {"current_hp": "min_damage"}

ACTIVE_FORMULA_TERMS: Mapping[str, tuple[TermSchema, ...]] = {
    "flat_ap": ((Basis.FLAT, "base"), (Basis.ABILITY_POWER, "ap_ratio")),
    "total_ad": ((Basis.TOTAL_ATTACK_DAMAGE, "total_ad_ratio"),),
    "level_ap": ((Basis.FLAT, LevelRampKeys("base_min", "base_max", "linear_1_20")), (Basis.ABILITY_POWER, "ap_ratio")),
}

CHARGED_STRIKE_FORMULA_TERMS: Mapping[str, tuple[TermSchema, ...]] = {
    "flat": ((Basis.FLAT, "base"),),
    "flat_base_ad": ((Basis.FLAT, "base"), (Basis.BASE_ATTACK_DAMAGE, "base_ad_ratio")),
    "flat_max_hp": ((Basis.FLAT, "base"), (Basis.HOLDER_MAX_HEALTH, "max_hp_ratio")),
    "flat_plus_lethality": ((Basis.FLAT, "base"), (Basis.LETHALITY, "lethality_ratio")),
    "current_hp": ((Basis.TARGET_CURRENT_HEALTH, ("current_hp_ratio_melee", "current_hp_ratio_ranged")),),
    "base_ad_max_hp": (
        (Basis.BASE_ATTACK_DAMAGE, ("base_ad_ratio_melee", "base_ad_ratio_ranged")),
        (Basis.HOLDER_MAX_HEALTH, ("max_hp_ratio_melee", "max_hp_ratio_ranged")),
    ),
    "level_missing_hp": (
        (
            Basis.FLAT,
            LevelSteppedKeys(
                base=("base_melee", "base_ranged"), per_level=("per_level_melee", "per_level_ranged"), from_level_key="scaling_start_level"
            ),
        ),
    ),
    "shaped_charge": ((Basis.FLAT, ("base_melee", "base_ranged")), (Basis.LETHALITY, ("lethality_ratio_melee", "lethality_ratio_ranged"))),
}

EMPOWERED_HIT_TAG = "on_hit_once"
REPEATING_STRIKE_TAG = "on_hit_stacking"
SHAPED_CHARGE_TAG = "shaped_charge"
EMPOWERED_AUTO_BUFF_TAG = "ult_empowered_autos"

SHAPED_CHARGE_FORMULA = "shaped_charge"
MISSING_HEALTH_BONUS_KEY = "missing_hp_bonus_max"

ENERGIZED_KEYS = ("energized_max_stacks", "energized_attack_stacks")
ENERGIZED_ABILITY_FLAG = "energized_ability_trigger"
TEMPORARY_LETHALITY_KEYS = ("temporary_lethality_melee", "temporary_lethality_ranged", "temporary_lethality_duration")
CHAIN_TARGET_KEYS = ("chain_targets_min", "chain_targets_max")

USES_EMPOWERED_AUTO_COUNT = "uses_empowered_auto_count"
EMPOWERED_AUTO_COUNT_KEY = "empowered_auto_count"
HITS_REQUIRED_KEY = "hits_required"

FIRES_ONCE = Const(1.0, "count")

EMPOWERED_AUTO_BUFF_KEYS = (
    "bonus_attack_speed_percent",
    "empowered_auto_count",
    "duration",
    "reduced_crit_ratio",
    "natural_crit_true_damage_ratio",
)

CAST_PROC_FORMULA_TERMS: Mapping[str, tuple[TermSchema, ...]] = {
    "charged_ap": ((Basis.FLAT, "base_per_charge"), (Basis.ABILITY_POWER, "ap_ratio_per_charge")),
    "flat_ap": ((Basis.FLAT, "base"), (Basis.ABILITY_POWER, "ap_ratio")),
    "flat": ((Basis.FLAT, "base"),),
    "flat_ap_max_hp": ((Basis.FLAT, "base"), (Basis.ABILITY_POWER, "ap_ratio"), (Basis.TARGET_MAX_HEALTH, "target_max_hp_ratio")),
    "max_hp": ((Basis.TARGET_MAX_HEALTH, ("target_max_hp_ratio_melee", "target_max_hp_ratio_ranged")),),
}

LATE_PHASE_TAGS: frozenset[str] = frozenset({"max_hp_proc"})
ULTIMATE_PROC_TAG = "ult_proc"

CHARGED_FORMULA = "charged_ap"
CHARGE_COUNT_KEY = "charges"
SINGLE_TARGET_MULTIPLIER_KEY = "single_target_multiplier"

PROC_TRIGGER_KEY = "trigger"
DEFAULT_PROC_TRIGGER = ProcTrigger.COARSE

THRESHOLD_KEYS = ("damage_threshold_ratio", "damage_threshold_window")
ATTACK_REFUND_FLAG = "attack_refund"
ATTACK_REFUND_KEY = "on_attack_cooldown_refund"
STACK_GATE_KEYS = ("stack_required", "stack_window")
SELF_SHIELD_KEYS = (
    "shield_melee_base",
    "shield_ranged_base",
    "shield_melee_bonus_ad_ratio",
    "shield_ranged_bonus_ad_ratio",
    "shield_duration",
)

DURATION_KEY = "duration"
MR_REDUCTION_KEY = "mr_reduction"

IS_ABILITY_DAMAGE_KEY = "is_ability_damage"
BASIC_DAMAGE_KEY = "basic_damage"
REPEAT_ON_COOLDOWN_KEY = "repeat_on_cooldown"

SPELLBLADE_FORMULA_TERMS: Mapping[str, tuple[TermSchema, ...]] = {
    "base_ad": ((Basis.BASE_ATTACK_DAMAGE, "base_ad_ratio"),),
    "base_ad_ap": ((Basis.BASE_ATTACK_DAMAGE, "base_ad_ratio"), (Basis.ABILITY_POWER, "ap_ratio")),
    "base_ad_crit": ((Basis.BASE_ATTACK_DAMAGE, "base_ad_ratio"), (Basis.HOLDER_CRIT_FRACTION, "crit_bonus_max")),
}

SPELLBLADE_SIBLING_GROUPS: tuple[tuple[str, ...], ...] = (
    ("bonus_attack_speed_percent",),
    ("mana_restore_base_ad_ratio", "mana_restore_crit_ratio"),
    ("self_heal_ap_ratio", "self_heal_bonus_health_ratio"),
)

WEAVE_DELAY_KEY = "weave_delay"
DOUBLE_ON_HIT_KEY = "double_on_hit"

PERIODIC_FORMULA_TERMS: Mapping[str, tuple[TermSchema, ...]] = {
    "max_hp": ((Basis.TARGET_MAX_HEALTH, "max_hp_ratio_total"),),
    "flat_ap": ((Basis.FLAT, "base_total"), (Basis.ABILITY_POWER, "ap_ratio_total")),
    "flat": ((Basis.FLAT, "base_total"),),
    "bonus_hp_dps": ((Basis.FLAT, "base_per_second"), (Basis.HOLDER_BONUS_HEALTH, "bonus_hp_ratio_per_second")),
    "flat_dps": ((Basis.FLAT, "base_per_second"),),
    "bonus_hp": ((Basis.HOLDER_BONUS_HEALTH, "bonus_hp_ratio"),),
}

PERIODIC_CADENCE_TAGS: Mapping[str, tuple[PeriodicCadence, str]] = {
    "burn": (PeriodicCadence.REFRESHED_BURN, "tick_interval"),
    "immolate": (PeriodicCadence.CONTINUOUS_AURA, "event_interval"),
    "periodic_aoe": (PeriodicCadence.FIXED_INTERVAL, "interval"),
}

BURN_DURATION_KEY = "duration"

AOE_RANGE_KEY = "range_units"
SELF_HEAL_SHARE_KEY = "self_heal_post_mitigation_multiplier"

LIFESTEAL_EFFECTIVENESS_KEY = "lifesteal_effectiveness"

COOLDOWN_KEY = "cooldown"

PER_ABILITY_HIT_BEHAVIOR = "per_ability_hit"

COMBAT_START = Const(0.0, "origin")

MULTIPLIER_ORIGIN = Const(1.0, "origin")

ASSUMED_SECONDS_PER_AMP_STACK = Const(2.0, "unit_scale")

ASSUMED_CARVE_LEADING_ABILITY_HITS = Const(4.0, "count")

NO_LEADING_STACKS = Const(0.0, "count")


def _declares_secondary(registry: ValueRegistry, entry: Mapping[str, Any], family: RuleFamily) -> bool:
    return any(key in entry for key, declared in SECONDARY_KEY_FAMILY[registry].items() if declared is family)


@cache
def _mechanic_slug(owner: str) -> str:
    stripped = owner.replace("'", "").replace("’", "")
    slug = "".join(char if char.isalnum() else "_" for char in stripped.lower())
    while "__" in slug:
        slug = slug.replace("__", "_")
    return slug.strip("_")


def _all_damage_typing() -> Typing:
    return Typing(damage_classes=frozenset(DamageClass), attack_classes=frozenset(AttackClass))


def _part_amp_typing(attack_class: AttackClass) -> Typing:
    return Typing(damage_classes=frozenset(DamageClass), attack_classes=frozenset({attack_class}))


def _damage_class_amp_typing(damage_class: DamageClass) -> Typing:
    return Typing(damage_classes=frozenset({damage_class}), attack_classes=frozenset(AttackClass))


def _ability_part_amp_rule(source: ValueSource) -> BehaviorRule:
    return BehaviorRule(
        family=RuleFamily.DELTA_AMP,
        owner=source.owner,
        mechanic_id=f"{_mechanic_slug(source.owner)}.ability_part_amp",
        payload=PartAmpRule(
            pool=Pool.ALL_EVENTS,
            activation=AbsoluteWindow(start=Const(0.0, "count"), end=source.ref("mana_made_real_duration")),
            consumption=Persist(),
            magnitude=StatScaled(base=source.ref("base_amp"), per_hundred=source.ref("amp_per_100_bonus_mana"), stat=HolderStat.BONUS_MANA),
            typing=_part_amp_typing(AttackClass.ABILITY),
            bonus_typing=BonusTyping.SAME_AS_SOURCE,
            subject=Subject.HOLDER,
        ),
        compilability=AMP_COMPILABILITY,
        receipt=source.receipt(declared=cached_source_receipt(source.owner, CACHED_ITEM_SOURCE)),
        zero_policy=ZeroPolicy(
            Disposition.MEASURED,
            "the amp is a sourced base plus a sourced rate on the holder's "
            "own bonus mana; a zero means the holder bought no mana, which "
            "the rule measured",
        ),
    )


def _basic_part_amp_rule(source: ValueSource) -> BehaviorRule:
    max_amp = source.ref("max_amp")
    max_distance = source.ref("max_distance")
    return BehaviorRule(
        family=RuleFamily.DELTA_AMP,
        owner=source.owner,
        mechanic_id=f"{_mechanic_slug(source.owner)}.basic_part_amp",
        payload=PartAmpRule(
            pool=Pool.ALL_EVENTS,
            activation=Always(),
            consumption=Persist(),
            magnitude=MeleeRangedSplit(
                melee=DerivedValueRef(
                    "MUL",
                    (
                        max_amp,
                        DerivedValueRef(
                            "RATIO", (DerivedValueRef("MIN", (source.ref("melee_assumed_distance"), max_distance)), max_distance)
                        ),
                    ),
                ),
                ranged=max_amp,
            ),
            typing=_part_amp_typing(AttackClass.BASIC_ATTACK),
            bonus_typing=BonusTyping.SAME_AS_SOURCE,
            subject=Subject.HOLDER,
        ),
        compilability=AMP_COMPILABILITY,
        receipt=source.receipt(declared=cached_source_receipt(source.owner, CACHED_ITEM_SOURCE)),
        zero_policy=ZeroPolicy(
            Disposition.MEASURED,
            "the amp is a sourced ratio scaled by the declared range "
            "assumption; a zero would mean the registry holds zero, which is "
            "a measurement",
        ),
    )


def _magic_part_amp_rule(source: ValueSource) -> BehaviorRule:
    return BehaviorRule(
        family=RuleFamily.DELTA_AMP,
        owner=source.owner,
        mechanic_id=f"{_mechanic_slug(source.owner)}.magic_amp",
        payload=PartAmpRule(
            pool=Pool.ALL_EVENTS,
            activation=Always(),
            consumption=Persist(),
            magnitude=Fixed(source.ref(MAGIC_AMP_KEY)),
            typing=_damage_class_amp_typing(DamageClass.MAGIC),
            bonus_typing=BonusTyping.SAME_AS_SOURCE,
            subject=Subject.TARGET,
        ),
        compilability=AMP_COMPILABILITY,
        receipt=source.receipt(declared=cached_source_receipt(source.owner, CACHED_ITEM_SOURCE)),
        zero_policy=ZeroPolicy(
            Disposition.MEASURED,
            "the curse is a sourced share added to every magic packet the "
            "target takes; a zero would mean the registry holds zero, which "
            "is a measurement",
        ),
    )


def _hypershot_rule(source: ValueSource) -> BehaviorRule:
    return BehaviorRule(
        family=RuleFamily.DELTA_AMP,
        owner=source.owner,
        mechanic_id="horizon_focus.hypershot",
        payload=DeltaAmpRule(
            pool=Pool.ALL_EVENTS,
            activation=ExcludeTrigger(trigger=TriggerEvent.ABILITY_HIT, isolation=Isolation.TRIGGER_EVENT_ONLY),
            consumption=Persist(),
            magnitude=Fixed(source.ref("amp")),
            typing=_all_damage_typing(),
            bonus_typing=BonusTyping.SAME_AS_SOURCE,
            subject=Subject.HOLDER,
            lane_chain_rank=chain_rank(AmpChainSlot.HYPERSHOT),
        ),
        compilability=AMP_COMPILABILITY,
        receipt=source.receipt(declared=cached_source_receipt(source.owner, CACHED_ITEM_SOURCE)),
        zero_policy=ZeroPolicy(
            Disposition.MEASURED,
            "the amp is a sourced ratio read live from the registry; a zero "
            "here would mean the registry holds zero, which is a measurement",
        ),
    )


def _whole_total_magnitude(source: ValueSource, entry: Mapping[str, Any]) -> Magnitude:
    if "health_state_damage_amp_above_half" in entry:
        return Fixed(source.ref("health_state_damage_amp_above_half"))
    for per_second, maximum in (("damage_amp_per_second", "damage_amp_max"), ("amp_per_second", "amp_max")):
        if per_second in entry:
            return RampPerSecond(per_second=source.ref(per_second), maximum=source.ref(maximum))
    if "bonus_hp_cap" in entry:
        return TargetBonusHealthScaled(maximum=source.ref("max_amp"), bonus_health_cap=source.ref("bonus_hp_cap"))
    if "amp_per_stack" in entry:
        return RampPerStack(
            per_stack=source.ref("amp_per_stack"),
            max_stacks=source.ref("max_stacks"),
            seconds_per_stack=ASSUMED_SECONDS_PER_AMP_STACK,
            model=RampModel.EXACT,
        )
    raise RuntimeError(
        f"{source.label} declares a whole-total amp in no shape the "
        "magnitude union names; a new schema is a new member and a new "
        "interpreter branch, never a silent zero"
    )


def _whole_total_rule(source: ValueSource, entry: Mapping[str, Any]) -> BehaviorRule:
    return BehaviorRule(
        family=RuleFamily.DELTA_AMP,
        owner=source.owner,
        mechanic_id=f"{_mechanic_slug(source.owner)}.whole_total_amp",
        payload=DeltaAmpRule(
            pool=Pool.ALL_EVENTS,
            activation=Always(),
            consumption=Persist(),
            magnitude=_whole_total_magnitude(source, entry),
            typing=_all_damage_typing(),
            bonus_typing=BonusTyping.SAME_AS_SOURCE,
            subject=Subject.HOLDER,
            lane_chain_rank=chain_rank(AmpChainSlot.WHOLE_TOTAL),
        ),
        compilability=AMP_COMPILABILITY,
        receipt=source.receipt(declared=cached_source_receipt(source.owner, CACHED_ITEM_SOURCE)),
        zero_policy=ZeroPolicy(
            Disposition.MEASURED,
            "the amp is a sourced ratio scaled by declared fight facts; a "
            "zero means the ramp had no time or the target no bonus health, "
            "both of which the rule measured",
        ),
    )


def _opening_window_rule(source: ValueSource) -> BehaviorRule:
    return BehaviorRule(
        family=RuleFamily.DELTA_AMP,
        owner=source.owner,
        mechanic_id=f"{_mechanic_slug(source.owner)}.opening_window_amp",
        payload=DeltaAmpRule(
            pool=Pool.CERTIFIED_ONLY,
            activation=AbsoluteWindow(start=COMBAT_START, end=source.ref("buff_duration_seconds")),
            consumption=Persist(),
            magnitude=Fixed(source.ref("bonus_true_damage_ratio")),
            typing=_all_damage_typing(),
            bonus_typing=BonusTyping.TRUE,
            subject=Subject.HOLDER,
            lane_chain_rank=chain_rank(AmpChainSlot.OPENING_WINDOW),
        ),
        compilability=AMP_COMPILABILITY,
        receipt=source.receipt(declared=cached_source_receipt(source.owner, CACHED_RUNE_SOURCE)),
        zero_policy=ZeroPolicy(
            Disposition.MEASURED,
            "the bonus is a sourced ratio of the certified damage inside the "
            "window; a zero means nothing certified landed there, which the "
            "rule measured over the ledger",
        ),
    )


def _post_immobilize_rule(source: ValueSource) -> BehaviorRule:
    return BehaviorRule(
        family=RuleFamily.DELTA_AMP,
        owner=source.owner,
        mechanic_id=f"{_mechanic_slug(source.owner)}.command",
        payload=DeltaAmpRule(
            pool=Pool.ALL_EVENTS,
            activation=TriggerWindow(
                trigger=TriggerEvent.IMMOBILIZE,
                duration=source.ref("command_duration"),
                merge=WindowMerge.REFRESH,
                boundary=WindowBoundary.OPEN_CLOSED,
            ),
            consumption=Persist(),
            magnitude=Fixed(source.ref("command_damage_amp")),
            typing=_all_damage_typing(),
            bonus_typing=BonusTyping.SAME_AS_SOURCE,
            subject=Subject.ANY_ATTACKER,
            lane_chain_rank=chain_rank(AmpChainSlot.POST_IMMOBILIZE),
        ),
        compilability=AMP_COMPILABILITY,
        receipt=source.receipt(declared=cached_source_receipt(source.owner, CACHED_ITEM_SOURCE)),
        zero_policy=ZeroPolicy(
            Disposition.MEASURED,
            "the amp is a sourced ratio of the damage inside a window an "
            "authored immobilize opened; a zero means no immobilize was "
            "authored or nothing landed inside the window, and the walk over "
            "the ledger is what measured that",
        ),
    )


def _expose_weakness_rule(source: ValueSource) -> BehaviorRule:
    return BehaviorRule(
        family=RuleFamily.DELTA_AMP,
        owner=source.owner,
        mechanic_id=f"{_mechanic_slug(source.owner)}.expose_weakness",
        payload=DeltaAmpRule(
            pool=Pool.COARSE_ROW,
            activation=ExcludeTrigger(trigger=TriggerEvent.BASIC_ATTACK_HIT, isolation=Isolation.TRIGGER_SEQUENCE),
            consumption=Persist(),
            magnitude=MeleeRangedSplit(melee=source.ref("expose_weakness_melee"), ranged=source.ref("expose_weakness_ranged")),
            typing=_all_damage_typing(),
            bonus_typing=BonusTyping.SAME_AS_SOURCE,
            subject=Subject.ANY_ATTACKER,
            lane_chain_rank=chain_rank(AmpChainSlot.EXPOSE_WEAKNESS),
        ),
        compilability=AMP_COMPILABILITY,
        receipt=source.receipt(declared=cached_source_receipt(source.owner, CACHED_ITEM_SOURCE)),
        zero_policy=ZeroPolicy(
            Disposition.MEASURED,
            "the amp is a sourced ratio of the total left after the arming "
            "chain; a zero means the spellblade never procced or nothing "
            "landed after it, which the rule measured over the ledger",
        ),
    )


def _cinderbloom_rule(source: ValueSource) -> BehaviorRule:
    return BehaviorRule(
        family=RuleFamily.DELTA_AMP,
        owner=source.owner,
        mechanic_id=f"{_mechanic_slug(source.owner)}.cinderbloom",
        payload=DeltaAmpRule(
            pool=Pool.ALL_EVENTS,
            activation=LivePredicate(probe=Probe.TARGET_HEALTH_FRACTION, cmp=Comparison.LT, threshold=source.ref("health_threshold")),
            consumption=Persist(),
            magnitude=Fixed(DerivedValueRef("SUB", (source.ref("crit_multiplier"), MULTIPLIER_ORIGIN))),
            typing=_magic_and_true_typing(),
            bonus_typing=BonusTyping.SAME_AS_SOURCE,
            subject=Subject.HOLDER,
            lane_chain_rank=chain_rank(AmpChainSlot.CINDERBLOOM),
        ),
        compilability=AMP_COMPILABILITY,
        receipt=source.receipt(declared=cached_source_receipt(source.owner, CACHED_ITEM_SOURCE)),
        zero_policy=ZeroPolicy(
            Disposition.MEASURED,
            "the bonus is a sourced ratio of the magic and true damage that "
            "landed while the target was under the declared health "
            "threshold; a zero means the target never went low enough or "
            "nothing qualifying landed there, which the ordered ledger "
            "measured",
        ),
    )


def _magic_and_true_typing() -> Typing:
    return Typing(damage_classes=frozenset({DamageClass.MAGIC, DamageClass.TRUE}), attack_classes=frozenset(AttackClass))


def _compile_ally_delta_amp(source: ValueSource, entry: Mapping[str, Any]) -> tuple[BehaviorRule, ...]:
    rules: list[BehaviorRule] = []
    for slot, keys in ALLY_DELTA_AMP_SLOTS.items():
        missing = [key for key in keys if key not in entry]
        if len(missing) == len(keys):
            continue
        if missing:
            raise RuntimeError(
                f"ALLY_ITEM_EFFECTS[{source.owner!r}] declares the {slot.value} chain "
                f"slot and is missing {missing}; a partly-parsed amplifier is a "
                "registry defect, not an item that quietly amplifies nothing"
            )
        if slot is AmpChainSlot.EXPOSE_WEAKNESS:
            rules.append(_expose_weakness_rule(source))
            continue
        if slot is AmpChainSlot.POST_IMMOBILIZE:
            rules.append(_post_immobilize_rule(source))
            continue
        raise RuntimeError(
            f"ALLY_ITEM_EFFECTS[{source.owner!r}] is declared in the {slot.value} chain " "slot and no compiler builds that slot's rule yet"
        )
    return tuple(rules)


def _non_true_typing() -> Typing:
    return Typing(damage_classes=frozenset({DamageClass.MAGIC, DamageClass.PHYSICAL}), attack_classes=frozenset(AttackClass))


def _lasting_proc_amp_rule(source: ValueSource) -> BehaviorRule:
    return BehaviorRule(
        family=RuleFamily.DELTA_AMP,
        owner=source.owner,
        mechanic_id=f"{_mechanic_slug(source.owner)}.lasting_proc_amp",
        payload=DeltaAmpRule(
            pool=Pool.CERTIFIED_ONLY,
            activation=AfterTrigger(trigger=TriggerEvent.BASIC_ATTACK_HIT, strict=True),
            consumption=Persist(),
            magnitude=Fixed(source.ref("damage_amp_ratio")),
            typing=_non_true_typing(),
            bonus_typing=BonusTyping.SAME_AS_SOURCE,
            subject=Subject.HOLDER,
            lane_chain_rank=chain_rank(AmpChainSlot.LASTING_PROC_AMP),
        ),
        compilability=AMP_COMPILABILITY,
        receipt=source.receipt(declared=cached_source_receipt(source.owner, CACHED_RUNE_SOURCE)),
        zero_policy=ZeroPolicy(
            Disposition.MEASURED,
            "the amp is a sourced ratio of the certified non-true damage after "
            "the first proc; a zero means nothing qualifying landed after it, "
            "which the rule measured over the ledger",
        ),
    )


def _cached_health_gate(owner: str) -> Comparison:
    stated = str(rune_effects.cached_effects(owner).value("damage_amp_health_gate"))
    cached = CACHED_HEALTH_GATE_WORDS.get(stated)
    if cached is None:
        raise RuntimeError(
            f"RUNE_EFFECTS[{owner!r}] states the {stated!r} health gate, which "
            f"is not one of {sorted(CACHED_HEALTH_GATE_WORDS)} — wiki parse "
            "degraded or a gate no chain slot reads"
        )
    declared = TARGET_HEALTH_GATE_DIRECTIONS[owner]
    if cached is not declared:
        raise RuntimeError(
            f"RUNE_EFFECTS[{owner!r}] states a {stated!r} gate and this catalog "
            f"declares the {declared.value} one — wiki description reordered"
        )
    return declared


def _target_health_gate_rule(source: ValueSource) -> BehaviorRule:
    return BehaviorRule(
        family=RuleFamily.DELTA_AMP,
        owner=source.owner,
        mechanic_id=f"{_mechanic_slug(source.owner)}.target_health_gate",
        payload=DeltaAmpRule(
            pool=Pool.ALL_EVENTS,
            activation=LivePredicate(
                probe=Probe.TARGET_HEALTH_FRACTION, cmp=_cached_health_gate(source.owner), threshold=source.ref("damage_amp_health_ratio")
            ),
            consumption=Persist(),
            magnitude=Fixed(source.ref("damage_amp_ratio")),
            typing=_all_damage_typing(),
            bonus_typing=BonusTyping.SAME_AS_SOURCE,
            subject=Subject.HOLDER,
            lane_chain_rank=chain_rank(AmpChainSlot.TARGET_HEALTH_GATE),
        ),
        compilability=AMP_COMPILABILITY,
        receipt=source.receipt(declared=cached_source_receipt(source.owner, CACHED_RUNE_SOURCE)),
        zero_policy=ZeroPolicy(
            Disposition.MEASURED,
            "the bonus is a sourced ratio of the timestamped damage that "
            "landed while the target's health satisfied the declared gate; a "
            "zero means none did, which the ordered ledger measured",
        ),
    )


def _compile_rune_amp(source: ValueSource) -> tuple[BehaviorRule, ...]:
    slot = RUNE_AMP_SLOTS[source.owner]
    if slot is AmpChainSlot.OPENING_WINDOW:
        return (_opening_window_rule(source),)
    if slot is AmpChainSlot.LASTING_PROC_AMP:
        return (_lasting_proc_amp_rule(source),)
    if slot is AmpChainSlot.TARGET_HEALTH_GATE:
        return (_target_health_gate_rule(source),)
    raise RuntimeError(f"{source.label} is declared in the {slot.value} chain slot " "and no compiler builds that slot's rule yet")


def _compile_delta_amp(family: RuleFamily, source: ValueSource, entry: Mapping[str, Any]) -> tuple[BehaviorRule, ...]:
    del family
    rules: list[BehaviorRule] = []
    if source.registry == "RUNE_EFFECTS":
        rules.extend(_compile_rune_amp(source))
    elif source.registry == "ALLY_ITEM_EFFECTS":
        rules.extend(_compile_ally_delta_amp(source, entry))
    else:
        tag = str(entry.get("type"))
        if tag == "ability_damage_amp":
            rules.append(_ability_part_amp_rule(source))
        if tag == "basic_damage_amp":
            rules.append(_basic_part_amp_rule(source))
        if tag == "hypershot_amp":
            rules.append(_hypershot_rule(source))
        if tag == "magic_damage_amp":
            rules.append(_magic_part_amp_rule(source))
        if tag == "magic_true_crit":
            rules.append(_cinderbloom_rule(source))
        if tag == "damage_amp" or _declares_secondary(source.registry, entry, RuleFamily.DELTA_AMP):
            rules.append(_whole_total_rule(source, entry))
    for rule in rules:
        validate_rule(rule)
    return tuple(rules)


def _rate_reference(source: ValueSource, keys: str | tuple[str, str]) -> ValueRef | MeleeRangedSplit:
    if isinstance(keys, tuple):
        melee_key, ranged_key = keys
        return MeleeRangedSplit(melee=source.ref(melee_key), ranged=source.ref(ranged_key))
    return source.ref(keys)


def _formula_terms(source: ValueSource, schema: tuple[TermSchema, ...]) -> tuple[Term, ...]:
    terms: list[Term] = []
    for basis, keys in schema:
        if isinstance(keys, LevelSteppedKeys):
            coefficient = LevelSteppedRate(
                base=_rate_reference(source, keys.base),
                per_level=_rate_reference(source, keys.per_level),
                from_level=source.ref(keys.from_level_key),
            )
        elif isinstance(keys, LevelRampKeys):
            coefficient = LevelValueRef(source.registry, source.owner, keys.min_key, keys.max_key, keys.scale)
        elif isinstance(keys, tuple):
            melee_key, ranged_key = keys
            coefficient = MeleeRangedSplit(melee=source.ref(melee_key), ranged=source.ref(ranged_key))
        else:
            coefficient = source.ref(keys)
        terms.append(Term(coefficient=coefficient, basis=basis))
    return tuple(terms)


def _damage_formula(
    source: ValueSource,
    entry: Mapping[str, Any],
    schemas: Mapping[str, tuple[TermSchema, ...]],
    floors: Mapping[str, str],
    *,
    scaling: Scaling | None = None,
    damage_class: DamageClass | None = None,
    formula_name: str | None = None,
) -> DamageFormula:
    name = str(entry.get("formula")) if formula_name is None else formula_name
    schema = schemas.get(name)
    if schema is None:
        raise RuntimeError(
            f"{source.label} declares formula {name!r}, which no term "
            "schema describes; a new registry schema is a new entry in the "
            "table, never a silent zero"
        )
    floor_key = floors.get(name)
    return DamageFormula(
        terms=_formula_terms(source, schema),
        scaling=NoScaling() if scaling is None else scaling,
        floor=(AtLeast(source.ref(floor_key)) if floor_key is not None else NoFloor()),
        damage_class=(DamageClass(str(entry.get("damage_type"))) if damage_class is None else damage_class),
    )


def _on_hit_strike_rule(source: ValueSource, entry: Mapping[str, Any]) -> BehaviorRule:
    return BehaviorRule(
        family=RuleFamily.ON_HIT_STRIKE,
        owner=source.owner,
        mechanic_id=f"{_mechanic_slug(source.owner)}.on_hit",
        payload=OnHitStrikeRule(
            formula=_damage_formula(source, entry, ON_HIT_FORMULA_TERMS, ON_HIT_FORMULA_FLOORS),
            superseded_by_ability_proc=(entry.get("secondary_behavior") == PER_ABILITY_HIT_BEHAVIOR),
        ),
        compilability=Compilable(),
        receipt=source.receipt(declared=cached_source_receipt(source.owner, CACHED_ITEM_SOURCE)),
        zero_policy=ZeroPolicy(
            Disposition.MEASURED,
            "the strike is a sum of sourced shares of the holder's stats and "
            "the target's pools; a zero means every share resolved to zero, "
            "which the formula measured",
        ),
    )


def _compile_on_hit_strike(family: RuleFamily, source: ValueSource, entry: Mapping[str, Any]) -> tuple[BehaviorRule, ...]:
    del family
    rule = _on_hit_strike_rule(source, entry)
    validate_rule(rule)
    return (rule,)


DELIVERY_KEY = "secondary_delivery"


def _compile_secondary_target(family: RuleFamily, source: ValueSource, entry: Mapping[str, Any]) -> tuple[BehaviorRule, ...]:
    del family
    if DELIVERY_KEY not in entry:
        raise RuntimeError(
            f"{source.label} routes packets at a second subject and declares " f"no {DELIVERY_KEY!r}, so its rows have nothing to be called"
        )
    rule = BehaviorRule(
        family=RuleFamily.SECONDARY_TARGET,
        owner=source.owner,
        mechanic_id=f"{_mechanic_slug(source.owner)}.secondary_target",
        payload=SecondaryTargetRule(
            max_targets=source.ref("max_secondary_targets"),
            damage_share=source.ref("secondary_ad_ratio"),
            applies_on_hit=bool(entry.get("applies_on_hit", False)),
            delivery=SecondaryDelivery.for_tag(str(entry[DELIVERY_KEY])),
        ),
        compilability=Compilable(),
        receipt=source.receipt(declared=cached_source_receipt(source.owner, CACHED_ITEM_SOURCE)),
        zero_policy=ZeroPolicy(
            Disposition.MEASURED,
            "the bolts are a sourced share of the attack that fired them, "
            "priced over the roster's own event ledger; a zero means no extra "
            "target was in range, which the ledger measured",
        ),
    )
    validate_rule(rule)
    return (rule,)


def _schema_keys(source: ValueSource, entry: Mapping[str, Any]) -> frozenset[str]:
    if source.registry == "ITEM_EFFECTS":
        return item_effects.entry_schema_keys(source.owner)
    return frozenset(entry)


def _optional_ref(source: ValueSource, entry: Mapping[str, Any], key: str) -> ValueRef | None:
    return source.ref(key) if key in _schema_keys(source, entry) else None


def _sibling_refs(source: ValueSource, entry: Mapping[str, Any]) -> dict[str, ValueRef | None]:
    schema = _schema_keys(source, entry)
    refs: dict[str, ValueRef | None] = {}
    for group in SPELLBLADE_SIBLING_GROUPS:
        declared = any(key in schema for key in group)
        for key in group:
            refs[key] = source.ref(key) if declared else None
    return refs


def _group_refs(source: ValueSource, entry: Mapping[str, Any], keys: Sequence[str]) -> tuple[ValueRef, ...] | None:
    schema = _schema_keys(source, entry)
    if not any(key in schema for key in keys):
        return None
    return tuple(source.ref(key) for key in keys)


def _cooldown_proc_rule(source: ValueSource, entry: Mapping[str, Any]) -> BehaviorRule:
    trigger = ProcTrigger(str(entry.get(PROC_TRIGGER_KEY, DEFAULT_PROC_TRIGGER.value)))
    charged = (
        ChargedSplash(charges=source.ref(CHARGE_COUNT_KEY), single_target_multiplier=source.ref(SINGLE_TARGET_MULTIPLIER_KEY))
        if str(entry.get("formula")) == CHARGED_FORMULA
        else None
    )
    threshold_refs = tuple(source.ref(key) for key in THRESHOLD_KEYS) if trigger is ProcTrigger.DAMAGE_THRESHOLD else None
    stack_refs = _group_refs(source, entry, STACK_GATE_KEYS)
    shield_refs = _group_refs(source, entry, SELF_SHIELD_KEYS)
    return BehaviorRule(
        family=RuleFamily.CAST_PROC,
        owner=source.owner,
        mechanic_id=f"{_mechanic_slug(source.owner)}.proc",
        payload=CooldownProcRule(
            formula=_damage_formula(
                source,
                entry,
                CAST_PROC_FORMULA_TERMS,
                {},
                scaling=(TimesValue(charged.single_target_multiplier) if charged is not None else None),
            ),
            cooldown=source.ref(COOLDOWN_KEY),
            trigger=trigger,
            repeat_on_cooldown=bool(entry.get(REPEAT_ON_COOLDOWN_KEY, True)),
            is_ability_damage=bool(entry.get(IS_ABILITY_DAMAGE_KEY, False)),
            basic_damage=bool(entry.get(BASIC_DAMAGE_KEY, False)),
            late_phase=str(entry.get("type")) in LATE_PHASE_TAGS,
            threshold=(DamageThreshold(*threshold_refs) if threshold_refs is not None else None),
            attack_cooldown_refund=(source.ref(ATTACK_REFUND_KEY) if entry.get(ATTACK_REFUND_FLAG) else None),
            charged=charged,
            stacks=StackGate(*stack_refs) if stack_refs is not None else None,
            self_shield=(SelfShield(*shield_refs, stacking=ShieldStacking.ADDITIVE) if shield_refs is not None else None),
        ),
        compilability=(COMPILED_KERNEL_CANNOT_SELF_SHIELD if shield_refs is not None else Compilable()),
        receipt=source.receipt(declared=cached_source_receipt(source.owner, CACHED_ITEM_SOURCE)),
        zero_policy=ZeroPolicy(
            Disposition.MEASURED,
            "the proc is a sum of sourced shares priced once per arming; a "
            "zero means the trigger never armed or every share resolved to "
            "zero, both of which the rule measured",
        ),
    )


def _ultimate_proc_rule(source: ValueSource, entry: Mapping[str, Any]) -> BehaviorRule:
    return BehaviorRule(
        family=RuleFamily.CAST_PROC,
        owner=source.owner,
        mechanic_id=f"{_mechanic_slug(source.owner)}.ultimate_proc",
        payload=UltimateProcRule(
            formula=_damage_formula(source, entry, CAST_PROC_FORMULA_TERMS, {}),
            duration=source.ref(DURATION_KEY),
            mr_reduction=_optional_ref(source, entry, MR_REDUCTION_KEY),
        ),
        compilability=Compilable(),
        receipt=source.receipt(declared=cached_source_receipt(source.owner, CACHED_ITEM_SOURCE)),
        zero_policy=ZeroPolicy(
            Disposition.MEASURED,
            "the ultimate proc is a sum of sourced shares spread over its "
            "declared window; a zero means the rotation cast no ultimate, "
            "which the rotation walk measured",
        ),
    )


def _empowered_hit_rule(source: ValueSource, entry: Mapping[str, Any]) -> BehaviorRule:
    energized = _group_refs(source, entry, ENERGIZED_KEYS)
    lethality = _group_refs(source, entry, TEMPORARY_LETHALITY_KEYS)
    chain = _group_refs(source, entry, CHAIN_TARGET_KEYS)
    return BehaviorRule(
        family=RuleFamily.CHARGED_STRIKE,
        owner=source.owner,
        mechanic_id=f"{_mechanic_slug(source.owner)}.empowered_hit",
        payload=EmpoweredHitRule(
            formula=_damage_formula(source, entry, CHARGED_STRIKE_FORMULA_TERMS, {}),
            max_procs=(source.ref(EMPOWERED_AUTO_COUNT_KEY) if entry.get(USES_EMPOWERED_AUTO_COUNT) else FIRES_ONCE),
            basic_damage=bool(entry.get(BASIC_DAMAGE_KEY, False)),
            energized=(
                EnergizedCharge(*energized, abilities_also_charge=bool(entry.get(ENERGIZED_ABILITY_FLAG, False)))
                if energized is not None
                else None
            ),
            temporary_lethality=(TemporaryLethality(*lethality) if lethality is not None else None),
            chain_targets=ChainTargets(*chain) if chain is not None else None,
        ),
        compilability=Compilable(),
        receipt=source.receipt(declared=cached_source_receipt(source.owner, CACHED_ITEM_SOURCE)),
        zero_policy=ZeroPolicy(
            Disposition.MEASURED,
            "the empowered hit is a sum of sourced shares priced once per "
            "charge spent; a zero means the fight spent no charge or every "
            "share resolved to zero, both of which the rule measured",
        ),
    )


def _repeating_strike_rule(source: ValueSource, entry: Mapping[str, Any]) -> BehaviorRule:
    scaling = TimesMissingHealth(source.ref(MISSING_HEALTH_BONUS_KEY)) if MISSING_HEALTH_BONUS_KEY in _schema_keys(source, entry) else None
    return BehaviorRule(
        family=RuleFamily.CHARGED_STRIKE,
        owner=source.owner,
        mechanic_id=f"{_mechanic_slug(source.owner)}.repeating_strike",
        payload=RepeatingStrikeRule(
            formula=_damage_formula(source, entry, CHARGED_STRIKE_FORMULA_TERMS, {}, scaling=scaling),
            hits_required=source.ref(HITS_REQUIRED_KEY),
            basic_damage=bool(entry.get(BASIC_DAMAGE_KEY, False)),
        ),
        compilability=Compilable(),
        receipt=source.receipt(declared=cached_source_receipt(source.owner, CACHED_ITEM_SOURCE)),
        zero_policy=ZeroPolicy(
            Disposition.MEASURED,
            "the strike is a sum of sourced shares priced every declared "
            "number of on-hit applications; a zero means the fight landed "
            "fewer, which the swing schedule measured",
        ),
    )


def _shaped_charge_rule(source: ValueSource, entry: Mapping[str, Any]) -> BehaviorRule:
    return BehaviorRule(
        family=RuleFamily.CHARGED_STRIKE,
        owner=source.owner,
        mechanic_id=f"{_mechanic_slug(source.owner)}.shaped_charge",
        payload=ShapedChargeRule(
            formula=_damage_formula(
                source, entry, CHARGED_STRIKE_FORMULA_TERMS, {}, damage_class=DamageClass.TRUE, formula_name=SHAPED_CHARGE_FORMULA
            ),
            cooldown=source.ref(COOLDOWN_KEY),
        ),
        compilability=Compilable(),
        receipt=source.receipt(declared=cached_source_receipt(source.owner, CACHED_ITEM_SOURCE)),
        zero_policy=ZeroPolicy(
            Disposition.MEASURED,
            "the charge is a sum of sourced shares of the holder's lethality; "
            "a zero means the rotation armed none, which the cast walk "
            "measured",
        ),
    )


def _empowered_auto_buff_rule(source: ValueSource, entry: Mapping[str, Any]) -> BehaviorRule:
    del entry
    references = tuple(source.ref(key) for key in EMPOWERED_AUTO_BUFF_KEYS)
    return BehaviorRule(
        family=RuleFamily.CHARGED_STRIKE,
        owner=source.owner,
        mechanic_id=f"{_mechanic_slug(source.owner)}.empowered_autos",
        payload=EmpoweredAutoBuffRule(*references),
        compilability=Compilable(),
        receipt=source.receipt(declared=cached_source_receipt(source.owner, CACHED_ITEM_SOURCE)),
        zero_policy=ZeroPolicy(
            Disposition.STRUCTURAL_ZERO,
            "the window deals no damage of its own; it changes how the " "holder's own attacks land, and the attacks carry the number",
        ),
    )


_CHARGED_STRIKE_RULES: Mapping[str, Any] = {
    EMPOWERED_HIT_TAG: _empowered_hit_rule,
    REPEATING_STRIKE_TAG: _repeating_strike_rule,
    SHAPED_CHARGE_TAG: _shaped_charge_rule,
    EMPOWERED_AUTO_BUFF_TAG: _empowered_auto_buff_rule,
}


class SwingScheduleSchema(NamedTuple):

    stack_keys: tuple[str, str, str] | None
    window_keys: tuple[str, str, str, str, str] | None
    schedules_single_rotation: bool


SWING_SCHEDULES: Mapping[str, SwingScheduleSchema] = {
    "seething_attack_speed_per_stack": SwingScheduleSchema(
        ("seething_attack_speed_per_stack", "seething_max_stacks", "seething_duration"), None, False
    ),
    "attack_refund_base": SwingScheduleSchema(
        None, ("bonus_attack_speed_percent", "duration", "cooldown", "attack_refund_base", "attack_refund_crit"), True
    ),
}


def _swing_group_refs(source: ValueSource, schema: frozenset[str], keys: Sequence[str] | None) -> tuple[ValueRef, ...] | None:
    if keys is None:
        return None
    missing = sorted(key for key in keys if key not in schema)
    if missing:
        raise RuntimeError(
            f"{source.label} carries the swing-rate group {keys[0]!r} "
            f"and is missing {missing}; a schedule is claimed whole or not at "
            "all, because half of one re-rates the attack stream with a "
            "number nobody sourced"
        )
    return tuple(source.ref(key) for key in keys)


def _swing_schedule_rules(source: ValueSource, entry: Mapping[str, Any]) -> list[BehaviorRule]:
    keys = _schema_keys(source, entry)
    rules: list[BehaviorRule] = []
    for signature, spec in SWING_SCHEDULES.items():
        if signature not in keys:
            continue
        stacks = _swing_group_refs(source, keys, spec.stack_keys)
        window = _swing_group_refs(source, keys, spec.window_keys)
        rules.append(
            BehaviorRule(
                family=RuleFamily.CHARGED_STRIKE,
                owner=source.owner,
                mechanic_id=f"{_mechanic_slug(source.owner)}.swing_rate",
                payload=SwingScheduleRule(
                    decaying_stacks=(None if stacks is None else DecayingAttackStacks(*stacks)),
                    refunded_window=(None if window is None else RefundedAttackWindow(*window)),
                    schedules_single_rotation=spec.schedules_single_rotation,
                ),
                compilability=Compilable(),
                receipt=source.receipt(declared=cached_source_receipt(source.owner, CACHED_ITEM_SOURCE)),
                zero_policy=ZeroPolicy(
                    Disposition.STRUCTURAL_ZERO,
                    "the schedule deals no damage of its own; it re-rates the "
                    "holder's own attack stream, and the attacks carry the "
                    "number",
                ),
            )
        )
    return rules


def _compile_charged_strike(family: RuleFamily, source: ValueSource, entry: Mapping[str, Any]) -> tuple[BehaviorRule, ...]:
    del family
    rules: list[BehaviorRule] = []
    shape = _CHARGED_STRIKE_RULES.get(str(entry.get("type")))
    if shape is not None:
        rules.append(shape(source, entry))
    rules.extend(_swing_schedule_rules(source, entry))
    if not rules:
        raise RuntimeError(
            f"{source.label} is claimed by the charged-strike family and "
            "carries neither one of its tags nor a swing-rate key group; a "
            "charged strike that strikes nothing is a parse that failed"
        )
    for rule in rules:
        validate_rule(rule)
    return tuple(rules)


def _compile_cast_proc(family: RuleFamily, source: ValueSource, entry: Mapping[str, Any]) -> tuple[BehaviorRule, ...]:
    del family
    tag = str(entry.get("type"))
    if tag == ULTIMATE_PROC_TAG:
        rule = _ultimate_proc_rule(source, entry)
    else:
        rule = _cooldown_proc_rule(source, entry)
    validate_rule(rule)
    return (rule,)


def _compile_spellblade(family: RuleFamily, source: ValueSource, entry: Mapping[str, Any]) -> tuple[BehaviorRule, ...]:
    del family
    siblings = _sibling_refs(source, entry)
    rule = BehaviorRule(
        family=RuleFamily.SPELLBLADE,
        owner=source.owner,
        mechanic_id=f"{_mechanic_slug(source.owner)}.spellblade",
        payload=SpellbladeRule(
            formula=_damage_formula(source, entry, SPELLBLADE_FORMULA_TERMS, {}),
            cooldown=source.ref(COOLDOWN_KEY),
            weave_delay=source.ref(WEAVE_DELAY_KEY),
            double_on_hit=bool(entry.get(DOUBLE_ON_HIT_KEY, False)),
            bonus_attack_speed_percent=siblings["bonus_attack_speed_percent"],
            mana_restore_base_ad_ratio=siblings["mana_restore_base_ad_ratio"],
            mana_restore_crit_ratio=siblings["mana_restore_crit_ratio"],
            self_heal_ap_ratio=siblings["self_heal_ap_ratio"],
            self_heal_bonus_health_ratio=siblings["self_heal_bonus_health_ratio"],
        ),
        compilability=Compilable(),
        receipt=source.receipt(declared=cached_source_receipt(source.owner, CACHED_ITEM_SOURCE)),
        zero_policy=ZeroPolicy(
            Disposition.MEASURED,
            "the empowered attack is a sum of sourced shares of the holder's "
            "stats; a zero means every share resolved to zero, which the "
            "formula measured",
        ),
    )
    validate_rule(rule)
    return (rule,)


def _compile_periodic(family: RuleFamily, source: ValueSource, entry: Mapping[str, Any]) -> tuple[BehaviorRule, ...]:
    del family
    tag = str(entry.get("type"))
    cadence, interval_key = PERIODIC_CADENCE_TAGS[tag]
    rule = BehaviorRule(
        family=RuleFamily.PERIODIC,
        owner=source.owner,
        mechanic_id=f"{_mechanic_slug(source.owner)}.{cadence.value}",
        payload=PeriodicRule(
            formula=_damage_formula(source, entry, PERIODIC_FORMULA_TERMS, {}),
            cadence=cadence,
            interval=source.ref(interval_key),
            duration=(source.ref(BURN_DURATION_KEY) if cadence is PeriodicCadence.REFRESHED_BURN else None),
            aoe_range_units=_optional_ref(source, entry, AOE_RANGE_KEY),
            self_heal_share=_optional_ref(source, entry, SELF_HEAL_SHARE_KEY),
        ),
        compilability=Compilable(),
        receipt=source.receipt(declared=cached_source_receipt(source.owner, CACHED_ITEM_SOURCE)),
        zero_policy=ZeroPolicy(
            Disposition.MEASURED,
            "the tick is a sum of sourced shares priced over the clock the "
            "cadence declares; a zero means the fight was too short to hold a "
            "tick or every share resolved to zero, both of which the rule "
            "measured",
        ),
    )
    validate_rule(rule)
    return (rule,)


def _compile_active_cast(family: RuleFamily, source: ValueSource, entry: Mapping[str, Any]) -> tuple[BehaviorRule, ...]:
    del family
    rule = BehaviorRule(
        family=RuleFamily.ACTIVE_CAST,
        owner=source.owner,
        mechanic_id=f"{_mechanic_slug(source.owner)}.active",
        payload=ActiveCastRule(
            formula=_damage_formula(source, entry, ACTIVE_FORMULA_TERMS, {}),
            cooldown=source.ref(COOLDOWN_KEY),
            lifesteal_effectiveness=_optional_ref(source, entry, LIFESTEAL_EFFECTIVENESS_KEY),
        ),
        compilability=Compilable(),
        receipt=source.receipt(declared=cached_source_receipt(source.owner, CACHED_ITEM_SOURCE)),
        zero_policy=ZeroPolicy(
            Disposition.MEASURED,
            "the active is a sum of sourced shares of the holder's stats; a "
            "zero means every share resolved to zero, which the formula "
            "measured",
        ),
    )
    validate_rule(rule)
    return (rule,)


def _carve_rule(source: ValueSource) -> BehaviorRule:
    return BehaviorRule(
        family=RuleFamily.RESISTANCE_SHRED,
        owner=source.owner,
        mechanic_id=f"{_mechanic_slug(source.owner)}.armor_reduction",
        payload=ResistanceShredRule(
            resistance=Resistance.ARMOR,
            ramp=StackRamp(
                per_stack=source.ref("reduction_per_stack"),
                max_stacks=source.ref("max_stacks"),
                accrual=TriggerEvent.BASIC_ATTACK_HIT,
                leading_stacks=ASSUMED_CARVE_LEADING_ABILITY_HITS,
                model=RampModel.CESARO_APPROX,
            ),
            typing=Typing(damage_classes=frozenset({DamageClass.PHYSICAL}), attack_classes=frozenset(AttackClass)),
            subject=Subject.TARGET,
        ),
        compilability=Compilable(),
        receipt=source.receipt(declared=cached_source_receipt(source.owner, CACHED_ITEM_SOURCE)),
        zero_policy=ZeroPolicy(
            Disposition.MEASURED,
            "the reduction is a sourced per-stack ratio averaged over the "
            "fight's own hit count; a zero means the fight landed no hits, "
            "which the rule measured",
        ),
    )


def _vile_decay_rule(source: ValueSource) -> BehaviorRule:
    return BehaviorRule(
        family=RuleFamily.RESISTANCE_SHRED,
        owner=source.owner,
        mechanic_id=f"{_mechanic_slug(source.owner)}.mr_reduction",
        payload=ResistanceShredRule(
            resistance=Resistance.MAGIC_RESIST,
            ramp=StackRamp(
                per_stack=source.ref("mr_reduction_per_stack"),
                max_stacks=source.ref("max_stacks"),
                accrual=TriggerEvent.ABILITY_HIT,
                leading_stacks=NO_LEADING_STACKS,
                model=RampModel.EXACT,
            ),
            typing=Typing(damage_classes=frozenset({DamageClass.MAGIC}), attack_classes=frozenset({AttackClass.ABILITY})),
            subject=Subject.TARGET,
        ),
        compilability=Compilable(),
        receipt=source.receipt(declared=cached_source_receipt(source.owner, CACHED_ITEM_SOURCE)),
        zero_policy=ZeroPolicy(
            Disposition.MEASURED,
            "the reduction is a sourced per-stack ratio at the stack count the "
            "rotation applied; a zero means no magic ability landed, which the "
            "rotation walk measured",
        ),
    )


def _compile_resistance_shred(family: RuleFamily, source: ValueSource, entry: Mapping[str, Any]) -> tuple[BehaviorRule, ...]:
    del family
    tag = str(entry.get("type"))
    rules: list[BehaviorRule] = []
    if tag == "armor_reduction":
        rules.append(_carve_rule(source))
    if tag == "mr_reduction_stacking":
        rules.append(_vile_decay_rule(source))
    if not rules:
        raise RuntimeError(
            f"{source.label} carries tag {tag!r} in the resistance-shred "
            "family and no compiler builds a rule for it; a shred with no "
            "declaration is an item that quietly cuts nothing"
        )
    for rule in rules:
        validate_rule(rule)
    return tuple(rules)


FORCED_CRIT_HEAL_KEYS: tuple[str, ...] = (
    "heal_base_ad_ratio",
    "heal_base_ad_ratio_ranged",
    "heal_missing_health_ratio",
    "temporary_health_duration",
)

CRIT_DAMAGE_BONUS_KEY = "bonus_crit_damage"
COOLDOWN_REFUND_KEY = "cd_refund_percent"
FORCED_CRIT_RATIO_KEY = "reduced_crit_ratio"

CRIT_PROFILE_KEYS: frozenset[str] = frozenset({CRIT_DAMAGE_BONUS_KEY, COOLDOWN_REFUND_KEY, FORCED_CRIT_RATIO_KEY})


def _crit_damage_bonus_rule(source: ValueSource) -> BehaviorRule:
    return BehaviorRule(
        family=RuleFamily.CRIT_PROFILE,
        owner=source.owner,
        mechanic_id=f"{_mechanic_slug(source.owner)}.crit_damage_bonus",
        payload=CritDamageBonusRule(bonus=source.ref(CRIT_DAMAGE_BONUS_KEY), typing=_all_damage_typing(), subject=Subject.HOLDER),
        compilability=Compilable(),
        receipt=source.receipt(declared=cached_source_receipt(source.owner, CACHED_ITEM_SOURCE)),
        zero_policy=ZeroPolicy(
            Disposition.MEASURED,
            "the bonus is a sourced fraction added to the crit multiplier; a "
            "zero would be the registry stating the item adds nothing, which "
            "the rule read rather than assumed",
        ),
    )


def _attack_cooldown_refund_rule(source: ValueSource) -> BehaviorRule:
    return BehaviorRule(
        family=RuleFamily.CRIT_PROFILE,
        owner=source.owner,
        mechanic_id=f"{_mechanic_slug(source.owner)}.cooldown_refund",
        payload=AttackCooldownRefundRule(
            refund_fraction=source.ref(COOLDOWN_REFUND_KEY), trigger=TriggerEvent.BASIC_ATTACK_HIT, subject=Subject.HOLDER
        ),
        compilability=Compilable(),
        receipt=source.receipt(declared=cached_source_receipt(source.owner, CACHED_ITEM_SOURCE)),
        zero_policy=ZeroPolicy(
            Disposition.MEASURED,
            "the refund is a sourced fraction of the remaining cooldown per "
            "attack; a zero means the registry states no refund, which the "
            "rule read",
        ),
    )


def _forced_crit_heal(source: ValueSource, entry: Mapping[str, Any]) -> Any:
    schema = _schema_keys(source, entry)
    if not any(key in schema for key in FORCED_CRIT_HEAL_KEYS):
        return None
    return ForcedCritHeal(
        base_ad_ratio=source.ref("heal_base_ad_ratio"),
        base_ad_ratio_ranged=source.ref("heal_base_ad_ratio_ranged"),
        missing_health_ratio=source.ref("heal_missing_health_ratio"),
        temporary_health_duration=source.ref("temporary_health_duration"),
    )


def _forced_crit_rule(source: ValueSource, entry: Mapping[str, Any]) -> BehaviorRule:
    return BehaviorRule(
        family=RuleFamily.CRIT_PROFILE,
        owner=source.owner,
        mechanic_id=f"{_mechanic_slug(source.owner)}.forced_crit",
        payload=ForcedCritRule(
            occurrence=CritOccurrence.FIRST_ATTACK,
            reduced_ratio=source.ref(FORCED_CRIT_RATIO_KEY),
            cooldown=source.ref(COOLDOWN_KEY),
            heal=_forced_crit_heal(source, entry),
            typing=Typing(damage_classes=frozenset(DamageClass), attack_classes=frozenset({AttackClass.BASIC_ATTACK})),
            subject=Subject.HOLDER,
        ),
        compilability=Compilable(),
        receipt=source.receipt(declared=cached_source_receipt(source.owner, CACHED_ITEM_SOURCE)),
        zero_policy=ZeroPolicy(
            Disposition.MEASURED,
            "the forced strike pays a sourced fraction of a full critical "
            "strike; a zero means the registry states the strike does not "
            "crit, which the rule read rather than defaulted",
        ),
    )


def _compile_crit_profile(family: RuleFamily, source: ValueSource, entry: Mapping[str, Any]) -> tuple[BehaviorRule, ...]:
    del family
    schema = _schema_keys(source, entry)
    rules: list[BehaviorRule] = []
    if CRIT_DAMAGE_BONUS_KEY in schema:
        rules.append(_crit_damage_bonus_rule(source))
    if COOLDOWN_REFUND_KEY in schema:
        rules.append(_attack_cooldown_refund_rule(source))
    if FORCED_CRIT_RATIO_KEY in schema:
        rules.append(_forced_crit_rule(source, entry))
    if not rules:
        raise RuntimeError(
            f"{source.label} is tagged into the crit-profile family and "
            f"carries none of {sorted(CRIT_PROFILE_KEYS)}; a crit modifier that "
            "modifies nothing is a parse that failed, not an item with no "
            "behaviour"
        )
    for rule in rules:
        validate_rule(rule)
    return tuple(rules)


EXECUTE_THRESHOLD_KEY = "threshold"
SHIELD_BYPASS_KEYS = ("shield_reduction_melee", "shield_reduction_ranged")
VENOM_DURATION_KEY = "venom_duration"


def _execute_rule(source: ValueSource) -> BehaviorRule:
    return BehaviorRule(
        family=RuleFamily.DAMAGE_ROUTING,
        owner=source.owner,
        mechanic_id=f"{_mechanic_slug(source.owner)}.execute",
        payload=ExecuteRule(threshold=source.ref(EXECUTE_THRESHOLD_KEY), typing=_all_damage_typing(), subject=Subject.TARGET),
        compilability=Compilable(),
        receipt=source.receipt(declared=cached_source_receipt(source.owner, CACHED_ITEM_SOURCE)),
        zero_policy=ZeroPolicy(
            Disposition.MEASURED,
            "the threshold is a sourced share of the target's maximum health; "
            "a zero would be the registry stating nothing is ever executed, "
            "which the rule read rather than assumed",
        ),
    )


def _shield_bypass_rule(source: ValueSource) -> BehaviorRule:
    melee_key, ranged_key = SHIELD_BYPASS_KEYS
    return BehaviorRule(
        family=RuleFamily.DAMAGE_ROUTING,
        owner=source.owner,
        mechanic_id=f"{_mechanic_slug(source.owner)}.shield_bypass",
        payload=ShieldBypassRule(
            fraction=MeleeRangedSplit(melee=source.ref(melee_key), ranged=source.ref(ranged_key)),
            duration=source.ref(VENOM_DURATION_KEY),
            trigger=TriggerEvent.CHAMPION_DAMAGE,
            typing=_all_damage_typing(),
            subject=Subject.TARGET,
        ),
        compilability=Compilable(),
        receipt=source.receipt(declared=cached_source_receipt(source.owner, CACHED_ITEM_SOURCE)),
        zero_policy=ZeroPolicy(
            Disposition.MEASURED,
            "the bypassed share is a sourced fraction of the shielding the "
            "target holds; a zero means the registry states no shielding is "
            "bypassed, which the rule read",
        ),
    )


def _compile_damage_routing(family: RuleFamily, source: ValueSource, entry: Mapping[str, Any]) -> tuple[BehaviorRule, ...]:
    tag = str(entry.get("type"))
    rules: list[BehaviorRule] = []
    if tag == "execute":
        rules.append(_execute_rule(source))
    if tag == "shield_reduction":
        rules.append(_shield_bypass_rule(source))
    rules.extend(_compile_defense(family, source, entry))
    if not rules:
        raise RuntimeError(
            f"{source.label} is offered to the damage-routing compiler "
            f"carrying tag {tag!r} and no routing signature key; a routing rule "
            "that routes nothing is a parse that failed"
        )
    for rule in rules:
        validate_rule(rule)
    return tuple(rules)


SUSTAIN_STAT_KEYS: Mapping[str, SustainStat] = {
    "lifesteal_percent": SustainStat.LIFESTEAL_PERCENT,
    "stat_override_omnivamp_percent": SustainStat.OMNIVAMP_PERCENT,
}


class SaturatingGrantSchema(NamedTuple):

    stat: SustainStat
    ranged_key: str
    per_second_key: str
    maximum_key: str


SATURATING_SUSTAIN_STATS: Mapping[str, SaturatingGrantSchema] = {
    "max_stack_omnivamp": SaturatingGrantSchema(SustainStat.OMNIVAMP_PERCENT, "max_stack_omnivamp_ranged", "amp_per_second", "amp_max")
}

STAT_OVERRIDE_PREFIX = "stat_override_"

ON_HIT_HEAL_KEY = "health_per_on_hit"

POST_MITIGATION_HEAL_KEYS = ("direct_heal_post_mitigation_ratio", "direct_heal_aoe_effectiveness")

RESOURCE_DRAIN_KEYS = (
    "drain_restoration_per_second",
    "drain_combat_restoration_per_second",
    "drain_combat_duration",
    "drain_health_conversion",
    "drain_tick_interval",
)

MANA_SPENT_HEAL_KEYS = (
    "mana_spent_heal_ratio",
    "mana_spent_heal_cap_per_cast",
    "mana_spent_heal_cap_per_second",
    "damage_taken_to_mana_ratio",
)

BELOW_HALF_HEALING_KEY = "health_state_healing_multiplier_below_half"

REGENERATION_KEYS = (
    "enduring_focus_total_melee",
    "enduring_focus_total_reduced",
    "enduring_focus_duration",
    "enduring_focus_missing_health_cap",
    "health_regen_tick_interval",
)

_SOURCED_HEAL_ZERO = ZeroPolicy(
    Disposition.MEASURED,
    "every share is a sourced registry number; a zero means the registry "
    "states the mechanic restores nothing, which the rule read rather than "
    "defaulted",
)


def _sustain_rule(source: ValueSource, mechanic: str, payload: Any) -> BehaviorRule:
    return BehaviorRule(
        family=RuleFamily.SUSTAIN,
        owner=source.owner,
        mechanic_id=f"{_mechanic_slug(source.owner)}.{mechanic}",
        payload=payload,
        compilability=LEDGER_UNSTAGEABLE_SUSTAIN.get(type(payload), Compilable()),
        receipt=source.receipt(declared=cached_source_receipt(source.owner, CACHED_ITEM_SOURCE)),
        zero_policy=_SOURCED_HEAL_ZERO,
    )


def _sustain_stat_rules(source: ValueSource, schema: frozenset[str]) -> list[BehaviorRule]:
    return [
        _sustain_rule(
            source,
            f"{stat.value}_grant",
            SustainStatRule(
                stat=stat,
                percent=source.ref(key),
                overrides_cached_stat=key.startswith(STAT_OVERRIDE_PREFIX),
                arms_at=None,
                subject=Subject.HOLDER,
            ),
        )
        for key, stat in SUSTAIN_STAT_KEYS.items()
        if key in schema
    ]


def _saturating_stat_rules(source: ValueSource, schema: frozenset[str]) -> list[BehaviorRule]:
    rules: list[BehaviorRule] = []
    for key, spec in SATURATING_SUSTAIN_STATS.items():
        if key not in schema:
            continue
        missing = sorted(named for named in (spec.ranged_key, spec.per_second_key, spec.maximum_key) if named not in schema)
        if missing:
            raise RuntimeError(
                f"{source.label} carries the saturating grant {key!r} and "
                f"is missing {missing}; the grant and the ramp that arms it are "
                "claimed together, because a grant nothing arms would be paid "
                "from the first tick"
            )
        rules.append(
            _sustain_rule(
                source,
                f"{spec.stat.value}_on_saturation",
                SustainStatRule(
                    stat=spec.stat,
                    percent=MeleeRangedSplit(melee=source.ref(key), ranged=source.ref(spec.ranged_key)),
                    overrides_cached_stat=False,
                    arms_at=RampSaturation(per_second=source.ref(spec.per_second_key), maximum=source.ref(spec.maximum_key)),
                    subject=Subject.HOLDER,
                ),
            )
        )
    return rules


SUSTAIN_DECLARED_ELSEWHERE: Mapping[str, str] = {
    "slay_omnivamp_per_takedown": (
        "declared as the stacked omnivamp grant of the stat-derivation "
        "family, whose per-stack shape carries both of Slay's ceilings; a "
        "takedown is not pre-fight-projectable, so the stacks arrive as the "
        "bounded ``slay_stacks`` scenario control rather than from a sustain "
        "formula resolving them"
    )
}


def _compile_sustain(family: RuleFamily, source: ValueSource, entry: Mapping[str, Any]) -> tuple[BehaviorRule, ...]:
    schema = _schema_keys(source, entry)
    rules = _sustain_rule_list(source, schema)
    rules.extend(_compile_defense(family, source, entry))
    if not rules and not any(key in schema for key in SUSTAIN_DECLARED_ELSEWHERE):
        raise RuntimeError(
            f"{source.label} is tagged into the sustain family and "
            "carries none of its signature keys; sustain that restores nothing "
            "is a parse that failed, not an item with no behaviour"
        )
    for rule in rules:
        validate_rule(rule)
    return tuple(rules)


def _sustain_rule_list(source: ValueSource, schema: frozenset[str]) -> list[BehaviorRule]:
    rules = _sustain_stat_rules(source, schema)
    rules.extend(_saturating_stat_rules(source, schema))
    if ON_HIT_HEAL_KEY in schema:
        rules.append(
            _sustain_rule(
                source,
                "on_hit_heal",
                OnHitHealRule(amount=source.ref(ON_HIT_HEAL_KEY), trigger=TriggerEvent.BASIC_ATTACK_HIT, subject=Subject.HOLDER),
            )
        )
    if POST_MITIGATION_HEAL_KEYS[0] in schema:
        ratio, area = (source.ref(key) for key in POST_MITIGATION_HEAL_KEYS)
        rules.append(
            _sustain_rule(
                source, "post_mitigation_heal", PostMitigationHealRule(ratio=ratio, area_effectiveness=area, subject=Subject.HOLDER)
            )
        )
    if RESOURCE_DRAIN_KEYS[0] in schema:
        rate, combat_rate, window, conversion, tick = (source.ref(key) for key in RESOURCE_DRAIN_KEYS)
        rules.append(
            _sustain_rule(
                source,
                "resource_drain",
                ResourceDrainRule(
                    restoration_per_second=rate,
                    combat_restoration_per_second=combat_rate,
                    combat_window=window,
                    health_conversion=conversion,
                    tick_interval=tick,
                    subject=Subject.HOLDER,
                ),
            )
        )
    if MANA_SPENT_HEAL_KEYS[0] in schema:
        heal, per_cast, per_second, taken = (source.ref(key) for key in MANA_SPENT_HEAL_KEYS)
        rules.append(
            _sustain_rule(
                source,
                "mana_spent_heal",
                ManaSpentHealRule(
                    heal_ratio=heal,
                    cap_per_cast=per_cast,
                    cap_per_second=per_second,
                    damage_taken_to_mana_ratio=taken,
                    subject=Subject.HOLDER,
                ),
            )
        )
    if REGENERATION_KEYS[0] in schema:
        melee, reduced, duration, cap, tick = (source.ref(key) for key in REGENERATION_KEYS)
        rules.append(
            _sustain_rule(
                source,
                "regeneration_window",
                RegenerationRule(
                    total_melee=melee,
                    total_reduced=reduced,
                    duration=duration,
                    missing_health_cap=cap,
                    tick_interval=tick,
                    subject=Subject.HOLDER,
                ),
            )
        )
    if BELOW_HALF_HEALING_KEY in schema:
        rules.append(
            _sustain_rule(
                source, "below_half_healing", BelowHalfHealingRule(bonus=source.ref(BELOW_HALF_HEALING_KEY), subject=Subject.HOLDER)
            )
        )
    return rules


CITATION_KEYS: frozenset[str] = frozenset({"source_url", "source_revision_id", "source_revision_timestamp"})

COMPILED_SUPPORT_KINDS: frozenset[PacketKind] = frozenset({PacketKind.HEAL, PacketKind.SHIELD, PacketKind.DAMAGE})


@dataclass(frozen=True, slots=True)
class EntryShape:

    registry: ValueRegistry
    keys: tuple[str, ...]

    def matches(self, entry: Mapping[str, Any]) -> bool:
        if self.registry == "ALLY_ITEM_EFFECTS":
            return frozenset(entry) - CITATION_KEYS == frozenset(self.keys)
        return self.keys[0] in entry

    def missing(self, entry: Mapping[str, Any]) -> tuple[str, ...]:
        return tuple(key for key in self.keys if key not in entry)


@dataclass(frozen=True, slots=True)
class AllyPacketDeclaration:

    trigger: PacketTrigger
    packets: tuple[PacketSpec, ...]
    secondary_target: Recipients | None
    persistence: Persistence
    redirects_incoming_damage: bool
    reads: tuple[str, ...]
    ramps: tuple[DeclaredRamp, ...]
    zero_reason: str


_DREAM_KEYS: tuple[str, ...] = (
    "blue_reduction_max",
    "blue_reduction_min",
    "dream_duration",
    "level_scaling_start",
    "purple_magic_max",
    "purple_magic_min",
)

_QUEST_KEYS: tuple[str, ...] = ("support_quest_threshold", "ward_charges")

ALLY_ENTRY_SHAPES: Mapping[AllyProducer, EntryShape] = {
    AllyProducer.EVERLASTING: EntryShape(
        "ITEM_EFFECTS",
        (
            "everlasting_base_shield",
            "everlasting_cooldown",
            "everlasting_current_mana_ratio",
            "everlasting_duration",
            "everlasting_mana_gate_status",
            "everlasting_mana_threshold_ratio",
            "everlasting_multi_target_multiplier",
        ),
    ),
    AllyProducer.LIFE_FROM_DEATH: EntryShape(
        "ALLY_ITEM_EFFECTS",
        ("life_from_death_ap_ratio", "life_from_death_base_heal", "life_from_death_cooldown", "life_from_death_nova_duration"),
    ),
    AllyProducer.STARLIT_GRACE: EntryShape("ALLY_ITEM_EFFECTS", ("heal_chain_fraction", "shield_chain_fraction")),
    AllyProducer.SOUL_SIPHON: EntryShape("ALLY_ITEM_EFFECTS", ("charge_cap_max", "charge_cap_min", "charge_damage_ratio")),
    AllyProducer.CONSONANCE: EntryShape(
        "ALLY_ITEM_EFFECTS", ("consonance_cooldown", "consonance_max_mana_ratio", "harmony_bonus_mana_ratio")
    ),
    AllyProducer.GOING_SLEDDING: EntryShape(
        "ALLY_ITEM_EFFECTS",
        ("bonus_move_speed_percent", "cooldown", "duration", "level_scaling_start", "temporary_health_max", "temporary_health_min"),
    ),
    AllyProducer.SACRIFICE: EntryShape(
        "ALLY_ITEM_EFFECTS", ("holder_heal_fraction", "holder_health_threshold_ratio", "redirect_fraction", "worthy_range_units")
    ),
    AllyProducer.SANCTIFY: EntryShape("ALLY_ITEM_EFFECTS", ("sanctify_bonus_attack_speed", "sanctify_duration", "sanctify_on_hit_magic")),
    AllyProducer.RAPIDS: EntryShape("ALLY_ITEM_EFFECTS", ("bonus_ability_haste", "bonus_ability_power", "duration")),
    AllyProducer.FANFARE: EntryShape(
        "ALLY_ITEM_EFFECTS",
        (
            "fanfare_ally_attack_speed_melee",
            "fanfare_ally_attack_speed_ranged",
            "fanfare_bonus_move_speed",
            "fanfare_duration_melee",
            "fanfare_duration_ranged",
        ),
    ),
    AllyProducer.UNMAKE: EntryShape("ALLY_ITEM_EFFECTS", ("magic_damage_amp",)),
    AllyProducer.EXPOSE_WEAKNESS: EntryShape(
        "ALLY_ITEM_EFFECTS", ("expose_weakness_cooldown", "expose_weakness_duration", "expose_weakness_melee", "expose_weakness_ranged")
    ),
    AllyProducer.CARVE: EntryShape(
        "ALLY_ITEM_EFFECTS", ("armor_reduction_duration", "armor_reduction_max_stacks", "armor_reduction_per_stack")
    ),
    AllyProducer.VILE_DECAY: EntryShape(
        "ALLY_ITEM_EFFECTS", ("mr_reduction_duration", "mr_reduction_max_stacks", "mr_reduction_per_stack")
    ),
    AllyProducer.BLUE_BUBBLE: EntryShape("ALLY_ITEM_EFFECTS", _DREAM_KEYS),
    AllyProducer.PURPLE_BUBBLE: EntryShape("ALLY_ITEM_EFFECTS", _DREAM_KEYS),
    AllyProducer.COMMAND: EntryShape("ALLY_ITEM_EFFECTS", ("command_damage_amp", "command_duration", "control_ability_haste")),
    AllyProducer.REAP: EntryShape("ITEM_EFFECTS", ("reap_gold_per_minion", "reap_completion_gold", "reap_max_gold")),
    AllyProducer.RAGE: EntryShape("ITEM_EFFECTS", ("rage_duration", "rage_bonus_move_speed_melee", "rage_bonus_move_speed_ranged")),
    AllyProducer.SHARED_RICHES: EntryShape("ITEM_EFFECTS", _QUEST_KEYS),
    AllyProducer.WARD: EntryShape("ITEM_EFFECTS", _QUEST_KEYS),
    AllyProducer.NIGHTSTALKER: EntryShape(
        "ITEM_EFFECTS", ("nightstalker_unseen_seconds", "nightstalker_trigger_window", "blackout_duration")
    ),
    AllyProducer.DEVOTION: EntryShape("ALLY_ITEM_EFFECTS", ("level_scaling_start", "shield_duration", "shield_max", "shield_min")),
    AllyProducer.PURIFY: EntryShape("ALLY_ITEM_EFFECTS", ("heal_max", "heal_min")),
    AllyProducer.INTERVENTION: EntryShape(
        "ALLY_ITEM_EFFECTS",
        ("beam_delay", "cooldown", "enemy_max_health_true_damage_ratio", "heal_max", "heal_min", "target_area_range_units"),
    ),
    AllyProducer.INSPIRING_SPEECH: EntryShape("ALLY_ITEM_EFFECTS", ("bonus_move_speed_percent", "duration")),
    AllyProducer.BREAKING_SHOCKWAVE: EntryShape(
        "ITEM_EFFECTS",
        ("front_offset", "area_radius", "bonus_move_speed_duration", "bonus_move_speed_percent", "slow_duration", "slow_percent"),
    ),
}


ALLY_PACKET_DECLARATIONS: Mapping[AllyProducer, AllyPacketDeclaration] = {
    AllyProducer.EVERLASTING: AllyPacketDeclaration(
        trigger=PacketTrigger.CROWD_CONTROL,
        packets=(PacketSpec(PacketKind.SHIELD, Recipients.SELF),),
        secondary_target=None,
        persistence=Persistence.TIMED_WINDOW,
        redirects_incoming_damage=False,
        reads=(
            "everlasting_mana_threshold_ratio",
            "everlasting_mana_gate_status",
            "everlasting_cooldown",
            "everlasting_multi_target_multiplier",
            "everlasting_base_shield",
            "everlasting_current_mana_ratio",
            "everlasting_duration",
        ),
        ramps=(),
        zero_reason=(
            "the shield is a sourced base plus a sourced share of the mana the "
            "ordered cast receipt says the holder still had; a zero means the "
            "receipt measured no qualifying immobilize"
        ),
    ),
    AllyProducer.LIFE_FROM_DEATH: AllyPacketDeclaration(
        trigger=PacketTrigger.TAKEDOWN,
        packets=(PacketSpec(PacketKind.HEAL, Recipients.HOLDER_AND_ALLIES),),
        secondary_target=None,
        persistence=Persistence.TIMED_WINDOW,
        redirects_incoming_damage=False,
        reads=("life_from_death_base_heal", "life_from_death_ap_ratio", "life_from_death_nova_duration", "life_from_death_cooldown"),
        ramps=(),
        zero_reason=(
            "the nova is a sourced base plus a sourced share of the holder's "
            "ability power; a zero means the authored stream carried no "
            "takedown, which the walk measured"
        ),
    ),
    AllyProducer.STARLIT_GRACE: AllyPacketDeclaration(
        trigger=PacketTrigger.ALLY_HEAL_OR_SHIELD,
        packets=(PacketSpec(PacketKind.HEAL, Recipients.OTHER_ALLY), PacketSpec(PacketKind.SHIELD, Recipients.OTHER_ALLY)),
        secondary_target=None,
        persistence=Persistence.TIMED_WINDOW,
        redirects_incoming_damage=False,
        reads=("heal_chain_fraction", "shield_chain_fraction"),
        ramps=(),
        zero_reason=(
            "the chain is a sourced share of the heal or shield that triggered "
            "it; a zero means the triggering packet carried nothing to chain"
        ),
    ),
    AllyProducer.SOUL_SIPHON: AllyPacketDeclaration(
        trigger=PacketTrigger.ALLY_HEAL_OR_SHIELD,
        packets=(PacketSpec(PacketKind.HEAL, Recipients.TRIGGERING_ALLY),),
        secondary_target=None,
        persistence=Persistence.SINGLE_MOMENT,
        redirects_incoming_damage=False,
        reads=("charge_damage_ratio",),
        ramps=(DeclaredRamp("charge_cap_min", "charge_cap_max", LevelSubject.HOLDER),),
        zero_reason=(
            "the heal is the stored charge pool, a sourced share of the "
            "authored damage capped by a sourced level ramp read at the "
            "holder's level; a zero means the ledger carried no damage to "
            "charge from"
        ),
    ),
    AllyProducer.CONSONANCE: AllyPacketDeclaration(
        trigger=PacketTrigger.ALLY_HEAL_OR_SHIELD,
        packets=(PacketSpec(PacketKind.HEAL, Recipients.TRIGGERING_ALLY),),
        secondary_target=None,
        persistence=Persistence.SINGLE_MOMENT,
        redirects_incoming_damage=False,
        reads=("consonance_max_mana_ratio", "consonance_cooldown"),
        ramps=(),
        zero_reason=(
            "the heal is a sourced share of the holder's own mana pool; a zero "
            "means the holder has no mana, which the stat block measured"
        ),
    ),
    AllyProducer.GOING_SLEDDING: AllyPacketDeclaration(
        trigger=PacketTrigger.CROWD_CONTROL,
        packets=(PacketSpec(PacketKind.TEMPORARY_HEALTH, Recipients.HOLDER_AND_SELECTED_ALLY),),
        secondary_target=None,
        persistence=Persistence.TIMED_WINDOW,
        redirects_incoming_damage=False,
        reads=("duration", "bonus_move_speed_percent", "cooldown"),
        ramps=(DeclaredRamp("temporary_health_min", "temporary_health_max", LevelSubject.HOLDER),),
        zero_reason=("the temporary health is a sourced level ramp read at the holder's " "level; a zero means no authored control landed"),
    ),
    AllyProducer.SACRIFICE: AllyPacketDeclaration(
        trigger=PacketTrigger.ALLY_DAMAGE_DEALT,
        packets=(PacketSpec(PacketKind.HEAL, Recipients.SELF),),
        secondary_target=None,
        persistence=Persistence.SINGLE_MOMENT,
        redirects_incoming_damage=True,
        reads=("redirect_fraction", "holder_heal_fraction", "holder_health_threshold_ratio", "worthy_range_units", "source_revision_id"),
        ramps=(),
        zero_reason=(
            "the holder's heal is a sourced share of the damage the Worthy "
            "ally dealt; a zero means the Worthy dealt none, which the "
            "outgoing ledger measured"
        ),
    ),
    AllyProducer.SANCTIFY: AllyPacketDeclaration(
        trigger=PacketTrigger.ALLY_HEAL_OR_SHIELD,
        packets=(PacketSpec(PacketKind.STAT_BUFF, Recipients.HOLDER_AND_TRIGGERING_ALLY),),
        secondary_target=None,
        persistence=Persistence.TIMED_WINDOW,
        redirects_incoming_damage=False,
        reads=("sanctify_bonus_attack_speed", "sanctify_duration", "sanctify_on_hit_magic"),
        ramps=(),
        zero_reason=(
            "the buff is a sourced attack-speed ratio and a sourced on-hit "
            "number; a zero means the holder healed or shielded nobody, which "
            "the authored trigger stream measured"
        ),
    ),
    AllyProducer.RAPIDS: AllyPacketDeclaration(
        trigger=PacketTrigger.ALLY_HEAL_OR_SHIELD,
        packets=(PacketSpec(PacketKind.STAT_BUFF, Recipients.HOLDER_AND_TRIGGERING_ALLY),),
        secondary_target=None,
        persistence=Persistence.TIMED_WINDOW,
        redirects_incoming_damage=False,
        reads=("bonus_ability_power", "duration", "bonus_ability_haste"),
        ramps=(),
        zero_reason=("the buff is a sourced ability-power and ability-haste grant; a " "zero means the holder healed or shielded nobody"),
    ),
    AllyProducer.FANFARE: AllyPacketDeclaration(
        trigger=PacketTrigger.CROWD_CONTROL,
        packets=(PacketSpec(PacketKind.MOVEMENT, Recipients.SELF), PacketSpec(PacketKind.STAT_BUFF, Recipients.HOLDER_AND_ALLIES)),
        secondary_target=Recipients.HOLDER_AND_ALLIES,
        persistence=Persistence.TIMED_WINDOW,
        redirects_incoming_damage=False,
        reads=(
            "fanfare_bonus_move_speed",
            "fanfare_duration_melee",
            "fanfare_duration_ranged",
            "fanfare_ally_attack_speed_melee",
            "fanfare_ally_attack_speed_ranged",
        ),
        ramps=(),
        zero_reason=(
            "both halves are sourced ratios chosen by the holder's own range "
            "class; a zero means no authored control landed, which the bus's "
            "CC stream measured"
        ),
    ),
    AllyProducer.UNMAKE: AllyPacketDeclaration(
        trigger=PacketTrigger.FIGHT_START,
        packets=(PacketSpec(PacketKind.DAMAGE_MODIFIER, Recipients.ENEMIES),),
        secondary_target=None,
        persistence=Persistence.PERSISTENT_AURA,
        redirects_incoming_damage=False,
        reads=("magic_damage_amp",),
        ramps=(),
        zero_reason=(
            "the curse is a sourced magic-damage ratio in force from the first "
            "frame; a zero would mean the registry holds zero, which is a "
            "measurement"
        ),
    ),
    AllyProducer.EXPOSE_WEAKNESS: AllyPacketDeclaration(
        trigger=PacketTrigger.DAMAGE_DEALT,
        packets=(PacketSpec(PacketKind.DAMAGE_MODIFIER, Recipients.TRIGGERING_ENEMY),),
        secondary_target=None,
        persistence=Persistence.TIMED_WINDOW,
        redirects_incoming_damage=False,
        reads=("expose_weakness_melee", "expose_weakness_ranged", "expose_weakness_duration", "expose_weakness_cooldown"),
        ramps=(),
        zero_reason=(
            "the modifier is a sourced ratio chosen by the holder's range "
            "class; a zero means the spellblade never procced, which the "
            "authored damage stream measured"
        ),
    ),
    AllyProducer.CARVE: AllyPacketDeclaration(
        trigger=PacketTrigger.DAMAGE_DEALT,
        packets=(PacketSpec(PacketKind.DAMAGE_MODIFIER, Recipients.TRIGGERING_ENEMY),),
        secondary_target=None,
        persistence=Persistence.TIMED_WINDOW,
        redirects_incoming_damage=False,
        reads=("armor_reduction_max_stacks", "armor_reduction_per_stack", "armor_reduction_duration"),
        ramps=(),
        zero_reason=(
            "the reduction is a sourced per-stack ratio at the stack count the "
            "authored physical stream applied; a zero means it applied none"
        ),
    ),
    AllyProducer.VILE_DECAY: AllyPacketDeclaration(
        trigger=PacketTrigger.DAMAGE_DEALT,
        packets=(PacketSpec(PacketKind.DAMAGE_MODIFIER, Recipients.TRIGGERING_ENEMY),),
        secondary_target=None,
        persistence=Persistence.TIMED_WINDOW,
        redirects_incoming_damage=False,
        reads=("mr_reduction_max_stacks", "mr_reduction_per_stack", "mr_reduction_duration"),
        ramps=(),
        zero_reason=(
            "Carve's shape, magic- and ability-gated: a zero means no magic " "ability hit landed, which the authored stream measured"
        ),
    ),
    AllyProducer.BLUE_BUBBLE: AllyPacketDeclaration(
        trigger=PacketTrigger.ALLY_HEAL_OR_SHIELD,
        packets=(PacketSpec(PacketKind.DAMAGE_MODIFIER, Recipients.TRIGGERING_ALLY),),
        secondary_target=None,
        persistence=Persistence.TIMED_WINDOW,
        redirects_incoming_damage=False,
        reads=("dream_duration",),
        ramps=(DeclaredRamp("blue_reduction_min", "blue_reduction_max", LevelSubject.HOLDER),),
        zero_reason=(
            "the reduction is a sourced level ramp read at the holder's level; " "a zero means the holder healed or shielded nobody"
        ),
    ),
    AllyProducer.PURPLE_BUBBLE: AllyPacketDeclaration(
        trigger=PacketTrigger.ALLY_HEAL_OR_SHIELD,
        packets=(PacketSpec(PacketKind.ON_HIT_MAGIC, Recipients.TRIGGERING_ALLY),),
        secondary_target=None,
        persistence=Persistence.TIMED_WINDOW,
        redirects_incoming_damage=False,
        reads=("dream_duration",),
        ramps=(DeclaredRamp("purple_magic_min", "purple_magic_max", LevelSubject.HOLDER),),
        zero_reason=(
            "the on-hit bonus is a sourced level ramp read at the holder's " "level; a zero means the holder healed or shielded nobody"
        ),
    ),
    AllyProducer.DEVOTION: AllyPacketDeclaration(
        trigger=PacketTrigger.ITEM_ACTIVE,
        packets=(PacketSpec(PacketKind.SHIELD, Recipients.HOLDER_AND_ALLIES),),
        secondary_target=None,
        persistence=Persistence.TIMED_WINDOW,
        redirects_incoming_damage=False,
        reads=("shield_duration",),
        ramps=(DeclaredRamp("shield_min", "shield_max", LevelSubject.RECIPIENT),),
        zero_reason=(
            "the shield is a sourced level ramp read at each recipient's own "
            "level; a zero means the scenario cast no active, and no packet is "
            "emitted at all rather than one carrying nothing"
        ),
    ),
    AllyProducer.PURIFY: AllyPacketDeclaration(
        trigger=PacketTrigger.ITEM_ACTIVE,
        packets=(PacketSpec(PacketKind.HEAL, Recipients.SELECTED_ALLY),),
        secondary_target=None,
        persistence=Persistence.SINGLE_MOMENT,
        redirects_incoming_damage=False,
        reads=(),
        ramps=(DeclaredRamp("heal_min", "heal_max", LevelSubject.RECIPIENT),),
        zero_reason=("the heal is a sourced level ramp read at the tethered ally's own " "level; a zero means the scenario cast no active"),
    ),
    AllyProducer.INTERVENTION: AllyPacketDeclaration(
        trigger=PacketTrigger.ITEM_ACTIVE,
        packets=(PacketSpec(PacketKind.HEAL, Recipients.HOLDER_AND_ALLIES), PacketSpec(PacketKind.DAMAGE, Recipients.ENEMIES)),
        secondary_target=Recipients.ENEMIES,
        persistence=Persistence.SINGLE_MOMENT,
        redirects_incoming_damage=False,
        reads=("beam_delay", "target_area_range_units", "enemy_max_health_true_damage_ratio"),
        ramps=(DeclaredRamp("heal_min", "heal_max", LevelSubject.RECIPIENT),),
        zero_reason=(
            "the heal is a sourced level ramp read at each healed ally's own "
            "level and the beam a sourced share of each enemy's maximum "
            "health; a zero means the scenario cast no active"
        ),
    ),
    AllyProducer.INSPIRING_SPEECH: AllyPacketDeclaration(
        trigger=PacketTrigger.ITEM_ACTIVE,
        packets=(PacketSpec(PacketKind.MOVEMENT, Recipients.HOLDER_AND_ALLIES),),
        secondary_target=None,
        persistence=Persistence.TIMED_WINDOW,
        redirects_incoming_damage=False,
        reads=("bonus_move_speed_percent", "duration"),
        ramps=(),
        zero_reason=("the bonus is a sourced ratio for a sourced duration; a zero means " "the scenario cast no active"),
    ),
    AllyProducer.BREAKING_SHOCKWAVE: AllyPacketDeclaration(
        trigger=PacketTrigger.ITEM_ACTIVE,
        packets=(PacketSpec(PacketKind.SLOW, Recipients.ENEMIES), PacketSpec(PacketKind.MOVEMENT, Recipients.SELF)),
        secondary_target=Recipients.SELF,
        persistence=Persistence.TIMED_WINDOW,
        redirects_incoming_damage=False,
        reads=("front_offset", "area_radius", "slow_percent", "slow_duration", "bonus_move_speed_percent", "bonus_move_speed_duration"),
        ramps=(),
        zero_reason=(
            "both halves are sourced ratios and durations under the sourced " "area radius; a zero means the scenario cast no active"
        ),
    ),
    AllyProducer.REAP: AllyPacketDeclaration(
        trigger=PacketTrigger.FIGHT_START,
        packets=(PacketSpec(PacketKind.ECONOMY, Recipients.SELF),),
        secondary_target=None,
        persistence=Persistence.SINGLE_MOMENT,
        redirects_incoming_damage=False,
        reads=("reap_max_gold", "reap_gold_per_minion", "reap_completion_gold"),
        ramps=(),
        zero_reason=(
            "the gold is a sourced per-minion rate over the authored kill "
            "count, plus a sourced completion bonus; a zero means the caller "
            "supplied no kills, and the packet is withheld rather than booked"
        ),
    ),
    AllyProducer.RAGE: AllyPacketDeclaration(
        trigger=PacketTrigger.BASIC_ATTACK,
        packets=(PacketSpec(PacketKind.MOVEMENT, Recipients.SELF),),
        secondary_target=None,
        persistence=Persistence.TIMED_WINDOW,
        redirects_incoming_damage=False,
        reads=("rage_duration", "rage_bonus_move_speed_melee", "rage_bonus_move_speed_ranged"),
        ramps=(),
        zero_reason=(
            "the bonus is a sourced ratio chosen by the holder's range class; "
            "a zero means the authored auto stream carried no basic attack"
        ),
    ),
    AllyProducer.SHARED_RICHES: AllyPacketDeclaration(
        trigger=PacketTrigger.FIGHT_START,
        packets=(PacketSpec(PacketKind.ECONOMY, Recipients.SELF),),
        secondary_target=None,
        persistence=Persistence.SINGLE_MOMENT,
        redirects_incoming_damage=False,
        reads=("support_quest_threshold",),
        ramps=(),
        zero_reason=(
            "the gold is the authored quest progress capped by the sourced "
            "threshold; a zero means the caller supplied no progress, and the "
            "packet is withheld rather than booked"
        ),
    ),
    AllyProducer.WARD: AllyPacketDeclaration(
        trigger=PacketTrigger.FIGHT_START,
        packets=(PacketSpec(PacketKind.VISION, Recipients.SELF),),
        secondary_target=None,
        persistence=Persistence.SINGLE_MOMENT,
        redirects_incoming_damage=False,
        reads=("ward_charges", "support_quest_threshold"),
        ramps=(),
        zero_reason=(
            "the ward count is the authored use count capped by the sourced "
            "charge count; a zero means the caller placed none, and the packet "
            "is withheld rather than booked"
        ),
    ),
    AllyProducer.NIGHTSTALKER: AllyPacketDeclaration(
        trigger=PacketTrigger.FIGHT_START,
        packets=(PacketSpec(PacketKind.VISION, Recipients.SELF),),
        secondary_target=None,
        persistence=Persistence.SINGLE_MOMENT,
        redirects_incoming_damage=False,
        reads=("nightstalker_unseen_seconds", "nightstalker_trigger_window", "blackout_duration"),
        ramps=(),
        zero_reason=(
            "the receipt states the sourced unseen gate, trigger window and "
            "denial duration for an authored ready state; a zero means the "
            "caller armed no Nightstalker, and no packet is emitted at all"
        ),
    ),
    AllyProducer.COMMAND: AllyPacketDeclaration(
        trigger=PacketTrigger.CROWD_CONTROL,
        packets=(PacketSpec(PacketKind.DAMAGE_MODIFIER, Recipients.TRIGGERING_ENEMY),),
        secondary_target=None,
        persistence=Persistence.TIMED_WINDOW,
        redirects_incoming_damage=False,
        reads=("command_damage_amp", "command_duration"),
        ramps=(),
        zero_reason=(
            "the amp is a sourced ratio on a target an authored immobilize "
            "marked; a zero means no immobilize was authored, which the bus's "
            "CC stream measured"
        ),
    ),
}


def _ally_compilability(declaration: AllyPacketDeclaration) -> Compilability:
    if any(spec.kind is PacketKind.SHIELD and spec.recipients is Recipients.SELF for spec in declaration.packets):
        return COMPILED_KERNEL_CANNOT_SELF_SHIELD
    unstageable = sorted(spec.kind.value for spec in declaration.packets if spec.kind not in COMPILED_SUPPORT_KINDS)
    if unstageable:
        return ReceiptOnly(
            "the compiled score kernel stages only shield and heal support "
            "templates: unrepresentable_template_receipt returns "
            f"support_kind=<kind> for {unstageable}",
            scope=ReceiptScope.SUPPORT_TEMPLATE_SHAPE,
        )
    if declaration.persistence is not Persistence.SINGLE_MOMENT:
        return ReceiptOnly(
            "the compiled score kernel stages only instantaneous support "
            "templates: unrepresentable_template_receipt returns "
            "support_duration=<d> for a shield or heal that stays in force",
            scope=ReceiptScope.SUPPORT_TEMPLATE_SHAPE,
        )
    return Compilable()


def _ally_packet_rule(producer: AllyProducer, source: ValueSource) -> BehaviorRule:
    declaration = ALLY_PACKET_DECLARATIONS[producer]
    ramps = tuple(
        LevelRamp(LevelValueRef(source.registry, source.owner, ramp.min_key, ramp.max_key, "registry_start"), ramp.subject)
        for ramp in declaration.ramps
    )
    values: tuple[Any, ...] = tuple(source.ref(key) for key in declaration.reads) + tuple(ramp.reference for ramp in ramps)
    return BehaviorRule(
        family=RuleFamily.ALLY_PACKET,
        owner=source.owner,
        mechanic_id=f"{_mechanic_slug(source.owner)}.{producer.value}",
        payload=AllyPacketRule(
            producer=producer,
            trigger=declaration.trigger,
            packets=declaration.packets,
            secondary_target=declaration.secondary_target,
            persistence=declaration.persistence,
            redirects_incoming_damage=declaration.redirects_incoming_damage,
            values=values,
            ramps=ramps,
        ),
        compilability=_ally_compilability(declaration),
        receipt=source.receipt(declared=cached_source_receipt(source.owner, CACHED_ITEM_SOURCE)),
        zero_policy=ZeroPolicy(Disposition.MEASURED, declaration.zero_reason),
    )


def producers_for(registry: ValueRegistry, entry: Mapping[str, Any]) -> tuple[AllyProducer, ...]:
    matched: list[AllyProducer] = []
    for producer, shape in ALLY_ENTRY_SHAPES.items():
        if shape.registry != registry or not shape.matches(entry):
            continue
        missing = shape.missing(entry)
        if missing:
            raise RuntimeError(
                f"{registry} declares the {producer.value} producer and is "
                f"missing {list(missing)}; a partly-parsed producer is a "
                "registry defect, not an item that quietly emits nothing"
            )
        matched.append(producer)
    return tuple(matched)


def owners_for(producer: AllyProducer) -> frozenset[str]:
    shape = ALLY_ENTRY_SHAPES[producer]
    records = item_effects.ITEM_EFFECTS if shape.registry == "ITEM_EFFECTS" else item_effects.ALLY_ITEM_EFFECTS
    return frozenset(
        owner for owner, entry in records.items() if isinstance(entry, Mapping) and producer in producers_for(shape.registry, entry)
    )


def _compile_ally_packet(family: RuleFamily, source: ValueSource, entry: Mapping[str, Any]) -> tuple[BehaviorRule, ...]:
    del family
    rules = tuple(
        _ally_packet_rule(producer, source) for producer in producers_for(source.registry, entry) if producer in ALLY_PACKET_DECLARATIONS
    )
    for rule in rules:
        validate_rule(rule)
    return rules


def _defense_values(declaration: DefenseDeclaration, source: ValueSource) -> tuple[Any, ...]:
    return (
        tuple(source.ref(key) for key in declaration.reads)
        + tuple(LevelValueRef(source.registry, source.owner, low, high, "linear_1_18") for low, high in declaration.ramps)
        + tuple(LateLevelValueRef(source.registry, source.owner, low, high, start, end) for low, high, start, end in declaration.late_ramps)
    )


def _defense_policy(owner: str, key: str | None, kind: type) -> Any:
    if key is None:
        return None
    value = item_effects.required_effect_value(owner, key)
    try:
        return kind(str(value))
    except ValueError as error:
        raise RuntimeError(f"ITEM_EFFECTS[{owner!r}][{key!r}] is {value!r}, which is not a " f"{kind.__name__}") from error


def _defense_rule(mechanic: DefenseMechanic, source: ValueSource) -> BehaviorRule:
    declaration = DEFENSE_DECLARATIONS[mechanic]
    for key in declaration.shape.requires:
        item_effects.required_effect_value(source.owner, key)
    family = DEFENSE_SOURCE_FAMILY[mechanic]
    values = _defense_values(declaration, source)
    absorbs = _defense_policy(source.owner, declaration.absorbs_key, ShieldAbsorbs)
    payload: Any
    if family is RuleFamily.OPENING_DEFENSE:
        payload = OpeningDefenseRule(
            mechanic=mechanic, writes=declaration.writes, exclusivity=declaration.exclusivity, option=declaration.option, values=values
        )
    elif family is RuleFamily.THRESHOLD_DEFENSE:
        payload = ThresholdDefenseRule(
            mechanic=mechanic,
            writes=declaration.writes,
            exclusivity=declaration.exclusivity,
            threshold=_optional_key_ref(source, declaration.threshold_key),
            duration=_optional_key_ref(source, declaration.duration_key),
            absorbs=absorbs,
            values=values,
        )
    elif family is RuleFamily.SUSTAIN:
        payload = ReceivedHealingRule(mechanic=mechanic, writes=declaration.writes, exclusivity=declaration.exclusivity, values=values)
    elif family is RuleFamily.DAMAGE_ROUTING:
        payload = DamageDeferralRule(mechanic=mechanic, writes=declaration.writes, exclusivity=declaration.exclusivity, values=values)
    elif family is RuleFamily.COMBAT_STATE:
        payload = CombatStateRule(
            mechanic=mechanic, writes=declaration.writes, exclusivity=declaration.exclusivity, option=declaration.option, values=values
        )
    else:
        payload = ReactiveRule(
            mechanic=mechanic,
            writes=declaration.writes,
            exclusivity=declaration.exclusivity,
            trigger=declaration.trigger,
            absorbs=absorbs,
            damage_class=_defense_policy(source.owner, declaration.damage_class_key, DamageClass),
            values=values,
        )
    rule = BehaviorRule(
        family=family,
        owner=source.owner,
        mechanic_id=f"{_mechanic_slug(source.owner)}.{mechanic.value}",
        payload=payload,
        compilability=COMPILED_KERNEL_CANNOT_STAGE.get(mechanic, Compilable()),
        receipt=source.receipt(declared=DEFENSE_RECEIPTS.get(mechanic)),
        zero_policy=declaration.zero_policy,
    )
    validate_rule(rule)
    return rule


def _optional_key_ref(source: ValueSource, key: str | None) -> Any:
    return None if key is None else source.ref(key)


def defense_mechanics_for(family: RuleFamily, entry: Mapping[str, Any]) -> tuple[DefenseMechanic, ...]:
    return tuple(
        mechanic
        for mechanic in DefenseMechanic
        if DEFENSE_SOURCE_FAMILY[mechanic] is family
        and mechanic in DEFENSE_DECLARATIONS
        and DEFENSE_DECLARATIONS[mechanic].shape.claims(entry)
    )


def _compile_defense(family: RuleFamily, source: ValueSource, entry: Mapping[str, Any]) -> tuple[BehaviorRule, ...]:
    _require_a_claiming_defense(source.owner, entry)
    return tuple(
        _defense_rule(mechanic, source) for mechanic in defense_mechanics_for(family, entry) if _defense_flag_holds(mechanic, entry)
    )


_DEFENSE_TAG_FAMILIES = frozenset({RuleFamily.OPENING_DEFENSE, RuleFamily.THRESHOLD_DEFENSE, RuleFamily.COMBAT_STATE, RuleFamily.REACTIVE})


def _tagged_a_defense(entry: Mapping[str, Any]) -> bool:
    return TAG_FAMILY.get(str(entry.get("type"))) in _DEFENSE_TAG_FAMILIES


def _claimed_by_a_defense(entry: Mapping[str, Any]) -> bool:
    return any(declaration.shape.claims(entry) for declaration in DEFENSE_DECLARATIONS.values())


def _require_a_claiming_defense(owner: str, entry: Mapping[str, Any]) -> None:
    if not _tagged_a_defense(entry) or _claimed_by_a_defense(entry):
        return
    signatures = sorted({key for declaration in DEFENSE_DECLARATIONS.values() for key in declaration.shape.signature_keys})
    raise KeyError(
        f"ITEM_EFFECTS[{owner!r}] is tagged a defence but carries no declared "
        f"mechanic's signature key (one of {signatures}); a parse dropped it"
    )


def _defense_flag_holds(mechanic: DefenseMechanic, entry: Mapping[str, Any]) -> bool:
    if mechanic is DefenseMechanic.ANNUL:
        return bool(entry.get("spell_shield_ready", False))
    return True


class StatConversionSchema(NamedTuple):

    basis: StatBasis
    granted: DerivedStat
    ranged_key: str | None
    basis_unit_key: str | None
    flat_base_key: str | None


STAT_CONVERSIONS: Mapping[str, StatConversionSchema] = {
    "bonus_mana_to_ap_ratio": StatConversionSchema(StatBasis.BONUS_MANA, DerivedStat.ABILITY_POWER, None, None, None),
    "max_mana_to_ad_ratio": StatConversionSchema(StatBasis.MAX_MANA, DerivedStat.ATTACK_DAMAGE, None, None, None),
    "bonus_mana_to_health_ratio": StatConversionSchema(StatBasis.BONUS_MANA, DerivedStat.HEALTH, None, None, None),
    "bonus_mana_to_heal_shield_power_ratio": StatConversionSchema(
        StatBasis.BONUS_MANA, DerivedStat.HEAL_AND_SHIELD_POWER, None, None, None
    ),
    "bonus_health_to_ad_ratio": StatConversionSchema(StatBasis.BONUS_HEALTH, DerivedStat.ATTACK_DAMAGE, None, None, None),
    "base_ad_to_bonus_ad_ratio": StatConversionSchema(StatBasis.BASE_ATTACK_DAMAGE, DerivedStat.ATTACK_DAMAGE, None, None, None),
    "adaptive_force_per_total_move_speed": StatConversionSchema(StatBasis.TOTAL_MOVE_SPEED, DerivedStat.ADAPTIVE_FORCE, None, None, None),
    "ap_per_mana_regen_unit": StatConversionSchema(
        StatBasis.BONUS_MANA_REGEN_PERCENT, DerivedStat.ABILITY_POWER, None, "mana_regen_threshold_percent", None
    ),
    "famine_bonus_ad_to_ability_haste_melee": StatConversionSchema(
        StatBasis.BONUS_ATTACK_DAMAGE,
        DerivedStat.ABILITY_HASTE,
        "famine_bonus_ad_to_ability_haste_ranged",
        None,
        "famine_base_ability_haste",
    ),
}

STAT_MULTIPLIERS: Mapping[str, DerivedStat] = {
    "ap_percent_increase": DerivedStat.ABILITY_POWER,
    "item_bonus_health_ratio": DerivedStat.HEALTH,
}

MANAFLOW_KEYS = (
    "manaflow_charge_interval",
    "manaflow_bonus_mana_per_trigger",
    "manaflow_bonus_mana_per_champion",
    "manaflow_bonus_mana_max",
)
MANAFLOW_TRANSFORM_KEYS = ("manaflow_max_charges", "manaflow_transform_bonus_mana")


class StackedStatSchema(NamedTuple):

    granted: DerivedStat
    ranged_key: str | None
    max_stacks_key: str | None
    max_stacks_ranged_key: str | None
    cap_key: str | None
    flat_base_key: str | None
    duration_key: str | None
    level_gain_key: str | None
    availability: StatAvailability


STACKED_STATS: Mapping[str, StackedStatSchema] = {
    "timeless_bonus_ap_per_stack": StackedStatSchema(
        DerivedStat.ABILITY_POWER,
        None,
        "timeless_max_stacks",
        None,
        None,
        None,
        None,
        "timeless_level_gain_at_max",
        StatAvailability.BUILD_OPTION,
    ),
    "timeless_bonus_health_per_stack": StackedStatSchema(
        DerivedStat.HEALTH, None, "timeless_max_stacks", None, None, None, None, "timeless_level_gain_at_max", StatAvailability.BUILD_OPTION
    ),
    "timeless_bonus_mana_per_stack": StackedStatSchema(
        DerivedStat.MANA, None, "timeless_max_stacks", None, None, None, None, "timeless_level_gain_at_max", StatAvailability.BUILD_OPTION
    ),
    "eminence_ad_per_stack": StackedStatSchema(
        DerivedStat.ATTACK_DAMAGE, None, None, None, None, "eminence_base_ad", "eminence_duration", None, StatAvailability.BUILD_OPTION
    ),
    "crit_chance_per_stack_melee": StackedStatSchema(
        DerivedStat.CRITICAL_STRIKE_CHANCE,
        "crit_chance_per_stack_ranged",
        "crit_stack_max_melee",
        "crit_stack_max_ranged",
        "crit_chance_cap",
        None,
        None,
        None,
        StatAvailability.BUILD_OPTION,
    ),
    "slay_omnivamp_per_takedown": StackedStatSchema(
        DerivedStat.OMNIVAMP_PERCENT, None, "slay_max_stacks", None, "slay_max_omnivamp", None, None, None, StatAvailability.BUILD_OPTION
    ),
}


class FlatStatGrantSchema(NamedTuple):

    granted: DerivedStat
    ranged_key: str | None
    duration_key: str | None
    cooldown_key: str | None
    window_key: str | None
    availability: StatAvailability


FLAT_STAT_GRANTS: Mapping[str, FlatStatGrantSchema] = {
    "ultimate_haste": FlatStatGrantSchema(DerivedStat.ULTIMATE_HASTE, None, None, None, None, StatAvailability.ALWAYS),
    "bonus_attack_speed_melee": FlatStatGrantSchema(
        DerivedStat.ATTACK_SPEED_PERCENT, "bonus_attack_speed_ranged", "duration", "cooldown", None, StatAvailability.ASSUMED_ACTIVE
    ),
    "bonus_attack_speed_percent": FlatStatGrantSchema(
        DerivedStat.ATTACK_SPEED_PERCENT, None, "duration", "cooldown", None, StatAvailability.ASSUMED_ACTIVE
    ),
    "rapids_bonus_ap": FlatStatGrantSchema(DerivedStat.ABILITY_POWER, None, None, None, None, StatAvailability.ASSUMED_ACTIVE),
    "feast_omnivamp_percent": FlatStatGrantSchema(
        DerivedStat.OMNIVAMP_PERCENT, None, "feast_duration", None, "feast_trigger_window", StatAvailability.BUILD_OPTION
    ),
}

STAT_AURA_KEYS = ("attack_speed_reduction", "range_units")
THRESHOLD_REGEN_KEYS = (
    "heart_bonus_health_threshold",
    "heart_max_health_ratio_per_tick",
    "heart_tick_interval",
    "heart_champion_damage_cooldown",
    "heart_nonchampion_damage_cooldown",
)
ULTIMATE_REFUND_KEYS = ("ultimate_refund_base_ratio", "ultimate_refund_per_lethality_ratio", "ultimate_refund_trigger_window")
ACTIVE_WINDOW_CAST_ECONOMY_KEYS = ("mana_cost_multiplier", "basic_cooldown_progress_multiplier", "mana_made_real_duration")
RESOURCE_RESTORE_KEYS = ("enlighten_restore_percent", "enlighten_duration_seconds", "enlighten_ticks")

RESTRICTED_CHANNELS: Mapping[str, RestrictedChannel] = {
    "summoner_spell_haste": RestrictedChannel.SUMMONER_SPELL_HASTE,
    "helping_hand_minion_damage": RestrictedChannel.MINION_CLASS_ON_HIT,
}

STAT_DERIVATION_DECLARED_ELSEWHERE: Mapping[str, str] = {
    "rage_duration": (
        "declared as the ally packet that grants the move speed; Rage is a "
        "movement buff the packet ledger carries and not a number the stat "
        "block holds"
    ),
    "support_quest_threshold": (
        "declared as the ally packet that pays the shared gold and the ward " "charges; neither is a stat the build's block holds"
    ),
    "health_threshold": ("declared as the threshold defence the resolver builds, together with " "the omnivamp its own Lifeline grants"),
}

_SOURCED_STAT_ZERO = ZeroPolicy(
    Disposition.MEASURED,
    "every rate is a sourced registry number; a zero means the registry "
    "states the derivation grants nothing, which the rule read rather than "
    "defaulted",
)


def _stat_rule(source: ValueSource, mechanic: str, payload: Any) -> BehaviorRule:
    return BehaviorRule(
        family=RuleFamily.STAT_DERIVATION,
        owner=source.owner,
        mechanic_id=f"{_mechanic_slug(source.owner)}.{mechanic}",
        payload=payload,
        compilability=Compilable(),
        receipt=source.receipt(declared=cached_source_receipt(source.owner, CACHED_ITEM_SOURCE)),
        zero_policy=_SOURCED_STAT_ZERO,
    )


def _split_or_ref(source: ValueSource, melee_key: str, ranged_key: str | None) -> ValueRef | MeleeRangedSplit:
    if ranged_key is None:
        return source.ref(melee_key)
    return MeleeRangedSplit(melee=source.ref(melee_key), ranged=source.ref(ranged_key))


def _stat_conversion_rules(source: ValueSource, schema: frozenset[str]) -> list[BehaviorRule]:
    return [
        _stat_rule(
            source,
            f"{spec.granted.value}_from_{spec.basis.value}",
            StatConversionRule(
                basis=spec.basis,
                granted=spec.granted,
                ratio=_split_or_ref(source, key, spec.ranged_key),
                basis_unit=(None if spec.basis_unit_key is None else source.ref(spec.basis_unit_key)),
                flat_base=(None if spec.flat_base_key is None else source.ref(spec.flat_base_key)),
                availability=StatAvailability.ALWAYS,
                subject=Subject.HOLDER,
            ),
        )
        for key, spec in STAT_CONVERSIONS.items()
        if key in schema
    ]


def _stacked_stat_rules(source: ValueSource, entry: Mapping[str, Any], schema: frozenset[str]) -> list[BehaviorRule]:
    return [
        _stat_rule(
            source,
            f"{spec.granted.value}_per_stack",
            StackedStatRule(
                granted=spec.granted,
                per_stack=_split_or_ref(source, key, spec.ranged_key),
                max_stacks=(
                    None if spec.max_stacks_key is None else _split_or_ref(source, spec.max_stacks_key, spec.max_stacks_ranged_key)
                ),
                cap=(None if spec.cap_key is None else source.ref(spec.cap_key)),
                flat_base=(None if spec.flat_base_key is None else source.ref(spec.flat_base_key)),
                duration=(None if spec.duration_key is None else source.ref(spec.duration_key)),
                grants_level_at_max=(
                    None if spec.level_gain_key is None else Const(1.0 if bool(entry.get(spec.level_gain_key)) else 0.0, "flag")
                ),
                availability=spec.availability,
                subject=Subject.HOLDER,
            ),
        )
        for key, spec in STACKED_STATS.items()
        if key in schema
    ]


def _flat_stat_grant_rules(source: ValueSource, entry: Mapping[str, Any], schema: frozenset[str]) -> list[BehaviorRule]:
    return [
        _stat_rule(
            source,
            f"{spec.granted.value}_grant",
            FlatStatGrantRule(
                granted=spec.granted,
                amount=_split_or_ref(source, key, spec.ranged_key),
                duration=(None if spec.duration_key is None else _optional_ref(source, entry, spec.duration_key)),
                cooldown=(None if spec.cooldown_key is None else _optional_ref(source, entry, spec.cooldown_key)),
                trigger_window=(None if spec.window_key is None else source.ref(spec.window_key)),
                availability=spec.availability,
                subject=Subject.HOLDER,
            ),
        )
        for key, spec in FLAT_STAT_GRANTS.items()
        if key in schema
    ]


def _manaflow_rule(source: ValueSource, schema: frozenset[str]) -> BehaviorRule:
    interval, per_trigger, per_champion, ceiling = MANAFLOW_KEYS
    missing = sorted(key for key in MANAFLOW_KEYS if key not in schema)
    if missing:
        raise RuntimeError(
            f"{source.label} carries a manaflow ledger missing {missing}; "
            "a charge ledger is claimed whole or not at all, because half of "
            "one is a parse that dropped a key rather than a weaker item"
        )
    charges_key, transform_key = MANAFLOW_TRANSFORM_KEYS
    return _stat_rule(
        source,
        "mana_charge",
        ManaflowRule(
            granted=DerivedStat.MANA,
            charge_interval=source.ref(interval),
            bonus_mana_per_trigger=source.ref(per_trigger),
            bonus_mana_per_champion=source.ref(per_champion),
            bonus_mana_max=source.ref(ceiling),
            max_charges=(source.ref(charges_key) if charges_key in schema else None),
            transform_bonus_mana=(source.ref(transform_key) if transform_key in schema else None),
            availability=StatAvailability.BUILD_OPTION,
            subject=Subject.HOLDER,
        ),
    )


def _keyed_stat_rules(source: ValueSource, schema: frozenset[str]) -> list[BehaviorRule]:
    rules: list[BehaviorRule] = []
    if MANAFLOW_KEYS[0] in schema:
        rules.append(_manaflow_rule(source, schema))
    reduction_key, radius_key = STAT_AURA_KEYS
    if reduction_key in schema:
        rules.append(
            _stat_rule(
                source,
                f"{DerivedStat.ATTACK_SPEED_PERCENT.value}_aura",
                StatAuraRule(
                    granted=DerivedStat.ATTACK_SPEED_PERCENT,
                    reduction=source.ref(reduction_key),
                    radius=source.ref(radius_key),
                    availability=StatAvailability.ALWAYS,
                    subject=Subject.TARGET,
                ),
            )
        )
    if THRESHOLD_REGEN_KEYS[1] in schema:
        threshold, share, tick, champion_cooldown, other_cooldown = THRESHOLD_REGEN_KEYS
        rules.append(
            _stat_rule(
                source,
                "threshold_regeneration",
                ThresholdRegenRule(
                    granted=DerivedStat.HEALTH_REGEN,
                    bonus_health_threshold=source.ref(threshold),
                    share_of_max_health=source.ref(share),
                    tick_interval=source.ref(tick),
                    champion_damage_cooldown=source.ref(champion_cooldown),
                    nonchampion_damage_cooldown=source.ref(other_cooldown),
                    availability=StatAvailability.ALWAYS,
                    subject=Subject.HOLDER,
                ),
            )
        )
    if ULTIMATE_REFUND_KEYS[0] in schema:
        base, per_lethality, window = ULTIMATE_REFUND_KEYS
        rules.append(
            _stat_rule(
                source,
                "ultimate_refund",
                UltimateRefundRule(
                    base_ratio=source.ref(base),
                    per_lethality_ratio=source.ref(per_lethality),
                    trigger_window=source.ref(window),
                    availability=StatAvailability.ALWAYS,
                    subject=Subject.HOLDER,
                ),
            )
        )
    if RESOURCE_RESTORE_KEYS[0] in schema:
        share, duration, ticks = RESOURCE_RESTORE_KEYS
        rules.append(
            _stat_rule(
                source,
                "resource_restore",
                ResourceRestoreRule(
                    granted=DerivedStat.MANA,
                    share_of_maximum=source.ref(share),
                    duration=source.ref(duration),
                    ticks=source.ref(ticks),
                    availability=StatAvailability.BUILD_OPTION,
                    subject=Subject.HOLDER,
                ),
            )
        )
    if ACTIVE_WINDOW_CAST_ECONOMY_KEYS[0] in schema:
        cost, cooldown_progress, window = ACTIVE_WINDOW_CAST_ECONOMY_KEYS
        rules.append(
            _stat_rule(
                source,
                "active_window_cast_economy",
                ActiveWindowCastEconomyRule(
                    resource_cost_multiplier=source.ref(cost),
                    basic_cooldown_progress_multiplier=source.ref(cooldown_progress),
                    window=source.ref(window),
                    availability=StatAvailability.BUILD_OPTION,
                    subject=Subject.HOLDER,
                ),
            )
        )
    return rules


def _restricted_channel_rules(source: ValueSource, schema: frozenset[str]) -> list[BehaviorRule]:
    return [
        _stat_rule(
            source,
            f"{channel.value}_channel",
            RestrictedChannelRule(channel=channel, amount=source.ref(key), availability=StatAvailability.ALWAYS, subject=Subject.HOLDER),
        )
        for key, channel in RESTRICTED_CHANNELS.items()
        if key in schema
    ]


def _penetration_channel_rule(source: ValueSource, entry: Mapping[str, Any]) -> BehaviorRule:
    bonus_only = bool(entry.get(ARMOR_PENETRATION_CHANNEL_KEY, False))
    return _stat_rule(
        source,
        ARMOR_PENETRATION_CHANNEL_TAG,
        PenetrationChannelRule(
            granted=(DerivedStat.ARMOR_PENETRATION_BONUS_PERCENT if bonus_only else DerivedStat.ARMOR_PENETRATION_PERCENT),
            availability=StatAvailability.ALWAYS,
            subject=Subject.HOLDER,
        ),
    )


def _compile_stat_derivation(family: RuleFamily, source: ValueSource, entry: Mapping[str, Any]) -> tuple[BehaviorRule, ...]:
    del family
    schema = _schema_keys(source, entry)
    rules = _stat_conversion_rules(source, schema)
    rules.extend(
        _stat_rule(
            source,
            f"{granted.value}_multiplier",
            StatMultiplierRule(granted=granted, share=source.ref(key), availability=StatAvailability.ALWAYS, subject=Subject.HOLDER),
        )
        for key, granted in STAT_MULTIPLIERS.items()
        if key in schema
    )
    rules.extend(_stacked_stat_rules(source, entry, schema))
    rules.extend(_flat_stat_grant_rules(source, entry, schema))
    rules.extend(_keyed_stat_rules(source, schema))
    rules.extend(_restricted_channel_rules(source, schema))
    if ARMOR_PENETRATION_CHANNEL_KEY in schema:
        rules.append(_penetration_channel_rule(source, entry))
    if not rules:
        elsewhere = sorted(reason for key, reason in STAT_DERIVATION_DECLARED_ELSEWHERE.items() if key in schema)
        if not elsewhere:
            raise RuntimeError(
                f"{source.label} is tagged into the stat-derivation "
                "family and carries none of its signature keys; a derivation "
                "that derives nothing is a parse that failed, not an item with "
                "no behaviour"
            )
    for rule in rules:
        validate_rule(rule)
    return tuple(rules)


_COMPILERS: Mapping[RuleFamily, Compiler] = {
    RuleFamily.ON_HIT_STRIKE: _compile_on_hit_strike,
    RuleFamily.CHARGED_STRIKE: _compile_charged_strike,
    RuleFamily.SPELLBLADE: _compile_spellblade,
    RuleFamily.CAST_PROC: _compile_cast_proc,
    RuleFamily.PERIODIC: _compile_periodic,
    RuleFamily.ACTIVE_CAST: _compile_active_cast,
    RuleFamily.SECONDARY_TARGET: _compile_secondary_target,
    RuleFamily.DELTA_AMP: _compile_delta_amp,
    RuleFamily.RESISTANCE_SHRED: _compile_resistance_shred,
    RuleFamily.CRIT_PROFILE: _compile_crit_profile,
    RuleFamily.DAMAGE_ROUTING: _compile_damage_routing,
    RuleFamily.OPENING_DEFENSE: _compile_defense,
    RuleFamily.THRESHOLD_DEFENSE: _compile_defense,
    RuleFamily.COMBAT_STATE: _compile_defense,
    RuleFamily.REACTIVE: _compile_defense,
    RuleFamily.SUSTAIN: _compile_sustain,
    RuleFamily.STAT_DERIVATION: _compile_stat_derivation,
    RuleFamily.ALLY_PACKET: _compile_ally_packet,
}


def registry_entries(owner: str) -> tuple[tuple[ValueRegistry, RuleFamily, Mapping[str, Any]], ...]:
    found: list[tuple[ValueRegistry, RuleFamily, Mapping[str, Any]]] = []
    item_entry = item_effects.ITEM_EFFECTS.get(owner)
    if isinstance(item_entry, Mapping):
        tag = item_entry.get("type")
        family = TAG_FAMILY.get(str(tag))
        if family is None:
            raise RuntimeError(
                f"ITEM_EFFECTS[{owner!r}] carries tag {tag!r}, which no family " "claims — extend TAG_FAMILY in the slice that models it"
            )
        found.append(("ITEM_EFFECTS", family, item_entry))
    ally_entry = item_effects.ALLY_ITEM_EFFECTS.get(owner)
    if isinstance(ally_entry, Mapping):
        found.append(("ALLY_ITEM_EFFECTS", RuleFamily.ALLY_PACKET, ally_entry))
    return tuple(found)


_BEHAVIOR_RULES_MEMO: dict[tuple[int, str], tuple[Any, Any, Any, tuple[BehaviorRule, ...]]] = {}


def _live_registry_records(owner: str) -> tuple[Any, Any, Any]:
    return (
        item_effects.ITEM_EFFECTS.get(owner),
        item_effects.ALLY_ITEM_EFFECTS.get(owner),
        rune_effects.RUNE_EFFECTS.get(owner) if owner in RUNE_AMP_SLOTS else None,
    )


PACKET_AUTHORING_FAMILIES: frozenset[RuleFamily] = frozenset(
    {
        RuleFamily.ACTIVE_CAST,
        RuleFamily.CAST_PROC,
        RuleFamily.CHARGED_STRIKE,
        RuleFamily.ON_HIT_STRIKE,
        RuleFamily.PERIODIC,
        RuleFamily.SECONDARY_TARGET,
        RuleFamily.SPELLBLADE,
    }
)


def declared_pricing_home(owner: str) -> str | None:
    homes = set()
    for rule in behavior_rules(owner):
        capability = trigger_stream.CAPABILITIES.get(rule.mechanic_id)
        if capability is None:
            continue
        pair = capability if capability.engine is trigger_stream.Engine.PAIR else trigger_stream.CAPABILITIES.get(capability.pair_of or "")
        homes.add((pair or capability).impl)
    return homes.pop() if len(homes) == 1 else None


def _validate_declared_pricing_homes(rules: tuple[BehaviorRule, ...]) -> None:
    for rule in rules:
        if rule.family not in PACKET_AUTHORING_FAMILIES:
            continue
        if rule.mechanic_id not in trigger_stream.CAPABILITIES:
            raise RuntimeError(
                f"{rule.owner!r} compiles {rule.mechanic_id!r} in the "
                f"{rule.family.value} family and trigger_stream.CAPABILITIES "
                "declares no capability for it, so no step owns its price"
            )


def behavior_rules(owner: str) -> tuple[BehaviorRule, ...]:
    key = (data_registry.data_version(), owner)
    cached = _BEHAVIOR_RULES_MEMO.get(key)
    if cached is not None:
        records = _live_registry_records(owner)
        if cached[0] is records[0] and cached[1] is records[1] and cached[2] is records[2]:
            return cached[3]
    entries = registry_entries(owner) + rune_amp_entries(owner)
    rules: list[BehaviorRule] = []
    for registry, family, entry in entries:
        source = ValueSource(registry, owner)
        for claimed in entry_families(registry, family, entry, owner):
            rules.extend(_COMPILERS[claimed](claimed, source, entry))
    compiled = tuple(rules)
    _validate_declared_pricing_homes(compiled)
    data_registry.store_for_generation(_BEHAVIOR_RULES_MEMO, key, (*_live_registry_records(owner), compiled))
    return compiled


def rune_amp_entries(owner: str) -> tuple[tuple[ValueRegistry, RuleFamily, Mapping[str, Any]], ...]:
    if owner not in RUNE_AMP_SLOTS:
        return ()
    entry = rune_effects.RUNE_EFFECTS.get(owner)
    if not isinstance(entry, Mapping):
        raise RuntimeError(
            f"{owner!r} declares an amp-chain slot and RUNE_EFFECTS holds no "
            "record for it — a declaration against a missing rune is a stop, "
            "not a rune that quietly amplifies nothing"
        )
    return (("RUNE_EFFECTS", RuleFamily.DELTA_AMP, entry),)


def declares_runtime_behaviour(rule: BehaviorRule) -> bool:
    return not isinstance(rule.payload, STAT_CHANNEL_PAYLOADS)


def rule_owners() -> frozenset[str]:
    return registry_owners() | frozenset(RUNE_AMP_SLOTS)


def entry_families(registry: ValueRegistry, family: RuleFamily, entry: Mapping[str, Any], owner: str) -> tuple[RuleFamily, ...]:
    keys = _schema_keys(ValueSource(registry, owner), entry)
    extra = tuple(declared for key, declared in SECONDARY_KEY_FAMILY[registry].items() if key in keys and declared is not family)
    return (family, *dict.fromkeys(extra))


def declared_tags() -> frozenset[str]:
    return frozenset(
        str(entry.get("type"))
        for owner in registry_owners()
        for registry, family, entry in registry_entries(owner)
        if registry == "ITEM_EFFECTS" and _COMPILERS[family](family, ValueSource(registry, owner), entry)
    )


def registry_owners() -> frozenset[str]:
    return frozenset(item_effects.ITEM_EFFECTS) | frozenset(item_effects.ALLY_ITEM_EFFECTS)


def declared_owners() -> frozenset[str]:
    return frozenset(owner for owner in registry_owners() if behavior_rules(owner))


def undeclared_owners() -> frozenset[str]:
    return registry_owners() - declared_owners()


def undeclared_entry_count() -> int:
    return sum(len(registry_entries(owner)) for owner in sorted(undeclared_owners()))


def build_context(owner: str, facts: FightFacts) -> BuildContext:
    return BuildContext(
        level=facts.level,
        owner=owner,
        data_version=data_registry.data_version(),
        fight_duration_seconds=facts.fight_duration_seconds,
        target_bonus_health=facts.target_bonus_health,
        holder_is_melee=facts.holder_is_melee,
    )


def built_per_rule[T](
    rules: Sequence[BehaviorRule], build: Callable[[BehaviorRule, BuildContext], T], *, facts: FightFacts
) -> tuple[T, ...]:
    return tuple(build(rule, build_context(rule.owner, facts)) for rule in rules)


def _validate_tag_closure(tags: frozenset[str] | None = None) -> None:
    known = frozenset(item_effects.known_effect_types()) if tags is None else tags
    mapped = frozenset(TAG_FAMILY)
    if mapped != known:
        missing = sorted(known - mapped)
        extra = sorted(mapped - known)
        raise RuntimeError("TAG_FAMILY must be total over item_effects' effect tags; " f"unmapped={missing} unknown={extra}")
    for tag, family in TAG_FAMILY.items():
        if not isinstance(family, RuleFamily):
            raise RuntimeError(f"TAG_FAMILY[{tag!r}] is not a RuleFamily")


def _validate_h4_closure() -> None:
    if len(H4_DEAD_TAGS) != 4 or len(H4_SELF_REFERENTIAL_TAGS) != 6:
        raise RuntimeError(
            "H4 is a four/six split: four dead tags and six self-referential "
            "ones. Changing the membership is the human's decision, not a "
            "consequence of an edit here"
        )
    ten = H4_DEAD_TAGS | H4_SELF_REFERENTIAL_TAGS
    if H4_DEAD_TAGS & H4_SELF_REFERENTIAL_TAGS:
        raise RuntimeError("a tag cannot be both dead and self-referential")
    unknown = sorted(ten - frozenset(TAG_FAMILY))
    if unknown:
        raise RuntimeError(f"H4 names tags no registry declares: {unknown}")
    unreasoned = sorted(ten - frozenset(H4_TAG_REASONS))
    if unreasoned or frozenset(H4_TAG_REASONS) != ten:
        raise RuntimeError("every H4 tag carries an explicit reason for the family it " f"fails closed into; missing={unreasoned}")


def _validate_action_kind_closure(kinds: frozenset[Any] | None = None) -> None:
    mapped = frozenset(ACTION_KIND_FAMILY)
    declared = frozenset(ActionKind) if kinds is None else kinds
    if mapped != declared:
        raise RuntimeError(
            "ACTION_KIND_FAMILY must be total over ActionKind; unmapped="
            f"{sorted(str(getattr(kind, 'value', kind)) for kind in declared - mapped)}"
        )


def _validate_defense_source_closure(mechanics: frozenset[DefenseMechanic] | None = None) -> None:
    declared = frozenset(DefenseMechanic) if mechanics is None else mechanics
    mapped = frozenset(DEFENSE_SOURCE_FAMILY)
    if mapped != declared:
        raise RuntimeError(
            "DEFENSE_SOURCE_FAMILY must name every DefenseMechanic; unmapped="
            f"{sorted(str(getattr(m, 'value', m)) for m in declared - mapped)} "
            f"stale={sorted(str(getattr(m, 'value', m)) for m in mapped - declared)}"
        )


def _validate_event_certification(certified: Mapping[DefenseMechanic, str] | None = None) -> None:
    claimed = EVENT_CERTIFIED_MECHANICS if certified is None else certified
    known = frozenset(DEFENSE_DECLARATIONS) | frozenset(UNDECLARED_DEFENSE_MECHANICS)
    unknown = sorted(str(getattr(mechanic, "value", mechanic)) for mechanic in frozenset(claimed) - known)
    if unknown:
        raise RuntimeError("every event-certified mechanic is one this catalog declares or " f"cites; unknown={unknown}")
    unexplained = sorted(str(getattr(mechanic, "value", mechanic)) for mechanic, reason in claimed.items() if not str(reason).strip())
    if unexplained:
        raise RuntimeError(
            "an event-certified mechanic withholds a calculation, so each one "
            f"states why its timing cannot be inferred; unexplained={unexplained}"
        )


def _validate_defense_migration() -> None:
    declared = frozenset(DEFENSE_DECLARATIONS)
    covered = declared | frozenset(UNDECLARED_DEFENSE_MECHANICS)
    unnamed = sorted(mechanic.value for mechanic in frozenset(DefenseMechanic) - covered)
    if unnamed:
        raise RuntimeError(
            "every DefenseMechanic is either declared with the entry shape "
            "that carries it or owned by a champion; unshaped="
            f"{unnamed}"
        )
    for mechanic, declaration in DEFENSE_DECLARATIONS.items():
        if not declaration.shape.requires:
            raise RuntimeError(f"{mechanic.value} declares no signature key, so no entry " "could ever carry it")
        for field in declaration.writes:
            if field not in DEFENSE_FIELD_COMBINE:
                raise RuntimeError(f"{mechanic.value} writes {field} with no declared combine")
    _validate_defense_entry_closure()


def _validate_defense_entry_closure() -> None:
    unclaimed: list[str] = []
    for owner, entry in item_effects.ITEM_EFFECTS.items():
        if not isinstance(entry, Mapping) or not _tagged_a_defense(entry):
            continue
        if not _claimed_by_a_defense(entry):
            unclaimed.append(owner)
    if unclaimed:
        raise RuntimeError(
            "every entry tagged as a defence must be claimed by one declared " f"mechanic's signature key; unclaimed={sorted(unclaimed)}"
        )


def _validate_defense_receipts() -> None:
    for mechanic, declaration in DEFENSE_DECLARATIONS.items():
        if mechanic in DEFENSE_RECEIPTS:
            continue
        for owner, entry in item_effects.ITEM_EFFECTS.items():
            if not isinstance(entry, Mapping) or not declaration.shape.claims(entry):
                continue
            if CITATION_KEYS - frozenset(entry):
                raise RuntimeError(
                    f"{mechanic.value} declares no constant receipt and "
                    f"ITEM_EFFECTS[{owner!r}] carries no complete citation of "
                    "its own, so the rule would be declared against an "
                    "unsourced number"
                )


def _validate_compilers() -> None:
    families = frozenset(RuleFamily)
    if len(families) != RULE_FAMILY_COUNT:
        raise RuntimeError(f"RuleFamily is closed at {RULE_FAMILY_COUNT}; it now has " f"{len(families)} members")
    if frozenset(_COMPILERS) != families:
        raise RuntimeError(
            "_COMPILERS must be total over RuleFamily; unmapped=" f"{sorted(family.value for family in families - frozenset(_COMPILERS))}"
        )


def _validate_delta_amp_migration() -> None:
    declared = frozenset(tag for tag, family in TAG_FAMILY.items() if family is RuleFamily.DELTA_AMP)
    named = MIGRATED_DELTA_AMP_TAGS | frozenset(DELTA_AMP_UNMIGRATED_TAGS)
    if MIGRATED_DELTA_AMP_TAGS & frozenset(DELTA_AMP_UNMIGRATED_TAGS):
        raise RuntimeError("a delta-amp tag cannot be both migrated and awaiting a slice")
    if named != declared:
        raise RuntimeError(
            "every delta_amp tag is either migrated or carries the slice that "
            f"retires it; unnamed={sorted(declared - named)} "
            f"stale={sorted(named - declared)}"
        )


def _validate_target_health_gate_closure() -> None:
    gated = frozenset(owner for owner, slot in RUNE_AMP_SLOTS.items() if slot is AmpChainSlot.TARGET_HEALTH_GATE)
    declared = frozenset(TARGET_HEALTH_GATE_DIRECTIONS)
    if gated != declared:
        raise RuntimeError(
            "every target-health-gated rune declares which side it arms on; "
            f"undeclared={sorted(gated - declared)} "
            f"stale={sorted(declared - gated)}"
        )


def _validate_ally_packet_migration() -> None:
    declared = frozenset(AllyProducer)
    migrated = frozenset(ALLY_PACKET_DECLARATIONS)
    if migrated != declared:
        raise RuntimeError("every AllyProducer is declared; " f"undeclared={sorted(p.value for p in declared - migrated)}")
    if frozenset(ALLY_ENTRY_SHAPES) != declared:
        raise RuntimeError(
            "every AllyProducer declares the entry shape that carries it; "
            f"unshaped={sorted(p.value for p in declared - frozenset(ALLY_ENTRY_SHAPES))}"
        )


def _validate_ally_entry_closure() -> None:
    unclaimed = sorted(
        owner
        for owner, entry in item_effects.ALLY_ITEM_EFFECTS.items()
        if isinstance(entry, Mapping) and not producers_for("ALLY_ITEM_EFFECTS", entry)
    )
    if unclaimed:
        raise RuntimeError(
            "every ALLY_ITEM_EFFECTS record is an ally packet by construction "
            "and must match one producer's value keys; unclaimed="
            f"{unclaimed}"
        )
    carried = {
        producer
        for registry, records in (("ITEM_EFFECTS", item_effects.ITEM_EFFECTS), ("ALLY_ITEM_EFFECTS", item_effects.ALLY_ITEM_EFFECTS))
        for entry in records.values()
        if isinstance(entry, Mapping)
        for producer in producers_for(registry, entry)
    }
    orphans = sorted(producer.value for producer in frozenset(AllyProducer) - carried)
    if orphans:
        raise RuntimeError(f"these producers are declared and no registry record carries " f"them: {orphans}")


def validate_catalog() -> None:
    _validate_tag_closure()
    _validate_h4_closure()
    _validate_action_kind_closure()
    _validate_defense_source_closure()
    _validate_event_certification()
    _validate_defense_migration()
    _validate_defense_receipts()
    _validate_compilers()
    _validate_delta_amp_migration()
    _validate_target_health_gate_closure()
    _validate_ally_packet_migration()
    _validate_ally_entry_closure()


validate_catalog()


__all__ = [
    "ACKNOWLEDGED_READING_DIVERGENCES",
    "ACTION_KIND_FAMILY",
    "ALLY_DELTA_AMP_KEYS",
    "ALLY_DELTA_AMP_SLOTS",
    "ALLY_ENTRY_SHAPES",
    "ALLY_PACKET_DECLARATIONS",
    "AMP_COMPILABILITY",
    "ASSUMED_CARVE_LEADING_ABILITY_HITS",
    "CACHED_HEALTH_GATE_WORDS",
    "CACHED_ITEM_SOURCE",
    "CACHED_RUNE_SOURCE",
    "CITATION_KEYS",
    "COMBAT_START",
    "COMPILED_KERNEL_CANNOT_AMP",
    "COMPILED_KERNEL_CANNOT_STAGE",
    "COMPILED_KERNEL_CAN_AMP",
    "COMPILED_SUPPORT_KINDS",
    "DEFENSE_DECLARATIONS",
    "DEFENSE_RECEIPTS",
    "DEFENSE_SOURCE_FAMILY",
    "DELTA_AMP_UNMIGRATED_TAGS",
    "EVENT_CERTIFIED_MECHANICS",
    "H4_DEAD_TAGS",
    "H4_SELF_REFERENTIAL_TAGS",
    "H4_TAG_REASONS",
    "MIGRATED_DELTA_AMP_TAGS",
    "MULTIPLIER_ORIGIN",
    "NO_LEADING_STACKS",
    "ON_HIT_FORMULA_FLOORS",
    "ON_HIT_FORMULA_TERMS",
    "PER_ABILITY_HIT_BEHAVIOR",
    "RUNE_AMP_SLOTS",
    "TAG_FAMILY",
    "TARGET_HEALTH_GATE_DIRECTIONS",
    "UNDECLARED_DEFENSE_MECHANICS",
    "AllyPacketDeclaration",
    "Compiler",
    "DefenseDeclaration",
    "DefenseShape",
    "EntryShape",
    "TermSchema",
    "behavior_rules",
    "build_context",
    "built_per_rule",
    "cached_source_receipt",
    "declared_owners",
    "declared_tags",
    "declares_runtime_behaviour",
    "defense_mechanics_for",
    "entry_families",
    "owners_for",
    "producers_for",
    "registry_entries",
    "registry_owners",
    "rule_owners",
    "rune_amp_entries",
    "undeclared_entry_count",
    "undeclared_owners",
    "validate_catalog",
]
