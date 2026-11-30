from typing import Any

from ..ability_spec import DamagePart
from ..binary_roots import data_value_at_rank, spell_object
from .contract_vocabulary import coverage
from .engine import SlotCtx, build_parser
from .inputs import champion_stat
from .module_helpers import no_damage_slot, ranked_slot
from .slot_cc import CC_PER_PART
from .slot_entries import damage_entry
from .slot_extract import ability_name, extract_named
from .slotlib import simple_damage

_ANIVIA_R_SPELL = spell_object("Anivia", "GlacialStorm")
_R_TICK_INTERVAL = data_value_at_rank(_ANIVIA_R_SPELL, "TickRate", 1)
_R_GROWTH_SECONDS = data_value_at_rank(_ANIVIA_R_SPELL, "GrowthTime", 1)

@ranked_slot
def _glacial_storm(ctx: SlotCtx, ability: dict[str, Any], rank: int) -> dict[str, Any] | None:

    duration = max(float(ctx.option("r_duration")), 1.5)
    total_ticks = int(duration / 0.5)
    initial_ticks = min(3, total_ticks)
    empowered_ticks = total_ticks - initial_ticks
    initial = extract_named(ability, "Magic Damage per Tick", rank, ctx.stats, ctx.target)
    empowered = extract_named(ability, "Empowered Damage per Tick", rank, ctx.stats, ctx.target)
    total = initial_ticks * initial + empowered_ticks * empowered
    entry = damage_entry(ability_name(ability), rank, 999.0, total, "magic")
    parts = [DamagePart("magic", initial, count=initial_ticks, time_offset=0.0, hit_interval=_R_TICK_INTERVAL,)]
    if empowered_ticks:
        parts.append(DamagePart("magic", empowered, count=empowered_ticks, time_offset=_R_GROWTH_SECONDS, hit_interval=_R_TICK_INTERVAL,))
    entry["parts"] = tuple(parts)
    return entry

_crystallize = no_damage_slot(
    "Crystallize summons a 5-second knockback wall (width and "
    "segment count scale by rank); the cached W entry carries no "
    "damage/heal/shield leveling row at all (data/champions.json "
    "Anivia W), confirmed against the atoms capture "
    "(damage_type: null) and the game binary's DataValues "
    "(WallDuration/WallWidth/WallChunks/ChampPushDistance/"
    "NonChampPushDistance — no damage field)."
)

REVIVE_DELAY_SECONDS = 6.0
REVIVE_COOLDOWN_SECONDS = 240.0
REVIVE_MAX_HEALTH_RATIO = 1.0

def starting_revive_defense(level: int, stats: dict[str, float]) -> dict[str, float]:
    return {
        "revive_health_amount": float(champion_stat(stats, "health"))
        * REVIVE_MAX_HEALTH_RATIO,
        "revive_delay": REVIVE_DELAY_SECONDS,
        "revive_cooldown": REVIVE_COOLDOWN_SECONDS,
    }

SLOTS = {
    "Q": simple_damage(attr="Total Magic Damage", dmg_type="magic"),
    "W": _crystallize,
    "E": simple_damage(attr="Enhanced Damage", dmg_type="magic", event_order_certified="single_hit"),
    "R": _glacial_storm,
}

MODULE_CC = {"E": "none", "Q": CC_PER_PART, "W": "knockback", "R": CC_PER_PART}

parse_abilities = build_parser(SLOTS, "Anivia", cc_kinds=MODULE_CC)

MODULE_COVERAGE = coverage(no_damage="W")
COVERAGE_CHANNELS = {"P": ("starting_revive_defense",)}
