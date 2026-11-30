from typing import Any

from .. import healing_helpers as _healing
from ..ability_spec import DamagePart
from .contract_vocabulary import coverage
from .engine import SlotCtx, build_parser
from .healing_contract import SelfHealCtx, self_healing_rule
from .module_helpers import innate_on_hit, ranked_slot
from .ranked_slots import ranked_at
from .shared_option_keys import TAHM_KENCH_GREY_SHIELD
from .slot_cc import CC_PER_PART
from .slot_entries import damage_entry
from .slot_extract import ability_name, extract_cooldown, extract_named
from .slotlib import simple_damage

_acquired_taste = innate_on_hit(
    "Per-Level Scaling",
    "magic",
    name="An Acquired Taste",
    detail="basic attacks and Tongue Lash apply one stack",
)

@ranked_slot
def _tongue_lash(ctx: SlotCtx, ability: dict[str, Any], rank: int) -> dict[str, Any] | None:
    total = extract_named(ability, "Magic Damage", rank, ctx.stats, ctx.target, level=ctx.level)
    stacks = min(max(int(ctx.option("q_passive_stacks")), 0), 3)
    if stacks:
        total += extract_named(ctx.ability("P") or ability, "Per-Level Scaling", ctx.level, ctx.stats, ctx.target,)
    entry = damage_entry(ability_name(ability), rank, extract_cooldown(ability, rank), total, "magic",)
    entry["parts"] = (DamagePart("magic", total, time_offset=0.0, cc_kind="stun" if stacks >= 3 else "slow",),)
    entry["detail"] = f"{stacks} Acquired Taste stack(s) before Q"
    return entry

@ranked_at("R", 1)
def _regurgitate(ctx: SlotCtx, ability: dict[str, Any], rank: int) -> dict[str, Any] | None:
    total = extract_named(ability, "Magic Damage", rank, ctx.stats, ctx.target)
    entry = damage_entry(ability_name(ability), rank, extract_cooldown(ctx.ability("R") or ability, rank), total, "magic",)
    entry["parts"] = (DamagePart("magic", total, time_offset=0.4),)
    entry["detail"] = "enemy Regurgitate target"
    return entry

SLOTS = {
    "P": _acquired_taste,
    "Q": _tongue_lash,
    "W": simple_damage(attr="Magic Damage", dmg_type="magic", event_order_certified="single_hit"),
    "R": _regurgitate,
}

MODULE_CC = {"Q": CC_PER_PART, "W": "immobilize", "R": "suppression", "P": "none"}

parse_abilities = build_parser(SLOTS, "Tahm Kench", cc_kinds=MODULE_CC)

MODULE_COVERAGE = coverage(no_damage="E")

def derive_self_healing(ctx: SelfHealCtx) -> list[dict[str, Any]]:
    q_rank = _healing.parsed_rank(ctx.ability_damages, "Q")
    (q_flat,) = ctx.ranked_rows("Q", "Heal")
    q_missing_pct = _healing.leveling_modifier(_healing.ability_json(ctx.champion_data, "Q"), "Heal", q_rank, 1)
    return _healing.cast_heals(
        "Q",
        "Tongue Lash",
        ctx.damage_events,
        ctx.cast_timeline,
        amount_formula=_healing.flat_plus_missing_heal(q_flat, q_missing_pct),
    )

SELF_HEALING_RULE = self_healing_rule("Tahm Kench")(derive_self_healing)
