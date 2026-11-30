from __future__ import annotations

from collections.abc import Callable
from functools import wraps
from typing import Any, TypeVar

from .slot_context import SlotCtx

_Result = TypeVar("_Result")

def ranked_at(slot: str, index: int = 0) -> Callable[
    [Callable[[SlotCtx, dict[str, Any], int], _Result | None]],
    Callable[[SlotCtx], _Result | None],
]:

    def decorate(body: Callable[[SlotCtx, dict[str, Any], int], _Result | None],) -> Callable[[SlotCtx], _Result | None]:
        @wraps(body)
        def guarded(ctx: SlotCtx) -> _Result | None:
            ranked = ctx.ranked(slot, index)
            if ranked is None:
                return None
            ability, rank = ranked
            return body(ctx, ability, rank)

        return guarded

    return decorate
