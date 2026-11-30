import sys
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from contextvars import ContextVar
from types import MappingProxyType
from typing import Any

_RECORDING: ContextVar[bool] = ContextVar("fight_step_recording", default=False)

_PACKAGE_PREFIX = "src.calculator."

_NO_STEPS: Mapping[str, str] = MappingProxyType({})


def _writing_step() -> str:
    frame = sys._getframe(2)
    module = str(frame.f_globals["__name__"])
    function = frame.f_code.co_qualname.split(".<locals>.")[0]
    return f"{module.removeprefix(_PACKAGE_PREFIX)}.{function}"


class RecordedBreakdown(dict):
    def __init__(self) -> None:
        super().__init__()
        self.steps: dict[str, str] = {}

    def __setitem__(self, key: str, value: Any) -> None:
        self.steps[str(key)] = _writing_step()
        super().__setitem__(key, value)


def new_breakdown() -> dict[str, Any]:
    return RecordedBreakdown() if _RECORDING.get() else {}


def steps_of(breakdown: Mapping[str, Any]) -> Mapping[str, str]:
    return getattr(breakdown, "steps", _NO_STEPS)


@contextmanager
def recording() -> Iterator[None]:
    token = _RECORDING.set(True)
    try:
        yield
    finally:
        _RECORDING.reset(token)
