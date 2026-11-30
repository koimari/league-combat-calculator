from __future__ import annotations

from enum import IntEnum


class TransitionRank(IntEnum):
    STATE_GRANT = 0
    BARRIER_GRANT = 1
    AURA_ARM = 2
    DAMAGE = 3
    LATE_BARRIER = 4
    REACTIVE = 5
    DEBUFF_ARM = 6
    RECOVERY = 7
    UTILITY_ARM = 8
    TERMINAL = 9


_ORDERING_SLOTS: dict[TransitionRank, TransitionRank] = {TransitionRank.REACTIVE: TransitionRank.LATE_BARRIER}


def ordering_slot(rank: TransitionRank) -> TransitionRank:
    return _ORDERING_SLOTS.get(rank, rank)


_PUBLIC_PHASES: dict[TransitionRank, str] = {
    TransitionRank.STATE_GRANT: "state_transition",
    TransitionRank.BARRIER_GRANT: "shield_or_temporary_health",
    TransitionRank.AURA_ARM: "persistent_aura_arming",
    TransitionRank.DAMAGE: "damage_and_mitigation",
    TransitionRank.LATE_BARRIER: "shield_or_temporary_health",
    TransitionRank.REACTIVE: "reactive_effect",
    TransitionRank.DEBUFF_ARM: "state_transition",
    TransitionRank.RECOVERY: "healing_and_regeneration",
    TransitionRank.UTILITY_ARM: "state_transition",
    TransitionRank.TERMINAL: "death_or_terminal_cutoff",
}


def public_phase(rank: TransitionRank) -> str:
    try:
        return _PUBLIC_PHASES[rank]
    except KeyError:
        raise KeyError(f"TransitionRank.{rank.name} declares no published phase") from None
