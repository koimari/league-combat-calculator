import math
from collections.abc import Iterable, Mapping
from typing import Any

from . import item_effects
from .fight_params import FightParams
from .interpreters import sustain
from .item_behavior import SustainStat
from .item_sustain_events import _timestamped_damage_events
from .rune_effects import (
    KeystoneConquerorEffect,
    KeystoneFleetEffect,
    RuneHealEffect,
    RuneHealTrigger,
    RunePage,
    resolve_rune,
    resolve_rune_page,
)
from .trigger_stream import applies_control


def _rune_heal_times(result: Mapping[str, Any], effect: RuneHealEffect) -> list[float]:
    rows = _timestamped_damage_events(result)
    if effect.trigger is RuneHealTrigger.IMPAIRING_INSTANCES:
        rows = [row for row in rows if applies_control(row)]
    if not rows:
        return []
    if effect.trigger is RuneHealTrigger.TAKEDOWNS:
        if float(result.get("target_ending_health", 1.0) or 0.0) > 0.0:
            return []
        return [float(rows[-1]["time"]) + effect.delay_seconds]
    times: list[float] = []
    ready_at = 0.0
    for row in rows:
        time = float(row["time"])
        if time < ready_at:
            continue
        times.append(time + effect.delay_seconds)
        ready_at = time + effect.cooldown_seconds
    return times


def _rune_self_healing_events(result: Mapping[str, Any], rune_page: RunePage | None) -> list[dict[str, Any]]:
    if rune_page is None:
        return []
    effects = [effect for effect in resolve_rune_page(rune_page) if isinstance(effect, RuneHealEffect)]
    if not effects:
        return []
    stats = result.get("champion_stats")
    stats = stats if isinstance(stats, Mapping) else {}
    inputs = item_effects.DamageInputs(
        champion_stats=stats,
        level=int(stats.get("level", 1) or 1),
        is_melee=bool(stats.get("is_melee", True)),
        target_max_health=float(result.get("target_effective_max_health", 0.0) or 0.0),
        target_current_health=float(result.get("target_ending_health", 0.0) or 0.0),
    )
    events: list[dict[str, Any]] = []
    for effect in effects:
        amount = effect.amount(inputs)
        if not math.isfinite(amount) or amount <= 0.0:
            continue
        for sequence, time in enumerate(_rune_heal_times(result, effect)):
            events.append(
                {
                    "time": time,
                    "amount": amount,
                    "source": effect.source,
                    "kind": "rune_proc",
                    "_trigger_time": time,
                    "_trigger_sequence": sequence,
                }
            )
    return events


def _keystone_self_healing_events(result: Mapping[str, Any], params: "FightParams") -> list[dict[str, Any]]:
    if params.keystone not in {"Fleet Footwork", "Conqueror"}:
        return []
    row = result.get("breakdown", {}).get(f"heal_{params.keystone}")
    if not isinstance(row, Mapping) or not isinstance(row.get("heal_events"), list):
        return []
    source = "Fleet Footwork · Energized heal" if params.keystone == "Fleet Footwork" else "Conqueror · max-stack heal"
    effect = resolve_rune(params.keystone)
    if params.keystone == "Fleet Footwork" and not isinstance(effect, KeystoneFleetEffect):
        return []
    if params.keystone == "Conqueror" and not isinstance(effect, KeystoneConquerorEffect):
        return []
    slug = "fleet-footwork" if params.keystone == "Fleet Footwork" else "conqueror"
    events: list[dict[str, Any]] = []
    for index, event in enumerate(row["heal_events"]):
        if not isinstance(event, Mapping):
            continue
        events.append(
            {
                **event,
                "source": source,
                "kind": "keystone",
                "healing_category": "direct",
                "actor_wide": True,
                "_event_id": event.get("_event_id", f"main:{slug}:heal:{index}"),
            }
        )
    return events


def _saturated_omnivamp_percent(items: Iterable[dict[str, Any]], fight_duration_seconds: float, *, is_melee: bool = True) -> float:
    return sustain.saturating_stat_percent(
        [str(item.get("name", "")) for item in items],
        SustainStat.OMNIVAMP_PERCENT,
        fight_duration_seconds=fight_duration_seconds,
        holder_is_melee=is_melee,
    )
