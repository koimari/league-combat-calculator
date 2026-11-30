from collections.abc import Sequence
from typing import Any

from ... import rune_effects
from ...interpreters import delta_amp
from ...interpreters.interpretation_error import InterpretationError
from ...item_behavior import AmpChainSlot, FightFacts
from ..state import FightState, _held_owners


def _amplifier_delta_events(amped_events: list, bonus: float) -> list[dict[str, Any]]:
    amped_total = sum(row[1] for row in amped_events)
    if bonus <= 0 or amped_total <= 0:
        return []
    return [
        {"damage_type": row[2], "damage": bonus * row[1] / amped_total, "time": row[0][0], "timeline_order": row[0][1]}
        for row in amped_events
    ]


def _amp_slot(state: FightState, slot: AmpChainSlot, *extra_owners: str) -> "delta_amp.AmpSlot | None":
    owners = _held_owners(state)
    owners.extend(extra_owners)
    return _amp_slot_for(state, slot, owners)


def _amp_slot_for(state: FightState, slot: AmpChainSlot, owners: Sequence[str]) -> "delta_amp.AmpSlot | None":
    return delta_amp.resolve_slot(
        owners,
        slot,
        facts=FightFacts(
            level=state.level,
            fight_duration_seconds=state.fight_duration_seconds,
            target_bonus_health=max(0.0, state.target_bonus_health),
            holder_is_melee=state.is_melee,
        ),
    )


def _required_amp_slot(state: FightState, slot: AmpChainSlot, effect: "rune_effects.RuneEffect") -> "delta_amp.AmpSlot":
    resolved = _amp_slot(state, slot, effect.rune_name)
    if resolved is None:
        raise InterpretationError(
            f"{effect.rune_name} resolved to a {type(effect).__name__} and "
            f"declares no rule in the {slot.value} chain slot; a keystone the "
            "engine prices needs a declaration to price it from"
        )
    return resolved


def _record_amp_row(state: FightState, key: str, name: str, multiplier: float, *, amped: list, bonus: float) -> None:
    row: dict[str, Any] = {"name": f"Damage Amplification ({name})", "multiplier": multiplier, "total_damage": bonus}
    delta_events = _amplifier_delta_events(amped, bonus)
    if delta_events:
        row["damage_events"] = delta_events
        row["event_phase"] = "amplifier"
    state.breakdown[key] = row
    state.total_damage += bonus
