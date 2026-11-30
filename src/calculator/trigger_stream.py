from __future__ import annotations

import json
import math
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from enum import Enum
from functools import cache
from pathlib import Path
from types import MappingProxyType
from typing import Any, NamedTuple

from .ability_spec import Authority
from .control_spec import CC_KIND_VOCABULARY, IMMOBILIZING_CC_KINDS
from .program.views.view_tag import ViewTag
from .quantity import projection_starvation

__all__ = [
    "CAPABILITIES",
    "CROSS_PARTICIPANT_AUTHORITIES",
    "DIVERGENCES",
    "RAW_STREAMS",
    "Authority",
    "CcClass",
    "ChampionSlotOwner",
    "DivergenceReceipt",
    "Engine",
    "EngineOwner",
    "Field",
    "HolderPacket",
    "HolderStacking",
    "ItemOwner",
    "MechanicCapability",
    "MechanicOwner",
    "Pairing",
    "RiderDelivery",
    "RuneOwner",
    "SELF_SCOPED_DELIVERIES",
    "Stream",
    "Trigger",
    "TriggerKind",
    "applies_control",
    "authored_triggers",
    "cross_participant_packet_source",
    "delivery_reference",
    "enriched_view_items",
    "event_triggers",
    "holders_in",
    "is_immobilizing_event",
    "packet_source_literal",
    "pair_outcome_items",
    "streams_for",
    "tuple_incapable_items",
]


class TriggerKind(Enum):
    CC = "cc"
    DAMAGE = "damage"
    TAKEDOWN = "takedown"


class CcClass(Enum):
    NONE = "none"
    SLOW = "slow"
    IMMOBILIZE = "immobilize"
    UNCLASSIFIED_CONTROL = "unclassified_control"
    UNREVIEWED = "unreviewed"


class Stream(Enum):
    CC = "cc"
    DAMAGE = "damage"
    TAKEDOWN = "takedown"
    SUPPORT_TRIGGER = "support_trigger"


class Field(Enum):
    TIME = "time"
    TARGET_ID = "target_id"
    EVENT_ID = "event_id"
    ATTACKER_ID = "attacker_id"
    SOURCE_KEY = "source_key"
    SEQUENCE = "sequence"
    DAMAGE = "damage"
    RAW_DAMAGE = "raw_damage"
    DAMAGE_TYPE = "damage_type"
    IS_ABILITY = "is_ability"
    BASIC_ATTACK = "basic_attack"
    REACTIVE = "reactive"
    CC = "cc"
    ABILITY_INSTANCE = "ability_instance"


class Engine(Enum):
    PAIR = "pair"
    WALK = "walk"


class Pairing(Enum):
    SOLO = "solo"
    PAIRED = "paired"
    UNPAIRED_KNOWN_DEFECT = "unpaired_known_defect"


class HolderStacking(Enum):
    IDEMPOTENT_AURA = "idempotent_aura"
    PER_HOLDER = "per_holder"


RAW_STREAMS = frozenset({Stream.CC, Stream.DAMAGE, Stream.TAKEDOWN})
_ROW_KINDS = frozenset({TriggerKind.CC, TriggerKind.DAMAGE})
_CONTROL_CLASSES = frozenset({CcClass.SLOW, CcClass.IMMOBILIZE, CcClass.UNCLASSIFIED_CONTROL})
_ENRICHED_FIELDS = frozenset({Field.EVENT_ID, Field.TARGET_ID})
CROSS_PARTICIPANT_AUTHORITIES = frozenset({Authority.SPLIT, Authority.COUPLED_ONLY, Authority.COUPLED_AUTHORITATIVE_WITH_PAIR_PREVIEW})
_DAMAGE_TYPES = frozenset({"physical", "magic", "true"})
PREVIEW_SUFFIX = "_preview"


