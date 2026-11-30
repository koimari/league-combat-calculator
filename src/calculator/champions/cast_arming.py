from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

@dataclass(frozen=True, slots=True)
class CastArmingRule:
    stacks_required: int
    stack_seconds: float
    max_stacks: int

    def __post_init__(self) -> None:
        if self.stacks_required < 1:
            raise ValueError("cast_requires_stacks needs at least one stack; a cast gated " "on nothing is a cast with no gate")
        if self.stacks_required > self.max_stacks:
            raise ValueError(
                f"cast_requires_stacks needs {self.stacks_required} stacks but "
                f"holds at most {self.max_stacks}, so the cast never arms"
            )
        if self.stack_seconds <= 0.0:
            raise ValueError("cast_requires_stacks declares no positive stack_seconds; a " "stack with no life cannot be banked")

def declared_rules(ability_damages: Mapping[str, Any],) -> dict[str, CastArmingRule]:
    rules: dict[str, CastArmingRule] = {}
    for key, info in ability_damages.items():
        if not isinstance(info, Mapping):
            continue
        payload = info.get("cast_requires_stacks")
        if not payload:
            continue
        for required in ("stacks_required", "stack_seconds", "max_stacks"):
            if payload.get(required) is None:
                raise ValueError(
                    f"{key}: cast_requires_stacks declares no {required!r}; "
                    "every number of the rule is sourced by the module"
                )
        rules[key] = CastArmingRule(
            stacks_required=int(payload["stacks_required"]),
            stack_seconds=float(payload["stack_seconds"]),
            max_stacks=int(payload["max_stacks"]),
        )
    return rules

def ready_at(rule: CastArmingRule, banking_times: Sequence[float]) -> float:
    live: list[float] = []
    for time in sorted(float(banked) for banked in banking_times):
        live = [expiry for expiry in live if expiry > time]
        if len(live) >= rule.max_stacks:
            live.pop(0)
        live.append(time + rule.stack_seconds)
        if len(live) >= rule.stacks_required:
            return time
    return float("inf")
