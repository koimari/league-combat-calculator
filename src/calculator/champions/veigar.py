from collections.abc import Callable
from typing import Any

from ..ability_spec import DamagePart
from .contract_vocabulary import coverage
from .engine import SlotCtx, build_parser
from .module_helpers import delayed_damage, no_damage_parser, ranked_slot
from .slot_control import park_control_interval
from .slot_entries import damage_entry
from .slot_extract import ability_name, extract_cooldown, extract_named, extract_value
from .slotlib import simple_damage

_EXECUTE_MISSING_RATIO_CAP = 2.0 / 3.0


@ranked_slot
def _event_horizon(_ctx: SlotCtx, ability: dict[str, Any], rank: int) -> dict[str, Any] | None:
    entry = damage_entry(
        ability_name(ability),
        rank,
        extract_cooldown(ability, rank),
        0.0,
        "magic",
        parts=(),
        detail="One edge stun after the sourced 0.5 second cage delay.",
    )
    park_control_interval(entry, extract_value(ability, "Stun Duration", rank), time_offset=0.5)
    return entry


def _primordial_burst_scaled(base: float) -> Callable[[float], float]:
    def scaled(missing_ratio: float) -> float:
        boost = max(0.0, min(1.0, missing_ratio / _EXECUTE_MISSING_RATIO_CAP))
        return base * (1.0 + boost)

    return scaled


@ranked_slot
def _primordial_burst(ctx: SlotCtx, ability: dict[str, Any], rank: int) -> dict[str, Any] | None:
    base = extract_named(ability, "Minimum Magic Damage", rank, ctx.stats, ctx.target)
    return damage_entry(
        ability_name(ability),
        rank,
        extract_cooldown(ability, rank),
        base,
        "magic",
        event_order_certified="single_hit",
        parts=(DamagePart("magic", hp_scaled_damage=_primordial_burst_scaled(base)),),
        detail=("Minimum Magic Damage base, boosted up to +100% (Maximum row) " "at 66.66% missing health, then capped"),
    )


SLOTS = {
    "P": no_damage_parser("P", "Phenomenal Evil Power is a stacking AP passive; no enemy damage."),
    "Q": simple_damage(attr="Magic Damage", dmg_type="magic", event_order_certified="single_hit"),
    "W": delayed_damage(delay=1.221, attr="Magic Damage", dmg_type="magic"),
    "E": _event_horizon,
    "R": _primordial_burst,
}

MODULE_COVERAGE = coverage(no_damage="PE")

MODULE_CC = {"Q": "none", "W": "none", "R": "none", "P": "none", "E": "stun"}

parse_abilities = build_parser(SLOTS, "Veigar", cc_kinds=MODULE_CC)