@dataclass(frozen=True, slots=True)
class Trigger:
    kind: TriggerKind
    time: float
    source_key: str
    event_id: str
    attacker_id: str
    target_id: str
    sequence: int
    ability_instance: str
    damage: float
    raw_damage: float
    damage_type: str
    is_ability: bool
    basic_attack: bool
    reactive: bool
    cc: CcClass
    cc_kind: str
    cc_reviewed: bool

    def __post_init__(self) -> None:
        if not math.isfinite(self.time):
            raise ValueError(f"Trigger time must be finite, got {self.time!r}")
        if self.cc_kind and self.cc_kind not in CC_KIND_VOCABULARY:
            raise ValueError(f"Trigger cc_kind {self.cc_kind!r} is not in CC_KIND_VOCABULARY")
        if self.kind is TriggerKind.CC and self.cc is CcClass.NONE:
            raise ValueError("Trigger cc must not be NONE on a CC trigger")
        if self.kind is TriggerKind.DAMAGE and not self.source_key:
            raise ValueError(f"Trigger source_key is required on a {self.kind.value} trigger")
        if self.kind is TriggerKind.DAMAGE and self.damage_type and self.damage_type not in _DAMAGE_TYPES:
            raise ValueError(f"Trigger damage_type {self.damage_type!r} invalid")
        if not math.isfinite(self.damage) or self.damage < 0.0 or not math.isfinite(self.raw_damage) or self.raw_damage < 0.0:
            raise ValueError("Trigger damage/raw_damage must be finite and non-negative")


@dataclass(frozen=True, slots=True)
class ItemOwner:
    name: str


@dataclass(frozen=True, slots=True)
class RuneOwner:
    name: str


@dataclass(frozen=True, slots=True)
class ChampionSlotOwner:
    champion: str
    slot: str


@dataclass(frozen=True, slots=True)
class EngineOwner:
    label: str


MechanicOwner = ItemOwner | RuneOwner | ChampionSlotOwner | EngineOwner


@dataclass(frozen=True, slots=True)
class DivergenceReceipt:
    ref: str
    mechanic: str
    source_url: str
    revision_id: int


DIVERGENCES: Mapping[str, DivergenceReceipt] = MappingProxyType({})


@dataclass(frozen=True, slots=True)
class RiderDelivery:
    stamp: str


@dataclass(frozen=True, slots=True)
class HolderPacket:
    source: str


SELF_SCOPED_DELIVERIES = (RiderDelivery, HolderPacket)


@dataclass(frozen=True, slots=True)
class MechanicCapability:
    mechanic: str
    owner: MechanicOwner
    engine: Engine
    reads: frozenset[Stream]
    needs: frozenset[Field]
    authority: Authority
    pairing: Pairing
    pair_of: str | None
    divergence_ref: str | None
    impl: str
    packet_source: str | RiderDelivery | HolderPacket | None
    view_tags: Mapping[Engine, ViewTag]
    holder_stacking: HolderStacking | None


def packet_source_literal(capability: MechanicCapability) -> str | None:
    source = capability.packet_source
    if isinstance(source, HolderPacket):
        return source.source
    return source if isinstance(source, str) else None


def delivery_reference(capability: MechanicCapability) -> str | None:
    source = capability.packet_source
    if isinstance(source, RiderDelivery):
        return source.stamp
    if isinstance(source, HolderPacket):
        return source.source
    return source


def cross_participant_packet_source(capability: MechanicCapability) -> str | None:
    if capability.engine is not Engine.WALK or capability.authority not in CROSS_PARTICIPANT_AUTHORITIES:
        return None
    if isinstance(capability.packet_source, SELF_SCOPED_DELIVERIES):
        return None
    return packet_source_literal(capability)


def _dec_owner(raw: list[str]) -> MechanicOwner:
    kind = raw[0]
    if kind == "item":
        return ItemOwner(raw[1])
    if kind == "rune":
        return RuneOwner(raw[1])
    if kind == "champ":
        return ChampionSlotOwner(raw[1], raw[2])
    return EngineOwner(raw[1])


def _dec_ps(raw: list[str] | None) -> str | RiderDelivery | HolderPacket | None:
    if raw is None:
        return None
    kind, val = raw
    if kind == "str":
        return val
    if kind == "rider":
        return RiderDelivery(val)
    return HolderPacket(val)


def _load_capabilities() -> Mapping[str, MechanicCapability]:
    path = Path(__file__).resolve().parents[2] / "data" / "trigger_capabilities.json"
    rows = json.loads(path.read_text(encoding="utf-8"))
    caps = {
        r["m"]: MechanicCapability(
            mechanic=r["m"],
            owner=_dec_owner(r["o"]),
            engine=Engine(r["e"]),
            reads=frozenset(Stream(s) for s in r["r"]),
            needs=frozenset(Field(f) for f in r["n"]),
            authority=Authority(r["a"]),
            pairing=Pairing(r["p"]),
            pair_of=r["po"],
            divergence_ref=r["dr"],
            impl=r["i"],
            packet_source=_dec_ps(r["ps"]),
            view_tags=MappingProxyType({Engine(k): ViewTag(v) for k, v in r["vt"].items()}),
            holder_stacking=HolderStacking(r["hs"]) if r["hs"] else None,
        )
        for r in rows
    }
    return MappingProxyType(caps)


