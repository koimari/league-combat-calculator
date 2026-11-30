from __future__ import annotations

import json
from pathlib import Path
from typing import Any


def _restore(obj: Any) -> Any:
    if isinstance(obj, dict):
        if "__tuple__" in obj and len(obj) == 1:
            return tuple(_restore(x) for x in obj["__tuple__"])
        return {k: _restore(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_restore(x) for x in obj]
    return obj


_DATA: dict[str, Any] = _restore(
    json.loads((Path(__file__).resolve().parents[2] / "data" / "cleanse_declarations.json").read_text(encoding="utf-8"))
)

REMOVE_SCURVY_HEAL_ATOMS: list[dict[str, Any]] = _DATA["REMOVE_SCURVY_HEAL_ATOMS"]
RENGAR_EMPOWERED_W_CLEANSE_DECLARATION: dict[str, Any] = _DATA["RENGAR_EMPOWERED_W_CLEANSE_DECLARATION"]
CHAMPION_CLEANSE_DECLARATIONS: dict[str, dict[str, Any]] = _DATA["CHAMPION_CLEANSE_DECLARATIONS"]
CHAMPION_CLEANSE_SOURCES: dict[str, str] = _DATA["CHAMPION_CLEANSE_SOURCES"]
