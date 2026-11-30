from __future__ import annotations

from typing import Any

from ..ability_atoms import ability_field, ability_payload
from ..ability_spec import DamagePart
from ..cast_event_row import cast_time as _row_cast_time
from .engine import SlotCtx, build_parser
from .healing_contract import SelfHealCtx, self_healing_rule
from .inputs import champion_stat
from .module_helpers import no_damage
from .slot_cc import CC_PER_PART
from .slot_entries import damage_entry
from .slot_extract import ability_name, extract_cooldown, extract_named, extract_value

def _mantra_variant(ctx: SlotCtx, slot: str, toggle: str) -> tuple[dict[str, Any], int] | None:
    mantra = bool(ctx.option(toggle))
    ability = ctx.ability(slot, 1 if mantra else 0)
    if ability is None:
        return None
    rank = ctx.rank_for("R") if mantra else ctx.rank_for(slot)
    return ability, max(1, min(rank, 4 if mantra else 5))

def _inner_flame(ctx: SlotCtx) -> dict[str, Any] | None:
    variant = _mantra_variant(ctx, "Q", "q_mantra")
    if variant is None:
        return None
    ability, rank = variant
    attr = "Total Damage" if bool(ctx.option("q_mantra")) else "Magic Damage"
    value = extract_named(ability, attr, rank, ctx.stats, ctx.target)
    entry = damage_entry(ability_name(ability), rank, extract_cooldown(ctx.ability("Q", 0), rank), value, "magic",)
    entry["parts"] = (DamagePart("magic", value, time_offset=0.25),)
    entry["detail"] = ("Mantra Soulflare field/detonation is included only when the explicit Mantra toggle is on.")
    return entry

def _focused_resolve(ctx: SlotCtx) -> dict[str, Any] | None:
    variant = _mantra_variant(ctx, "W", "w_renewal")
    if variant is None:
        return None
    ability, rank = variant
    renewal = bool(ctx.option("w_renewal"))
    value = extract_named(ability, "Magic Damage", rank, ctx.stats, ctx.target)
    holds = bool(ctx.option("w_tether_holds"))
    parts = [DamagePart("magic", value, time_offset=0.1, cc_kind="none")]
    if holds:
        parts.append(
            DamagePart("magic", value, time_offset=2.0, cc_kind="root", cc_duration=extract_value(ability, "Root Duration", rank),)
        )
    entry = damage_entry(ability_name(ability), rank, extract_cooldown(ctx.ability("W", 0), rank), value * (2 if holds else 1), "magic",)
    entry["parts"] = tuple(parts)
    entry["cc_reviewed"] = True
    entry["detail"] = (f"{'Renewal' if renewal else 'Focused Resolve'}; tether holds={holds}. " f"Healing/root duration are utility/state.")
    return entry

SLOTS = {
    "P": lambda ctx: no_damage(ctx, name="Gathering Fire", reason="Mantra cooldown refunds are a cast-state mechanic.",),
    "Q": _inner_flame,
    "W": _focused_resolve,
    "E": lambda ctx: no_damage(ctx, name="Inspire/Defiance", reason="Shield, ally spread and movement speed are ally-facing utility.",),
    "R": lambda ctx: no_damage(
        ctx,
        name="Mantra",
        reason="Mantra empowers the next Q/W/E variant; the toggle itself has no outgoing damage.",
    ),
}
MODULE_CC = {"Q": "slow", "W": CC_PER_PART, "P": "none", "E": "none", "R": "none"}

parse_abilities = build_parser(SLOTS, "Karma", cc_kinds=MODULE_CC)

def derive_self_healing(ctx: SelfHealCtx) -> list[dict[str, Any]]:
    healing = []
    w_payload = ability_payload(ctx.ability_damages, "W")
    if w_payload and str(ability_field(w_payload, "name")) == "Renewal":
        ap = champion_stat(ctx.champion_stats, "ability_power")
        ratio = 0.17 + ap / 10000.0

        def _renewal_heal(current_health: float, maximum_health: float) -> float:
            return max(0.0, maximum_health - current_health) * ratio

        for cast in ctx.cast_timeline or []:
            if cast.get("slot") != "W":
                continue
            cast_time = _row_cast_time(cast)
            healing.extend(
                {
                    "time": cast_time + offset,
                    "amount": 0.0,
                    "amount_formula": _renewal_heal,
                    "source": "Renewal",
                    "kind": "champion_ability",
                    "actor_wide": True,
                }
                for offset in (0.0, 2.0)
            )
    return healing

SELF_HEALING_RULE = self_healing_rule("Karma")(derive_self_healing)
