from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from functools import cache
from types import MappingProxyType
from typing import Any

from ..item_behavior import Compilability, Compilable, EngineLane
from ..trigger_stream import (CAPABILITIES, SELF_SCOPED_DELIVERIES, Engine, HolderPacket, HolderStacking, packet_source_literal,)
from .identity import MechanicId
from .tagged import tag_for
from .views.view_tag import ViewTag

@dataclass(frozen=True, slots=True)
class MechanicView:
    compilability: Compilability
    view_tags: Mapping[EngineLane, ViewTag]
    holder_stacking: HolderStacking | None

@dataclass(frozen=True, slots=True)
class CapabilityView:
    mechanics: Mapping[MechanicId, MechanicView]

    def compilability_for(self, mechanic: MechanicId) -> Compilability:
        try:
            return self.mechanics[mechanic].compilability
        except KeyError:
            raise KeyError(
                f"{mechanic!r} declares no capability; the compiled lane may "
                "not assume a mechanic it has never heard of is representable"
            ) from None

    def refusals(self) -> tuple[tuple[MechanicId, str], ...]:
        return tuple(
            (mechanic, view.compilability.reason)
            for mechanic, view in sorted(self.mechanics.items())
            if not isinstance(view.compilability, Compilable)
        )

_LANES_OF: Mapping[Engine, tuple[EngineLane, ...]] = MappingProxyType(
    {Engine.PAIR: (EngineLane.PAIR_ENGINE,), Engine.WALK: (EngineLane.RECEIPT_WALK, EngineLane.COMPILED_SCORE_WALK)}
)

@cache
def declared_view_tags() -> Mapping[MechanicId, Mapping[EngineLane, ViewTag]]:
    tags: dict[MechanicId, dict[EngineLane, ViewTag]] = {}
    for capability in CAPABILITIES.values():
        declared = tags.setdefault(MechanicId(capability.mechanic), {})
        for engine, tag in capability.view_tags.items():
            for lane in _LANES_OF[engine]:
                if declared.setdefault(lane, tag) is not tag:
                    raise ValueError(
                        f"{capability.mechanic!r} declares two tags for "
                        f"{lane.value}: {declared[lane].value} and "
                        f"{tag.value}; a number with two declared meanings "
                        "may not be folded into a total"
                    )
    return MappingProxyType({mechanic: MappingProxyType(declared) for mechanic, declared in tags.items()})

@cache
def pair_preview_mechanics() -> frozenset[str]:
    previewed: set[str] = set()
    for mechanic, declared in declared_view_tags().items():
        if EngineLane.PAIR_ENGINE not in declared:
            continue
        if tag_for(declared, EngineLane.PAIR_ENGINE) is not ViewTag.THEORETICAL:
            continue
        previewed.add(str(mechanic))
        previewed.update(walk.mechanic for walk in CAPABILITIES.values() if walk.pair_of == mechanic)
    return frozenset(previewed)

def _rows_previewing(result_breakdown: Mapping[str, Any], mechanics: frozenset[str]) -> frozenset[str]:
    if not mechanics:
        return frozenset()
    return frozenset(
        source
        for source, entry in result_breakdown.items()
        if isinstance(entry, Mapping) and entry.get("pair_preview_of") in mechanics
    )

def pair_preview_sources(result_breakdown: Mapping[str, Any]) -> frozenset[str]:
    return _rows_previewing(result_breakdown, pair_preview_mechanics())

@cache
def walk_repriced_mechanics() -> frozenset[str]:
    previews = pair_preview_mechanics()
    if not previews:
        return frozenset()
    repriced: set[str] = set()
    for capability in CAPABILITIES.values():
        if capability.engine is not Engine.WALK:
            continue
        if not isinstance(capability.packet_source, HolderPacket):
            continue
        repriced.add(capability.mechanic)
        if capability.pair_of is not None:
            repriced.add(capability.pair_of)
    return frozenset(repriced) & previews

@cache
def dropped_preview_mechanics() -> frozenset[str]:
    return pair_preview_mechanics() - walk_repriced_mechanics()

def dropped_pair_previews(result_breakdown: Mapping[str, Any]) -> frozenset[str]:
    return _rows_previewing(result_breakdown, dropped_preview_mechanics())

@cache
def arming_stacking() -> Mapping[str, tuple[MechanicId, HolderStacking]]:
    return MappingProxyType(
        {
            source: (MechanicId(capability.mechanic), capability.holder_stacking,)
            for capability in CAPABILITIES.values()
            if capability.holder_stacking is not None
            and not isinstance(capability.packet_source, SELF_SCOPED_DELIVERIES)
            and (source := packet_source_literal(capability)) is not None
        }
    )