CAPABILITIES: Mapping[str, MechanicCapability] = _load_capabilities()


class CcReading(NamedTuple):
    cc_class: CcClass
    kind: str
    reviewed: bool


_CC_UNREVIEWED = CcReading(CcClass.UNREVIEWED, "", False)
_CC_NONE_REV = CcReading(CcClass.NONE, "none", True)
_CC_SLOW_REV = CcReading(CcClass.SLOW, "slow", True)
_CC_SLOW_FLAG = CcReading(CcClass.SLOW, "", False)
_CC_IMMOB_FLAG = CcReading(CcClass.IMMOBILIZE, "", False)
_CC_UNCLASS = CcReading(CcClass.UNCLASSIFIED_CONTROL, "", False)
_CC_BY_KIND: dict[str, CcReading] = {
    k: CcReading(CcClass.IMMOBILIZE if k in IMMOBILIZING_CC_KINDS else (CcClass.SLOW if k == "slow" else CcClass.NONE), k, True)
    for k in CC_KIND_VOCABULARY
}


def _classify_cc(row: Mapping[str, Any]) -> CcReading:
    get = row.get
    raw_kind = get("cc_kind")
    if not raw_kind:
        if get("immobilized") or get("hard_cc"):
            return CcReading(CcClass.IMMOBILIZE, "", True) if get("cc_reviewed") else _CC_IMMOB_FLAG
        if get("slowed") or get("slow"):
            return CcReading(CcClass.SLOW, "", True) if get("cc_reviewed") else _CC_SLOW_FLAG
        if get("crowd_control"):
            return CcReading(CcClass.UNCLASSIFIED_CONTROL, "", True) if get("cc_reviewed") else _CC_UNCLASS
        return CcReading(CcClass.UNREVIEWED, "", True) if get("cc_reviewed") else _CC_UNREVIEWED
    if type(raw_kind) is str:
        fast = _CC_BY_KIND.get(raw_kind)
        if fast is not None:
            if fast.cc_class is CcClass.IMMOBILIZE:
                return fast
            if get("immobilized") or get("hard_cc"):
                return CcReading(CcClass.IMMOBILIZE, raw_kind, True)
            if fast.cc_class is CcClass.SLOW:
                return fast
            if get("slowed") or get("slow"):
                return CcReading(CcClass.SLOW, raw_kind, True)
            if get("crowd_control"):
                return CcReading(CcClass.UNCLASSIFIED_CONTROL, raw_kind, True)
            return fast
    kind = str(raw_kind).lower().strip()
    if kind and kind not in CC_KIND_VOCABULARY:
        raise ValueError(f"cc_kind {kind!r} is not in CC_KIND_VOCABULARY")
    reviewed = bool(kind) or bool(get("cc_reviewed"))
    if kind in IMMOBILIZING_CC_KINDS or get("immobilized") or get("hard_cc"):
        return CcReading(CcClass.IMMOBILIZE, kind, reviewed)
    if kind == "slow" or get("slowed") or get("slow"):
        return CcReading(CcClass.SLOW, kind, reviewed)
    if get("crowd_control"):
        return CcReading(CcClass.UNCLASSIFIED_CONTROL, kind, reviewed)
    return CcReading(CcClass.NONE if kind else CcClass.UNREVIEWED, kind, reviewed)


def _float(value: Any) -> float:
    try:
        parsed = float(value or 0.0)
    except (TypeError, ValueError):
        return 0.0
    return parsed if math.isfinite(parsed) else 0.0


_NO_SEQUENCE = -1


def _sequence(value: Any) -> int:
    if value is None:
        return _NO_SEQUENCE
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        return _NO_SEQUENCE
    return int(parsed) if math.isfinite(parsed) else _NO_SEQUENCE


