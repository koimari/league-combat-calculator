from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from ..data_registry import data_version
from ..delivery_facts import CombatantFacts
from ..state_machines import LifeStateMachine
from .defense_contracts import _resolved_defence_contracts
from .transitions import participant_pools

_STATE_PROTO_MEMO: dict[tuple[Any, ...], tuple[dict[str, Any], list[str]]] = {}
_STATE_PROTO_MEMO_LIMIT = 512

_STATE_KEY_STATS = ("armor", "magic_resistance", "bonus_armor", "bonus_magic_resistance")


def _state_proto_key(combatant: CombatantFacts, below_half_healing_bonus: float) -> tuple[Any, ...]:
    stats = combatant.stats
    return (data_version(), combatant.defenses, below_half_healing_bonus, *(stats.get(field) for field in _STATE_KEY_STATS))


def build_state(combatant: CombatantFacts, below_half_healing_bonus: float) -> dict[str, Any]:
    memo_key = _state_proto_key(combatant, below_half_healing_bonus)
    memo = _STATE_PROTO_MEMO.get(memo_key)
    if memo is None:
        proto = _build_state_uncached(combatant, below_half_healing_bonus)
        container_keys = [key for key, value in proto.items() if value.__class__ in (list, set, dict)]
        if len(_STATE_PROTO_MEMO) > _STATE_PROTO_MEMO_LIMIT:
            _STATE_PROTO_MEMO.clear()
        _STATE_PROTO_MEMO[memo_key] = (proto, container_keys)
    else:
        proto, container_keys = memo
    pools = participant_pools(combatant)
    state = dict(proto)
    state["pools"] = pools
    state["life_fsm"] = LifeStateMachine(revive_available=bool(state["revive_armed_amount"] > 0.0 and state["revive_delay"] > 0.0))
    state["starting_shield"] = sum((pools.magic_shield, pools.physical_shield, pools.general_shield))
    state.update(_resolved_defence_contracts(combatant))
    for key in container_keys:
        state[key] = proto[key].copy()
    return state


