from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from enum import Enum
from functools import partial
from types import MappingProxyType
from typing import Any, NamedTuple

from .ability_spec import Disposition, ZeroPolicy
from .champions.inputs import champion_stat
from .data_fetcher import fetch_rune_data
from .item_effects import DamageInputs
from .request_parsing import request_positional_string_list, request_string_list
ADAPTIVE_FORCE_KEY = "adaptive_force"
DEFAULT_LEVEL_COUNT = 18
SHARDS_KEY = "shards"
RESERVED_CACHE_KEYS = (SHARDS_KEY, ADAPTIVE_FORCE_KEY)
from .stack_rules import StackRule
from .state_timeline import SourceReceipt
from .timed_stacks import TimedStackState

def _load_rune_cache() -> dict[str, Any]:
    try:
        return dict(fetch_rune_data())
    except FileNotFoundError:
        return {}

def _split_cache(contents: Mapping[str, Any],) -> tuple[dict[str, dict[str, Any]], dict[str, Any], dict[str, Any]]:
    if not contents:
        return {}, {}, {}
    for key in (SHARDS_KEY, ADAPTIVE_FORCE_KEY):
        if not isinstance(contents.get(key), Mapping):
            raise KeyError(f"data/runes.json has no {key!r} table")
    runes = {name: entry for name, entry in contents.items() if name not in RESERVED_CACHE_KEYS}
    return (runes, dict(contents[SHARDS_KEY]), dict(contents[ADAPTIVE_FORCE_KEY]),)

RUNE_EFFECTS: dict[str, dict[str, Any]]
RUNE_SHARDS: dict[str, Any]
ADAPTIVE_FORCE: dict[str, Any]
RUNE_EFFECTS, RUNE_SHARDS, ADAPTIVE_FORCE = _split_cache(_load_rune_cache())

def at_level(values: "tuple[float, ...] | list[float]", level: int) -> float:
    return values[max(1, min(level, len(values))) - 1]

def _slot_word(rune_name: str) -> str:
    row = RUNE_EFFECTS.get(rune_name, {}).get("row", 0)
    return "keystone" if int(row or 0) == 0 else "rune"

def breakdown_key(rune_name: str) -> str:
    return f"{_slot_word(rune_name)}_{rune_name}"

def display_name(rune_name: str) -> str:
    return f"{rune_name} ({_slot_word(rune_name)})"

def refresh_rune_effects() -> None:
    runes, shards, adaptive = _split_cache(_load_rune_cache())
    RUNE_EFFECTS.clear()
    RUNE_EFFECTS.update(runes)
    RUNE_SHARDS.clear()
    RUNE_SHARDS.update(shards)
    ADAPTIVE_FORCE.clear()
    ADAPTIVE_FORCE.update(adaptive)

def rune_effect_value(rune_name: str, key: str) -> float:
    entry = RUNE_EFFECTS.get(rune_name)
    if not isinstance(entry, Mapping):
        raise KeyError(f"RUNE_EFFECTS[{rune_name!r}] is missing")
    effects = entry.get("effects")
    effects = effects if isinstance(effects, Mapping) else {}
    top_level = entry.get(key) is not None
    if top_level and effects.get(key) is not None:
        raise KeyError(
            f"RUNE_EFFECTS[{rune_name!r}] holds {key!r} at both levels; two "
            "numbers under one name is a parse defect, not a preference"
        )
    if top_level:
        return RuneValues(rune_name, entry).number(key)
    return RuneValues(rune_name, effects).number(key)

class RuneTrigger(Enum):
    DAMAGE_INSTANCES = "damage_instances"
    BASIC_ATTACKS = "basic_attacks"
    DAMAGING_CASTS = "damaging_casts"
    IMPAIRED_INSTANCES = "impaired_instances"
    SELF_SHIELD_EVENTS = "self_shield_events"

def _always_armed(options: "Mapping[str, Mapping[str, float]]") -> bool:
    del options
    return True

ASSUMPTIONS: tuple[str, ...] = (
    "Unsealed Spellbook is the one keystone that books no damage. It is a "
    "summoner-spell selection state: the user chooses the equipped spells and "
    "each swap, and every summoner spell has its own effect (damage, shield, "
    "heal, movement, or CC). The cached wiki template (data/runes.json) "
    "carries empty 'effects' and a null 'cooldown', and its swap-cooldown "
    "sentences use unresolved {{#var:...}} placeholders, so the rune itself "
    "states no combat number. It compiles to a RuneNoDamageEffect with a "
    "STRUCTURAL_ZERO disposition: selectable, listed as implemented, and "
    "publishing its receipt in the fight notes rather than refusing at the "
    "API boundary.",
    "The compiler reads only keys a keystone's own template authored. Some "
    "registry entries carry mis-attributed generic-parse keys (Lethal Tempo "
    "and Conqueror record a 'deathfire_tick_interval_seconds' from the shared "
    "'every N seconds' prose; Arcane Comet records its max-range ratio pair "
    "under 'deathfire_*' keys). These are parser false positives: no compiler "
    "reads them, they must never be treated as sourced values, and fixing "
    "them belongs to rune_parser (generic regexes must be Deathfire-scoped).",
    "Arcane Comet's proc is priced at the assumed 375-unit travel distance "
    "(mid-range poke); every comet is assumed to land. Aery's return travel "
    "has no sourced duration, so the next signal uses the sourced linger "
    "boundary as a lower bound. First Strike assumes the user initiates "
    "combat. These assumptions are disclosed in the fight notes by the "
    "engine.",
    "Dark Harvest's sourced 1.75s delay is the Soul-reap delay; the wiki "
    "prices the damage as immediate on the triggering hit. The compiler "
    "stores the value generically as proc_delay_seconds, and any engine that "
    "lands the damage at trigger + delay is making an engine-side choice.",
)

def zero_receipts(rune_name: str, zero_policy: ZeroPolicy, disclosures: tuple[str, ...] = ()) -> tuple[str, ...]:
    verdict = ("deals no damage in any fight" if zero_policy.disposition is Disposition.STRUCTURAL_ZERO else "is not priced")
    return (f"{rune_name} {verdict}: {zero_policy.reason}.", *disclosures)

@dataclass(frozen=True, slots=True)
class RuneProcEffect:
    rune_name: str
    breakdown_key: str
    display_name: str
    stacks_required: int
    stack_window_seconds: float | None
    cooldown_seconds: float
    proc_delay_seconds: float
    raw_damage: Callable[[DamageInputs], float]
    damage_type: Callable[[Mapping[str, float]], str]
    trigger: RuneTrigger = RuneTrigger.DAMAGE_INSTANCES
    consumes_stacks: bool = True
    disclosures: tuple[str, ...] = ()
    armed: "Callable[[Mapping[str, Mapping[str, float]]], bool]" = _always_armed

class RuneHealTrigger(Enum):
    DAMAGE_DEALT = "damage_dealt"
    IMPAIRING_INSTANCES = "impairing_instances"
    TAKEDOWNS = "takedowns"

@dataclass(frozen=True, slots=True)
class RuneHealEffect:
    rune_name: str
    trigger: RuneHealTrigger
    cooldown_seconds: float
    delay_seconds: float
    amount: Callable[[DamageInputs], float]
    disclosures: tuple[str, ...] = ()

    @property
    def source(self) -> str:
        return display_name(self.rune_name)

