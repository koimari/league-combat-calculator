from dataclasses import replace
from typing import Any

from ..ability_spec import DamagePart
from .contract_vocabulary import coverage
from .engine import SlotCtx, build_parser
from .module_helpers import (REVIEWED_MODULE_ASSUMPTIONS, no_damage, ranked_slot, typed_damage,)
from .slot_cc import CC_PER_PART
from .slot_extract import ability_name, extract_cooldown, extract_named
from .slotlib import simple_damage

@ranked_slot
def _reaping_slash(ctx: SlotCtx, ability: dict[str, Any], rank: int) -> dict[str, Any] | None:
    hits = 2
    form = str(ctx.option("form"))
    value = extract_named(ability, "Total Physical Damage", rank, ctx.stats, ctx.target)
    if form == "darkin":
        per_hit = extract_named(ability, "Physical Damage", rank, ctx.stats, ctx.target)
        max_hp = float(ctx.target_stat("target_max_health") or 0.0)
        health_part = max_hp * (0.06 + 0.035 * ctx.stat("bonus_attack_damage") / 100.0)
        value = per_hit * hits + health_part * hits
        parts = (
            DamagePart("physical", per_hit, count=hits, time_offset=0.1, hit_interval=0.15),
            DamagePart(
                "physical",
                health_part,
                count=hits,
                hp_scaled_damage=lambda _missing, *, amount=health_part: amount,
                time_offset=0.1,
                hit_interval=0.15,
            ),
        )
    else:
        parts = (DamagePart("physical", value / hits, count=hits, time_offset=0.1, hit_interval=0.15),)
    return {
        "name": ability_name(ability),
        "rank": rank,
        "cooldown": extract_cooldown(ability, rank),
        "damage_type": "physical",
        "total_raw": value,
        "parts": parts,
        "target_max_health_sensitive": form == "darkin",
        "detail": f"Two ordered Reaping Slash hits; form={form}.",
    }

def _blades_reach(ctx: SlotCtx) -> dict[str, Any] | None:
    entry = simple_damage(attr="Physical Damage", dmg_type="physical", event_order_certified="single_hit",)(ctx)
    if entry is None:
        return None
    kind = "knockup" if str(ctx.option("form")) == "darkin" else "slow"
    entry["parts"] = tuple(replace(part, cc_kind=kind) for part in entry["parts"])
    return entry

def _umbral_trespass(ctx: SlotCtx) -> dict[str, Any] | None:
    result = typed_damage(ctx, "Physical Damage", "physical", time_offset=0.75)
    if result:
        result["detail"] = ("Umbral Trespass recast after the sourced attach/channel delay; " f"form={ctx.option('form')}.")
    return result

SLOTS = {
    "P": lambda ctx: no_damage(
        ctx,
        name="The Darkin Scythe",
        reason=(
            "Form transformation and Shadow Assassin post-mitigation bonus/Darkin "
            "healing are explicit state; choose form for Q/R branches."
        ),
    ),
    "Q": _reaping_slash,
    "W": _blades_reach,
    "E": lambda ctx: no_damage(ctx, name="Shadow Step", reason="Terrain phasing, movement speed and first-entry heal are utility state.",),
    "R": _umbral_trespass,
}
MODULE_CC = {"Q": "none", "W": CC_PER_PART, "R": "none", "P": "none", "E": "none"}

parse_abilities = build_parser(SLOTS, "Kayn", cc_kinds=MODULE_CC)

MODULE_COVERAGE = coverage(no_damage="PE")
