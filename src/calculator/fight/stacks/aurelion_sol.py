from typing import Any

from ...cast_event_row import cast_ordinal, cast_slot
from ...cast_event_row import cast_time as cast_event_time
from ...champions.aurelion_sol_stardust import (_Q_BURSTS_PER_CHANNEL, _STARDUST_PER_Q_BURST, AURELION_SOL_STARDUST_RULE,)
from ...champions.shared_option_keys import AURELION_SOL_STARDUST_STACKS
from ..config import _seeded_option_stacks
from ..results import RotationResult
from ..state import FightState
from .account import StackEvent, _resource_ledger, _StackAccount, walks_for

def _add_aurelion_sol_stardust(state: FightState, rotation: RotationResult) -> None:
    if not walks_for(state, "Aurelion Sol"):
        return
    if AURELION_SOL_STARDUST_STACKS not in (state.champion_options):
        return

    option = state.champion_options
    seeded = _seeded_option_stacks(option, "champion", "Aurelion Sol", AURELION_SOL_STARDUST_STACKS)
    account = _StackAccount("stardust", seeded, 999)
    milestones: list[dict[str, Any]] = []
    q_casts = [event for event in rotation.cast_events if cast_slot(event) == "Q"]
    timed = not (state.one_rotation or state.auto_attacks_only)
    bursts_per_cast = (int(state.fight_duration_seconds) if timed else _Q_BURSTS_PER_CHANNEL)
    if q_casts and bursts_per_cast > 0:
        for cast in q_casts:
            cast_time = cast_event_time(cast)
            ordinal = cast_ordinal(cast)
            for burst_index in range(bursts_per_cast):
                account.add(
                    StackEvent(
                        "gain",
                        _STARDUST_PER_Q_BURST,
                        cast_time,
                        "q_burst_champion",
                        accepted=True,
                        reason="",
                        fields={
                            "event": "q_burst",
                            "source_key": "Q",
                            "cast_ordinal": ordinal,
                            "burst_index": burst_index + 1,
                            "event_time": round(cast_time, 3),
                        },
                    )
                )
    else:
        account.add(StackEvent("gain", 0.0, 0.0, "q_burst_champion", accepted=False, reason="no_q_burst_event",))

    for source in ("champion_takedown", "e_champion_seconds", "e_kill_bounty", "r_multihit", "minion_farm",):
        account.add(
            StackEvent(
                "gain",
                0.0,
                0.0,
                f"unsupported_stardust_source:{source}",
                accepted=False,
                reason=f"unsupported_stardust_source:{source}",
                fields={"event": source, "event_time": 0.0},
            )
        )
    account.add(StackEvent("gain", 0.0, 0.0, "stardust_event_without_identity", accepted=False, reason="missing_identity",))

    step = AURELION_SOL_STARDUST_RULE.execute_breakpoint_stacks
    milestone = seeded // step * step + step
    while milestone <= account.current:
        k = milestone // step
        milestones.append(
            {
                "threshold": milestone,
                "threshold_count": milestone,
                "q_burst_maxhp_pct": (AURELION_SOL_STARDUST_RULE.q_burst_maxhp_pct_per_100 * k),
                "e_execute_threshold_pct": (
                    AURELION_SOL_STARDUST_RULE.e_execute_base_pct
                    + AURELION_SOL_STARDUST_RULE.e_execute_pct_per_100 * k
                ),
                "execute_pct_delta": AURELION_SOL_STARDUST_RULE.e_execute_pct_per_100,
                "mechanical": False,
                "stacks_before": milestone - step,
                "stacks_after": milestone,
                "stat_application": "parse_time_seeded",
            }
        )
        milestone += step

    _resource_ledger(rotation)["stardust"] = account.ledger_section(seeded, milestones, AURELION_SOL_STARDUST_RULE.public_receipt())
    state.breakdown["stardust"] = {
        "name": AURELION_SOL_STARDUST_RULE.public_receipt()["name"],
        "owner": "champion",
        "informational": True,
        "event_phase": "effect",
        "count": account.gains,
        "starting_stacks": seeded,
        "state": f"{seeded} seeded Stardust; {account.current} at fight end",
        "max_stacks": 999,
        "gain_events": [receipt for receipt in account.receipts if receipt["operation"] == "gain"],
        "threshold_transitions": milestones,
    }
    if account.gains:
        state.notes.append(
            f"Aurelion Sol Stardust: {account.current} stacks at fight end "
            f"({account.gains} Q-burst champion hit(s) gained over the seeded "
            f"{seeded})."
        )
    else:
        state.notes.append(
            f"Aurelion Sol Stardust: {account.current} stacks (no Q burst — the "
            "seeded counter is the whole admission; E champion-seconds, E "
            "kill bounties, R multihits, and minion farming are named "
            "unsupported sources)."
        )