@dataclass(frozen=True, slots=True)
class RuneRegenerationEffect:
    rune_name: str
    missing_health_ratio: float
    duration_seconds: float
    disclosures: tuple[str, ...] = ()

    @property
    def source(self) -> str:
        return display_name(self.rune_name)

@dataclass(frozen=True, slots=True)
class RunePlatingEffect:
    rune_name: str
    flat_by_level: tuple[float, ...]
    hits: int
    window_seconds: float
    cooldown_seconds: float
    disclosures: tuple[str, ...] = ()

    @property
    def source(self) -> str:
        return display_name(self.rune_name)

@dataclass(frozen=True, slots=True)
class RuneNoDamageEffect:
    rune_name: str
    zero_policy: ZeroPolicy
    disclosures: tuple[str, ...] = ()

    @property
    def receipts(self) -> tuple[str, ...]:
        return zero_receipts(self.rune_name, self.zero_policy, self.disclosures)

@dataclass(frozen=True, slots=True)
class RuneWindowAmpEffect:
    rune_name: str
    breakdown_key: str
    display_name: str
    activation_gold: float
    gold_conversion_melee: float
    gold_conversion_ranged: float

    def gold_conversion(self, is_melee: bool) -> float:
        return self.gold_conversion_melee if is_melee else self.gold_conversion_ranged

@dataclass(frozen=True, slots=True)
class RuneProcAmpEffect:
    rune_name: str
    breakdown_key: str
    display_name: str
    stacks_required: int
    stack_duration_seconds: float
    cooldown_seconds: float
    raw_damage: Callable[[DamageInputs], float]
    damage_type: Callable[[Mapping[str, float]], str]

    @property
    def amp_breakdown_key(self) -> str:
        return f"{self.breakdown_key} amp"

    @property
    def amp_display_name(self) -> str:
        return f"{self.rune_name} amp ({_slot_word(self.rune_name)})"

@dataclass(frozen=True, slots=True)
class RuneAbilityProcEffect:
    rune_name: str
    breakdown_key: str
    display_name: str
    cooldown_by_level: tuple[float, ...]
    proc_delay_seconds: float
    assumed_travel_distance: float
    distance_amp_ratio: float
    raw_damage: Callable[[DamageInputs], float]
    damage_type: Callable[[Mapping[str, float]], str]

    def cooldown_at(self, level: int) -> float:
        return at_level(self.cooldown_by_level, level)

class RuneStat(Enum):
    ADAPTIVE_FORCE = "adaptive_force"
    ATTACK_SPEED_PERCENT = "attack_speed_percent"
    ABILITY_HASTE = "ability_haste"
    BASIC_ABILITY_HASTE = "basic_ability_haste"
    ULTIMATE_HASTE = "ultimate_haste"
    ITEM_HASTE = "item_haste"
    LIFESTEAL_PERCENT = "lifesteal_percent"
    MOVE_SPEED_PERCENT = "move_speed_percent"
    MOVE_SPEED_FLAT = "move_speed_flat"
    BONUS_HEALTH = "bonus_health"
    LETHALITY = "lethality"
    MAGIC_PENETRATION_FLAT = "magic_penetration_flat"
    ARMOR = "armor"
    MAGIC_RESIST = "magic_resist"
    HEAL_AND_SHIELD_POWER = "heal_and_shield_power_percent"
    MAX_MANA = "max_mana"

class RuneOptionKind(Enum):
    SWITCH = "switch"
    COUNT = "count"

@dataclass(frozen=True, slots=True)
class RuneOption:
    key: str
    label: str
    kind: RuneOptionKind
    default: float
    bounds: tuple[float, float]
    disclosure: str

    def as_catalog_entry(self) -> dict[str, Any]:
        return {
            "key": self.key,
            "label": self.label,
            "kind": self.kind.value,
            "default": self.default,
            "minimum": self.bounds[0],
            "maximum": self.bounds[1],
            "disclosure": self.disclosure,
        }

    def validated(self, value: object) -> float:
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ValueError(f"rune option {self.key!r} must be a number")
        number = float(value)
        if number != int(number):
            raise ValueError(f"rune option {self.key!r} must be a whole number")
        low, high = self.bounds
        if not low <= number <= high:
            raise ValueError(f"rune option {self.key!r} must be between {low:g} and {high:g}")
        return number

def _option_value(options: Mapping[str, Mapping[str, float]], rune_name: str, key: str, default: float,) -> float:
    value = options.get(rune_name, {}).get(key)
    return default if value is None else float(value)

def armed_by_option(rune_name: str, key: str, default: float = 0.0) -> Callable[[Mapping[str, Mapping[str, float]]], bool]:

    def armed(options: Mapping[str, Mapping[str, float]]) -> bool:
        return bool(_option_value(options, rune_name, key, default))

    return armed

def stack_count_option(rune_name: str, key: str, label: str, disclosure: str, *, ceiling_key: str = "max_stacks",) -> RuneOption:
    ceiling = rune_effect_value(rune_name, ceiling_key)
    if ceiling < 1.0:
        raise KeyError(f"RUNE_EFFECTS[{rune_name!r}] {ceiling_key} is {ceiling:g} and " "bounds nothing — wiki parse degraded")
    return RuneOption(
        key=key,
        label=label,
        kind=RuneOptionKind.COUNT,
        default=0.0,
        bounds=(0.0, ceiling),
        disclosure=f"{disclosure} The count runs 0 to {ceiling:g}, 0 by default.",
    )

@dataclass(frozen=True, slots=True)
class RuneStatContext:
    level: int
    is_melee: bool
    options: Mapping[str, Mapping[str, float]]
    item_stat_types: int = 0

    def option(self, rune_name: str, key: str, default: float) -> float:
        return _option_value(self.options, rune_name, key, default)

@dataclass(frozen=True, slots=True)
class RuneStatGrantEffect:
    rune_name: str
    stat: RuneStat
    amount: Callable[[RuneStatContext], float]
    disclosures: tuple[str, ...] = ()

@dataclass(frozen=True, slots=True)
class RuneMultiStatGrantEffect:
    rune_name: str
    stats: tuple[RuneStat, ...]
    amounts: Callable[[RuneStatContext], Mapping[RuneStat, float]]
    disclosures: tuple[str, ...] = ()

    def declared_amounts(self, context: RuneStatContext) -> Mapping[RuneStat, float]:
        amounts = self.amounts(context)
        undeclared = sorted(stat.value for stat in amounts if stat not in set(self.stats))
        if undeclared:
            raise KeyError(
                f"rune {self.rune_name!r} granted into undeclared channels "
                f"{undeclared} — a stat rune's channels are declared, not "
                "discovered at apply time"
            )
        return amounts

RUNE_RECEIPT_ONLY_KINDS = (RuneStatGrantEffect, RuneMultiStatGrantEffect, RuneHealEffect, RuneRegenerationEffect, RunePlatingEffect,)

