from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass

from ..item_behavior import EngineLane
from ..quantity import Quantity
from .views.view_tag import UnrankableNumber, ViewTag

def mixed_view_fold(left: ViewTag, right: ViewTag) -> TypeError:
    return TypeError(f"a {left.value} quantity may not be folded with a {right.value} " "one; a sum may never mix views (D-62)")

@dataclass(frozen=True, slots=True)
class Tagged:
    quantity: Quantity
    tag: ViewTag

    def __add__(self, other: object) -> Tagged:
        if not isinstance(other, Tagged):
            return NotImplemented
        if other.tag is not self.tag:
            raise mixed_view_fold(self.tag, other.tag)
        return Tagged(quantity=self.quantity + other.quantity, tag=self.tag)

def fold_tagged(parts: Iterable[Tagged]) -> Tagged:
    total: Tagged | None = None
    for part in parts:
        total = part if total is None else total + part
    if total is None:
        raise ValueError("an empty fold has no view tag to carry; a total over nothing is " "not a measured zero")
    return total

def ranked_total(parts: Iterable[Tagged], *, surface: str) -> float:
    total = fold_tagged(parts)
    if total.tag is not ViewTag.APPLIED:
        raise UnrankableNumber(surface, f"a {total.tag.value} total", ["<fold>"])
    return total.quantity.read()

def tag_for(view_tags: Mapping[EngineLane, ViewTag], lane: EngineLane) -> ViewTag:
    try:
        return view_tags[lane]
    except KeyError:
        raise KeyError(
            f"no view tag is declared for {lane.value}; a number with no "
            "declared meaning may not be folded into a total"
        ) from None
