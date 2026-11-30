from __future__ import annotations

import json
from functools import cache
from pathlib import Path
from types import ModuleType
from typing import Any

from .contract_vocabulary import ChampionModuleContract, default_coverage

_METADATA_PATH = Path(__file__).resolve().parents[3] / "data" / "champion_metadata.json"


@cache
def external_champion_metadata() -> dict[str, dict[str, list]]:
    if not _METADATA_PATH.exists():
        return {}
    return json.loads(_METADATA_PATH.read_text(encoding="utf-8"))


def _first_attr(objs: tuple[Any, ...], attr: str) -> Any:
    for obj in objs:
        val = getattr(obj, attr, None)
        if val:
            return val
    return None


def contract_from_module(name: str, module_name: str, module: ModuleType) -> ChampionModuleContract:
    parser = getattr(module, "parse_abilities", None)
    slots = getattr(module, "SLOTS", None)
    if not callable(parser) or not isinstance(slots, dict) or not slots:
        raise ValueError(f"{module.__name__} must declare callable parse_abilities and non-empty SLOTS")
    ext = external_champion_metadata().get(name)
    options = list(ext["options"]) if ext and "options" in ext else list(getattr(module, "OPTIONS", ()))
    assumptions = list(ext["assumptions"]) if ext and "assumptions" in ext else list(getattr(module, "ASSUMPTIONS", ()))
    sources = list(ext["sources"]) if ext and "sources" in ext else list(getattr(module, "SOURCES", ()))
    coverage = dict(getattr(module, "MODULE_COVERAGE", None) or default_coverage(slots))
    raw_ch = getattr(module, "COVERAGE_CHANNELS", None) or {}
    coverage_channels = {s: ((v,) if isinstance(v, str) else tuple(v)) for s, v in raw_ch.items()}
    packet_spec = _first_attr((parser, slots), "packet_spec")
    packet_sha256 = _first_attr((module, parser, slots), "packet_sha256") or getattr(module, "PACKET_SHA256", None)
    cast_deps = tuple(_first_attr((module, parser, slots), "cast_dependencies") or getattr(module, "CAST_DEPENDENCIES", ()) or ())
    cc_kinds = dict(getattr(module, "MODULE_CC", None) or {})
    return ChampionModuleContract(
        name=name,
        module_name=module_name,
        module=module,
        parse_abilities=parser,
        slots=slots,
        options=tuple(options),
        assumptions=tuple(assumptions),
        sources=tuple(sources),
        coverage=coverage,
        coverage_channels=coverage_channels,
        packet_spec=packet_spec,
        packet_sha256=packet_sha256,
        cast_dependencies=cast_deps,
        cc_kinds=cc_kinds,
        ultimate_recasts=bool(getattr(module, "ULTIMATE_RECASTS", False)),
        stat_conversion=getattr(module, "MODULE_STAT_CONVERSION", None),
    )