@dataclass(frozen=True, slots=True)
class KeystoneAeryEffect:
    rune_name: str
    breakdown_key: str
    display_name: str
    damage_by_level: tuple[float, ...]
    shield_by_level: tuple[float, ...]
    bonus_ad_ratio: float
    ap_ratio: float
    damage_flight_seconds: float
    shield_flight_seconds: float
    shield_duration_seconds: float
    linger_seconds: float
    damage_type: Callable[[Mapping[str, float]], str]
    unpriced_receipts: tuple[str, ...] = ()

    def raw_damage(self, inputs: DamageInputs) -> float:
        return leveled_adaptive_damage(self.damage_by_level, self.bonus_ad_ratio, self.ap_ratio, inputs)

    def raw_shield(self, inputs: DamageInputs) -> float:
        stats = inputs.champion_stats
        return (
            at_level(self.shield_by_level, inputs.level)
            + self.bonus_ad_ratio * champion_stat(stats, "bonus_attack_damage")
            + self.ap_ratio * champion_stat(stats, "ability_power")
        )

    def shield_amount(self, level: int, stats: Mapping[str, float]) -> float:
        return self.raw_shield(
            DamageInputs(champion_stats=stats, level=level, is_melee=False, target_max_health=0.0, target_current_health=0.0,)
        )

@dataclass(frozen=True, slots=True)
class KeystoneGuardianEffect:
    rune_name: str
    breakdown_key: str
    display_name: str
    threshold_by_level: tuple[float, ...]
    shield_by_level: tuple[float, ...]
    cooldown_by_level: tuple[float, ...]
    ap_ratio: float
    bonus_health_ratio: float
    trigger_window_seconds: float
    shield_duration_seconds: float
    unpriced_receipts: tuple[str, ...] = ()

    def threshold_at(self, level: int) -> float:
        return at_level(self.threshold_by_level, level)

    def cooldown_at(self, level: int) -> float:
        return at_level(self.cooldown_by_level, level)

    def shield_amount(self, level: int, stats: Mapping[str, float]) -> float:
        return (
            at_level(self.shield_by_level, level)
            + self.ap_ratio * champion_stat(stats, "ability_power")
            + self.bonus_health_ratio * champion_stat(stats, "bonus_health")
        )

@dataclass(frozen=True, slots=True)
class KeystoneAftershockEffect:
    rune_name: str
    breakdown_key: str
    display_name: str
    resistance_cap_by_level: tuple[float, ...]
    shockwave_damage_by_level: tuple[float, ...]
    cooldown_seconds: float
    flat_armor: float
    flat_magic_resistance: float
    bonus_armor_ratio: float
    bonus_magic_resistance_ratio: float
    bonus_health_ratio: float
    duration_seconds: float
    shockwave_radius: float
    unpriced_receipts: tuple[str, ...] = ()

    def resistance_bonus(self, level: int, stats: Mapping[str, float], resistance_type: str) -> float:
        if resistance_type == "armor":
            base = self.flat_armor
            ratio = self.bonus_armor_ratio
            stat_key = "bonus_armor"
        elif resistance_type == "magic_resistance":
            base = self.flat_magic_resistance
            ratio = self.bonus_magic_resistance_ratio
            stat_key = "bonus_magic_resistance"
        else:
            raise ValueError(f"Aftershock has unknown resistance type {resistance_type!r}")
        uncapped = base + ratio * stats.get(stat_key, 0.0)
        return min(uncapped, at_level(self.resistance_cap_by_level, level))

    def shockwave_raw_damage(self, level: int, stats: Mapping[str, float]) -> float:
        return at_level(self.shockwave_damage_by_level, level) + self.bonus_health_ratio * champion_stat(stats, "bonus_health")

@dataclass(frozen=True, slots=True)
class KeystoneGraspEffect:
    rune_name: str
    breakdown_key: str
    display_name: str
    damage_melee_ranged_ratios: tuple[float, float]
    heal_melee_ranged_ratios: tuple[float, float]
    bonus_health_melee_ranged: tuple[float, float]
    stack_cadence_seconds: float
    stack_generation_seconds: float
    max_stacks: int
    ready_window_seconds: float
    unpriced_receipts: tuple[str, ...] = ()

    @staticmethod
    def _select(values: tuple[float, float], is_melee: bool) -> float:
        return values[0 if is_melee else 1]

    def damage_ratio(self, is_melee: bool) -> float:
        return self._select(self.damage_melee_ranged_ratios, is_melee)

    def heal_ratio(self, is_melee: bool) -> float:
        return self._select(self.heal_melee_ranged_ratios, is_melee)

    def bonus_health(self, is_melee: bool) -> float:
        return self._select(self.bonus_health_melee_ranged, is_melee)

    def raw_damage(self, stats: Mapping[str, float], is_melee: bool) -> float:
        return self.damage_ratio(is_melee) * champion_stat(stats, "health")

    def heal_amount(self, stats: Mapping[str, float], is_melee: bool) -> float:
        return self.heal_ratio(is_melee) * champion_stat(stats, "health")

@dataclass(frozen=True, slots=True)
class KeystoneHailOfBladesEffect:
    rune_name: str
    breakdown_key: str
    display_name: str
    damage_by_level: tuple[float, ...]
    bonus_ad_ratio: float
    ap_ratio: float
    bonus_attack_speed_melee_ranged: tuple[float, float]
    initial_stacks: int
    stack_duration_seconds: float
    reset_stack_limit: int
    cooldown_seconds: float
    unpriced_receipts: tuple[str, ...] = ()

    @staticmethod
    def _select(values: tuple[float, float], is_melee: bool) -> float:
        return values[0 if is_melee else 1]

    def bonus_attack_speed_percent(self, is_melee: bool) -> float:
        return self._select(self.bonus_attack_speed_melee_ranged, is_melee)

    def raw_damage(self, inputs: DamageInputs) -> float:
        return leveled_adaptive_damage(self.damage_by_level, self.bonus_ad_ratio, self.ap_ratio, inputs)

@dataclass(frozen=True, slots=True)
class KeystoneLethalTempoEffect:
    rune_name: str
    breakdown_key: str
    display_name: str
    bolt_damage_melee_by_level: tuple[float, ...]
    bolt_damage_ranged_by_level: tuple[float, ...]
    attack_speed_percent_melee_ranged: tuple[float, float]
    bolt_damage_increase_ratio_melee_ranged: tuple[float, float]
    max_stacks: int
    stack_duration_seconds: float
    expiry_step_seconds: float
    damage_type: Callable[[Mapping[str, float]], str]
    unpriced_receipts: tuple[str, ...] = ()

    @staticmethod
    def _select(values: tuple[float, float], is_melee: bool) -> float:
        return values[0 if is_melee else 1]

    def attack_speed_percent(self, is_melee: bool, stacks: int) -> float:
        return self._select(self.attack_speed_percent_melee_ranged, is_melee) * max(0, min(int(stacks), self.max_stacks))

    def bolt_raw_damage(self, inputs: DamageInputs, is_melee: bool, stacks: int) -> float:
        table = (self.bolt_damage_melee_by_level if is_melee else self.bolt_damage_ranged_by_level)
        base = at_level(table, inputs.level)
        total_bonus_attack_speed = champion_stat(inputs.champion_stats, "bonus_attack_speed") + self.attack_speed_percent(is_melee, stacks)
        increase = self._select(self.bolt_damage_increase_ratio_melee_ranged, is_melee)
        return base * (1.0 + total_bonus_attack_speed * increase)

