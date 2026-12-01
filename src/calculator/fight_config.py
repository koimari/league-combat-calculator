from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from functools import cache
from types import MappingProxyType
from typing import Any

from . import item_effects, minion_stats, rune_effects
from .attack_cadence import Windup
from .attack_windows import AttackSpeedWindow
from .champions import get_champion_options_meta
from .combat_events import CombatEvent

BASE_CRIT_MULTIPLIER = 2.0
DEFAULT_CAST_ORDER = ("Q", "Q2", "W", "E", "R")


def _declared_options(meta: Mapping[str, Any], owner: str) -> Mapping[str, Any]:
    return meta[owner]["options"] if owner in meta else {}


_OPTION_SPECS: dict[str, Callable[[str], Mapping[str, Any]]] = {
    "champion": lambda owner: {str(option["key"]): option for option in get_champion_options_meta(owner)["options"]},
    "item": lambda owner: _declared_options(item_effects.item_input_options_meta(), owner),
    "keystone": lambda owner: _declared_options(rune_effects.keystone_input_options_meta(), owner),
}


@cache
def declared_option_spec(family: str, owner: str, key: str) -> Mapping[str, Any]:
    spec = _OPTION_SPECS[family](owner).get(key)
    if not isinstance(spec, Mapping) or "default" not in spec:
        raise KeyError(f"{family} option {owner}.{key} declares no default")
    return spec


def declared_option_default(family: str, owner: str, key: str) -> Any:
    return declared_option_spec(family, owner, key)["default"]


def _seeded_option_stacks(options: Mapping[str, Any], family: str, owner: str, key: str) -> int:
    spec = declared_option_spec(family, owner, key)
    default = spec["default"]
    try:
        seeded = int(options.get(key, default) or default)
    except (TypeError, ValueError):
        seeded = int(default)
    return max(int(spec["min"]), min(seeded, int(spec["max"])))


MINION_SOURCED_TARGET_FIELDS: Mapping[str, str | None] = MappingProxyType(
    {"target_health": "health", "target_armor": "armor", "target_bonus_health": None, "target_bonus_armor": None}
)


def sourced_minion_target(minion_type: str) -> dict[str, float]:
    return {
        field_name: (0.0 if stat is None else minion_stats.sourced_stat(minion_type, stat))
        for field_name, stat in MINION_SOURCED_TARGET_FIELDS.items()
    }


@dataclass(frozen=True)
class FightConfig:
    target_health: float
    target_armor: float
    target_magic_resistance: float
    fight_duration_seconds: float
    target_bonus_health: float = 0.0
    target_bonus_armor: float | None = None
    auto_attack_uptime: float = 0.0
    auto_attack_uptime_mode: str = "legacy"
    rotation_count: int = 1
    one_rotation: bool = False
    include_actives: bool = True
    count_damage_after_fight_end: bool = True
    cast_order: list[str] | None = None
    combat_events: tuple[CombatEvent, ...] | None = None
    combat_events_mode: str = "replace"
    event_actor_id: str = "main"
    event_target_id: str = ""
    event_attack_speed_windows: tuple[AttackSpeedWindow, ...] = ()
    auto_attacks_only: bool = False
    ultimate_recasts: bool = False
    deterministic: bool = False
    target_magic_shield: float = 0.0
    target_physical_shield: float = 0.0
    target_general_shield: float = 0.0
    target_basic_damage_multiplier: float = 1.0
    target_basic_damage_flat_reduction: float = 0.0
    target_basic_damage_flat_reduction_cap: float = 0.0
    target_physical_damage_flat_reduction: float = 0.0
    target_physical_damage_flat_reduction_cap: float = 0.0
    target_champion_damage_flat_reduction: float = 0.0
    target_champion_dot_damage_flat_reduction: float = 0.0
    target_critical_strike_damage_multiplier: float = 1.0
    attacker_attack_speed_multiplier: float = 1.0
    windup: Windup | None = None
    champion_name: str | None = None
    target_threshold_shield_amount: float = 0.0
    target_threshold_shield_health_ratio: float = 0.0
    target_threshold_shield_duration: float = 0.0
    target_threshold_shield_damage_type: str = "all"
    target_threshold_health_bonus: float = 0.0
    target_threshold_health_heal: float = 0.0
    target_threshold_health_ratio: float = 0.0
    target_threshold_health_duration: float = 0.0
    enforce_resource_limits: bool = False
    resource_restore_events: tuple[tuple[float, float], ...] = ()
    resource_ledger_owner: str = "main"
    roster_target_index: int = 0
    roster_target_count: int = 1
    roster_composed: bool = False
    keystone: str = ""
    minor_runes: tuple[str, ...] = ()
    stat_shards: tuple[str, ...] = ()
    rune_options: dict[str, dict[str, float]] | None = None
    keystone_options: Mapping[str, int | float] = field(default_factory=dict)
    target_class: str = item_effects.DEFAULT_TARGET_CLASS
    minion_type: str = ""
    ally_stat_disclosures: tuple[str, ...] = ()

    @property
    def rune_page(self) -> "rune_effects.RunePage":
        return rune_effects.RunePage(
            keystone=self.keystone,
            minor_runes=tuple(self.minor_runes),
            stat_shards=tuple(self.stat_shards),
            options=self.rune_options or {},
        )

    def __post_init__(self) -> None:
        if self.target_class not in item_effects.TARGET_CLASSES:
            raise ValueError("target_class must be one of " f"{', '.join(item_effects.TARGET_CLASSES)}; " f"got {self.target_class!r}")
        self._validate_minion_target()

    def _validate_minion_target(self) -> None:
        if not self.minion_type:
            return
        if self.minion_type not in minion_stats.MINION_TYPES:
            raise ValueError("minion_type must be one of " f"{', '.join(minion_stats.MINION_TYPES)}; " f"got {self.minion_type!r}")
        if self.target_class != item_effects.MINION_TARGET_CLASS:
            raise ValueError(
                f"minion_type={self.minion_type!r} requires "
                f"target_class={item_effects.MINION_TARGET_CLASS!r}; "
                f"got {self.target_class!r}"
            )
        record = minion_stats.base_stats(self.minion_type).record
        for field_name, sourced in sourced_minion_target(self.minion_type).items():
            supplied = getattr(self, field_name)
            if supplied is not None and float(supplied) == sourced:
                continue
            stat = MINION_SOURCED_TARGET_FIELDS[field_name]
            cited = (
                f"{stat}={sourced!r}, {minion_stats.SOURCE_FIELDS[stat]} in {record}"
                if stat is not None
                else f"{sourced!r}, since all of a spawn-time minion's " f"durability is base ({record} states no bonus)"
            )
            raise ValueError(
                f"{field_name}={supplied!r} contradicts the sourced "
                f"{self.minion_type} minion ({cited}). Fill these fields from "
                "sourced_minion_target; a sourced-minion fight does not "
                "accept a second answer for them."
            )
