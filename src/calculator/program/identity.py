from __future__ import annotations

from dataclasses import dataclass
from typing import NamedTuple, NewType

PIdx = NewType("PIdx", int)

MechanicId = NewType("MechanicId", str)

UNNUMBERED = -1


@dataclass(frozen=True, slots=True)
class PairOrigin:
    attacker: str
    defender: str


@dataclass(frozen=True, slots=True)
class SupportOrigin:
    holder: str
    label: str


@dataclass(frozen=True, slots=True)
class ReactiveOrigin:
    trigger: EventId
    label: str


@dataclass(frozen=True, slots=True)
class DerivedOrigin:
    parent: EventId
    role: str


Origin = PairOrigin | SupportOrigin | ReactiveOrigin | DerivedOrigin


class EventId(NamedTuple):
    origin: Origin
    ordinal: int = UNNUMBERED


def origin_text(origin: Origin) -> str:
    match origin:
        case PairOrigin():
            return f"{origin.attacker}:{origin.defender}"
        case SupportOrigin():
            return f"{origin.holder}:{origin.label}"
        case ReactiveOrigin():
            return f"{event_id_text(origin.trigger)}:{origin.label}"
        case DerivedOrigin():
            return f"{event_id_text(origin.parent)}:{origin.role}"
        case _:
            raise TypeError(
                f"{type(origin).__name__} is not an Origin; the union is closed "
                "(PairOrigin | SupportOrigin | ReactiveOrigin | DerivedOrigin)"
            )


def event_id_text(event: EventId) -> str:
    text = origin_text(event.origin)
    if event.ordinal == UNNUMBERED:
        return text
    if event.ordinal < 0:
        raise ValueError(
            f"EventId ordinal {event.ordinal} is negative but is not " "UNNUMBERED; an id is either numbered from zero or unnumbered"
        )
    return f"{text}:{event.ordinal}"


__all__ = [
    "UNNUMBERED",
    "DerivedOrigin",
    "EventId",
    "MechanicId",
    "Origin",
    "PIdx",
    "PairOrigin",
    "ReactiveOrigin",
    "SupportOrigin",
    "event_id_text",
    "origin_text",
]