@dataclass(frozen=True, slots=True)
class KeystoneGlacialEffect:
    rune_name: str
    breakdown_key: str
    display_name: str
    cooldown_seconds: float
    ray_count: int
    zone_radius_units: float
    zone_width_units: float
    zone_base_duration_seconds: float
    zone_duration_cc_ratio: float
    slow_base_ratio: float
    slow_bonus_ad_ratio_per_100: float
    slow_ap_ratio_per_100: float
    slow_heal_shield_ratio_per_10: float
    damage_reduction_ratio: float
    unpriced_receipts: tuple[str, ...] = ()

    def zone_duration(self, cc_duration: float) -> float:
        return self.zone_base_duration_seconds + self.zone_duration_cc_ratio * max(0.0, cc_duration)

    def slow_ratio(self, stats: Mapping[str, float]) -> float:
        return (
            self.slow_base_ratio
            + self.slow_bonus_ad_ratio_per_100
            * max(0.0, champion_stat(stats, "bonus_attack_damage"))
            / 100.0
            + self.slow_ap_ratio_per_100
            * max(0.0, champion_stat(stats, "ability_power"))
            / 100.0
            + self.slow_heal_shield_ratio_per_10
            * max(0.0, champion_stat(stats, "heal_and_shield_power_percent"))
            / 10.0
        )

@dataclass(frozen=True, slots=True)
class KeystoneStormraiderEffect:
    rune_name: str
    breakdown_key: str
    display_name: str
    cooldown_by_level: tuple[float, ...]
    damage_threshold_ratio: float
    damage_window_seconds: float
    bonus_move_speed_melee_ranged: tuple[float, float]
    slow_resist_ratio: float
    duration_seconds: float
    unpriced_receipts: tuple[str, ...] = ()

    def cooldown_at(self, level: int) -> float:
        return at_level(self.cooldown_by_level, level)

    def bonus_move_speed_percent(self, is_melee: bool) -> float:
        return self.bonus_move_speed_melee_ranged[0 if is_melee else 1]

@dataclass(frozen=True, slots=True)
class KeystoneFleetEffect:
    rune_name: str
    breakdown_key: str
    display_name: str
    heal_melee_by_level: tuple[float, ...]
    heal_ranged_by_level: tuple[float, ...]
    bonus_ad_ratio_melee_ranged: tuple[float, float]
    ap_ratio_melee_ranged: tuple[float, float]
    bonus_move_speed_melee_ranged: tuple[float, float]
    minion_heal_effectiveness: float
    charge_cap: int
    move_speed_duration_seconds: float
    unpriced_receipts: tuple[str, ...] = ()

    @staticmethod
    def _select(values: tuple[float, float], is_melee: bool) -> float:
        return values[0 if is_melee else 1]

    def heal_amount(self, level: int, stats: Mapping[str, float], is_melee: bool, *, against_minion: bool = False,) -> float:
        base = at_level(self.heal_melee_by_level if is_melee else self.heal_ranged_by_level, level,)
        amount = (
            base
            + self._select(self.bonus_ad_ratio_melee_ranged, is_melee)
            * champion_stat(stats, "bonus_attack_damage")
            + self._select(self.ap_ratio_melee_ranged, is_melee)
            * champion_stat(stats, "ability_power")
        )
        if against_minion:
            amount *= self.minion_heal_effectiveness
        return max(0.0, amount)

    def bonus_move_speed_percent(self, is_melee: bool) -> float:
        return self._select(self.bonus_move_speed_melee_ranged, is_melee)

@dataclass(frozen=True, slots=True)
class KeystoneConquerorEffect:
    rune_name: str
    breakdown_key: str
    display_name: str
    adaptive_force_by_level: tuple[float, ...]
    adaptive_force_max_by_level: tuple[float, ...]
    max_stacks: int
    stacks_per_application: int
    stack_duration_seconds: float
    cast_instance_interval_seconds: float
    heal_melee_ranged_ratios: tuple[float, float]
    unpriced_receipts: tuple[str, ...] = ()

    def adaptive_force_at(self, level: int, stacks: int) -> float:
        clamped = max(0, min(int(stacks), self.max_stacks))
        return at_level(self.adaptive_force_by_level, level) * clamped

    def max_adaptive_force_at(self, level: int) -> float:
        return at_level(self.adaptive_force_max_by_level, level)

    def heal_ratio(self, is_melee: bool) -> float:
        return self.heal_melee_ranged_ratios[0 if is_melee else 1]

    def heal_amount(self, post_mitigation_damage: float, is_melee: bool) -> float:
        return max(0.0, float(post_mitigation_damage)) * self.heal_ratio(is_melee)

_CONQUEROR_SOURCE = SourceReceipt(
    label="data/runes.json (League Wiki rune data templates)",
    url="https://wiki.leagueoflegends.com/en-us/Conqueror",
    revision_id=0,
    revision_timestamp="cached data/runes.json",
)

def conqueror_stack_state(effect: "KeystoneConquerorEffect", *, starting_stacks: int = 0) -> TimedStackState:
    rule = StackRule(
        name="Conqueror",
        max_stacks=int(effect.max_stacks),
        gain_per_application=int(effect.stacks_per_application),
        duration_seconds=float(effect.stack_duration_seconds),
        refresh="refresh",
        expiry="all_at_once",
        interval_seconds=float(effect.cast_instance_interval_seconds),
        interval_key="source_key",
        interval_gate_packets=frozenset({"ability_cast"}),
        source=_CONQUEROR_SOURCE,
    )
    return TimedStackState(rule, starting_stacks=starting_stacks)

@dataclass(frozen=True, slots=True)
class KeystoneDeathfireEffect:
    rune_name: str
    breakdown_key: str
    display_name: str
    damage_by_level: tuple[float, ...]
    amplified_damage_by_level: tuple[float, ...]
    bonus_ad_ratios_by_state: tuple[float, float]
    ap_ratios_by_state: tuple[float, float]
    tick_interval_seconds: float
    amp_delay_seconds: float
    amp_ratio: float
    duration_by_category: Mapping[str, float]
    unpriced_receipts: tuple[str, ...] = ()

    def duration_for(self, category: str) -> float:
        try:
            return float(self.duration_by_category[category])
        except KeyError as exc:
            raise KeyError(f"RUNE_EFFECTS[{self.rune_name!r}] is missing burn duration " f"category {category!r}") from exc

    def raw_tick(self, level: int, stats: Mapping[str, float], *, amplified: bool = False,) -> float:
        state = 1 if amplified else 0
        base = at_level(self.amplified_damage_by_level if amplified else self.damage_by_level, level,)
        return max(
            0.0,
            base
            + self.bonus_ad_ratios_by_state[state]
            * champion_stat(stats, "bonus_attack_damage")
            + self.ap_ratios_by_state[state] * champion_stat(stats, "ability_power"),
        )

