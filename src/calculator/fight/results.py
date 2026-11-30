from dataclasses import dataclass, field
from typing import Any, NamedTuple

CHAMPION_PRODUCER_PREFIX = "champion:"


class ShredDeclaration(NamedTuple):
    source_key: str
    debuff: Any
    opening_times: tuple[float, ...]
    after_its_trigger: bool = False


class SwingStream(NamedTuple):
    times: list[float]
    effectiveness: float


class OnHitShare(NamedTuple):
    producer_id: str
    damage_type: str
    mitigated: float
    raw: float

    def declared_mechanic(self) -> str | None:
        if self.producer_id.startswith(CHAMPION_PRODUCER_PREFIX):
            return None
        return self.producer_id


@dataclass(frozen=True)
class AbilityItemApplication:
    effectiveness: float
    target_hp: float
    on_hit: bool
    on_attack: bool
    time: float | None = None


@dataclass
class RotationResult:
    total_ability_casts: int = 0
    total_ability_hits: int = 0
    forced_basic_attacks: int = 0
    forced_swing_casts: int = 0
    total_muramana_procs: int = 0
    first_ability_damage: float = 0.0
    has_navori: bool = False
    navori_refund: float = 0.0
    autos_per_second: float = 0.0
    last_cast_time: float = 0.0
    cast_events: list[dict[str, Any]] = field(default_factory=list)
    control_events: list[dict[str, Any]] = field(default_factory=list)
    resource_spent: float = 0.0
    resource_remaining: float = 0.0
    resource_ledger: dict[str, Any] | None = None
    ability_item_applications: list[AbilityItemApplication] = field(default_factory=list)


@dataclass(frozen=True)
class CastPlan:
    counts: dict[str, int]
    times: dict[str, tuple[float, ...]]
    last_cast_time: float
    resource_spent: float = 0.0
    resource_remaining: float = 0.0
    omitted_for_resource: tuple[str, ...] = ()
    resource_by_cast: dict[tuple[str, int], dict[str, float]] = field(default_factory=dict)
    resource_ledger: dict[str, Any] | None = None


@dataclass(frozen=True)
class StackApplication:
    time: float
    stacks_before: int
    stacks_after: int
    buff_bonus_ad: float


@dataclass(frozen=True)
class CastPricing:
    bonus_attack_damage: float = 0.0
    dot_stacks: int = 0
    stack_level: int = 0
    ferocity_empowered: bool = False


@dataclass(frozen=True)
class StackTimeline:
    dot_key: str
    spec: dict[str, Any]
    applications: tuple[StackApplication, ...]
    buff_windows: tuple[tuple[float, float], ...]
    buff_bonus_ad: float
    buff_name: str
    starting_stacks: int
    _by_cast: dict[tuple[str, int], int]
    _by_auto: dict[int, int]

    def _at_time(self, time: float) -> StackApplication | None:
        found = None
        for application in self.applications:
            if application.time >= time:
                break
            found = application
        return found

    def cast_pricing(self, ability_key: str, ordinal: int, time: float) -> CastPricing:
        index = self._by_cast.get((ability_key, ordinal))
        if index is not None:
            application = self.applications[index]
            return CastPricing(application.buff_bonus_ad, application.stacks_before)
        return CastPricing(self.bonus_ad_at(time), self.stacks_at(time))

    def auto_bonus_ad(self, auto_index: int, time: float) -> float:
        index = self._by_auto.get(auto_index)
        if index is not None:
            return self.applications[index].buff_bonus_ad
        return self.bonus_ad_at(time)

    def bonus_ad_at(self, time: float) -> float:
        for start, end in self.buff_windows:
            if start <= time < end:
                return self.buff_bonus_ad
        return 0.0

    def stacks_at(self, time: float) -> int:
        duration = float(self.spec["duration"])
        previous = self._at_time(time)
        if previous is None:
            return self.starting_stacks if time < duration else 0
        if time - previous.time >= duration:
            return 0
        return previous.stacks_after


@dataclass
class AutoAttackResult:
    auto_damage_per_hit: float = 0.0
    double_shot_info: dict[str, Any] | None = None


@dataclass
class OnHitResult:
    phantom_hit_count: int = 0
    phantom_hit_autos: set[int] = field(default_factory=set)
    static_on_hit_per_hit: float = 0.0
    static_on_hit_shares: list[OnHitShare] = field(default_factory=list)
    current_health_on_hit_avg: float = 0.0
    current_health_damage_type: str = "physical"
    has_current_health_on_hit: bool = False
    phantom_ability_stack_positions: set[int] = field(default_factory=set)

    def static_on_hit_by_type(self) -> dict[str, float]:
        pooled: dict[str, float] = {}
        for share in self.static_on_hit_shares:
            pooled[share.damage_type] = pooled.get(share.damage_type, 0.0) + share.mitigated
        return pooled


@dataclass
class SpellbladeResult:
    item: str | None = None
    procs: int = 0
    damage_per_proc: float = 0.0
    double_on_hit_procs: int = 0
    mana_restored: float = 0.0
    self_healing: float = 0.0


@dataclass
class FerocityTimeline:
    stack: Any
    starting_stacks: int = 0
    _empowered_by_cast: dict[tuple[str, int], bool] = field(default_factory=dict)
    receipts: list[dict[str, Any]] = field(default_factory=list)

    def cast_empowered(self, ability_key: str, ordinal: int) -> bool:
        return self._empowered_by_cast.get((ability_key, ordinal), False)
