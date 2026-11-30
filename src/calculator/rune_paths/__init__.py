from collections.abc import Callable, Mapping
from typing import Any

from ..rune_effects import RuneEffect, RuneOption, register_rune_compilers
from . import (domination, inspiration, keystones, precision, resolve, shards, sorcery,)

RuneCompiler = Callable[[Mapping[str, Any]], RuneEffect]

PATH_MODULES = (precision, domination, sorcery, resolve, inspiration)

def path_compilers() -> dict[str, RuneCompiler]:
    merged: dict[str, RuneCompiler] = {}
    for module in PATH_MODULES:
        for name, compiler in module.COMPILERS.items():
            owner = _owner(merged, name)
            if owner is not None:
                raise ValueError(f"rune {name!r} is compiled by both {owner} and " f"{module.__name__.rsplit('.', 1)[-1]}")
            merged[name] = compiler
    return merged

def path_options() -> dict[str, tuple[RuneOption, ...]]:
    merged: dict[str, tuple[RuneOption, ...]] = {}
    for module in PATH_MODULES:
        for name, options in module.OPTIONS.items():
            if name in merged:
                raise ValueError(f"rune {name!r} has options declared by two paths, one of " f"them {module.__name__.rsplit('.', 1)[-1]}")
            merged[name] = options
    return merged

def publish_rune_compilers() -> None:
    register_rune_compilers(dict(keystones.COMPILERS), path_compilers(), dict(shards.COMPILERS), path_options(),)

def _owner(merged: Mapping[str, RuneCompiler], name: str) -> str | None:
    if name not in merged:
        return None
    for module in PATH_MODULES:
        if name in module.COMPILERS:
            return module.__name__.rsplit(".", 1)[-1]
    return "another path"