@dataclass(frozen=True, slots=True)
class KeystoneDarkHarvestEffect:
    rune_name: str
    breakdown_key: str
    display_name: str
    cooldown_seconds: float
    health_threshold_ratio: float
    base_damage: float
    soul_damage: float
    bonus_ad_ratio: float
    ap_ratio: float
    proc_delay_seconds: float
    takedown_reset_seconds: float
    damage_type: Callable[[Mapping[str, float]], str]
    unpriced_receipts: tuple[str, ...] = ()

    def raw_damage(self, inputs: DamageInputs, souls: int = 0) -> float:
        stats = inputs.champion_stats
        return (
            self.base_damage
            + self.soul_damage * max(0, int(souls))
            + self.bonus_ad_ratio * champion_stat(stats, "bonus_attack_damage")
            + self.ap_ratio * champion_stat(stats, "ability_power")
        )

@dataclass(frozen=True, slots=True)
class RuneConditionalAmpEffect:
    rune_name: str
    breakdown_key: str
    display_name: str

ULTIMATE_SLOT = "R"

@dataclass(frozen=True, slots=True)
class RuneAmpContext:
    level: int
    is_melee: bool
    champion_stats: Mapping[str, float]
    target_max_health: float
    options: Mapping[str, Mapping[str, float]]
    slot: str = ""

    def option(self, rune_name: str, key: str, default: float) -> float:
        return _option_value(self.options, rune_name, key, default)

@dataclass(frozen=True, slots=True)
class RuneFlatAmpEffect:
    rune_name: str
    breakdown_key: str
    display_name: str
    amp_ratio: Callable[[RuneAmpContext], float]
    disclosures: tuple[str, ...] = ()

RuneEffect = (
    RuneProcEffect
    | RuneWindowAmpEffect
    | RuneProcAmpEffect
    | RuneAbilityProcEffect
    | RuneNoDamageEffect
    | RuneHealEffect
    | RuneRegenerationEffect
    | RunePlatingEffect
    | RuneStatGrantEffect
    | RuneMultiStatGrantEffect
    | RuneConditionalAmpEffect
    | RuneFlatAmpEffect
    | KeystoneAeryEffect
    | KeystoneGuardianEffect
    | KeystoneAftershockEffect
    | KeystoneGraspEffect
    | KeystoneHailOfBladesEffect
    | KeystoneLethalTempoEffect
    | KeystoneGlacialEffect
    | KeystoneStormraiderEffect
    | KeystoneFleetEffect
    | KeystoneConquerorEffect
    | KeystoneDeathfireEffect
    | KeystoneDarkHarvestEffect
)

class RuneValues:
    def __init__(self, rune_name: str, values: Mapping[str, Any]) -> None:
        self.rune_name = rune_name
        self.values = values

    def value(self, key: str) -> Any:
        if key not in self.values or self.values[key] is None:
            raise KeyError(
                f"RUNE_EFFECTS[{self.rune_name!r}] is missing {key!r} — "
                "wiki parse degraded; check rune_parser and data/runes.json"
            )
        return self.values[key]

    def number(self, key: str) -> float:
        return float(self.value(key))

    def numbers(self, *keys: str) -> tuple[float, ...]:
        return tuple(self.number(key) for key in keys)

_FULL_LEVEL_COUNT = 20

LEVEL_TABLE_SIZES = (DEFAULT_LEVEL_COUNT, _FULL_LEVEL_COUNT)

def _certified_level_table(name: str, key: str, values: Sequence[Any]) -> list[float]:
    if not isinstance(values, (list, tuple)):
        raise KeyError(f"RUNE_EFFECTS[{name!r}] {key} is not a table of per-level " "values — wiki parse degraded")
    try:
        by_level = [float(value) for value in values]
    except (TypeError, ValueError) as exc:
        raise KeyError(f"RUNE_EFFECTS[{name!r}] {key} holds a non-numeric level " "value — wiki parse degraded") from exc
    if len(by_level) not in LEVEL_TABLE_SIZES:
        widths = " or ".join(str(size) for size in LEVEL_TABLE_SIZES)
        raise KeyError(f"RUNE_EFFECTS[{name!r}] {key} covers {len(by_level)} " f"levels; the wiki renders {widths} — wiki parse degraded")
    return by_level

def _required_table(name: str, effects: RuneValues, key: str, index: int) -> Sequence[Any]:
    tables = effects.value(key)
    if not isinstance(tables, (list, tuple)):
        raise KeyError(f"RUNE_EFFECTS[{name!r}] {key} is not a list of tables — " "wiki parse degraded")
    if index >= len(tables):
        raise KeyError(f"RUNE_EFFECTS[{name!r}] {key} holds {len(tables)} tables and " f"table {index} was required — wiki parse degraded")
    return tables[index]

def cached_effects(rune_name: str) -> RuneValues:
    return RuneValues(rune_name, RUNE_EFFECTS.get(rune_name, {}).get("effects", {}))

def required_leveling(name: str, effects: RuneValues, key: str = "leveling", index: int = 0,) -> list[float]:
    table = _required_table(name, effects, key, index)
    return _certified_level_table(name, key, table)

def required_level_table(name: str, effects: RuneValues, key: str) -> list[float]:
    return _certified_level_table(name, key, effects.value(key))

def keyed_columns(name: str, effects: RuneValues, key: str, index: int) -> tuple[float, ...]:
    table = _required_table(name, effects, key, index)
    try:
        columns = tuple(float(value) for value in table)
    except (TypeError, ValueError) as exc:
        raise KeyError(f"RUNE_EFFECTS[{name!r}] {key} table {index} holds a non-numeric " "column — wiki parse degraded") from exc
    if len(columns) < 2:
        raise KeyError(
            f"RUNE_EFFECTS[{name!r}] {key} table {index} holds {len(columns)} "
            "columns; a keyed table needs at least two to state its step — "
            "wiki parse degraded"
        )
    return columns

def threshold_gates(name: str, effects: RuneValues, key: str) -> tuple[tuple[int, float], ...]:
    gates = tuple((int(level), float(bonus)) for level, bonus in effects.value(key))
    if not gates:
        raise KeyError(f"RUNE_EFFECTS[{name!r}] {key} states no gates — wiki parse degraded")
    return gates

def required_pair(name: str, effects: RuneValues, key: str) -> tuple[float, float]:
    values = [float(value) for value in effects.value(key)]
    if len(values) != 2:
        raise KeyError(f"RUNE_EFFECTS[{name!r}] {key} holds {len(values)} values and is " "not a melee/ranged pair — wiki parse degraded")
    return values[0], values[1]

def pure_adaptive_type(stats: Mapping[str, float]) -> str:
    bonus_ad = champion_stat(stats, "bonus_attack_damage")
    return "physical" if bonus_ad > champion_stat(stats, "ability_power") else "magic"

def stated_type(damage_type: str) -> Callable[[Mapping[str, float]], str]:
    def stated(stats: Mapping[str, float]) -> str:
        del stats
        return damage_type

    return stated

def required_cooldown_by_level(name: str, entry: Mapping[str, Any]) -> tuple[float, ...]:
    cooldown = entry.get("cooldown")
    if not isinstance(cooldown, list) or len(cooldown) < 20:
        raise KeyError(
            f"RUNE_EFFECTS[{name!r}] cooldown is not a 20-level list — "
            "wiki parse degraded; check rune_parser and data/runes.json"
        )
    return tuple(float(value) for value in cooldown)

