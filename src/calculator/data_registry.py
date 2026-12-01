from __future__ import annotations

import json
import os
import time
from collections.abc import MutableMapping
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import Any

from .data_fetcher import _item_name_index, _read_json_version
from .patch_identity import PatchIdentityError, canonical_patch

CACHE_FILES = frozenset({"champions.json", "items.json", "runes.json"})

_DATA_VERSION = 0


def data_version() -> int:
    return _DATA_VERSION


def store_for_generation[K, V](memo: MutableMapping[tuple[int, K], V], key: tuple[int, K], value: V) -> None:
    for existing in memo:
        if existing[0] != key[0]:
            memo.clear()
        break
    memo[key] = value


class Invalidator(Enum):
    DATA_VERSION = "data_version"
    HAND_AUTHORED_ARTIFACT = "hand_authored_artifact"
    """A ``data/`` file no script writes, so the runtime-cache counter can
    never move for it."""

    REFRESH_CLEAR = "refresh_clear"
    """Emptied wholesale by the function that rebuilds what it derives from,
    so the counter has nothing to add."""

    IMPORTED_MODULE = "imported_module"
    """A Python module object, which cannot change inside a process — so no
    `data/` refresh can stale it and the counter would be noise in its key.
    Distinct from :attr:`HAND_AUTHORED_ARTIFACT`, which is a `data/` file
    nothing writes: this is not a `data/` file at all."""

    OBJECT_IDENTITY = "object_identity"
    """An address is part of what selects the entry — the honest spelling of
    a memo the counter alone does not determine.  Declared *alongside*
    ``DATA_VERSION`` where a memo carries both (``_CAST_ORDER_PARAMS_MEMO``
    keys on ``(data_version(), id(params), order)``), and alone where the
    address is the whole key.  Every member alone is a row on the deferred
    table with an issue reference; every member paired with ``DATA_VERSION``
    is outside migration frontier counter 7's scanned trees and names its
    owning lane.  Either way this reads as the gap it is rather than as a
    design, which is the reason not to let the counter member stand for the
    whole key."""


@dataclass(frozen=True, slots=True)
class MemoGovernance:
    invalidated_by: frozenset[Invalidator]
    why: str

    def __post_init__(self) -> None:
        if not self.invalidated_by:
            raise ValueError(
                "a memo governance declaring no invalidator says nothing; use "
                "Invalidator.OBJECT_IDENTITY if the honest answer is 'nothing "
                "stales it', which is a gap and reads like one"
            )
        if not self.why.strip():
            raise ValueError("a memo governance with no reason is undeclared")


def _governed(*invalidators: Invalidator):
    def declare(why: str) -> MemoGovernance:
        return MemoGovernance(invalidated_by=frozenset(invalidators), why=why)

    return declare


_version_keyed = _governed(Invalidator.DATA_VERSION)

_keyed_on_an_address_too = _governed(Invalidator.DATA_VERSION, Invalidator.OBJECT_IDENTITY)

