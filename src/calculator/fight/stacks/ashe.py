from collections.abc import Iterable, Mapping
from typing import Any, NamedTuple

from ...ability_atoms import ability_field, ability_payload
from ...cast_event_row import cast_slot
from ...cast_event_row import cast_time as cast_event_time
from ...champions.ashe import ASHE_FOCUS_STACK_RULE
from ...champions.shared_option_keys import ASHE_FOCUS_ACTIVE, ASHE_FOCUS_STACKS
from ...damage_event_row import event_time
from ...state_timeline import EventStamp
from ...timed_stacks import TimedStackState
from ..config import _seeded_option_stacks, declared_option_default
from ..ledger.breakdown import source_damage_events
from ..results import RotationResult
from ..state import FightState
from .account import StackEvent, _resource_ledger, _stack_receipt_row, walks_for

class FocusWalk(NamedTuple):
    receipts: list[dict[str, Any]]
    gains: int
    consumes: int

def _feed_ashe_focus_stack(
    stack: Any,
    swings: list[Any],
    q_casts: Iterable[Mapping[str, Any]],
    duration: float,
    *,
    q_window_end: float = 0.0,
) -> FocusWalk:
    receipts: list[dict[str, Any]] = []
    current = stack.stacks
    gains = 0
    consumes = 0
    sequence = 0

    def _record(operation: str, amount: float, time: float, source: str, *, status: tuple[bool, str],) -> None:
        nonlocal current, gains
        accepted, reason = status
        before = current
        if accepted:
            current = max(0, current + amount)
            if operation == "gain":
                gains += 1
        receipts.append(
            _stack_receipt_row(
                "focus",
                len(receipts) + 1,
                StackEvent(operation, amount, time, source, accepted, reason),
                current_before=before,
                current_after=current,
                maximum=4,
            )
        )

    events: list[tuple[float, str, int]] = []
    events.extend((cast_event_time(cast), "consume", 0) for cast in q_casts)
    for index, swing in enumerate(swings):
        if isinstance(swing, Mapping):
            events.append((event_time(swing), "gain", index + 1))
    events.sort(key=lambda entry: (entry[0], 0 if entry[1] == "consume" else 1, entry[2]))
    for time, kind, index in events:
        sequence += 1
        if kind == "consume":
            before = stack.stacks
            stack.consume(EventStamp(time, sequence), meta={"source": "Ranger's Focus activation"},)
            after = stack.stacks
            if before >= 4:
                consumes += 1
                _record("consume", -(before - after), time, "Ranger's Focus activation", status=(True, ""),)
            else:
                _record("consume", 0.0, time, "Ranger's Focus activation", status=(False, "below_cap"),)
        elif q_window_end > 0.0 and time < q_window_end:
            _record("gain", 0.0, time, f"auto attack {index}", status=(False, "active_window"),)
        else:
            before = stack.stacks
            transitions = stack.apply_gain(
                EventStamp(time, sequence),
                kind="auto_attack",
                packet="basic_attack",
                meta={"source": f"auto attack {index}", "source_key": "auto_attacks"},
            )
            after = stack.stacks
            denied = bool(transitions) and transitions[-1].kind == "gain_denied"
            if denied:
                _record("gain", 0.0, time, f"auto attack {index}", status=(False, "at_cap"),)
            else:
                _record("gain", after - before, time, f"auto attack {index}", status=(True, ""),)
    sequence += 1
    stack.materialize_expiries(duration, sequence=sequence)
    return FocusWalk(receipts, gains, consumes)

def _add_ashe_focus(state: FightState, rotation: RotationResult) -> None:
    if not walks_for(state, "Ashe"):
        return
    option = state.champion_options
    q_entry = ability_payload(state.ability_damages, "Q")
    q_active = bool(option.get(ASHE_FOCUS_ACTIVE, declared_option_default("champion", "Ashe", ASHE_FOCUS_ACTIVE),))
    is_ashe = bool(q_entry) and str(ability_field(q_entry, "name")) == "Ranger's Focus"
    if not is_ashe and (q_active or ASHE_FOCUS_ACTIVE not in option):
        return
    if q_active and not q_entry:
        return
    seeded = _seeded_option_stacks(option, "champion", "Ashe", ASHE_FOCUS_STACKS)
    stack = TimedStackState(ASHE_FOCUS_STACK_RULE, starting_stacks=seeded)
    auto_row = state.breakdown.get("auto_attacks")
    swings = [] if not auto_row else (source_damage_events(auto_row) or [])
    q_casts = [event for event in rotation.cast_events if cast_slot(event) == "Q"]
    walk = _feed_ashe_focus_stack(stack, swings, q_casts, float(state.fight_duration_seconds), q_window_end=float(state.as_window_end),)
    closing = stack.stacks

    if swings:
        _add_focus_denial(walk.receipts, "auto_attack_without_identity", "missing_identity",)
    for source, reason in (
        ("unsupported_focus_source:ability_cast", "unsupported_focus_source:ability_cast — only auto-attack " "swings generate Focus",),
        (
            "unsupported_focus_source:on_hit",
            "unsupported_focus_source:on_hit — on-hit riders never "
            "generate Focus (Runaan's bolts excluded)",
        ),
    ):
        _add_focus_denial(walk.receipts, source, reason)

    _resource_ledger(rotation)["focus"] = {
        "contract": "resource_ledger_v1",
        "owner": "main",
        "kind": "focus",
        "opening_maximum": 4,
        "opening_current": seeded,
        "closing_maximum": 4,
        "closing_current": closing,
        "base_maximum": 4,
        "bonus_maximum": 0,
        "receipts": walk.receipts,
        "declaration": ASHE_FOCUS_STACK_RULE.public_receipt(),
        "state_transitions": stack.public_receipt()["transitions"],
    }
    state.breakdown["focus"] = {
        "name": ASHE_FOCUS_STACK_RULE.public_receipt()["name"],
        "owner": "champion",
        "informational": True,
        "event_phase": "effect",
        "count": walk.gains,
        "starting_stacks": seeded,
        "state": f"{seeded}/4 Focus stacks (seeded); {closing}/4 at fight end",
        "max_stacks": 4,
        "stack_duration_seconds": 4.0,
        "combat_extension_seconds": 0.0,
        "stack_events": [
            {"time": receipt["time"], "swing_index": None, "kind": receipt["operation"]}
            for receipt in walk.receipts
            if receipt["operation"] in ("gain", "consume")
        ],
        "state_transitions": stack.public_receipt()["transitions"],
    }
    if walk.gains or walk.consumes:
        state.notes.append(
            f"Ashe Focus: {closing}/4 stacks at fight end ({walk.gains} accepted "
            f"auto-attack gain(s); {walk.consumes} Ranger's Focus activation(s))."
        )
    else:
        state.notes.append("Ashe Focus recorded no accepted auto-attack swings " "(the seeded stacks are the whole admission).")

def _add_focus_denial(receipts: list[dict[str, Any]], source: str, reason: str,) -> None:
    receipts.append(
        {
            "owner": "main",
            "kind": "focus",
            "operation": "gain",
            "amount": 0.0,
            "time": 0.0,
            "source": source,
            "sequence": len(receipts) + 1,
            "tier": 0.0,
            "atoms": [],
            "current_before": 0,
            "maximum_before": 4,
            "current_after": 0,
            "maximum_after": 4,
            "accepted": False,
            "reason": reason,
        }
    )
