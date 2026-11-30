from __future__ import annotations

import json
from pathlib import Path
from types import MappingProxyType

_PATH = Path(__file__).resolve().parents[2] / "data" / "certified_casts.json"
CERTIFIED_DAMAGE_CASTS = MappingProxyType({tuple(k): v for k, v in json.loads(_PATH.read_text(encoding="utf-8"))})