def _build_state_uncached(combatant: CombatantFacts, below_half_healing_bonus: float) -> dict[str, Any]:
    defenses = combatant.defenses
    starting_stasis_duration = max(0.0, float(defenses.starting_stasis_duration))
    base_armor = max(0.0, float(combatant.stats.get("armor", 0.0) or 0.0))
    base_magic_resistance = max(0.0, float(combatant.stats.get("magic_resistance", 0.0) or 0.0))
    return {
        "pools": None,
        "starting_shield": 0.0,
        "last_damage_time": 0.0,
        "healing_received": 0.0,
        "overhealing": 0.0,
        "healing_reduced": 0.0,
        "support_shield_received": 0.0,
        "support_shield_expired": 0.0,
        "support_buffs": [],
        "active_damage_modifiers": [],
        "active_on_hit_magic": [],
        "timed_shields": [],
        "temporary_health_received": 0.0,
        "temporary_health_amount": 0.0,
        "temporary_health_until": 0.0,
        "temporary_health_expired_at": None,
        "temporary_health_source": "",
        "permanent_bonus_health_received": 0.0,
        "permanent_bonus_health_events": [],
        "healing_reduction_until": 0.0,
        "healing_reduction_factor": 1.0,
        "healing_reduction_window_sources": set(),
        "healing_reduction_events": [],
        "venom_until": 0.0,
        "venom_factor": 1.0,
        "venom_events": [],
        "death_time": None,
        "action_downtime_intervals": (
            [
                {
                    "kind": "stasis",
                    "start": 0.0,
                    "end": starting_stasis_duration,
                    "source": str(getattr(defenses, "starting_stasis_source", "") or ""),
                }
            ]
            if starting_stasis_duration > 0.0
            else []
        ),
        "crowd_control_until": 0.0,
        "crowd_control_intervals": [],
        "crowd_control_immunity_until": 0.0,
        "crowd_control_immunity_source": "",
        "crowd_control_immunity_grants": [],
        "crowd_control_immunity_blocked": [],
        "crowd_control_immunity_decisions": [],
        "crowd_control_immunity_eligibility": None,
        "cleanse_uses": {},
        "cleanse_use": None,
        "cleanse": None,
        "cleanse_denied": [],
        "execute_time": None,
        "execute_source": "",
        "stasis_until": starting_stasis_duration,
        "stasis_started_at": 0.0 if starting_stasis_duration > 0.0 else None,
        "stasis_source": str(defenses.starting_stasis_source),
        "invulnerable_until": 0.0,
        "untargetable_until": 0.0,
        "spell_shield_until": (float("inf") if bool(defenses.spell_shield_ready) else 0.0),
        "spell_shield_source": str(defenses.spell_shield_source),
        "spell_shield_used": False,
        "spell_shield_blocked_cast": None,
        "spell_shield_heal_amount": 0.0,
        "spell_shield_heal_delay": 0.0,
        "spell_shield_heal_source": "",
        "spell_shield_heal_triggered": False,
        "spell_shield_heal_time": None,
        "spell_shield_eligibility": None,
        "spell_shield_composition": None,
        "spell_shield_uses_remaining": None,
        "spell_shield_blocked_packets": [],
        "spell_shield_decisions": [],
        "spell_shield_cooldown_seconds": None,
        "spell_shield_cooldown_atom": None,
        "spell_shield_rearm": None,
        "spell_shield_consumed_at": None,
        "spell_shield_rearm_events": [],
        "projectile_defense": None,
        "projectile_defense_eligibility": None,
        "projectile_defense_composition": None,
        "projectile_defense_uses_remaining": None,
        "projectile_defense_full_block_events": set(),
        "projectile_defense_blocked": [],
        "projectile_defense_event_id_matches": set(),
        "physical_damage_reduction": None,
        "ichorshield_cap": max(0.0, float(defenses.bloodthirster_shield_cap)),
        "ichorshield_current": max(0.0, float(defenses.bloodthirster_starting_shield)),
        "reactive_shield_amount": max(0.0, float(defenses.reactive_shield_amount)),
        "reactive_shield_damage_type": str(defenses.reactive_shield_damage_type),
        "reactive_shield_duration": max(0.0, float(defenses.reactive_shield_duration)),
        "reactive_shield_cooldown": max(0.0, float(defenses.reactive_shield_cooldown)),
        "reactive_shield_source": str(defenses.reactive_shield_source),
        "reactive_shield_cooldown_until": 0.0,
        "guardian_cooldown_until": 0.0,
        "guardian_damage_history": [],
        "guardian_pending_shields": {},
        "guardian_trigger_events": [],
        "aftershock_bonus_armor": 0.0,
        "aftershock_bonus_magic_resistance": 0.0,
        "aftershock_until": 0.0,
        "aftershock_trigger_events": [],
        "incoming_damage_multiplier": max(0.0, float(defenses.incoming_damage_multiplier)),
        "incoming_damage_linger": max(0.0, float(defenses.incoming_damage_linger)),
        "incoming_damage_cooldown": max(0.0, float(defenses.incoming_damage_cooldown)),
        "incoming_damage_source": str(defenses.incoming_damage_source),
        "incoming_damage_until": (float("inf") if float(defenses.incoming_damage_multiplier) < 1.0 else 0.0),
        "incoming_damage_cooldown_until": 0.0,
        "healing_received_multiplier": max(1.0, float(defenses.healing_received_multiplier)),
        "maw_lifeline_omnivamp_percent": max(0.0, float(defenses.maw_lifeline_omnivamp_percent)),
        "maw_lifeline_omnivamp_active": False,
        "below_half_healing_bonus": below_half_healing_bonus,
        "first_death_time": None,
        "revive_time": None,
        "revive_source": "",
        "revive_health_restored": 0.0,
        "revived": False,
        "revive_used": False,
        "revive_armed_amount": max(0.0, float(getattr(defenses, "revive_health_amount", 0.0) or 0.0)),
        "revive_delay": max(0.0, float(getattr(defenses, "revive_delay", 0.0) or 0.0)),
        "revive_cooldown": max(0.0, float(getattr(defenses, "revive_cooldown", 0.0) or 0.0)),
        "revive_armed_source": str(getattr(defenses, "revive_source", "") or ""),
        "revive_ready_at": 0.0,
        "revive_stasis_until": 0.0,
        "revive_stasis_death": float("-inf"),
        "revive_stasis_windows": [],
        "terminal_phase": "alive",
        "damage_deferral_pending": 0.0,
        "damage_deferral_cleared": 0.0,
        "deferred_batches": {},
        "cleared_deferred_batches": set(),
        "damage_records": [],
        "defy_triggered": False,
        "defy_trigger_time": None,
        "defy_heal_received": 0.0,
        "defy_triggered_damage_ids": set(),
        "force_stacks": 0,
        "force_stacks_until": 0.0,
        "force_cast_last_times": {},
        "force_last_stack_time": None,
        "force_last_cast_key": None,
        "force_stack_events": [],
        "jaksho_stacks": 0,
        "jaksho_stack_events": [],
        "base_armor": base_armor,
        "base_magic_resistance": base_magic_resistance,
        "bonus_armor": max(0.0, float(combatant.stats.get("bonus_armor", 0.0) or 0.0)),
        "bonus_magic_resistance": max(0.0, float(combatant.stats.get("bonus_magic_resistance", 0.0) or 0.0)),
    }


def build_states(combatants: Sequence[CombatantFacts], below_half_healing_bonuses: Sequence[float]) -> list[dict[str, Any]]:
    if len(below_half_healing_bonuses) != len(combatants):
        raise ValueError(
            f"{len(below_half_healing_bonuses)} compiled below-half healing "
            f"bonuses for {len(combatants)} participants; the sequence is "
            "participant-index-aligned, so a short one would give somebody "
            "else's bonus to the wrong subject"
        )
    return [build_state(combatant, bonus) for combatant, bonus in zip(combatants, below_half_healing_bonuses, strict=False)]


__all__ = ["build_state", "build_states"]
