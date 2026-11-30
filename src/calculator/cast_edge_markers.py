from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any, Literal

from .champions import get_champion_module_contract

_DIRECT_EDGE_KIND = {"consume": "mark_consume", "execute": "execute"}

_DAMAGE_AMP_STAT_KEYS = {
    "bonus_attack_damage",
    "ability_power",
    "armor_penetration_percent",
    "magic_penetration_percent",
    "bonus_ability_power",
    "bonus_magic_damage",
    "bonus_physical_damage",
    "lethality",
}

_ATTR_PER_STACK = re.compile(
    r"per stack|per additional stack|per subsequent stack|damage per stack|"
    r"stack bonus|full stack|at max stacks|max stacks|one stack|two stacks|three stacks"
)

_ATTR_ENHANCED_DMG = re.compile(r"enhanc[a-z]* (damage|physical|magic)|prowl-enhanc")

_ATTR_DETONATION = re.compile(r"detonat")

_ATTR_MISSING = re.compile(r"missing")

_ATTR_MARK_DMG = re.compile(r"mark magic damage")

_ATTR_STORED_DMG = re.compile(r"stored damage")

_P_APPLIES_STACK = re.compile(r"appl(y|ies|ied|ying).{0,40}\bstack")

_P_MARKS_TARGET = re.compile(
    r"mark(s|ed) (the target|them|enemies|the first enemy|with)"
)

_P_ABILITY_CONSUMES_MARK = re.compile(
    r"abilit(y|ies).{0,80}(consume|detonat).{0,40}mark", re.IGNORECASE
)

_P_TARGET_MISSING = re.compile(
    r"target's? missing|target’s? missing|missing health of the target|missing hp",
    re.IGNORECASE,
)

_P_NAMED_APPLIER_STACK = re.compile(
    r"([\w' ]+?) apply a stack of ([A-Za-z']+)", re.IGNORECASE
)

_P_NAMED_APPLIER_COND = re.compile(
    r"enemies? hit by ([\w' ]+?) (?:or ([\w' ]+?))?.{0,40}?become (chilled|poisoned|marked)",
    re.IGNORECASE,
)

_P_NAMED_CONSUMER = re.compile(
    r"([\w' ]+?) against an enemy with ([A-Za-z']+) stacks? consumes", re.IGNORECASE
)

_P_PASSIVE_ABILITIES_APPLY = re.compile(
    r"abilit(y|ies).{0,80}apply a stack of ([A-Za-z']+)", re.IGNORECASE
)

_P_PASSIVE_ABILITIES_MARK = re.compile(
    r"abilit(y|ies).{0,80}(apply a mark|become marked|are marked)", re.IGNORECASE
)

_P_COND_PHRASE = re.compile(
    r"(if|when|while|against|on|vs\.?|versus|doubled|increased|bonus).{0,50}"
    r"(the target|they|it|enemies|an enemy|a target|them|targets?|enemy)"
    r".{0,30}(is|are|were|has|had|take|takes|become)",
    re.IGNORECASE,
)

_P_SELF_RESOURCE = re.compile(
    r"\b(heat|fury|rage|mana|energy|reign of anger|has at least|gains? a stack|"
    r"generates? a stack|at max stacks)\b",
    re.IGNORECASE,
)

_CONDITIONS = (
    ("poisoned", r"poison"),
    ("chilled", r"chill|frost"),
    ("ablaze", r"ablaze|blaze"),
    ("bleeding", r"bleed"),
    ("marked", r"mark"),
    ("stunned", r"stun"),
    ("rooted", r"root"),
    ("slowed", r"slow"),
    ("charmed", r"charm"),
    ("feared", r"fear"),
    ("wounded", r"wound"),
    ("immobilized", r"immobiliz"),
)

_CAST_SLOTS = ("Q", "Q2", "W", "E", "R")

@dataclass(frozen=True)
class _Edge:

    setup: str
    consume: str
    kind: str
    cite: str
    origin: Literal["declared", "inferred"] = "inferred"

    def sentence(self) -> str:
        if self.kind == "recast":
            return f"{self.consume} is the recast of {self.setup} — {self.cite}"
        return self.cite

