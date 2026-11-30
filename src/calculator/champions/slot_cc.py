from collections.abc import Mapping
from dataclasses import replace
from typing import Any

from ..ability_spec import DamagePart, Disposition, ZeroPolicy, part_damage_types
from ..control_spec import CC_KIND_VOCABULARY, NO_CONTROL_KIND, ControlEvent
from .entry_shape import EmittedSlot, part_reaches_event_ledger
from .slot_context import PENDING_CONTROL_EVENTS

def _validate_cc_event_contract(emitted: EmittedSlot, entry: Mapping[str, Any], declared: str | None = None,) -> None:
    parts = entry.get("parts") or ()
    for part in parts:
        if (getattr(part, "cc_duration", 0.0) > 0 and getattr(part, "cc_kind", None) is None):
            raise emitted.refuse(f"a part authors cc_duration={part.cc_duration} " "without a cc_kind")
    cc_parts = [part for part in parts if getattr(part, "cc_kind", None) is not None]
    if not cc_parts:
        return
    for part in cc_parts:
        if part.cc_kind.lower().strip() not in CC_KIND_VOCABULARY:
            raise emitted.refuse(f"unknown cc_kind {part.cc_kind!r} (known kinds are " "defined by ability_spec.CC_KIND_VOCABULARY)")
    if declared and declared != CC_PER_PART:
        return
    for part in cc_parts:
        if not part_reaches_event_ledger(entry, part):
            raise emitted.refuse(
                f"cc_kind {part.cc_kind!r} would never reach the event ledger — "
                "certify event_order_certified='single_hit' (one landing), "
                "author the part's time_offset, author damage_events, or "
                "empower a basic attack; without one of these the CC "
                "silently triggers nothing"
            )

_EMPOWER_MARKER_ZERO = ZeroPolicy(
    disposition=Disposition.STRUCTURAL_ZERO,
    reason=(
        "an empowering cast deals no damage of its own: its bonus rides the "
        "basic attacks it forces, so this part exists only to carry the "
        "module's reviewed cc_kind onto the swings the fight engine "
        "reattributes to the row"
    ),
)

def _empower_marker_part(entry: Mapping[str, Any], kind: str, champion_name: str, slot: str,) -> DamagePart | None:
    if not entry.get("empowers_next_auto"):
        return None
    damage_type = str(entry.get("damage_type", ""))
    if damage_type not in part_damage_types():
        raise ValueError(
            f"{champion_name} slot {slot!r}: MODULE_CC declares {kind!r} on a "
            f"partless empower whose damage_type is {damage_type!r}, which is "
            "not a part damage type (known types are defined by "
            "ability_spec.part_damage_types)"
        )
    return DamagePart(damage_type, 0.0, cc_kind=kind, zero_policy=_EMPOWER_MARKER_ZERO,)

CC_PER_PART = "per_part"

def _apply_module_cc(entry: dict[str, Any], kind: str, champion_name: str, slot: str,) -> None:
    if kind == CC_PER_PART:
        if entry.get(PENDING_CONTROL_EVENTS):
            raise ValueError(
                f"{champion_name} slot {slot!r}: declares {CC_PER_PART!r} but a "
                "control event authored no kind — a slot whose control is not "
                "one answer names each one where it is built"
            )
        return
    parts = entry.get("parts") or ()
    if kind == NO_CONTROL_KIND:
        if entry.get("control_events") or entry.get(PENDING_CONTROL_EVENTS):
            raise ValueError(f"{champion_name} slot {slot!r}: MODULE_CC declares no crowd " "control but the entry authors control_events")
        entry["cc_reviewed"] = True
    elif any(event.kind == kind for event in entry.get("control_events") or ()):
        raise ValueError(
            f"{champion_name} slot {slot!r}: MODULE_CC declares {kind!r} and a "
            "control event restates it — one cast's crowd control has one "
            "home; drop the event's kind and the declared one is stamped onto "
            "the sourced interval"
        )
    elif entry.get(PENDING_CONTROL_EVENTS):
        entry["control_events"] = tuple(
            ControlEvent(
                kind,
                float(pending["duration"]),
                magnitude=float(pending["magnitude"]),
                time_offset=pending["time_offset"],
                skillshot=False,
                scope=pending["scope"],
            )
            for pending in entry.pop(PENDING_CONTROL_EVENTS)
        )
    if not parts:
        marker = _empower_marker_part(entry, kind, champion_name, slot)
        if marker is not None:
            entry["parts"] = (marker,)
        return
    stamped: list[Any] = []
    for part in parts:
        existing = getattr(part, "cc_kind", None)
        if existing is not None:
            raise ValueError(
                f"{champion_name} slot {slot!r}: MODULE_CC declares "
                f"{kind!r} and a part declares {existing!r} — one cast's "
                "crowd control has one home; drop the part's cc_kind, or "
                f"declare the slot {CC_PER_PART!r} if the kind really does "
                "vary within the cast"
            )
        stamped.append(replace(part, cc_kind=kind))
    entry["parts"] = tuple(stamped)

def _refuse_undeclared_part_cc(emitted: EmittedSlot, entry: Mapping[str, Any], declared_keys: frozenset[str],) -> None:
    if emitted.result_key in declared_keys:
        return
    authored = sorted({part.cc_kind for part in entry.get("parts") or () if getattr(part, "cc_kind", None) is not None})
    if authored:
        raise emitted.refuse(
            f"parts author cc_kind(s) {authored} for a slot MODULE_CC does "
            f"not declare — declare the slot (the constant kind, or "
            f"{CC_PER_PART!r} when the kind "
            "varies within the cast)"
        )

def _resolve_pending_control_events(emitted: EmittedSlot, entry: dict[str, Any]) -> None:
    if entry.pop(PENDING_CONTROL_EVENTS, ()):
        raise emitted.refuse(
            "a control event carries a sourced duration but no kind, because "
            "MODULE_CC does not declare the slot — declare it there, which is "
            "where a kit's crowd control is stated once"
        )
