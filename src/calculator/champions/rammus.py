from typing import Any

from ..ability_spec import DamagePart
from ..binary_roots import data_value, spell_object
from ..control_spec import ControlScope
from .contract_vocabulary import coverage
from .engine import BUFF, SlotCtx
from .module_helpers import ability_slot, ranked_slot
from .packet_module import build_packet_module
from .slot_cc import CC_PER_PART
from .slot_control import with_control_event
from .slot_entries import STEROID_ZERO, damage_entry
from .slot_extract import ability_name, extract_cooldown

_RAMMUS_W_SPELL = spell_object("Rammus", "DefensiveBallCurl")
_THORNS_BASE = data_value(_RAMMUS_W_SPELL, "FlatDamageReturn")
_THORNS_ARMOR_RATIO = data_value(_RAMMUS_W_SPELL, "DamageArmorRatio")
_THORNS_MAGIC_RESISTANCE_RATIO = data_value(_RAMMUS_W_SPELL, "DamageMRRatio")

_RAMMUS_P_SPELL = spell_object("Rammus", "RammusP")
_SPIKED_SHELL_ARMOR_RATIO = data_value(_RAMMUS_P_SPELL, "ArmorRatio")
_SPIKED_SHELL_MAGIC_RESISTANCE_RATIO = data_value(_RAMMUS_P_SPELL, "MagicResistRatio")

@ability_slot("P")
def _spiked_shell(ctx: SlotCtx, ability: dict[str, Any]) -> dict[str, Any] | None:
    armor = ctx.stat("armor")
    magic_resistance = ctx.stat("magic_resistance")
    bonus_ad = (_SPIKED_SHELL_ARMOR_RATIO * armor + _SPIKED_SHELL_MAGIC_RESISTANCE_RATIO * magic_resistance)
    ctx.stats["bonus_attack_damage"] = ctx.stat("bonus_attack_damage") + bonus_ad
    ctx.stats["attack_damage"] = ctx.stat("attack_damage") + bonus_ad
    entry = damage_entry(ability_name(ability), ctx.level, 0.0, 0.0, "physical", zero_policy=STEROID_ZERO,)
    entry["stat_buff"] = {"bonus_attack_damage": bonus_ad}
    entry["detail"] = (
        f"+{bonus_ad:.2f} bonus attack damage = "
        f"{_SPIKED_SHELL_ARMOR_RATIO * 100:g}% of {armor:.1f} armour + "
        f"{_SPIKED_SHELL_MAGIC_RESISTANCE_RATIO * 100:g}% of "
        f"{magic_resistance:.1f} magic resistance; Spiked Shell deals no "
        "damage of its own, and reads the build's resistances rather than "
        "the stance's, since W's bonus armour is a state row rather than "
        "a stat_buff"
    )
    return entry

_spiked_shell.phase = BUFF

PACKET_SHA256 = "e48aa5766d5565b485a6d7fa34421f25d11f56fdcfdec5bb0c0823acc991e0f0"

@ranked_slot
def _defensive_ball_curl(ctx: SlotCtx, ability: dict[str, Any], rank: int) -> dict[str, Any] | None:
    autos = min(max(int(ctx.option("w_thorns_autos")), 0), 30)
    armor = float(ctx.stat("armor") or 0.0)
    magic_resistance = float(ctx.stat("magic_resistance") or 0.0)
    per_auto = (_THORNS_BASE + _THORNS_ARMOR_RATIO * armor + _THORNS_MAGIC_RESISTANCE_RATIO * magic_resistance)
    total = per_auto * autos
    certified = autos <= 1
    entry = damage_entry(
        "Defensive Ball Curl (thorns)",
        rank,
        extract_cooldown(ability, rank),
        total,
        "magic",
        cc_kind="none" if certified else None,
        event_order_certified="single_hit" if certified else None,
    )
    if autos > 1:
        entry["parts"] = (DamagePart("magic", per_auto, count=autos),)
    entry["detail"] = (
        f"thorns: {per_auto:.2f} magic damage per enemy basic attack "
        f"(15 + 10% total armor ({armor:.1f}) + 10% total magic "
        f"resistance ({magic_resistance:.1f})) x {autos} auto(s) that hit "
        "Rammus during the stance; the stance's bonus armor/MR rows are "
        "the defensive buff, not damage"
    )
    return entry

MODULE_CC = {"Q": "immobilize", "W": CC_PER_PART, "E": "taunt", "R": "slow", "P": "none"}

parse_abilities, SLOTS, ASSUMPTIONS, SOURCES, OPTIONS = build_packet_module(
    "Rammus",
    PACKET_SHA256,
    single_hit_slots=frozenset({"Q", "R"}),
    slot_parsers={"W": _defensive_ball_curl, "P": _spiked_shell},
    slot_wrappers={"E": lambda parser: with_control_event(parser, duration_attr="Taunt Duration", scope=ControlScope.ONE_TARGET,)},
    cc_kinds=MODULE_CC,
)

MODULE_COVERAGE = coverage(no_damage="E")