@dataclass(slots=True)
class _EdgeScan:

    slots: list[str]
    corpora: dict[str, dict[str, list[str]]]
    infos: dict[str, Any]
    texts: dict[str, str]
    atexts: dict[str, str]
    slot_by_name: dict[str, str]
    apply_atoms: dict[str, list[str]] = field(default_factory=dict)
    passive_applies: list[str] = field(default_factory=list)
    consume_atoms: dict[str, list[tuple[str, str, str]]] = field(default_factory=dict)
    edges: list[_Edge] = field(default_factory=list)

    def add(self, setup: str, consume: str, kind: str, cite: str) -> None:
        if setup != consume and setup in self.corpora and consume in self.corpora:
            self.edges.append(_Edge(setup, consume, kind, cite))

    def slot_from_name(self, name: str) -> str | None:
        name = name.strip().lower()
        if name in self.slot_by_name:
            return self.slot_by_name[name]
        for key, slot in self.slot_by_name.items():
            if key.startswith(name) or name.startswith(key):
                return slot
        return None

    def has_consume_role(self, slot: str, roles: tuple[str, ...]) -> bool:
        return any(role in roles for role, _, _ in self.consume_atoms[slot])

def _slot_corpus(
    champion_data: Mapping[str, Any],
    slot: str,
    *,
    recast_of: str | None = None,
) -> dict[str, list[str]] | None:
    abilities = champion_data.get("abilities", {})
    rows = abilities.get(slot, []) or (
        abilities.get(recast_of, []) if recast_of else []
    )
    if not rows:
        return None
    out: dict[str, list[str]] = {
        "names": [],
        "attrs": [],
        "descs": [],
        "notes": [],
        "blurb": [],
        "fields": [],
    }
    for row in rows:
        out["names"].append(str(row.get("name") or ""))
        for eff in row.get("effects") or []:
            out["attrs"].extend(
                str(lvl.get("attribute") or "") for lvl in eff.get("leveling") or []
            )
            out["descs"].append(str(eff.get("description") or ""))
        out["notes"].append(str(row.get("notes") or ""))
        out["blurb"].append(str(row.get("blurb") or ""))
        for f in ("targeting", "spellEffects", "affects", "damageType"):
            v = row.get(f)
            if v:
                out["fields"].append(str(v))
    return out

def _corpus_text(corpus: Mapping[str, list[str]]) -> str:
    return " ".join(
        corpus["names"]
        + corpus["attrs"]
        + corpus["descs"]
        + corpus["notes"]
        + corpus["blurb"]
    ).lower()

def _corpus_attrs(corpus: Mapping[str, list[str]]) -> str:
    return " ".join(corpus["attrs"]).lower()

def _recast_parent(entry: Any) -> str | None:
    if not isinstance(entry, Mapping):
        return None
    parent = entry.get("recast_of")
    return parent if isinstance(parent, str) and parent else None

def _is_damage_row(info: Mapping[str, Any]) -> bool:
    if float(info.get("total_raw", 0.0) or 0.0) > 0:
        return True
    return any(
        float(getattr(p, "amount", 0.0) or 0.0) > 0 for p in info.get("parts", ())
    )

def _castable(info: Mapping[str, Any], slot: str) -> bool:
    if slot == "R":
        return True
    return float(info.get("cooldown", 0.0) or 0.0) > 0

_PRE_CAMPAIGN_CC_ORDERING: dict[str, frozenset[str]] = {
    "Ahri": frozenset({"E"}),
    "Pantheon": frozenset({"W"}),
    "Syndra": frozenset({"E"}),
}

def _has_champion_module(champion_name: str) -> bool:
    try:
        get_champion_module_contract(champion_name)
    except KeyError:
        return False
    return True

def _cc_orders_the_burst(champion_name: str, slot: str) -> bool:
    if slot in _PRE_CAMPAIGN_CC_ORDERING.get(champion_name, frozenset()):
        return True
    return not _has_champion_module(champion_name)

def detect_aoe_cap(
    champion_data: Mapping[str, Any], slot: str, *, recast_of: str | None = None
) -> int:
    corpus = _slot_corpus(champion_data, slot, recast_of=recast_of)
    if not corpus:
        return 1
    fields = " ".join(corpus["fields"]).lower()
    if any(t in fields for t in ("aoe", "area of effect")) or "Location" in " ".join(
        corpus["fields"]
    ):
        return 5
    return 1
