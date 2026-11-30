from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from enum import Enum

from .identity import PIdx


class RouteScope(Enum):
    SELF_ONLY = "self_only"
    HOLDER = "holder"
    PAIR_DEFENDER = "pair_defender"
    ALL_OPPONENTS = "all_opponents"
    ALL_ALLIES = "all_allies"
    SELF_AND_ALL_ALLIES = "self_and_all_allies"
    TRIGGER_TARGET = "trigger_target"


@dataclass(frozen=True, slots=True)
class OneAlly:
    ally: PIdx


@dataclass(frozen=True, slots=True)
class SelfAndOneAlly:
    ally: PIdx


@dataclass(frozen=True, slots=True)
class ExplicitTargets:
    targets: tuple[PIdx, ...]


RoutePolicy = RouteScope | OneAlly | SelfAndOneAlly | ExplicitTargets

ROUTE_POLICIES: tuple[str, ...] = (
    *(scope.name for scope in RouteScope),
    OneAlly.__name__,
    SelfAndOneAlly.__name__,
    ExplicitTargets.__name__,
)


@dataclass(frozen=True, slots=True)
class RouteAnnotation:
    label: str
    reason: str


@dataclass(frozen=True, slots=True)
class ResolvedRoute:
    subjects: tuple[PIdx, ...]
    annotations: tuple[RouteAnnotation, ...] = ()


def _policy_name(policy: object) -> str:
    return policy.name if isinstance(policy, RouteScope) else type(policy).__name__


def unroutable_event(policy: RoutePolicy, reason: str) -> ValueError:
    return ValueError(f"{_policy_name(policy)} cannot be resolved: {reason}")


@dataclass(frozen=True, slots=True)
class RouteContext:
    author: PIdx
    holder: PIdx
    pair_defender: PIdx | None = None
    allies: tuple[PIdx, ...] = ()
    opponents: tuple[PIdx, ...] = ()
    trigger_subjects: tuple[PIdx, ...] = ()
    annotations: tuple[RouteAnnotation, ...] = field(default=())


def _checked(policy: RoutePolicy, subjects: Sequence[PIdx], roster: int) -> tuple:
    for subject in subjects:
        if not 0 <= int(subject) < roster:
            raise unroutable_event(policy, f"subject {int(subject)} is outside a roster of {roster}")
    return tuple(subjects)


def resolve_route(policy: RoutePolicy, ctx: RouteContext, *, roster_size: int) -> tuple[PIdx, ...]:
    match policy:
        case RouteScope.SELF_ONLY:
            return _checked(policy, (ctx.author,), roster_size)
        case RouteScope.HOLDER:
            return _checked(policy, (ctx.holder,), roster_size)
        case RouteScope.PAIR_DEFENDER:
            if ctx.pair_defender is None:
                raise unroutable_event(policy, "the context names no pair defender")
            return _checked(policy, (ctx.pair_defender,), roster_size)
        case RouteScope.ALL_OPPONENTS:
            return _checked(policy, ctx.opponents, roster_size)
        case RouteScope.ALL_ALLIES:
            return _checked(policy, ctx.allies, roster_size)
        case RouteScope.SELF_AND_ALL_ALLIES:
            return _checked(policy, (ctx.author, *ctx.allies), roster_size)
        case RouteScope.TRIGGER_TARGET:
            if not ctx.trigger_subjects:
                raise unroutable_event(
                    policy,
                    "the triggering event reached nobody; a mark that hit no "
                    "subject routes to no subject rather than to roster slot zero",
                )
            return _checked(policy, ctx.trigger_subjects, roster_size)
        case OneAlly():
            return _checked(policy, (policy.ally,), roster_size)
        case SelfAndOneAlly():
            return _checked(policy, (ctx.author, policy.ally), roster_size)
        case ExplicitTargets():
            return _checked(policy, policy.targets, roster_size)
        case _:
            raise TypeError(f"{_policy_name(policy)} is not a RoutePolicy; the union is closed " f"({', '.join(ROUTE_POLICIES)})")


def resolve(policy: RoutePolicy, ctx: RouteContext, *, roster_size: int) -> ResolvedRoute:
    return ResolvedRoute(resolve_route(policy, ctx, roster_size=roster_size), ctx.annotations)


__all__ = [
    "ROUTE_POLICIES",
    "ExplicitTargets",
    "OneAlly",
    "ResolvedRoute",
    "RouteAnnotation",
    "RouteContext",
    "RoutePolicy",
    "RouteScope",
    "SelfAndOneAlly",
    "resolve",
    "resolve_route",
]
