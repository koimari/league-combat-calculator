from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Final, NamedTuple

from ..interpreters import amp_magnitude, delta_amp, part_amp
from ..item_behavior import AMP_CHAIN_ORDER, Comparison, FightFacts, LivePredicate, Probe, Subject
from ..survival.typed_action import LiveAmp, LiveProbe
from ..trigger_stream import HolderStacking
from .identity import MechanicId, PIdx

ArmKey = tuple[int, str] | tuple[int, str, int]


def arm_key(subject: PIdx, mechanic: MechanicId, holder: PIdx, stacking: HolderStacking) -> ArmKey:
    if stacking is HolderStacking.IDEMPOTENT_AURA:
        return (int(subject), str(mechanic))
    if stacking is HolderStacking.PER_HOLDER:
        return (int(subject), str(mechanic), int(holder))
    raise TypeError(
        f"{stacking!r} is not a HolderStacking; the enum is closed "
        "(IDEMPOTENT_AURA | PER_HOLDER) and a mechanic without a declaration "
        "must fail to construct rather than inherit a guess (D-66)"
    )


@dataclass(frozen=True, slots=True)
class ArmingDrop:
    mechanic: MechanicId
    stacking: HolderStacking
    first_holder: int

    def receipt(self) -> dict[str, object]:
        return {
            "reason": "dedupe",
            "mechanic": str(self.mechanic),
            "holder_stacking": self.stacking.value,
            "first_holder": self.first_holder,
        }


class ArmingLedger:
    def __init__(self, stacking_of: Mapping[str, tuple[MechanicId, HolderStacking]]) -> None:
        self._stacking_of = stacking_of
        self._armed: dict[ArmKey, int] = {}

    def admit(self, packet_source: str, subject: PIdx, holder: PIdx) -> ArmingDrop | None:
        declared = self._stacking_of.get(packet_source)
        if declared is None:
            return None
        mechanic, stacking = declared
        key = arm_key(subject, mechanic, holder, stacking)
        first = self._armed.setdefault(key, int(holder))
        if first == int(holder):
            return None
        return ArmingDrop(mechanic=mechanic, stacking=stacking, first_holder=first)


_KERNEL_PROBES: Mapping[tuple[Probe, Comparison], LiveProbe] = {(Probe.TARGET_HEALTH_FRACTION, Comparison.LT): LiveProbe.HEALTH_BELOW_RATIO}


@dataclass(frozen=True, slots=True)
class LiveAmpRider:
    amp: LiveAmp
    damage_types: frozenset[str]

    def rides(self, damage_type: str) -> bool:
        return damage_type in self.damage_types


class AmpRiders(NamedTuple):
    live: Sequence[LiveAmpRider] = ()
    holder: part_amp.StaticHolderAmps | None = None


NO_AMPS: Final = AmpRiders()


def live_amp_riders(owners: Sequence[str], *, facts: FightFacts) -> tuple[LiveAmpRider, ...]:
    riders: list[LiveAmpRider] = []
    for slot_name in AMP_CHAIN_ORDER:
        slot = delta_amp.resolve_slot(owners, slot_name, facts=facts)
        if slot is None:
            continue
        for index, rule in enumerate(slot.rules):
            activation = rule.payload.activation
            if not isinstance(activation, LivePredicate):
                continue
            riders.append(_rider_for(slot, rule, index, activation))
    return tuple(riders)


def live_amp_for(riders: Sequence[LiveAmpRider], damage_type: str) -> LiveAmp | None:
    claiming = [rider for rider in riders if rider.rides(damage_type)]
    if not claiming:
        return None
    if len(claiming) > 1:
        raise ValueError(
            "two live amplifiers claim one "
            f"{damage_type} packet ("
            + ", ".join(rider.amp.mechanic for rider in claiming)
            + "); a packet carries one rider, and how two of them compose is "
            "undeclared"
        )
    return claiming[0].amp


def _rider_for(slot, rule, index: int, activation: LivePredicate) -> LiveAmpRider:
    probe = _KERNEL_PROBES.get((activation.probe, activation.cmp))
    if probe is None:
        raise ValueError(
            f"{rule.mechanic_id} declares a live predicate the walk cannot "
            f"read ({activation.probe.value} {activation.cmp.value}); the "
            "kernel evaluates by tag, and a declaration with no tag is a "
            "rule that would not run rather than an amplifier of zero"
        )
    if rule.payload.subject is not Subject.HOLDER:
        raise ValueError(
            f"{rule.mechanic_id} declares subject "
            f"{rule.payload.subject.value} and rides its holder's own "
            "damage events; a rider amplifies the event it rides, so a "
            "subject naming somebody else would amplify the wrong packets"
        )
    return LiveAmpRider(
        amp=LiveAmp(
            probe=probe,
            threshold=slot.value(amp_magnitude.LIVE_THRESHOLD_FIELD, index),
            fraction=slot.value(amp_magnitude.AMP_FRACTION_FIELD, index),
            mechanic=rule.mechanic_id,
        ),
        damage_types=frozenset(damage_class.value for damage_class in rule.payload.typing.damage_classes),
    )


__all__ = [
    "NO_AMPS",
    "AmpRiders",
    "ArmKey",
    "ArmingDrop",
    "ArmingLedger",
    "HolderStacking",
    "LiveAmpRider",
    "arm_key",
    "live_amp_for",
    "live_amp_riders",
]
