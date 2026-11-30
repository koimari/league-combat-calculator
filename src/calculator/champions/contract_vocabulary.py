from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from types import ModuleType
from typing import Any, NamedTuple

from ..cast_dependency import CastDependency
from ..stat_conversion import BonusHealthConversion

REQUIRED_CHAMPION_SLOTS = ("P", "Q", "W", "E", "R")

VALID_COVERAGE = frozenset({"modeled", "no_damage", "out_of_scope"})

REVIEW_STATUS = "reviewed_module"

COVERAGE_CHANNELS = frozenset({"starting_revive_defense", "self_shield_events", "self_healing_rule", "post_hit_proc"})

_RESTATED_FACTS = ("REVIEW_STATUS", "PACKET_SPEC")


def default_coverage(slots: Mapping[str, Any]) -> dict[str, str]:
    return {slot: ("modeled" if slot in slots else "out_of_scope") for slot in REQUIRED_CHAMPION_SLOTS}


def coverage(*, no_damage: str = "", out_of_scope: str = "") -> dict[str, str]:
    named = no_damage + out_of_scope
    unknown = sorted(set(named) - set(REQUIRED_CHAMPION_SLOTS))
    if unknown:
        raise ValueError(f"coverage() named {unknown}, which are not champion slots")
    if len(set(named)) != len(named):
        raise ValueError("coverage() named one slot twice: " f"no_damage={no_damage!r} out_of_scope={out_of_scope!r}")
    stated = dict.fromkeys(no_damage, "no_damage")
    stated.update(dict.fromkeys(out_of_scope, "out_of_scope"))
    return {slot: stated.get(slot, "modeled") for slot in REQUIRED_CHAMPION_SLOTS}


@dataclass(frozen=True, slots=True)
class ChampionModuleContract:
    name: str
    module_name: str
    module: ModuleType
    parse_abilities: Callable[..., dict[str, dict[str, Any]]]
    slots: dict[str, Callable[..., Any]]
    options: tuple[dict[str, Any], ...]
    assumptions: tuple[str, ...]
    sources: tuple[dict[str, Any], ...]
    coverage: dict[str, str]
    coverage_channels: dict[str, tuple[str, ...]] = field(default_factory=dict)
    review_status: str = REVIEW_STATUS
    packet_spec: dict[str, Any] | None = None
    packet_sha256: str | None = None
    cast_dependencies: tuple[CastDependency, ...] = ()
    cc_kinds: dict[str, str] = field(default_factory=dict)
    ultimate_recasts: bool = False
    stat_conversion: BonusHealthConversion | None = None


class DeclarationSites(NamedTuple):
    module: ModuleType
    parser: Callable[..., Any]
    slots: dict[str, Any]
