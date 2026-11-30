from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from ..item_behavior import (
    AfterTrigger, AmpChainSlot, BehaviorRule, BonusTyping, Comparison, DeltaAmpRule, EngineLane, ExcludeTrigger, FightFacts,
    Isolation, KernelField, LivePredicate, Probe, RuleFamily, TriggerWindow, WindowBoundary, WindowMerge, chain_rank,
)
from ..item_behavior_catalog import build_context
from .amp_magnitude import (
    AMP_FRACTION_FIELD, LIVE_THRESHOLD_FIELD, WINDOW_DURATION_FIELD, WINDOW_END_FIELD, WINDOW_START_FIELD, _declared_field,
    amp_fields,
)
from .interpretation_error import InterpretationError
from .rule_selection import rules_of

@dataclass(frozen=True, slots=True)
class AmpSlot:
    slot: AmpChainSlot
    rules: tuple[BehaviorRule, ...]
    fields: tuple[tuple[KernelField, ...], ...]

    @property
    def fractions(self) -> tuple[float, ...]:
        return tuple(float(self.value(AMP_FRACTION_FIELD, index)) for index in range(len(self.rules)))

    def value(self, name: str, index: int = 0) -> float:
        return _declared_field(self.rules[index], self.fields[index], name)

    def window(self, index: int = 0) -> tuple[float, float]:
        return self.value(WINDOW_START_FIELD, index), self.value(WINDOW_END_FIELD, index)

    def prices_damage_type(self, damage_type: str, index: int = 0) -> bool:
        typing = self.rules[index].payload.typing
        return damage_type in {cls.value for cls in typing.damage_classes}

    def applies_after(self, event_time: float, trigger_time: float, index: int = 0) -> bool:
        activation = self.rules[index].payload.activation
        if not isinstance(activation, AfterTrigger):
            raise InterpretationError(
                f"{self.rules[index].mechanic_id} declares no after-trigger "
                "activation, so it has no answer for an event's position "
                "relative to one"
            )
        if activation.strict:
            return event_time > trigger_time
        return event_time >= trigger_time

    def _trigger_activation(self, index: int) -> TriggerWindow:
        activation = self.rules[index].payload.activation
        if not isinstance(activation, TriggerWindow):
            raise InterpretationError(
                f"{self.rules[index].mechanic_id} declares no trigger window, so "
                "it has no answer for when a trigger opens one"
            )
        return activation

    def trigger_windows(self, trigger_times: Sequence[float], index: int = 0) -> tuple[tuple[float, float], ...]:
        activation = self._trigger_activation(index)
        if activation.merge is not WindowMerge.REFRESH:
            raise InterpretationError(
                f"{self.rules[index].mechanic_id} declares the "
                f"{activation.merge.value} window merge and no rule this "
                "interpreter serves does; the slice that declares one owns "
                "the branch"
            )
        duration = self.value(WINDOW_DURATION_FIELD, index)
        windows: list[list[float]] = []
        for time in sorted(trigger_times):
            if windows and time <= windows[-1][1]:
                windows[-1][1] = max(windows[-1][1], time + duration)
            else:
                windows.append([time, time + duration])
        return tuple((start, end) for start, end in windows)

    def window_holds(self, windows: Sequence[tuple[float, float]], time: float, index: int = 0,) -> bool:
        boundary = self._trigger_activation(index).boundary
        if boundary is not WindowBoundary.OPEN_CLOSED:
            raise InterpretationError(
                f"{self.rules[index].mechanic_id} declares the "
                f"{boundary.value} expiry boundary and no rule this "
                "interpreter serves does; the slice that declares one owns "
                "the branch"
            )
        return any(start < time <= end for start, end in windows)

    def exclusion(self, index: int = 0) -> Isolation:
        activation = self.rules[index].payload.activation
        if not isinstance(activation, ExcludeTrigger):
            raise InterpretationError(
                f"{self.rules[index].mechanic_id} declares no exclusion, so it "
                "has no answer for what an amp leaves out"
            )
        return activation.isolation

    def live_comparison(self, index: int = 0) -> Comparison:
        activation = self.rules[index].payload.activation
        if not isinstance(activation, LivePredicate):
            raise InterpretationError(
                f"{self.rules[index].mechanic_id} declares no live predicate, "
                "so it has no side of a threshold to arm on"
            )
        return activation.cmp

    def live_predicate_holds(self, probe: Probe, value: float, scale: float, index: int = 0) -> bool:
        activation = self.rules[index].payload.activation
        if not isinstance(activation, LivePredicate):
            raise InterpretationError(
                f"{self.rules[index].mechanic_id} declares no live predicate, "
                "so it has no answer for a pool reading"
            )
        if activation.probe is not probe:
            raise InterpretationError(
                f"{self.rules[index].mechanic_id} reads {activation.probe.value} "
                f"and the engine offered {probe.value}"
            )
        if activation.cmp not in (Comparison.LT, Comparison.GT):
            raise InterpretationError(
                f"{self.rules[index].mechanic_id} declares the "
                f"{activation.cmp.value} comparison and no rule this "
                "interpreter serves does; the slice that declares one owns "
                "the branch"
            )
        threshold = scale * self.value(LIVE_THRESHOLD_FIELD, index)
        if activation.cmp is Comparison.GT:
            return value > threshold
        return value < threshold

    def bonus_damage_type(self, source_type: str, index: int = 0) -> str:
        typing = self.rules[index].payload.bonus_typing
        if typing is BonusTyping.SAME_AS_SOURCE:
            return source_type
        return typing.value

    def uniform_bonus_damage_type(self, index: int = 0) -> str:
        typing = self.rules[index].payload.bonus_typing
        if typing is BonusTyping.SAME_AS_SOURCE:
            raise InterpretationError(
                f"{self.rules[index].mechanic_id} declares a bonus that follows "
                "its source, so it has no single aggregate damage type"
            )
        return typing.value

    @property
    def bonus_fraction(self) -> float:
        return sum(self.fractions)

    @property
    def multiplier(self) -> float:
        return 1.0 + sum(self.fractions)

    @property
    def owner(self) -> str:
        return self.rules[0].owner

    def sources(self) -> tuple[tuple[str, float], ...]:
        return tuple((rule.owner, fraction) for rule, fraction in zip(self.rules, self.fractions, strict=False))

def slot_rules(owners: Sequence[str], slot: AmpChainSlot) -> tuple[BehaviorRule, ...]:
    rank = chain_rank(slot)
    return tuple(rule for rule in rules_of(owners, RuleFamily.DELTA_AMP, DeltaAmpRule) if rule.payload.lane_chain_rank == rank)

def resolve_slot(owners: Sequence[str], slot: AmpChainSlot, *, facts: FightFacts,) -> AmpSlot | None:
    rules = slot_rules(owners, slot)
    if not rules:
        return None
    compiled = tuple(amp_fields(rule, build_context(rule.owner, facts), EngineLane.PAIR_ENGINE,) for rule in rules)
    return AmpSlot(slot=slot, rules=rules, fields=compiled)

__all__ = ["AmpSlot", "resolve_slot", "slot_rules"]