DATA_VERSION_KEYED_MEMOS: dict[str, MemoGovernance] = {
    "calculator.item_behavior_catalog._BEHAVIOR_RULES_MEMO": _version_keyed(
        "one owner's compiled BehaviorRules; every number in them is read out "
        "of a registry the cache generation counts, and the entry objects are "
        "held beside the key so a refresh that rebuilds them without writing "
        "a file misses too"
    ),
    "calculator.economy._ITEM_BY_ID_MEMO": _version_keyed("the id-keyed view of the item cache the optimizer prices plans through"),
    "calculator.interpreters.threshold_defense._THRESHOLD_HEALTH_OWNER_MEMO": _version_keyed(
        "which item declares the temporary-health Lifeline, derived from the "
        "catalog the cache generation counts; read inside two fight loops, so "
        "the derivation is memoized rather than re-scanned per candidate"
    ),
    "calculator.interpreters.threshold_defense._THRESHOLD_HEALTH_TICK_MEMO": _version_keyed(
        "the cadence that Lifeline's heal is delivered on, read off the same "
        "declaration and through the same registry the cache generation "
        "counts; asked once per armed Lifeline inside the ordered damage walk"
    ),
    "calculator.pipeline._CAST_ORDER_PARAMS_MEMO": _keyed_on_an_address_too(
        "derived cast-order params; the order was resolved from cached ability "
        "data — and the key is (data_version(), id(params), order) with a "
        "strong-reference guard, so the address is half of it. Declared rather "
        "than implied: pipeline.py is outside migration frontier counter 7's "
        "scanned trees ({survival,program} and stats.py) and outside this "
        "lane's edit scope, so counter 7 reading 0 says nothing about it"
    ),
    "calculator.ability_atoms._ABILITY_ATOMS_MEMO": _version_keyed(
        "one cached champion's atomized ability rows, keyed "
        "(data_version(), champion_name); the fight path builds a fresh "
        "champion mapping per request, so an identity key would re-atomize "
        "every champion per request and retain the rows forever"
    ),
    "calculator.item_stat_block._ITEM_STATS_MEMO": _version_keyed("one cached item's extracted stat block"),
    "calculator.item_stat_block._ITEM_STATS_VALIDATION_MEMO": _version_keyed("the schema verdict on one cached item's stat map"),
    "calculator.support_scan._SUPPORT_ATTRS_MEMO": _keyed_on_an_address_too(
        "whether a cached champion carries any support attribute; keyed "
        "(data_version(), id(champion_data)) with a strong-reference guard"
    ),
    "calculator.support_scan._SUPPORT_PROFILE_MEMO": _keyed_on_an_address_too(
        "one cached ability's shield/heal attribute names and target scope; "
        "keyed (data_version(), id(ability)) with a strong-reference guard"
    ),
    "calculator.survival.receipt_state._STATE_PROTO_MEMO": _version_keyed(
        "a participant's survival prototype, derived from cached item stats"
    ),
    "calculator.fast_eval._ITEM_ROW_CACHE": _version_keyed("compiled C kernel item descriptor row, keyed on data_version()"),
    "calculator.interpreters.rule_selection._RULES_OF_MEMO": _governed(Invalidator.DATA_VERSION, Invalidator.REFRESH_CLEAR)(
        "selected BehaviorRules per owner set, keyed on data_version() and cleared by refresh_item_effects()"
    ),
}

ROTATION_MEMOS: dict[str, MemoGovernance] = {
    "calculator.champion_rotation_rule._DERIVED_RULE_CACHE": _version_keyed(
        "a champion's derived rotation rule, keyed with the cast-dependency work"
    ),
    "calculator.ability_dps_matrix._MATRIX_DPS_CACHE": _version_keyed("the per-signature DPS matrix behind that rule, keyed the same way"),
}

UNGOVERNED_MEMOS: dict[str, MemoGovernance] = {
    "calculator.certainty._AUDIT_CACHE": _governed(Invalidator.HAND_AUTHORED_ARTIFACT)(
        "derived from data/wiki-full-entry-audit.json, a HAND_AUTHORED " "artifact rather than a runtime cache"
    ),
    "calculator.champions.__init__._MODULE_CONTRACTS": _governed(Invalidator.IMPORTED_MODULE)(
        "the validated contract of an imported champion module, re-verified "
        "against the registered module name on every hit; a module object "
        "cannot change inside a process, so no data/ refresh reaches it"
    ),
    "calculator.survival.classify._CLASS_SETS": _governed(Invalidator.IMPORTED_MODULE)(
        "an interning table, not a derivation: it maps a frozenset of enum "
        "members to itself so packets declaring the same classes share one "
        "object.  Both key and value are members of a module-level enum "
        "vocabulary, so nothing in data/ appears in it and a refresh cannot "
        "make an entry wrong.  Bounded by the vocabulary at 2**N entries"
    ),
    "calculator.healing._HEALING_RULES": _governed(Invalidator.IMPORTED_MODULE)(
        "lazily imported per-champion SELF_HEALING_RULE declarations from champion modules; modules cannot mutate in-process"
    ),
}

