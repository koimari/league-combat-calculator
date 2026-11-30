from __future__ import annotations

from collections.abc import Container, Mapping, MutableMapping
from dataclasses import dataclass
from typing import Any

from ...quantity import Measured, Quantity, StructuralZero, Withheld
from .view_tag import UnrankableNumber, ViewTag

try:
    from ..._fast_kernel import stamp_dispositions as _c_stamp_dispositions
except ImportError:
    _c_stamp_dispositions = None

_MEASURED_ENTRY_BY_TAG: dict[ViewTag, dict[str, object]] = {tag: {"disposition": "MEASURED", "view_tag": tag.value} for tag in ViewTag}

@dataclass(frozen=True, slots=True)
class LeafOut:
    path: str
    value: float | None
    entry: dict[str, object]
    present: bool

def serialize_leaf(path: str, quantity: Quantity, tag: ViewTag) -> LeafOut:
    if type(quantity) is Measured:
        return LeafOut(path=path, value=quantity.amount, entry=_MEASURED_ENTRY_BY_TAG[tag], present=True,)
    entry: dict[str, object] = {"disposition": quantity.disposition.value, "view_tag": tag.value}
    if isinstance(quantity, Withheld):
        entry["receipts"] = list(quantity.receipts)
        return LeafOut(path=path, value=None, entry=entry, present=False)
    if isinstance(quantity, StructuralZero):
        entry["reason"] = quantity.reason
    return LeafOut(path=path, value=quantity.read(), entry=entry, present=True)

def _walk_stamp(value: Any, path: str, entries: dict[str, dict[str, object]], measured_entry: dict[str, object],) -> None:
    if _c_stamp_dispositions is not None:
        t = type(value)
        if t is float or t is dict or t is list or t is tuple:
            _c_stamp_dispositions(value, None, measured_entry, entries, path)
            return
    t = type(value)
    if t is float:
        entries[path] = measured_entry
    elif t is dict:
        prefix = f"{path}." if path else ""
        for k, v in value.items():
            vt = type(v)
            if vt is float:
                entries[f"{prefix}{k}"] = measured_entry
            elif vt is dict or vt is list or vt is tuple or isinstance(v, Mapping):
                _walk_stamp(v, f"{prefix}{k}", entries, measured_entry)
    elif t is list or t is tuple:
        for i, item in enumerate(value):
            it = type(item)
            if it is float:
                entries[f"{path}[{i}]"] = measured_entry
            elif it is dict or it is list or it is tuple or isinstance(item, Mapping):
                _walk_stamp(item, f"{path}[{i}]", entries, measured_entry)
    elif isinstance(value, Mapping):
        prefix = f"{path}." if path else ""
        for k, v in value.items():
            _walk_stamp(v, f"{prefix}{k}", entries, measured_entry)

class LeafBlock:
    __slots__ = ("_dot", "_entries", "_measured_entry", "_records", "_set", "_tag", "_target", "_writer")

    def __init__(self, writer: LeafWriter, target: MutableMapping[str, object], prefix: str, tag: ViewTag,) -> None:
        self._writer = writer
        self._target = target
        self._dot = f"{prefix}." if prefix else ""
        self._tag = tag
        self._records = writer.records
        self._entries = writer._entries
        self._measured_entry = _MEASURED_ENTRY_BY_TAG[tag]
        self._set = target.__setitem__

    def put(self, key: str, quantity: Quantity) -> None:
        if not self._records:
            if not isinstance(quantity, Withheld):
                self._set(key, quantity.read())
            return
        if type(quantity) is Measured:
            self._entries[f"{self._dot}{key}"] = self._measured_entry
            self._set(key, quantity.amount)
            return
        out = serialize_leaf(f"{self._dot}{key}", quantity, self._tag)
        self._entries[out.path] = out.entry
        if out.present:
            self._set(key, out.value)

    def nested(self, target: MutableMapping[str, object], key: str) -> LeafBlock:
        return LeafBlock(self._writer, target, f"{self._dot}{key}", self._tag)

    def structure(self, key: str, value: object) -> None:
        if self._records:
            _walk_stamp(value, f"{self._dot}{key}", self._entries, self._measured_entry)
        self._set(key, value)

    def publish(self, key: str, value: object) -> None:
        t = type(value)
        if t is float:
            if self._records:
                self._entries[f"{self._dot}{key}"] = self._measured_entry
            self._set(key, value)
        elif t is dict or t is list or t is tuple or isinstance(value, Mapping):
            if self._records:
                _walk_stamp(value, f"{self._dot}{key}", self._entries, self._measured_entry)
            self._set(key, value)
        else:
            self._set(key, value)

    def raw(self, key: str, value: object) -> None:
        self._set(key, value)

    def optional_measured(self, key: str, value: float | None) -> None:
        if value is None:
            self._set(key, None)
            return
        if self._records:
            self._entries[f"{self._dot}{key}"] = self._measured_entry
        self._set(key, float(value))

    def measured(self, key: str, value: float) -> None:
        if self._records:
            self._entries[f"{self._dot}{key}"] = self._measured_entry
        self._set(key, float(value))

class LeafWriter:
    __slots__ = ("_entries",)
    records = True

    def __init__(self) -> None:
        self._entries: dict[str, dict[str, object]] = {}

    def block(self, target: MutableMapping[str, object], prefix: str, tag: ViewTag = ViewTag.APPLIED,) -> LeafBlock:
        return LeafBlock(self, target, prefix, tag)

    def _record(self, out: LeafOut) -> None:
        self._entries[out.path] = out.entry

    def entries(self) -> dict[str, dict[str, object]]:
        return dict(self._entries)

    def paths(self) -> frozenset[str]:
        return frozenset(self._entries)

class RankingWriter(LeafWriter):
    __slots__ = ()

    def block(self, target: MutableMapping[str, object], prefix: str, tag: ViewTag = ViewTag.APPLIED,) -> LeafBlock:
        if tag is not ViewTag.APPLIED:
            raise UnrankableNumber("a payload that picks a winner", f"a {tag.value} block", [prefix or "<payload root>"],)
        return super().block(target, prefix, tag)

class _DiscardingWriter(RankingWriter):
    __slots__ = ()
    records = False

    def _record(self, out: LeafOut) -> None:
        pass

    def entries(self) -> dict[str, dict[str, object]]:
        return {}

DISCARD = _DiscardingWriter()

def name_every_number(
    payload: MutableMapping[str, object],
    writer: LeafWriter,
    *,
    skip: Container[str] = (),
) -> dict[str, dict[str, object]]:
    if not writer.records:
        return {}
    entries = writer._entries
    measured = _MEASURED_ENTRY_BY_TAG[ViewTag.APPLIED]
    if _c_stamp_dispositions is not None and type(payload) is dict:
        skip_arg = skip if isinstance(skip, (set, frozenset)) else (frozenset(skip) if skip else None)
        _c_stamp_dispositions(payload, skip_arg, measured, entries)
        return dict(entries)
    for key, value in payload.items():
        if key not in skip:
            _walk_stamp(value, str(key), entries, measured)
    return dict(entries)
