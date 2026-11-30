from collections.abc import Callable
from typing import Any

from ..ability_spec import DamagePart
from ..binary_roots import data_value, spell_object
from .contract_vocabulary import coverage
from .engine import ONHIT, SlotCtx, build_parser
from .module_helpers import ability_slot, no_damage_slot, ranked_slot
from .slot_entries import ability_on_hit_entry, damage_entry
from .slot_extract import ability_name, extract_cooldown, extract_named
from .slotlib import simple_damage

_SPIRIT_STACKS = 3
_SPIRIT_PCT_BASE = (data_value(spell_object("Aurora", "AuroraPassive"), "BaseHPDamage") * 100.0)
_SPIRIT_PCT_PER_100_AP = 2.7

@ability_slot()
def _spirit_abjuration(ctx: SlotCtx, ability: dict[str, Any]) -> dict[str, Any] | None:
    ap = ctx.stat("ability_power")
    percent = _SPIRIT_PCT_BASE + _SPIRIT_PCT_PER_100_AP * ap / 100.0
    per_proc = percent / 100.0 * ctx.target_stat("target_max_health")

    name = ability_name(ability)
    return ability_on_hit_entry(
        name,
        ctx.level,
        "magic",
        {
            "name": name,
            "damage_per_hit": per_proc / _SPIRIT_STACKS,
            "damage_type": "magic",
            "stacks_required": _SPIRIT_STACKS,
            "count_ability_hits": True,
        },
    )

_spirit_abjuration.phase = ONHIT

def _expunge_scaled(recast_min: float, recast_max: float) -> Callable[[float], float]:
    def scaled(missing_ratio: float) -> float:
        return recast_min + (recast_max - recast_min) * missing_ratio

    return scaled

@ranked_slot
def _twofold_hex(ctx: SlotCtx, ability: dict[str, Any], rank: int) -> dict[str, Any] | None:

    first = extract_named(ability, "Magic Damage", rank, ctx.stats, ctx.target)
    recast_min = extract_named(ability, "Minimum Magic Damage", rank, ctx.stats, ctx.target)
    recast_max = extract_named(ability, "Maximum Magic Damage", rank, ctx.stats, ctx.target)

    bolt_min = extract_named(ability, "Subsequent Bolt Minimum Magic Damage", rank, ctx.stats, ctx.target)
    bolt_max = extract_named(ability, "Subsequent Bolt Maximum Magic Damage", rank, ctx.stats, ctx.target)
    extra_marks = min(max(int(ctx.option("q_marked_enemies")), 0), 5)

    parts = [
        DamagePart("magic", first, time_offset=0.0),
        DamagePart("magic", amount=recast_min, hp_scaled_damage=_expunge_scaled(recast_min, recast_max), time_offset=0.1,),
    ]
    bound = first + recast_min
    if extra_marks:
        parts.append(
            DamagePart("magic", amount=bolt_min, hp_scaled_damage=_expunge_scaled(bolt_min, bolt_max), count=extra_marks, time_offset=0.1,)
        )
        bound += bolt_min * extra_marks

    entry = damage_entry(ability_name(ability), rank, extract_cooldown(ability, rank), bound, "magic",)
    entry["parts"] = tuple(parts)
    if extra_marks:
        entry["detail"] = (
            f"{extra_marks} additional marked enemy expunge bolt(s) pass "
            "through the primary target at 20% of the recast "
            "(missing-health scaled)"
        )
    return entry

_across_the_veil = no_damage_slot(
    "Across the Veil is a dash/invisibility/movement-speed "
    "utility with no enemy-damage attribute of its own "
    "(data/champions.json Aurora W carries damageType: None and "
    "no effect row carries an HP-damage leveling entry)."
)

SLOTS = {
    "P": _spirit_abjuration,
    "Q": _twofold_hex,
    "W": _across_the_veil,
    "E": simple_damage(attr="Magic Damage", dmg_type="magic", event_order_certified="single_hit"),
    "R": simple_damage(attr="Magic Damage", dmg_type="magic", event_order_certified="single_hit"),
}

MODULE_CC = {"Q": "none", "W": "none", "E": "slow", "R": "slow", "P": "none"}

parse_abilities = build_parser(SLOTS, "Aurora", cc_kinds=MODULE_CC)

MODULE_COVERAGE = coverage(no_damage="W")