def ratio_adaptive_type(bonus_ad_ratio: float, ap_ratio: float) -> Callable[[Mapping[str, float]], str]:

    def adaptive_type(stats: Mapping[str, float]) -> str:
        ad_contribution = bonus_ad_ratio * champion_stat(stats, "bonus_attack_damage")
        ap_contribution = ap_ratio * champion_stat(stats, "ability_power")
        return "physical" if ad_contribution > ap_contribution else "magic"

    return adaptive_type

def required_leveling_pair(name: str, effects: RuneValues, tables: str) -> tuple[tuple[float, ...], tuple[float, ...]]:
    leveling = effects.value("leveling")
    if not isinstance(leveling, list) or len(leveling) < 2:
        raise KeyError(
            f"RUNE_EFFECTS[{name!r}] leveling must contain {tables} tables — "
            "wiki parse degraded; check rune_parser and data/runes.json"
        )
    first = tuple(float(value) for value in leveling[0])
    second = tuple(float(value) for value in leveling[1])
    if len(first) < 20 or len(second) < 20:
        raise KeyError(
            f"RUNE_EFFECTS[{name!r}] leveling tables must cover 20 levels — "
            "wiki parse degraded; check rune_parser and data/runes.json"
        )
    return first, second

def leveled_adaptive_damage(by_level: Sequence[float], bonus_ad_ratio: float, ap_ratio: float, inputs: DamageInputs,) -> float:
    stats = inputs.champion_stats
    return (
        at_level(by_level, inputs.level)
        + bonus_ad_ratio * champion_stat(stats, "bonus_attack_damage")
        + ap_ratio * champion_stat(stats, "ability_power")
    )

class AdaptiveFormula(NamedTuple):
    price: Callable[[DamageInputs], float]
    bonus_ad_ratio: float
    ap_ratio: float

def adaptive_formula(name: str, effects: RuneValues) -> AdaptiveFormula:
    by_level = required_leveling(name, effects)
    bonus_ad_ratio = effects.number("bonus_ad_ratio")
    ap_ratio = effects.number("ap_ratio")
    pricer = partial(leveled_adaptive_damage, by_level, bonus_ad_ratio, ap_ratio)
    return AdaptiveFormula(pricer, bonus_ad_ratio, ap_ratio)

def leveled_damage(name: str, effects: RuneValues) -> Callable[[DamageInputs], float]:
    by_level = required_leveling(name, effects)
    return lambda inputs: at_level(by_level, inputs.level)

def per_stack_grant(name: str, base: float, per_stack: float, option: str) -> Callable[[RuneStatContext], float]:

    def amount(context: RuneStatContext) -> float:
        return base + per_stack * context.option(name, option, 0.0)

    return amount

def option_gated_level_grant(name: str, by_level: Sequence[float], option: str, default: float) -> Callable[[RuneStatContext], float]:

    def amount(context: RuneStatContext) -> float:
        if not context.option(name, option, default):
            return 0.0
        return at_level(by_level, context.level)

    return amount

def no_damage_compiler(
    name: str,
    disposition: Disposition,
    reason: str,
    disclosures: tuple[str, ...] = (),
) -> Callable[[Mapping[str, Any]], RuneNoDamageEffect]:

    def compile_declared(entry: Mapping[str, Any]) -> RuneNoDamageEffect:
        del entry
        return RuneNoDamageEffect(rune_name=name, zero_policy=ZeroPolicy(disposition, reason), disclosures=disclosures,)

    return compile_declared

_COMPILERS: Mapping[str, Callable[[Mapping[str, Any]], RuneEffect]] | None = None
_SHARD_COMPILERS: Mapping[tuple[int, str], Callable[[Mapping], RuneEffect]] | None = (None)
_DECLARED_OPTIONS: Mapping[str, tuple[RuneOption, ...]] | None = None

def register_rune_compilers(
    keystones: Mapping[str, Callable[[Mapping[str, Any]], RuneEffect]],
    paths: Mapping[str, Callable[[Mapping[str, Any]], RuneEffect]],
    shards: Mapping[tuple[int, str], Callable[[Mapping], RuneEffect]],
    options: Mapping[str, tuple[RuneOption, ...]],
) -> None:
    global _COMPILERS, _DECLARED_OPTIONS, _SHARD_COMPILERS
    merged: dict[str, Callable[[Mapping[str, Any]], RuneEffect]] = dict(keystones)
    for name, compiler in paths.items():
        if name in merged:
            raise ValueError(f"Rune {name!r} has two compilers; a rune is compiled by " "exactly one path module or by the keystone table")
        merged[name] = compiler
    _COMPILERS = MappingProxyType(merged)
    _SHARD_COMPILERS = MappingProxyType(dict(shards))
    _DECLARED_OPTIONS = MappingProxyType(dict(options))

def _registered[KeyT, ValueT](table: Mapping[KeyT, ValueT] | None, what: str) -> Mapping[KeyT, ValueT]:
    if table is None:
        raise ValueError(f"No {what} are registered; src.calculator.rune_paths publishes " "them through register_rune_compilers")
    return table

def _ensure_compilers() -> None:
    if _COMPILERS is None:
        from .rune_paths import publish_rune_compilers
        publish_rune_compilers()

def _compilers() -> Mapping[str, Callable[[Mapping[str, Any]], RuneEffect]]:
    _ensure_compilers()
    return _registered(_COMPILERS, "rune compilers")

def _shard_compilers() -> Mapping[tuple[int, str], Callable[[Mapping], RuneEffect]]:
    _ensure_compilers()
    return _registered(_SHARD_COMPILERS, "stat-shard compilers")

def _declared_options() -> Mapping[str, tuple[RuneOption, ...]]:
    _ensure_compilers()
    return _registered(_DECLARED_OPTIONS, "rune options")

def resolve_rune(name: str) -> RuneEffect | None:
    if not name:
        return None
    entry = RUNE_EFFECTS.get(name)
    if entry is None:
        raise ValueError(f"Unknown rune {name!r}")
    compiler = _compilers().get(name)
    if compiler is None:
        raise ValueError(f"Rune {name!r} is not modeled yet; its numbers would be " "estimates. Choose an implemented rune or none.")
    return compiler(entry)

def resolve_keystone(name: str) -> RuneEffect | None:
    if name and _rune_row(name) != KEYSTONE_ROW:
        raise ValueError(f"Rune {name!r} is not a keystone")
    return resolve_rune(name)

def resolve_shard(row: int, name: str) -> RuneEffect | None:
    if not name:
        return None
    compiler = _shard_compilers().get((row, name))
    if compiler is None:
        raise ValueError(
            f"Stat shard {name!r} in row {row} is not modeled yet; its "
            "numbers would be estimates. Choose an implemented shard or none."
        )
    return compiler(_shard_option(row, name))

def _shard_option(row: int, name: str) -> Mapping[str, Any]:
    for option in _shard_row_options(row):
        if option.get("name") == name:
            return option
    raise ValueError(f"Stat shard row {row} offers no option named {name!r}")

def _shard_row_options(row: int) -> list[Mapping[str, Any]]:
    return list(_shard_row(row).get("options", ()))

def shard_row_name(row: int) -> str:
    return str(RuneValues(f"stat shard row {row}", _shard_row(row)).value("name"))

