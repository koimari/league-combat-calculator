from __future__ import annotations

from dataclasses import dataclass

from . import route

@dataclass(frozen=True, slots=True)
class SingleTarget:
    pass

@dataclass(frozen=True, slots=True)
class MultiTarget:
    cap: int

    def __post_init__(self) -> None:
        if self.cap < 1:
            raise ValueError(
                f"MultiTarget cap must be at least 1, got {self.cap!r}; a scope "
                "that reaches nobody is not a scope, it is a missing trigger"
            )

@dataclass(frozen=True, slots=True)
class Unreviewed:
    ability: str

    def __post_init__(self) -> None:
        if not self.ability.strip():
            raise ValueError(
                "Unreviewed requires the ability that authored the crowd "
                "control; the shipped H2 default's disclosure names it"
            )

CcScope = SingleTarget | MultiTarget | Unreviewed

CC_SCOPES: tuple[type, ...] = (SingleTarget, MultiTarget, Unreviewed)

UNREVIEWED_SCOPE_LABEL = "cc_scope_unreviewed"

def reviewed_scope(scope: CcScope) -> tuple[CcScope, tuple[route.RouteAnnotation, ...]]:
    if isinstance(scope, Unreviewed):
        return (
            SingleTarget(),
            (
                route.RouteAnnotation(
                    label=UNREVIEWED_SCOPE_LABEL,
                    reason=(
                        f"{scope.ability} declares no reviewed crowd-control "
                        "scope (H2, deferred with the default shipped), so this "
                        "mark is delivered to the single defender of the pair "
                        "fight it was priced in: a claim about one fight, not "
                        "about the roster."
                    ),
                ),
            ),
        )
    return scope, ()

def scope_policy(scope: CcScope) -> route.RoutePolicy:
    match scope:
        case SingleTarget():
            return route.RouteScope.PAIR_DEFENDER
        case MultiTarget():
            return route.RouteScope.ALL_OPPONENTS
        case Unreviewed():
            raise ValueError(
                f"{scope.ability} has an unreviewed crowd-control scope and "
                "no route policy; call reviewed_scope() first so the shipped "
                "H2 default lands with the disclosure that qualifies it"
            )
        case _:
            raise TypeError(
                f"{type(scope).__name__} is not a CcScope; the union is closed "
                f"({', '.join(member.__name__ for member in CC_SCOPES)})"
            )

__all__ = ["CC_SCOPES", "UNREVIEWED_SCOPE_LABEL", "CcScope", "MultiTarget", "SingleTarget", "Unreviewed", "reviewed_scope", "scope_policy"]
