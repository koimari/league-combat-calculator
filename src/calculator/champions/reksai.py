from typing import Any

from .. import healing_helpers as _healing
from ..ability_atoms import ability_field, ability_payload
from ..ability_spec import DamagePart
from .engine import SlotCtx
from .healing_contract import SelfHealCtx, self_healing_rule
from .module_helpers import ranked_slot, typed_damage
from .packet_module import build_packet_module
from .slot_entries import damage_entry
from .slot_extract import ability_name, extract_cooldown, extract_named, extract_value

PACKET_SHA256 = "004116a55524cf55d387d236bcd22e8fbad9b79deb5679fc0c2be4257d364c0a"

_P_LEVEL_ROW = "Max Health Damage"


def _fury_of_the_xersai(compiled):
    def parse(ctx: SlotCtx) -> dict[str, Any] | None:
        entry = compiled(ctx)
        if entry is None:
            return None
        fury = max(0, min(100, int(ctx.option("p_burrow_fury"))))
        if fury <= 0:
            return entry
        percent = extract_value(ctx.ability("P") or {}, _P_LEVEL_ROW, ctx.level, level=ctx.level)
        amount = fury / 100.0 * percent / 100.0 * float(ctx.stat("health"))
        if amount <= 0.0:
            return entry
        entry["self_heal_state"] = {"fury": fury, "amount": amount}
        entry["detail"] = f"Burrow consumes {fury} Fury: {fury}% of {percent:g}% maximum " f"health ({amount:.1f})"
        return entry

    return parse


def _queens_wrath(ctx: SlotCtx) -> dict[str, Any] | None:
    return typed_damage(ctx, "Total Bonus Physical Damage", "physical", time_offset=0.0)


@ranked_slot
def _furious_bite(ctx: SlotCtx, ability: dict[str, Any], rank: int) -> dict[str, Any] | None:
    fury = max(0, min(100, int(ctx.option("e_fury"))))
    if fury >= 100:
        value = extract_named(ability, "True Damage", rank, ctx.stats, ctx.target)
        dtype = "true"
        detail = (
            "Maximum Fury: Furious Bite deals 120% damage converted to "
            "true damage (the cached True Damage row: 84-204 + 72% bonus "
            "AD)"
        )
    else:
        value = extract_named(ability, "Physical Damage", rank, ctx.stats, ctx.target)
        dtype = "physical"
        detail = f"Fury {fury}/100: the physical bite (70-170 + 60% bonus AD); " "at 100 Fury the E packet prices the true-damage variant"
    entry = damage_entry(ability_name(ability), rank, extract_cooldown(ability, rank), value, dtype, event_order_certified="single_hit")
    entry["parts"] = (DamagePart(dtype, value),)
    entry["detail"] = detail
    return entry


MODULE_CC = {"Q": "none", "W": "knockup", "E": "none", "R": "none", "P": "none"}

parse_abilities, SLOTS, ASSUMPTIONS, SOURCES, OPTIONS = build_packet_module(
    "Rek'Sai",
    PACKET_SHA256,
    single_hit_slots=frozenset({"Q", "W", "R"}),
    variant_parsers={("Q", 0): _queens_wrath},
    slot_parsers={"E": _furious_bite},
    slot_wrappers={"P": _fury_of_the_xersai},
    cc_kinds=MODULE_CC,
)


def derive_self_healing(ctx: SelfHealCtx) -> list[dict[str, Any]]:
    healing: list[dict[str, Any]] = []
    burrow = ability_payload(ctx.ability_damages, "passive").get("self_heal_state")
    w_casts = _healing.cast_slot_times(ctx.cast_timeline, "W")
    if isinstance(burrow, dict) and w_casts:
        amount = float(ability_field(burrow, "amount", form="self_heal_state"))
        if amount > 0.0:
            healing.append(
                {"time": w_casts[0], "amount": amount, "source": "Fury of the Xer'Sai", "kind": "champion_passive", "actor_wide": True}
            )
    return healing


SELF_HEALING_RULE = self_healing_rule("Rek'Sai")(derive_self_healing)