def _shard_row(row: int) -> Mapping[str, Any]:
    for slot in RUNE_SHARDS.get("slots", ()):
        if int(slot.get("row", 0)) == row:
            return slot
    return {}

SECONDARY_PATH_MINORS = 2
KEYSTONE_ROW = 0

@dataclass(frozen=True, slots=True)
class RunePage:
    keystone: str = ""
    minor_runes: tuple[str, ...] = ()
    stat_shards: tuple[str, ...] = ()
    options: Mapping[str, Mapping[str, float]] = MappingProxyType({})

    @property
    def rune_names(self) -> tuple[str, ...]:
        return ((self.keystone,) if self.keystone else ()) + self.minor_runes

def _rune_path(name: str) -> str:
    entry = RUNE_EFFECTS.get(name)
    if entry is None:
        raise ValueError(f"Unknown rune {name!r}")
    path = entry.get("path")
    if not path:
        raise KeyError(f"RUNE_EFFECTS[{name!r}] states no path — wiki parse degraded")
    return str(path)

def _minor_rows() -> tuple[int, ...]:
    rows = {int(entry.get("row", KEYSTONE_ROW)) for entry in RUNE_EFFECTS.values() if int(entry.get("row", KEYSTONE_ROW)) != KEYSTONE_ROW}
    return tuple(sorted(rows))

def _shard_rows() -> tuple[int, ...]:
    return tuple(int(slot.get("row", 0)) for slot in RUNE_SHARDS.get("slots", ()))

def _name_list(value: Any, field: str, limit: int, *, positional: bool) -> list[str]:
    reader = request_positional_string_list if positional else request_string_list
    return reader({field: [] if value is None else value}, field, maximum=limit)

def validate_rune_page(
    keystone: object = "",
    minor_runes: object = None,
    stat_shards: object = None,
    rune_options: object = None,
) -> RunePage:
    name = _validated_keystone(keystone)
    minors = _validated_minor_runes(minor_runes)
    _certify_path_shape(name, minors)
    for rune in (name, *minors):
        resolve_rune(rune)
    shards = _validated_stat_shards(stat_shards)
    page = RunePage(name, minors, shards)
    return RunePage(name, minors, shards, _validated_rune_options(rune_options, page))

def _validated_keystone(value: Any) -> str:
    if value is None:
        return ""
    if not isinstance(value, str):
        raise ValueError("keystone must be a string")
    name = value.strip()
    if not name:
        return ""
    if _rune_row(name) != KEYSTONE_ROW:
        raise ValueError(f"{name!r} is a minor rune, not a keystone; it belongs in " "minor_runes")
    return name

def keystone_input_options_meta() -> dict[str, dict[str, Any]]:
    options: dict[str, dict[str, Any]] = {}
    fleet = resolve_keystone("Fleet Footwork")
    if isinstance(fleet, KeystoneFleetEffect):
        options["Fleet Footwork"] = {
            "options": {
                "starting_charges": {
                    "type": "int",
                    "default": 0,
                    "min": 0,
                    "max": fleet.charge_cap,
                    "label": "Starting Fleet charges",
                    "description": ("Charges held before the fight window. Use the cap " "when the first attack starts Energized."),
                }
            }
        }
    conqueror = resolve_keystone("Conqueror")
    if isinstance(conqueror, KeystoneConquerorEffect):
        options["Conqueror"] = {
            "options": {
                "starting_stacks": {
                    "type": "int",
                    "default": 0,
                    "min": 0,
                    "max": conqueror.max_stacks,
                    "label": "Starting Conqueror stacks",
                    "description": (
                        "Stacks held before the fight window. They expire "
                        f"after {conqueror.stack_duration_seconds:g}s without damage."
                    ),
                }
            }
        }
    return options

def validate_keystone_options(value: object, rune_name: str) -> dict[str, int | float]:
    if value is None:
        value = {}
    if not isinstance(value, Mapping):
        raise ValueError("keystone_options must be an object")
    schemas = keystone_input_options_meta().get(rune_name, {}).get("options", {})
    unknown_options = set(value) - set(schemas)
    if unknown_options:
        raise ValueError(f"Unknown option for {rune_name or 'keystone'}: " f"{sorted(unknown_options)[0]}")
    parsed: dict[str, int | float] = {}
    for option_name, option in schemas.items():
        supplied = value.get(option_name, option["default"])
        if option["type"] == "int" and (isinstance(supplied, bool) or not isinstance(supplied, int)):
            raise ValueError(f"keystone_options.{option_name} must be an integer")
        if not option["min"] <= supplied <= option["max"]:
            raise ValueError(f"keystone_options.{option_name} must be between " f"{option['min']} and {option['max']}")
        parsed[option_name] = supplied
    return parsed

def rune_page_from_request(value: Mapping[str, Any],) -> tuple[RunePage, dict[str, int | float]]:
    page = validate_rune_page(value.get("keystone"), value.get("minor_runes"), value.get("stat_shards"), value.get("rune_options"),)
    requested = value.get("keystone_options")
    keystone_options = validate_keystone_options(requested, page.keystone)
    if not (isinstance(requested, Mapping) and requested):
        return page, keystone_options
    folded = {**page.options.get(page.keystone, {}), **{key: float(option) for key, option in keystone_options.items()}}
    return (replace(page, options={**page.options, page.keystone: folded}), keystone_options,)

def _rune_row(name: str) -> int:
    entry = RUNE_EFFECTS.get(name)
    if entry is None:
        raise ValueError(f"Unknown rune {name!r}")
    return int(entry.get("row", KEYSTONE_ROW))

def _validated_minor_runes(value: Any) -> tuple[str, ...]:
    rows = _minor_rows()
    requested = _name_list(value, "minor_runes", len(rows) + SECONDARY_PATH_MINORS, positional=False)
    claimed: dict[tuple[str, int], str] = {}
    for name in requested:
        row = _rune_row(name)
        if row == KEYSTONE_ROW:
            raise ValueError(f"{name!r} is a keystone, not a minor rune; it belongs in " "the keystone field")
        path = _rune_path(name)
        held = claimed.get((path, row))
        if held is not None:
            raise ValueError(f"a rune page takes one rune per row: {held!r} and {name!r} " f"are both in {path} row {row}")
        claimed[(path, row)] = name
    return tuple(requested)

def _certify_path_shape(keystone: str, minors: Sequence[str]) -> None:
    counts: dict[str, int] = {}
    for name in minors:
        path = _rune_path(name)
        counts[path] = counts.get(path, 0) + 1
    if not counts:
        return
    primary = _primary_path(keystone, counts)
    if len([path for path in counts if path != primary]) > 1:
        drawn = ", ".join(sorted(counts))
        raise ValueError(
            "a rune page draws from two paths; these minor runes come from "
            + drawn
            + (f", and the keystone's path is {primary}" if keystone else "")
        )
    primary_limit = len(_minor_rows())
    for path, count in sorted(counts.items()):
        limit = primary_limit if path == primary else SECONDARY_PATH_MINORS
        if count > limit:
            role = "primary" if path == primary else "secondary"
            raise ValueError(f"a rune page takes at most {limit} minor runes from its " f"{role} path; {count} came from {path}")

def _primary_path(keystone: str, counts: Mapping[str, int]) -> str:
    if keystone:
        return _rune_path(keystone)
    return max(sorted(counts), key=lambda path: counts[path], default="")

