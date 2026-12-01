from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import asdict, dataclass
from types import MappingProxyType
from typing import Any

from .ability_spec import DamageClass
from .survival.pricing import NO_RESISTANCE_PUBLISHED, AuthoredDeclaration

_RECORDING: ContextVar[bool] = ContextVar("fight_step_recording", default=False)
_NO_STEPS: Mapping[str, str] = MappingProxyType({})
NO_RAW_PUBLISHED = "no_raw_damage_published"
NO_STEP_MEASURED = "no_measured_step"
UNACCOUNTED_ROW_TOTAL = "unaccounted_row_total"
_NO_ROW: Mapping[str, Any] = {}


class RecordedBreakdown(dict):
    def __init__(self) -> None:
        super().__init__()
        self.steps: dict[str, str] = {}

    def __setitem__(self, key: str, value: Any) -> None:
        self.steps[str(key)] = "rust_kernel.run_fight"
        super().__setitem__(key, value)


def new_breakdown() -> dict[str, Any]:
    return RecordedBreakdown() if _RECORDING.get() else {}


def steps_of(breakdown: Mapping[str, Any]) -> Mapping[str, str]:
    return getattr(breakdown, "steps", _NO_STEPS)


@contextmanager
def recording() -> Iterator[None]:
    token = _RECORDING.set(True)
    try:
        yield
    finally:
        _RECORDING.reset(token)


@dataclass(frozen=True)
class TraceLine:
    time: float
    source: str
    mechanic: str
    raw: float | None
    damage_class: str
    resistance_met: float | None
    amp: str
    mitigated: float
    step: str
    refusals: tuple[str, ...]

    def published(self) -> dict[str, Any]:
        return asdict(self) | {"refusals": list(self.refusals)}


@dataclass(frozen=True)
class FightTrace:
    lines: tuple[TraceLine, ...]
    effective_armor: float
    effective_mr: float

    def published(self) -> dict[str, Any]:
        return {
            "effective_armor": self.effective_armor,
            "effective_mr": self.effective_mr,
            "lines": [line.published() for line in self.lines],
        }


def _declaration(event: Mapping[str, Any]) -> AuthoredDeclaration | None:
    declared = event.get("declared")
    return None if declared is None else AuthoredDeclaration(*declared)


def _mechanic(row: Mapping[str, Any], declaration: AuthoredDeclaration | None) -> str:
    for stated in (row.get("pair_preview_of"), row.get("mechanic")):
        if stated is not None:
            return str(stated)
    return "" if declaration is None else str(declaration.rule_id)


def _amplifier_factor(row: Mapping[str, Any]) -> float | None:
    for stated in (row.get("multiplier"), row.get("amplifier")):
        if stated is not None:
            return float(stated)
    return None


def _refusals(*facts: tuple[str, object]) -> tuple[str, ...]:
    return tuple(name for name, stated in facts if stated is None)


def _packet_line(source: str, event: Mapping[str, Any], row: Mapping[str, Any], steps: Mapping[str, str]) -> TraceLine:
    declaration = _declaration(event)
    raw = event.get("raw_damage")
    if raw is None and declaration is not None:
        raw = declaration.raw_amount
    damage_class = str(event["damage_type"])
    named = DamageClass.named(damage_class)
    meets_resistance = named is not None and named.is_mitigable
    resistance = None
    if meets_resistance:
        resistance = event.get("resistance_met")
        if resistance is None and declaration is not None:
            resistance = declaration.effective_resistance
    return TraceLine(
        time=float(event["time"]),
        source=source,
        mechanic=_mechanic(row, declaration),
        raw=None if raw is None else float(raw),
        damage_class=damage_class,
        resistance_met=None if resistance is None else float(resistance),
        amp="",
        mitigated=float(event["damage"]),
        step=steps.get(source, NO_STEP_MEASURED),
        refusals=_refusals(
            (NO_RAW_PUBLISHED, raw),
            (NO_RESISTANCE_PUBLISHED, resistance if meets_resistance else damage_class),
            (NO_STEP_MEASURED, steps.get(source)),
        ),
    )


def _amplifier_line(source: str, row: Mapping[str, Any], steps: Mapping[str, str], pool: Sequence[Mapping[str, Any]]) -> TraceLine:
    classes = {str(event["damage_type"]) for event in pool}
    return TraceLine(
        time=float(pool[0]["time"]),
        source=source,
        mechanic=_mechanic(row, None),
        raw=None,
        damage_class=next(iter(classes)) if len(classes) == 1 else "mixed",
        resistance_met=None,
        amp=f"x{_amplifier_factor(row):g} over {len(pool)} packets",
        mitigated=float(row["total_damage"]),
        step=steps.get(source, NO_STEP_MEASURED),
        refusals=_refusals((NO_STEP_MEASURED, steps.get(source))),
    )


def _residue_lines(breakdown: Mapping[str, Any], lines: Sequence[TraceLine], steps: Mapping[str, str]) -> list[TraceLine]:
    accounted: dict[str, float] = {}
    latest: dict[str, float] = {}
    classes: dict[str, set[str]] = {}
    for line in lines:
        accounted[line.source] = accounted.get(line.source, 0.0) + line.mitigated
        latest[line.source] = max(latest.get(line.source, 0.0), line.time)
        classes.setdefault(line.source, set()).add(line.damage_class)
    residues: list[TraceLine] = []
    for source, row in breakdown.items():
        if not isinstance(row, Mapping) or row.get("informational"):
            continue
        stated = row.get("total_damage")
        residue = 0.0 if stated is None else float(stated) - accounted.get(source, 0.0)
        if round(residue, 6) == 0.0:
            continue
        met = classes.get(source, set())
        residues.append(
            TraceLine(
                time=latest.get(source, 0.0),
                source=source,
                mechanic=_mechanic(row, None),
                raw=None,
                damage_class=next(iter(met)) if len(met) == 1 else "mixed",
                resistance_met=None,
                amp="",
                mitigated=residue,
                step=steps.get(source, NO_STEP_MEASURED),
                refusals=(UNACCOUNTED_ROW_TOTAL, *_refusals((NO_STEP_MEASURED, steps.get(source)))),
            )
        )
    return residues


def fight_trace(result: Mapping[str, Any]) -> FightTrace:
    if result.get("damage_events_tuple"):
        raise ValueError("a light-ledger fight publishes no traceable events")
    breakdown = result["breakdown"]
    steps = steps_of(breakdown)
    events = result["damage_events"]
    pools: dict[str, list[Mapping[str, Any]]] = {}
    for event in events:
        source = str(event["source_key"])
        if _amplifier_factor(breakdown.get(source, _NO_ROW)) is not None:
            pools.setdefault(source, []).append(event)
    lines: list[TraceLine] = []
    booked: set[str] = set()
    for event in events:
        source = str(event["source_key"])
        if source not in pools:
            lines.append(_packet_line(source, event, breakdown.get(source, _NO_ROW), steps))
        elif source not in booked:
            booked.add(source)
            lines.append(_amplifier_line(source, breakdown[source], steps, pools[source]))
    lines.extend(_residue_lines(breakdown, lines, steps))
    return FightTrace(tuple(lines), float(result["effective_armor"]), float(result["effective_mr"]))
