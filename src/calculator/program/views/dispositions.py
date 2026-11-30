from __future__ import annotations

from collections.abc import Mapping

from ...ability_spec import Disposition
from ...event_row_field import optional_field
from ...quantity import Measured, Quantity, StructuralZero, Withheld
from .view_tag import UnrankableNumber, ViewTag


def refuse_previewed(dispositions: Mapping[str, Mapping[str, object]], *, surface: str) -> None:
    previewed = [path for path, entry in dispositions.items() if entry["view_tag"] != ViewTag.APPLIED.value]
    if previewed:
        raise UnrankableNumber(surface, "a previewed number", previewed)


def published_tag(dispositions: Mapping[str, Mapping[str, object]], path: str, *, surface: str) -> ViewTag:
    try:
        entry = dispositions[path]
    except (KeyError, TypeError):
        raise UnrankableNumber(surface, "a number no entry names", [path]) from None
    return ViewTag(entry["view_tag"])


def published_quantity(dispositions: Mapping[str, Mapping[str, object]], path: str, value: float, *, surface: str) -> Quantity:
    try:
        entry = dispositions[path]
    except (KeyError, TypeError):
        raise UnrankableNumber(surface, "a number no entry names", [path]) from None
    disposition = entry.get("disposition")
    if disposition == Disposition.WITHHELD.value:
        receipts = optional_field(entry, "receipts", tuple) or ()
        if not receipts:
            raise UnrankableNumber(surface, "a withheld entry carrying no receipt", [path])
        return Withheld(receipts=receipts)
    if disposition == Disposition.STRUCTURAL_ZERO.value:
        reason = optional_field(entry, "reason", str) or ""
        if not reason.strip():
            raise UnrankableNumber(surface, "a structural zero carrying no reason", [path])
        return StructuralZero(reason=reason)
    if disposition != Disposition.MEASURED.value:
        raise UnrankableNumber(surface, f"a {disposition!r} disposition no payload may carry", [path])
    return Measured(amount=value)
