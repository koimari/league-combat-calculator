from __future__ import annotations

import re
from collections import deque
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from functools import partial
from typing import Any

from ..ability_atoms import declared_payload, required_declaration
from ..ability_prose import CachedSentence

_STACK_SENTENCE = re.compile(
    r"apply a stack of [^.]*?for (?P<seconds>\d+(?:\.\d+)?) seconds"
    r"[^.]*?stacking up to (?P<stacks>\d+) times",
    re.IGNORECASE,
)

def cached_stack_terms(ability: Mapping[str, Any], *, owner: str) -> tuple[float, int]:
    return CachedSentence(
        _STACK_SENTENCE,
        missing=(
            f"{owner}: the cached innate no longer states its stack life and cap "
            "('apply a stack of ... for N seconds ... stacking up to N times')"
        ),
    ).stack_terms(ability)

@dataclass(frozen=True)
class ArmedProcRule:
    arming_slots: frozenset[str]
    max_stacks: int
    requested: bool = False
    cooldown: float = 0.0
    cooldown_reduction_per_cast: float = 0.0
    per_cast: int = 0
    stack_seconds: float = 0.0
    armed_at_start: bool = True
    hits_required: int = 0
    stacks_from_swings: bool = False
    stacks_from_ability_hits: bool = False
    consumed_by_swing: bool = False
    collects_after_cast: bool = False
    spent_by_ability_hits: bool = False
    retained_at_threshold: bool = False

    def __post_init__(self) -> None:
        if self.max_stacks < 1:
            raise ValueError(f"ArmedProcRule max_stacks must be at least 1, got {self.max_stacks}")
        if self.cooldown <= 0.0 and self.per_cast <= 0 and self.hits_required <= 0:
            raise ValueError(
                "ArmedProcRule states no cooldown, no per_cast gain and no "
                "hits_required, so nothing would ever arm the swing; a rule that "
                "arms nothing is a rule with no referent"
            )
        if self.hits_required > 0 and not (self.stacks_from_swings or self.stacks_from_ability_hits):
            raise ValueError(
                "ArmedProcRule counts hits but names no stream to count them "
                "from; a counter with no input never reaches its threshold"
            )
        if self.retained_at_threshold and self.hits_required <= 0:
            raise ValueError(
                "ArmedProcRule retains its stacks at a threshold but names no "
                "hits_required, so there is no threshold to stand at"
            )
        if self.hits_required > self.max_stacks:
            raise ValueError(
                f"ArmedProcRule needs {self.hits_required} stacks to proc but "
                f"holds at most {self.max_stacks}, so it never procs"
            )

def _optional(payload: Mapping[str, Any], key: str) -> float:
    value = payload.get(key)
    return 0.0 if value is None else float(value)

def declared_rule(ability_damages: Mapping[str, Any],) -> tuple[str, ArmedProcRule] | None:
    declared = declared_payload(ability_damages, "armed_procs", one="one swing stream has one empowering innate")
    if declared is None:
        return None
    owner, payload = declared
    required = partial(required_declaration, payload, owner=owner, mechanic="armed_procs")
    return owner, ArmedProcRule(
        arming_slots=frozenset(required("arming_slots")),
        max_stacks=int(required("max_stacks")),
        requested=bool(required("requested")),
        hits_required=int(_optional(payload, "hits_required")),
        stacks_from_swings=bool(payload.get("stacks_from_swings")),
        stacks_from_ability_hits=bool(payload.get("stacks_from_ability_hits")),
        collects_after_cast=bool(payload.get("collects_after_cast")),
        consumed_by_swing=bool(payload.get("consumed_by_swing")),
        spent_by_ability_hits=bool(payload.get("spent_by_ability_hits")),
        retained_at_threshold=bool(payload.get("retained_at_threshold")),
        cooldown=_optional(payload, "cooldown"),
        cooldown_reduction_per_cast=_optional(payload, "cooldown_reduction_per_cast"),
        per_cast=int(_optional(payload, "per_cast")),
        stack_seconds=_optional(payload, "stack_seconds"),
        armed_at_start=bool(required("armed_at_start")),
    )

def _held_stack_spans(
    rule: ArmedProcRule,
    swing_times: Sequence[float],
    ability_hit_times: Sequence[float],
) -> tuple[tuple[float, float], ...]:
    events: list[float] = []
    if rule.stacks_from_swings:
        events += list(swing_times)
    if rule.stacks_from_ability_hits:
        events += list(ability_hit_times)
    stacks: deque[float] = deque()
    spans: list[tuple[float, float]] = []
    reached: float | None = None
    for time in sorted(events):
        while stacks and stacks[0] <= time:
            stacks.popleft()
            if reached is not None and len(stacks) < rule.hits_required:
                spans.append((reached, time))
                reached = None
        if len(stacks) >= rule.max_stacks:
            stacks.popleft()
        stacks.append(time + rule.stack_seconds if rule.stack_seconds > 0.0 else float("inf"))
        if reached is None and len(stacks) >= rule.hits_required:
            reached = time
    if reached is not None:
        spans.append((reached, stacks[0] if stacks else float("inf")))
    return tuple(spans)

