from __future__ import annotations

import copy
import json
from functools import cache
from pathlib import Path
from typing import Any


@cache
def _data() -> dict[str, Any]:
    path = Path(__file__).resolve().parents[2] / "data" / "capability_fields.json"
    return json.loads(path.read_text(encoding="utf-8"))


def _field(
    *,
    payload_field: str,
    state_path: str | None = None,
    frontend_token: str | None = None,
    supported: bool = True,
    reason: str | None = None,
    conditional: bool = False,
    availability: str = "static",
) -> dict[str, Any]:
    return {
        "supported": supported,
        "reason": reason,
        "payload_field": payload_field,
        "state_path": state_path,
        "frontend_token": frontend_token,
        "conditional": conditional,
        "availability": availability,
    }


def _participant_fields(kind: str) -> dict[str, dict[str, Any]]:
    return copy.deepcopy(_data()["participants"][kind])


def _feature_fields() -> dict[str, dict[str, Any]]:
    return copy.deepcopy(_data()["features"])
