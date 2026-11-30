from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

SUM_PANELS: tuple[str, ...] = ("events", "healing_events", "support_events")

@dataclass(frozen=True, slots=True)
class SumPlan:
    members: tuple[tuple[str, str], ...]

    def __post_init__(self) -> None:
        seen: dict[tuple[str, str], bool] = {}
        for member in self.members:
            if member in seen:
                raise ValueError(
                    f"panel {member[0]!r} publishes event id {member[1]!r} twice; "
                    "its own rows would count that event twice"
                )
            seen[member] = True

    @property
    def ids(self) -> tuple[str, ...]:
        ordered: list[str] = []
        seen: dict[str, bool] = {}
        for _panel, event_id in self.members:
            if event_id not in seen:
                seen[event_id] = True
                ordered.append(event_id)
        return tuple(ordered)

    @property
    def shared(self) -> tuple[tuple[str, tuple[str, ...]], ...]:
        panels_by_id: dict[str, list[str]] = {}
        for panel, event_id in self.members:
            if event_id in panels_by_id:
                panels_by_id[event_id].append(panel)
            else:
                panels_by_id[event_id] = [panel]
        return tuple((event_id, tuple(panels)) for event_id, panels in panels_by_id.items() if len(panels) > 1)

    def of(self, panel: str) -> tuple[str, ...]:
        return tuple(event_id for member_panel, event_id in self.members if member_panel == panel)

def sum_plan(panels: Mapping[str, Sequence[Mapping[str, Any]]]) -> SumPlan:
    unknown = sorted(panel for panel in panels if panel not in SUM_PANELS)
    if unknown:
        raise KeyError(f"{unknown} is not a declared sum panel; the declared panels are " f"{list(SUM_PANELS)}")
    members: list[tuple[str, str]] = []
    for panel in SUM_PANELS:
        for row in panels.get(panel, ()):
            event_id = row.get("event_id")
            if event_id is not None:
                members.append((panel, str(event_id)))
    return SumPlan(members=tuple(members))
