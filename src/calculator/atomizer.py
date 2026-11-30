from __future__ import annotations

import hashlib
import json
import re
import time
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


@dataclass
class Atom:
    atom_id: str
    behavior: str
    source: str
    name: str
    values: list[float] = field(default_factory=list)
    units: list[str] = field(default_factory=list)
    evidence: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        record = {
            "atom_id": self.atom_id,
            "behavior": self.behavior,
            "source": self.source,
            "name": self.name,
            "values": self.values,
            "units": self.units,
            "evidence": sorted(set(self.evidence)),
        }
        record["hash"] = hashlib.sha256(json.dumps(record, sort_keys=True, separators=(",", ":")).encode()).hexdigest()[:16]
        return record


class Atomizer:
    def __init__(self, domain: str, source_ref: str | None = None) -> None:
        self.domain = domain
        self.source_ref = source_ref
        self._atoms: dict[tuple[str, str], Atom] = {}

    def add(
        self,
        atom_id: str,
        behavior: str,
        source: str,
        name: str,
        *,
        values: Iterable[float] = (),
        units: Iterable[str] = (),
        evidence: Iterable[str] = (),
    ) -> None:
        values = [float(v) for v in values]
        units = list(units)
        key = (atom_id, behavior)
        atom = self._atoms.get(key)
        if atom is None:
            self._atoms[key] = Atom(atom_id, behavior, source, name, values, units, list(evidence))
            return
        if not atom.values and values:
            atom.values = values
            atom.units = units
        atom.evidence.extend(evidence)

    def emit(self) -> list[dict[str, Any]]:
        return sorted((a.to_dict() for a in self._atoms.values()), key=lambda d: (d["atom_id"], d["behavior"], d["source"]))


def number_and_unit(text: str) -> tuple[list[float], list[str]]:
    values: list[float] = []
    units: list[str] = []
    for match in re.finditer(r"(-?\d+(?:\.\d+)?)\s*(%|/5s|/s|gold|s)?", text):
        values.append(float(match.group(1)))
        unit = match.group(2) or ""
        if unit == "%":
            units.append("percent")
        elif unit:
            units.append(unit)
        else:
            units.append("flat")
    return values, units


def content_hash(payload: Mapping[str, Any]) -> str:
    stable = {"domain": payload["domain"], "source_ref": payload.get("source_ref"), "objects": payload["objects"]}
    return hashlib.sha256(json.dumps(stable, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()[:16]


def hash_domain_file(path: Path) -> str:
    payload = json.loads(path.read_text(encoding="utf-8"))
    return content_hash(payload)


def write_atoms(out_path: Path, *, domain: str, objects: dict[str, list[dict[str, Any]]], source_ref: str | None = None) -> dict[str, Any]:
    payload = {"domain": domain, "generated_at": time.time(), "source_ref": source_ref, "objects": objects}
    out_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = out_path.with_suffix(out_path.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, indent=1, ensure_ascii=False), encoding="utf-8")
    tmp.replace(out_path)
    return {
        "domain": domain,
        "object_count": len(objects),
        "atom_count": sum(len(rows) for rows in objects.values()),
        "sha256": content_hash(payload),
        "source_ref": source_ref,
    }


def write_manifest(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, indent=1, ensure_ascii=False), encoding="utf-8")
    tmp.replace(path)


def split_effect_fragments(effect: Mapping[str, Any], *, prefix: str, index: int) -> list[tuple[str, str]]:
    fragments: list[tuple[str, str]] = []
    branches = effect.get("branches") if isinstance(effect.get("branches"), list) else None
    if branches:
        for branch_index, branch in enumerate(branches):
            if isinstance(branch, str):
                fragments.append((f"{prefix}[{index}].branches[{branch_index}]", branch))
            elif isinstance(branch, dict):
                text = " ".join(str(branch.get(k, "")) for k in ("description", "name") if branch.get(k))
                if text:
                    fragments.append((f"{prefix}[{index}].branches[{branch_index}]", text))
    description = str(effect.get("description", ""))
    fragments.extend((f"{prefix}[{index}]", sentence) for sentence in re.split(r"(?<=[.!?])\s+", description) if sentence.strip())
    return fragments
