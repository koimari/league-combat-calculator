from typing import Any

from ..ability_spec import DamagePart
from ..binary_roots import (calculation_coefficient, calculation_stat_coefficient, data_value, spell_object,)
from .contract_vocabulary import coverage
from .engine import SlotCtx
from .module_helpers import ranked_slot
from .packet_module import build_packet_module
from .shared_option_keys import E_BLOCKED_SKILLSHOTS, E_WINDOW
from .slot_entries import damage_entry
from .slot_extract import ability_name, extract_cooldown, extract_named, extract_value

PACKET_SHA256 = "604839aed7fc6d6741cf14f1a8d6d58554dce93cd8c14bea5ac73d82215e771a"

_PANTHEON_Q_SPELL = spell_object("Pantheon", "PantheonQ")
_PANTHEON_W_SPELL = spell_object("Pantheon", "PantheonW")
_MORTAL_WILL_BONUS_AD_RATIO = calculation_coefficient(_PANTHEON_Q_SPELL, "EmpoweredDamageCalc")
_W_BONUS_HEALTH_PER_100 = (calculation_stat_coefficient(_PANTHEON_W_SPELL, "MaxHealthDamageCalc", 12) * 10000.0)
_W_STUN_SECONDS = data_value(_PANTHEON_W_SPELL, "StunDuration")

@ranked_slot
def _comet_spear(ctx: SlotCtx, ability: dict[str, Any], rank: int) -> dict[str, Any] | None:

    if bool(ctx.option("q_execute")):
        base = extract_named(ability, "Increased Hurl Damage", rank, ctx.stats, ctx.target)
        branch = "execute"
    else:
        base = extract_named(ability, "Hurl Physical Damage", rank, ctx.stats, ctx.target)
        branch = "hurl"

    empowered = 0.0
    if bool(ctx.option("q_mortal_will")):
        per_level = extract_value(ability, "Per-Level Scaling", ctx.level)
        empowered = per_level + _MORTAL_WILL_BONUS_AD_RATIO * float(ctx.stat("bonus_attack_damage") or 0.0)

    value = base + empowered
    entry = damage_entry(ability_name(ability), rank, extract_cooldown(ability, rank), value, "physical",)
    entry["parts"] = (DamagePart("physical", value),)
    entry["event_order_certified"] = "single_hit"
    entry["detail"] = (f"{branch} row + Mortal Will empowered term " f"({per_level if empowered else 0.0:g} by level + 115% bonus AD)")
    return entry

@ranked_slot
def _shield_vault(ctx: SlotCtx, ability: dict[str, Any], rank: int) -> dict[str, Any] | None:

    target_max = float(ctx.target_stat("target_max_health") or 0.0)
    ap = float(ctx.stat("ability_power") or 0.0)
    bonus_health = float(ctx.stat("bonus_health") or 0.0)
    percent = extract_value(ability, "Physical Damage", rank, 0)
    percent += extract_value(ability, "Physical Damage", rank, 1) * ap / 100.0
    percent += _W_BONUS_HEALTH_PER_100 * bonus_health / 100.0
    value = percent / 100.0 * target_max

    entry = damage_entry(
        ability_name(ability),
        rank,
        extract_cooldown(ability, rank),
        value,
        "physical",
        event_order_certified="single_hit",
    )
    entry["parts"] = (DamagePart("physical", value, cc_duration=_W_STUN_SECONDS),)
    entry["target_max_health_sensitive"] = True
    entry["detail"] = (
        f"%max-HP physical damage row: {percent:g}% of the target's "
        "maximum health (1.5% per 100 AP + 0.4% per 100 bonus health)."
    )
    return entry

@ranked_slot
def _grand_starfall(ctx: SlotCtx, ability: dict[str, Any], rank: int) -> dict[str, Any] | None:

    attr = "Reduced Damage" if bool(ctx.option("r_edge")) else "Magic Damage"
    value = extract_named(ability, attr, rank, ctx.stats, ctx.target)
    entry = damage_entry(ability_name(ability), rank, extract_cooldown(ability, rank), value, "magic",)
    entry["parts"] = (DamagePart("magic", value),)
    entry["event_order_certified"] = "single_hit"
    pen = extract_value(ability, "Armor Penetration", rank)
    if pen > 0:
        entry["stat_buff"] = {"armor_penetration_percent": pen}
        entry["innate_grant"] = True
    entry["detail"] = (f"{'Reduced edge' if attr == 'Reduced Damage' else 'Center'} " "Magic Damage row (edge hits take up to 50% less).")
    return entry

MODULE_CC = {"W": "stun", "Q": "none", "E": "none", "R": "slow", "P": "none"}

parse_abilities, SLOTS, ASSUMPTIONS, SOURCES, OPTIONS = build_packet_module(
    "Pantheon",
    PACKET_SHA256,
    single_hit_slots=frozenset({"E"}),
    slot_parsers={"Q": _comet_spear, "W": _shield_vault, "R": _grand_starfall},
    cc_kinds=MODULE_CC,
)

MODULE_COVERAGE = coverage(no_damage="P")