def counted_hit_times(
    rule: ArmedProcRule,
    swing_times: Sequence[float],
    ability_hit_times: Sequence[float],
    cast_times: Sequence[tuple[str, float]] = (),
) -> tuple[float, ...]:
    if rule.arming_slots:
        return _marked_counted_hit_times(rule, swing_times, ability_hit_times, cast_times)
    events: list[tuple[float, bool]] = []
    if rule.stacks_from_swings:
        events += [(time, True) for time in swing_times]
    elif rule.consumed_by_swing:
        events += [(time, False) for time in swing_times]
    if rule.stacks_from_ability_hits:
        events += [(time, True) for time in ability_hit_times]
    stacks: deque[float] = deque()
    procs: list[float] = []
    for time, applies in sorted(events, key=lambda row: row[0]):
        while stacks and stacks[0] < time:
            stacks.popleft()
        if applies:
            if len(stacks) >= rule.max_stacks:
                stacks.popleft()
            stacks.append(time + rule.stack_seconds if rule.stack_seconds > 0.0 else float("inf"))
        elif stacks and rule.stack_seconds > 0.0:
            stacks = deque(time + rule.stack_seconds for _ in stacks)
        spends = (not rule.consumed_by_swing) or (not applies)
        if spends and len(stacks) >= rule.hits_required:
            procs.append(time)
            stacks.clear()
    return tuple(procs)

def _marked_counted_hit_times(
    rule: ArmedProcRule,
    swing_times: Sequence[float],
    ability_hit_times: Sequence[float],
    cast_times: Sequence[tuple[str, float]],
) -> tuple[float, ...]:
    marks = sorted(time for slot, time in cast_times if slot in rule.arming_slots)
    hits: list[float] = []
    if rule.stacks_from_swings:
        hits += list(swing_times)
    if rule.stacks_from_ability_hits:
        hits += list(ability_hit_times)
    procs: list[float] = []
    stacks = 0
    marked_until = -1.0
    mark_index = 0
    for hit in sorted(hits):
        while mark_index < len(marks) and marks[mark_index] <= hit:
            marked_until = marks[mark_index] + rule.stack_seconds
            stacks = 0
            mark_index += 1
        if hit > marked_until:
            stacks = 0
            continue
        stacks = min(stacks + 1, rule.max_stacks)
        marked_until = hit + rule.stack_seconds
        if stacks >= rule.hits_required:
            procs.append(hit)
            stacks = 0
            marked_until = -1.0
    return tuple(procs)

def stack_levels_for_casts(
    rule: ArmedProcRule,
    cast_times: Sequence[float],
    swing_times: Sequence[float],
    ability_hit_times: Sequence[float],
) -> tuple[int, ...]:
    hits: list[float] = []
    if rule.stacks_from_swings:
        hits += list(swing_times)
    if rule.stacks_from_ability_hits:
        hits += list(ability_hit_times)
    hits.sort()
    levels: list[int] = []
    for cast in cast_times:
        if rule.collects_after_cast:
            end = (cast + rule.stack_seconds if rule.stack_seconds > 0.0 else float("inf"))
            landed = sum(1 for hit in hits if cast < hit <= end)
        else:
            start = (cast - rule.stack_seconds if rule.stack_seconds > 0.0 else -float("inf"))
            landed = sum(1 for hit in hits if start <= hit < cast)
        levels.append(min(landed, rule.max_stacks))
    return tuple(levels)

def armed_swing_times(
    rule: ArmedProcRule,
    cast_times: Sequence[tuple[str, float]],
    swing_times: Sequence[float],
    ability_hit_times: Sequence[float] = (),
) -> tuple[float, ...]:
    if rule.retained_at_threshold:
        spans = _held_stack_spans(rule, swing_times, ability_hit_times)
        return tuple(swing for swing in sorted(swing_times) if any(start < swing < end for start, end in spans))
    casts = sorted(((time, slot) for slot, time in cast_times), key=lambda row: row[0])
    stacks: deque[float] = deque()
    ready_at = 0.0 if rule.armed_at_start else rule.cooldown
    cast_index = 0
    empowered: list[float] = []

    spends = list(swing_times)
    if rule.spent_by_ability_hits:
        spends += list(ability_hit_times)
    for swing in sorted(spends):
        while cast_index < len(casts) and casts[cast_index][0] <= swing:
            time, slot = casts[cast_index]
            cast_index += 1
            if slot not in rule.arming_slots:
                continue
            if rule.cooldown_reduction_per_cast > 0.0:
                ready_at = max(time, ready_at - rule.cooldown_reduction_per_cast)
            if rule.per_cast > 0:
                for _ in range(rule.per_cast):
                    if len(stacks) >= rule.max_stacks:
                        stacks.popleft()
                    stacks.append(time + rule.stack_seconds if rule.stack_seconds > 0.0 else float("inf"))
        while stacks and stacks[0] < swing:
            stacks.popleft()
        if rule.cooldown > 0.0 and swing >= ready_at:
            empowered.append(swing)
            ready_at = swing + rule.cooldown
            continue
        if stacks:
            stacks.popleft()
            empowered.append(swing)
    return tuple(empowered)

def armed_swing_count(
    rule: ArmedProcRule,
    cast_times: Sequence[tuple[str, float]],
    swing_times: Sequence[float],
    ability_hit_times: Sequence[float] = (),
) -> int:
    return len(armed_swing_times(rule, cast_times, swing_times, ability_hit_times))
