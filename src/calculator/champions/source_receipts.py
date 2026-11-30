from __future__ import annotations

import json
from collections.abc import Mapping
from functools import lru_cache
from pathlib import Path
from typing import Any, NamedTuple

_STATIC_ROOT = Path(__file__).resolve().parents[3] / "static"
_RECEIPT_ASSET = _STATIC_ROOT / "champion-source-receipts.json"
_PACKET_MANIFEST = _STATIC_ROOT / "reviewed-packets.json"


def _read_json(path: Path) -> dict[str, Any]:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, TypeError, ValueError, json.JSONDecodeError) as exc:
        raise RuntimeError(f"Champion source receipts are unavailable: {path}") from exc
    if not isinstance(payload, dict):
        raise RuntimeError(f"Champion source receipt asset is not an object: {path}")
    return payload


def _valid_rows(rows: Any) -> list[dict[str, Any]] | None:
    if not isinstance(rows, list) or not rows:
        return None
    for row in rows:
        if not isinstance(row, dict):
            return None
        label = row.get("label")
        url = row.get("url")
        revision_id = row.get("revision_id")
        revision_timestamp = row.get("revision_timestamp")
        if (
            not isinstance(label, str)
            or not label
            or not isinstance(url, str)
            or not url
            or isinstance(revision_id, bool)
            or not isinstance(revision_id, int)
            or revision_id <= 0
            or not isinstance(revision_timestamp, str)
            or not revision_timestamp
        ):
            return None
    return [dict(row) for row in rows]


@lru_cache(maxsize=1)
def _source_index() -> dict[str, tuple[dict[str, Any], ...]]:
    index: dict[str, tuple[dict[str, Any], ...]] = {}
    for name, rows in _read_json(_RECEIPT_ASSET).items():
        valid = _valid_rows(rows)
        if valid is None:
            raise RuntimeError(f"Champion source receipts for {name!r} are incomplete in " f"{_RECEIPT_ASSET}")
        index[str(name)] = tuple(valid)

    manifest = _read_json(_PACKET_MANIFEST)
    champions = manifest.get("champions")
    if not isinstance(champions, dict):
        raise RuntimeError("reviewed-packets.json has no champion map")
    for name, entry in champions.items():
        if name in index or not isinstance(entry, dict):
            continue
        valid = _valid_rows(entry.get("sources"))
        if valid is not None:
            index[str(name)] = tuple(valid)
    return index


def load_champion_sources(name: str) -> list[dict[str, Any]]:
    rows = _source_index().get(name)
    if rows is None:
        raise RuntimeError(f"No source receipts are published for {name!r}")
    return [dict(row) for row in rows]


def _published(value: Any) -> Any:
    if isinstance(value, Mapping):
        return {key: _published(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return list(value)
    return value


def state_receipt(name: str, rule: NamedTuple) -> dict[str, Any]:
    fields = {key: _published(value) for key, value in rule._asdict().items()}
    return {"name": name, **fields}