def _validated_stat_shards(value: Any) -> tuple[str, ...]:
    rows = _shard_rows()
    requested = tuple(_name_list(value, "stat_shards", len(rows), positional=True))
    if any(requested) and not rows:
        raise ValueError("the cached stat-shard table is unavailable, so no shard can be " "selected; re-run the data update")
    for index, name in enumerate(requested):
        if not name:
            continue
        row = rows[index]
        options = [str(option.get("name")) for option in _shard_row_options(row)]
        if name not in options:
            raise ValueError(
                f"stat_shards[{index}] names shard row {row}, which offers "
                + ", ".join(repr(option) for option in options)
                + f" — not {name!r}"
            )
        resolve_shard(row, name)
    return requested

def _validated_rune_options(value: Any, page: RunePage) -> dict[str, dict[str, float]]:
    if value is None:
        return {}
    if not isinstance(value, Mapping):
        raise ValueError("rune_options must be an object")
    declared = _declared_options()
    selected = set(page.rune_names)
    resolved: dict[str, dict[str, float]] = {}
    for rune, options in value.items():
        if not isinstance(rune, str) or rune not in selected:
            raise ValueError(f"rune_options names {rune!r}, which this rune page does not select")
        if not isinstance(options, Mapping):
            raise ValueError(f"rune_options[{rune!r}] must be an object")
        by_key = {option.key: option for option in declared.get(rune, ())}
        entry: dict[str, float] = {}
        for key, raw in options.items():
            option = by_key.get(str(key))
            if option is None:
                raise ValueError(f"rune {rune!r} declares no option {key!r}")
            entry[option.key] = option.validated(raw)
        if entry:
            resolved[rune] = entry
    return resolved

def resolve_rune_page(page: RunePage) -> tuple[RuneEffect, ...]:
    effects = [resolve_rune(name) for name in page.rune_names]
    rows = _shard_rows()
    for index, name in enumerate(page.stat_shards):
        if name:
            effects.append(resolve_shard(rows[index], name))
    return tuple(effect for effect in effects if effect is not None)

def adaptive_force_attack_damage_ratio() -> float:
    return RuneValues("adaptive force", ADAPTIVE_FORCE).number("attack_damage_ratio")

_TIE_GRANTS_ABILITY_POWER: Mapping[str, bool] = MappingProxyType({"PHYSICAL_DAMAGE": False, "MAGIC_DAMAGE": True})

def adaptive_force_split(force: float, bonus_attack_damage: float, ability_power: float, adaptive_type: str) -> tuple[float, float]:
    if not force:
        return 0.0, 0.0
    if ability_power != bonus_attack_damage:
        grants_ability_power = ability_power > bonus_attack_damage
    elif adaptive_type in _TIE_GRANTS_ABILITY_POWER:
        grants_ability_power = _TIE_GRANTS_ABILITY_POWER[adaptive_type]
    else:
        raise RuntimeError(
            f"adaptiveType {adaptive_type!r} names neither physical nor magic "
            "damage, so an adaptive-force tie has no stat to grant"
        )
    if grants_ability_power:
        return 0.0, force
    return force * adaptive_force_attack_damage_ratio(), 0.0

@dataclass(frozen=True, slots=True)
class RuneStatGrants:
    adaptive_force: float = 0.0
    attack_speed_percent: float = 0.0
    ability_haste: float = 0.0
    basic_ability_haste: float = 0.0
    ultimate_haste: float = 0
    item_haste: float = 0.0
    lifesteal_percent: float = 0.0
    move_speed_percent: float = 0.0
    move_speed_flat: float = 0.0
    bonus_health: float = 0.0
    lethality: float = 0.0
    magic_penetration_flat: float = 0.0
    armor: float = 0.0
    magic_resist: float = 0.0
    heal_and_shield_power_percent: float = 0.0
    max_mana: float = 0.0

_STAT_FIELDS: Mapping[RuneStat, str] = MappingProxyType(
    {
        RuneStat.ADAPTIVE_FORCE: "adaptive_force",
        RuneStat.ATTACK_SPEED_PERCENT: "attack_speed_percent",
        RuneStat.ABILITY_HASTE: "ability_haste",
        RuneStat.BASIC_ABILITY_HASTE: "basic_ability_haste",
        RuneStat.ULTIMATE_HASTE: "ultimate_haste",
        RuneStat.ITEM_HASTE: "item_haste",
        RuneStat.LIFESTEAL_PERCENT: "lifesteal_percent",
        RuneStat.MOVE_SPEED_PERCENT: "move_speed_percent",
        RuneStat.MOVE_SPEED_FLAT: "move_speed_flat",
        RuneStat.BONUS_HEALTH: "bonus_health",
        RuneStat.LETHALITY: "lethality",
        RuneStat.MAGIC_PENETRATION_FLAT: "magic_penetration_flat",
        RuneStat.ARMOR: "armor",
        RuneStat.MAGIC_RESIST: "magic_resist",
        RuneStat.HEAL_AND_SHIELD_POWER: "heal_and_shield_power_percent",
        RuneStat.MAX_MANA: "max_mana",
    }
)

def resolve_stat_grants(effects: Sequence[RuneEffect], context: RuneStatContext) -> RuneStatGrants:
    totals: dict[str, float] = {}

    def add(stat: RuneStat, amount: float) -> None:
        field = _STAT_FIELDS[stat]
        totals[field] = totals.get(field, 0.0) + amount

    for effect in effects:
        if isinstance(effect, RuneStatGrantEffect):
            add(effect.stat, effect.amount(context))
        elif isinstance(effect, RuneMultiStatGrantEffect):
            for stat, amount in effect.declared_amounts(context).items():
                add(stat, amount)
    return RuneStatGrants(**totals)

def rune_stat_grants(page: RunePage | None, *, level: int, is_melee: bool, item_stat_types: int = 0) -> RuneStatGrants:
    if page is None:
        return RuneStatGrants()
    return resolve_stat_grants(
        resolve_rune_page(page),
        RuneStatContext(level=level, is_melee=is_melee, options=page.options, item_stat_types=item_stat_types,),
    )

def rune_catalog() -> list[dict[str, Any]]:
    compilers = _compilers()
    options = rune_options_catalog()
    return [
        {
            "name": entry.get("name", name),
            "path": entry.get("path", ""),
            "row": entry.get("row"),
            "icon": entry.get("icon", ""),
            "cooldown": entry.get("cooldown"),
            "implemented": name in compilers,
            "options": options.get(name, []),
        }
        for name, entry in RUNE_EFFECTS.items()
    ]

def rune_options_catalog() -> dict[str, list[dict[str, Any]]]:
    return {name: [option.as_catalog_entry() for option in options] for name, options in _declared_options().items()}

def shard_catalog() -> list[dict[str, Any]]:
    compilers = _shard_compilers()
    return [
        {
            "row": int(slot.get("row", 0)),
            "name": slot.get("name", ""),
            "options": [
                {"name": option.get("name", ""), "implemented": (int(slot.get("row", 0)), option.get("name")) in compilers}
                for option in slot.get("options", ())
            ],
        }
        for slot in RUNE_SHARDS.get("slots", ())
    ]