def event_triggers(row: object, *, kinds: frozenset[TriggerKind] = _ROW_KINDS) -> tuple[Trigger, ...]:
    if not isinstance(row, Mapping) or not (kinds & _ROW_KINDS):
        return ()
    reading = _classify_cc(row)
    shared = dict(
        time=_float(row.get("time")),
        source_key=str(row.get("source_key") or ""),
        event_id=str(row.get("_event_id") or ""),
        attacker_id=str(row.get("attacker") or ""),
        target_id=str(row.get("target") or ""),
        sequence=_sequence(row.get("sequence")),
        ability_instance=str(row.get("ability_instance") or ""),
        damage=max(0.0, _float(row.get("damage"))),
        raw_damage=max(0.0, _float(row.get("raw_damage"))),
        damage_type=str(row.get("damage_type") or ""),
        is_ability=bool(row.get("is_ability")),
        basic_attack=bool(row.get("basic_attack")),
        reactive=bool(row.get("_reactive")),
        cc=reading.cc_class,
        cc_kind=reading.kind,
        cc_reviewed=reading.reviewed,
    )
    triggers: list[Trigger] = []
    if TriggerKind.DAMAGE in kinds:
        triggers.append(Trigger(kind=TriggerKind.DAMAGE, **shared))
    if TriggerKind.CC in kinds and reading.cc_class in _CONTROL_CLASSES:
        triggers.append(Trigger(kind=TriggerKind.CC, **shared))
    return tuple(triggers)


def _takedown_trigger(row: Any) -> Trigger | None:
    if not isinstance(row, Mapping) or row.get("time") is None or not str(row.get("target") or ""):
        return None
    return Trigger(
        kind=TriggerKind.TAKEDOWN,
        time=_float(row.get("time")),
        source_key=str(row.get("source_key") or ""),
        event_id=str(row.get("_event_id") or ""),
        attacker_id=str(row.get("attacker") or ""),
        target_id=str(row.get("target") or ""),
        sequence=_NO_SEQUENCE,
        ability_instance="",
        damage=0.0,
        raw_damage=0.0,
        damage_type="",
        is_ability=False,
        basic_attack=False,
        reactive=False,
        cc=CcClass.UNREVIEWED,
        cc_kind="",
        cc_reviewed=False,
    )


_STREAM_OF_KIND = MappingProxyType({TriggerKind.CC: Stream.CC, TriggerKind.DAMAGE: Stream.DAMAGE, TriggerKind.TAKEDOWN: Stream.TAKEDOWN})


def authored_triggers(result: Mapping[str, Any], *, streams: frozenset[Stream], holder: str = "") -> tuple[Trigger, ...]:
    wanted = streams & RAW_STREAMS
    if not wanted:
        return ()
    if result.get("damage_events_tuple"):
        raise projection_starvation(", ".join(sorted(s.value for s in wanted)), holder, "tuple ledger cannot be scanned")
    triggers: list[Trigger] = []
    row_kinds = frozenset(k for k in _ROW_KINDS if _STREAM_OF_KIND[k] in wanted)
    if row_kinds:
        for row in result.get("damage_events", ()) or ():
            triggers.extend(event_triggers(row, kinds=row_kinds))
    if Stream.TAKEDOWN in wanted:
        for row in result.get("takedown_events", ()) or ():
            td = _takedown_trigger(row)
            if td is not None:
                triggers.append(td)
    return tuple(triggers)


def is_immobilizing_event(row: Mapping[str, Any]) -> bool:
    return _classify_cc(row).cc_class is CcClass.IMMOBILIZE


def applies_control(row: Mapping[str, Any]) -> bool:
    return _classify_cc(row).cc_class in _CONTROL_CLASSES


def _projected_items(predicate: Callable[[MechanicCapability], bool]) -> frozenset[str]:
    return frozenset(cap.owner.name for cap in CAPABILITIES.values() if isinstance(cap.owner, ItemOwner) and predicate(cap))


@cache
def tuple_incapable_items() -> frozenset[str]:
    return _projected_items(lambda cap: bool(cap.reads & RAW_STREAMS))


@cache
def enriched_view_items() -> frozenset[str]:
    return _projected_items(lambda cap: bool(cap.reads & RAW_STREAMS) and bool(cap.needs & _ENRICHED_FIELDS))


@cache
def pair_outcome_items() -> frozenset[str]:
    return _projected_items(lambda cap: Stream.TAKEDOWN in cap.reads)


@cache
def streams_for(names: frozenset[str]) -> frozenset[Stream]:
    return frozenset(
        stream for cap in CAPABILITIES.values() if isinstance(cap.owner, ItemOwner) and cap.owner.name in names for stream in cap.reads
    )


def holders_in(items: Iterable[Mapping[str, Any]], names: frozenset[str]) -> bool:
    return any(str(item.get("name", "")) in names for item in items)
