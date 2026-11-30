from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any, TypeVar

from .build import ParamPatch
from .identity import MechanicId


@dataclass(frozen=True, slots=True)
class CrossPassDependency:
    mechanic: MechanicId
    max_passes: int
    reads: str

    def __post_init__(self) -> None:
        if self.max_passes < 2:
            raise ValueError(
                f"{self.mechanic!r} declares max_passes={self.max_passes}; a "
                "cross-pass dependency needs at least two passes, and one "
                "pass is an ordinary mechanic that should not be declared here"
            )
        if not self.reads:
            raise ValueError(
                f"{self.mechanic!r} declares no walk-result field to read; a "
                "second pass that reads nothing from the first is a second "
                "identical pass"
            )


def incomplete_dependency(dependency: CrossPassDependency, passes_run: int, *, detail: str | None = None) -> RuntimeError:
    message = (
        f"{dependency.mechanic!r} still depends on {dependency.reads!r} " f"after {passes_run} of {dependency.max_passes} declared passes"
    )
    return RuntimeError(f"{message}; {detail}" if detail else message)


@dataclass(frozen=True, slots=True)
class PassRequest:
    dependency: CrossPassDependency
    value: Any


_Result = TypeVar("_Result")

PassOutcome = _Result | PassRequest

PassFunction = Callable[[int, ParamPatch | None], PassOutcome]


def pass_count(dependencies: Sequence[CrossPassDependency]) -> int:
    return max((dep.max_passes for dep in dependencies), default=1)


def patch_for_pass(dependency: CrossPassDependency, value: object, pass_index: int) -> ParamPatch:
    return ParamPatch(
        overrides={dependency.reads: value},
        reason=(
            f"{dependency.mechanic} reads {dependency.reads} from the "
            f"previous pass; this is pass {pass_index} of "
            f"{dependency.max_passes}"
        ),
    )


def run_passes[Result](run_pass: PassFunction[Result], dependencies: Sequence[CrossPassDependency]) -> Result:
    declared = set(dependencies)
    budget = pass_count(dependencies)
    patch: ParamPatch | None = None
    pending: PassRequest = None
    for index in range(1, budget + 1):
        outcome = run_pass(index, patch)
        if not isinstance(outcome, PassRequest):
            return outcome
        if outcome.dependency not in declared:
            raise incomplete_dependency(
                outcome.dependency,
                index,
                detail=("this composition declares no such cross-pass dependency, " "so the pass budget was never sized for it"),
            )
        pending = outcome
        patch = patch_for_pass(outcome.dependency, outcome.value, index + 1)
    raise incomplete_dependency(pending.dependency, budget)


__all__ = [
    "CrossPassDependency",
    "PassFunction",
    "PassOutcome",
    "PassRequest",
    "incomplete_dependency",
    "pass_count",
    "patch_for_pass",
    "run_passes",
]
