from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass

from . import item_effects, rune_effects
from .reference_vocabulary import VALUE_REGISTRIES, ValueRefError, ValueRegistry


@dataclass(frozen=True, slots=True)
class SourceReceipt:
    url: str
    revision_id: int
    revision_timestamp: str

    def __post_init__(self) -> None:
        if not self.url.startswith("http"):
            raise ValueRefError(f"SourceReceipt url must be a URL, got {self.url!r}")
        if isinstance(self.revision_id, bool):
            raise ValueRefError("SourceReceipt revision_id must be an int")
        if self.revision_id < 0:
            raise ValueRefError("SourceReceipt revision_id must not be negative")
        if not self.revision_timestamp.strip():
            raise ValueRefError("SourceReceipt revision_timestamp must not be empty")


def live_registry(registry: ValueRegistry) -> Mapping[str, Mapping[str, object]]:
    if registry == "ITEM_EFFECTS":
        return item_effects.ITEM_EFFECTS
    if registry == "ALLY_ITEM_EFFECTS":
        return item_effects.ALLY_ITEM_EFFECTS
    if registry == "RUNE_EFFECTS":
        return rune_effects.RUNE_EFFECTS
    raise ValueRefError(
        f"{registry!r} is not one of {sorted(VALUE_REGISTRIES)} — a declaration "
        "may only reference a registry that owns runtime numbers (D-46)"
    )