_CHAMPION_MEMO_DEFERRAL = (
    "champions/ is not swept for data-version keying; identity-keyed "
    "with a strong reference and re-verified on every hit, so the residual "
    "hazard is an in-place mutation of a cached ability dict"
)

REFRESH_CLEARED_MEMOS: dict[str, MemoGovernance] = {
    "calculator.item_effects._RESOLVED_DAMAGE_EFFECTS": _governed(Invalidator.REFRESH_CLEAR)(
        "refresh_item_effects() clears it in the same call that rebuilds " "ITEM_EFFECTS"
    )
}

_deferred = _governed(Invalidator.OBJECT_IDENTITY)

DEFERRED_MEMOS: dict[str, MemoGovernance] = {
    "calculator.champions.engine._CAST_TIME_MEMO": _deferred(_CHAMPION_MEMO_DEFERRAL),
    "calculator.champions.engine._RESOURCE_COST_MEMO": _deferred(_CHAMPION_MEMO_DEFERRAL),
    "calculator.champions.slot_extract._MODIFIER_PAIRS_MEMO": _deferred(_CHAMPION_MEMO_DEFERRAL),
    "calculator.champions.slot_extract._NAMED_LEVELING_MEMO": _deferred(_CHAMPION_MEMO_DEFERRAL),
    "calculator.champions.slot_extract._PRIMARY_LEVELING_MEMO": _deferred(_CHAMPION_MEMO_DEFERRAL),
}

GOVERNED_MEMOS: dict[str, MemoGovernance] = {
    **DATA_VERSION_KEYED_MEMOS,
    **ROTATION_MEMOS,
    **UNGOVERNED_MEMOS,
    **REFRESH_CLEARED_MEMOS,
    **DEFERRED_MEMOS,
}


def every_declaration() -> dict[str, frozenset[Invalidator]]:
    return {name: governance.invalidated_by for name, governance in GOVERNED_MEMOS.items()}


def write_runtime_cache(
    data_directory: Path,
    filename: str,
    payload: dict[str, Any],
    *,
    source_url: str | None = None,
    source_version: str | None = None,
    fetched_at: float | None = None,
) -> None:
    if filename not in CACHE_FILES:
        raise ValueError(f"{filename} is not a runtime-cache file; runtime cache is " f"limited to {sorted(CACHE_FILES)}")
    data_directory.mkdir(parents=True, exist_ok=True)
    data_path = data_directory / filename
    tmp_path = data_directory / f".{filename}.tmp"
    try:
        with tmp_path.open("w", encoding="utf-8") as handle:
            json.dump(payload, handle, indent=2)
            handle.flush()
            os.fsync(handle.fileno())
        tmp_path.replace(data_path)
    finally:
        if tmp_path.exists():
            tmp_path.unlink(missing_ok=True)

    _read_json_version.cache_clear()
    _item_name_index.cache_clear()
    global _DATA_VERSION
    _DATA_VERSION += 1

    metadata: dict[str, Any] = {
        "fetched_at": time.time() if fetched_at is None else fetched_at,
        "filename": filename,
        "source_url": source_url,
        "source_version": source_version,
    }
    if source_version:
        try:
            identity = canonical_patch(source_version)
        except PatchIdentityError:
            pass
        else:
            metadata["public_patch"] = identity.public_patch
            metadata["client_patch"] = identity.client_patch
            metadata["patch_namespace"] = {
                "public_patch": identity.public_patch,
                "client_patch": identity.client_patch,
                "source_version": source_version,
            }
    meta_path = data_directory / f".{filename}.meta"
    with meta_path.open("w", encoding="utf-8") as meta_file:
        json.dump(metadata, meta_file, indent=2)
