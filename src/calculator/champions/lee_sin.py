from typing import Any

from ..ability_spec import DamagePart
from .contract_vocabulary import coverage
from .engine import SlotCtx, build_parser
from .module_helpers import REVIEWED_MODULE_ASSUMPTIONS, no_damage, ranked_slot
from .slot_entries import damage_entry
from .slot_extract import ability_name, extract_cooldown, extract_named
from .slotlib import simple_damage

_RECAST_TIME_OFFSET = 0.5

@ranked_slot
def _sonic_wave_and_resonating_strike(ctx: SlotCtx, wave: dict[str, Any], rank: int) -> dict[str, Any] | None:

    sonic = extract_named(wave, "Physical Damage", rank, ctx.stats, ctx.target)
    parts = [DamagePart("physical", sonic, time_offset=0.0)]
    total = sonic

    if bool(ctx.option("q_recast")):
        strike = ctx.ability("Q", 1)
        minimum = extract_named(strike, "Minimum Physical Damage", rank, ctx.stats, ctx.target)
        maximum = extract_named(strike, "Maximum Physical Damage", rank, ctx.stats, ctx.target)

        def recast_damage(missing_ratio: float) -> float:
            return minimum + (maximum - minimum) * missing_ratio

        parts.append(DamagePart("physical", hp_scaled_damage=recast_damage, time_offset=_RECAST_TIME_OFFSET,))
        total += minimum

    entry = damage_entry(ability_name(wave), rank, extract_cooldown(wave, rank), total, "physical",)
    entry["parts"] = tuple(parts)
    entry["detail"] = (
        "Two-stage Q: Sonic Wave + Resonating Strike recast (Minimum/Maximum "
        "Physical Damage rows interpolated by target missing health); "
        f"recast cadence {_RECAST_TIME_OFFSET:g}s authored."
    )
    return entry

SLOTS = {
    "P": lambda ctx: no_damage(ctx, name="Flurry", reason="Two-attack haste and energy restoration are attack-timeline state.",),
    "Q": _sonic_wave_and_resonating_strike,
    "W": lambda ctx: no_damage(ctx, name="Safeguard", reason="Ally dash and shield are defensive/team state.",),
    "E": simple_damage(attr="Magic Damage", dmg_type="magic", event_order_certified="single_hit"),
    "R": simple_damage(attr="Physical Damage", dmg_type="physical", event_order_certified="single_hit"),
}

MODULE_CC = {"Q": "none", "E": "slow", "R": "knockback", "P": "none", "W": "none"}

parse_abilities = build_parser(SLOTS, "Lee Sin", cc_kinds=MODULE_CC)

MODULE_COVERAGE = coverage(no_damage="PW")
