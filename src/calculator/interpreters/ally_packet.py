from __future__ import annotations

from collections.abc import Collection, Mapping
from dataclasses import dataclass, field, replace

from ..item_behavior import (
    AllyPacketRule, AllyProducer, BehaviorRule, BuildContext, EngineLane, KernelField, LevelSubject, PacketKind, PacketSpec,
    PacketTrigger, Recipients, RuleFamily,
)
from ..item_behavior_catalog import behavior_rules
from ..item_effects import ITEM_INPUT_OPTIONS
from ..state_timeline import CcTriggerRule, SourceReceipt
from ..value_ref import DeclaredNumbers, LevelValueRef, ValueRef
from .interpretation_error import InterpretationError

_CONTROL_ARMING: Mapping[AllyProducer, CcTriggerRule] = {
    AllyProducer.EVERLASTING: CcTriggerRule(name="Everlasting crowd-control trigger", slow_melee_only=True),
}

def packet_fields(rule: BehaviorRule, ctx: BuildContext, lane: EngineLane) -> tuple[KernelField, ...]:
    payload = rule.payload
    if not isinstance(payload, AllyPacketRule):
        raise InterpretationError(f"{rule.mechanic_id} is not an ally-packet rule")
    fields: list[KernelField] = []
    for reference in payload.values:
        if isinstance(reference, ValueRef):
            name, value = reference.key, reference.get()
        elif isinstance(reference, LevelValueRef):
            name, value = reference.min_key, reference.get(ctx.level)
        else:
            raise InterpretationError(
                f"{rule.mechanic_id} declares {reference!r}, which names no "
                "registry key for the walk to read it back by"
            )
        fields.append(KernelField(name=name, value=value, lane=lane, rule_id=rule.mechanic_id))
    return tuple(fields)

@dataclass(frozen=True, slots=True)
class AllyPacketSlot:
    rule: BehaviorRule
    _numbers: DeclaredNumbers = field(init=False, repr=False, compare=False)

    def __post_init__(self) -> None:
        object.__setattr__(
            self,
            "_numbers",
            DeclaredNumbers(self.rule.payload.values, self.rule.mechanic_id, InterpretationError, "a producer",),
        )

    @property
    def owner(self) -> str:
        return self.rule.owner

    @property
    def producer(self) -> AllyProducer:
        return self.rule.payload.producer

    @property
    def trigger(self) -> PacketTrigger:
        return self.rule.payload.trigger

    def emits(self, kind: PacketKind, recipients: Recipients) -> bool:
        return any(spec.kind is kind and spec.recipients is recipients for spec in self.rule.payload.packets)

    def value(self, key: str) -> float:
        return self._numbers.value(key)

    def level_value(self, key: str, level: int) -> float:
        return self._numbers.ramp(key, level)

    def level_subject(self, key: str) -> LevelSubject:
        for ramp in self.rule.payload.ramps:
            if ramp.min_key == key:
                return ramp.subject
        raise InterpretationError(f"{self.rule.mechanic_id} declares no {key!r} level ramp, so " "nothing states whose level would read it")

    @property
    def control_arming(self) -> CcTriggerRule:
        arming = _CONTROL_ARMING.get(self.producer)
        if arming is None:
            raise InterpretationError(f"{self.rule.mechanic_id} names no CcTriggerRule, so which " "control arms it is undeclared")
        return replace(arming, name=f"{self.owner} — {arming.name}", source=SourceReceipt.from_mapping(ITEM_INPUT_OPTIONS[self.owner]),)

    def declared(self, kind: PacketKind) -> PacketSpec:
        for spec in self.rule.payload.packets:
            if spec.kind is kind:
                return spec
        raise InterpretationError(
            f"{self.rule.mechanic_id} declares no {kind.value} packet; the "
            "emitter built one its declaration does not carry"
        )

def resolve_slots(names: Collection[str],) -> Mapping[AllyProducer, tuple[AllyPacketSlot, ...]]:
    slots: dict[AllyProducer, tuple[AllyPacketSlot, ...]] = {}
    for owner in sorted(frozenset(names)):
        for rule in behavior_rules(owner):
            if rule.family is not RuleFamily.ALLY_PACKET:
                continue
            producer = rule.payload.producer
            slots[producer] = (*slots.get(producer, ()), AllyPacketSlot(rule))
    return slots

__all__ = ["AllyPacketSlot", "packet_fields", "resolve_slots"]
