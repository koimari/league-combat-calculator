from typing import Any

from .. import healing_helpers as _healing
from ..ability_spec import DamagePart
from ..binary_roots import data_value, spell_object
from .armed_procs import cached_stack_terms
from .contract_vocabulary import coverage
from .engine import SlotCtx
from .healing_contract import SelfHealCtx, self_healing_rule
from .inputs import champion_stat
from .module_helpers import ability_slot
from .packet_module import build_packet_module
from .shared_option_keys import PASSIVE_PROCS_OPTION
from .slot_extract import ability_name, find_named_leveling, sum_modifiers

_P_BLEED_TICKS = 16
_TALON_PASSIVE_SPELL = spell_object("Talon", "TalonPassive")
_P_BLEED_BONUS_AD_RATIO = data_value(_TALON_PASSIVE_SPELL, "BonusADRatio")
_P_BLEED_DURATION = data_value(_TALON_PASSIVE_SPELL, "BleedDuration")
_P_BLEED_TICK_INTERVAL = 0.125

@ability_slot()
def _blades_end(ctx: SlotCtx, ability: dict[str, Any]) -> dict[str, Any] | None:
    if ctx.option("auto_attacks_only"):
        return None
    count = max(0, int(ctx.option(PASSIVE_PROCS_OPTION)))
    requested = ctx.options.get(PASSIVE_PROCS_OPTION) is not None
    if count <= 0 and requested:
        return None

    stack_seconds, max_stacks = cached_stack_terms(ability, owner="Talon P")
    total_leveling = find_named_leveling(ability, "Per-Level Scaling", 0)
    tick_leveling = find_named_leveling(ability, "Per-Level Scaling", 1)
    if total_leveling is None or tick_leveling is None:
        return None

    per_tick = sum_modifiers(tick_leveling, ctx.level, ctx.stats, ctx.target)
    per_tick += (_P_BLEED_BONUS_AD_RATIO / _P_BLEED_TICKS * ctx.stat("bonus_attack_damage"))
    total = per_tick * _P_BLEED_TICKS
    return {
        "name": ability_name(ability),
        "rank": ctx.level,
        "cooldown": 0.0,
        "damage_type": "physical",
        "total_raw": total * count,
        "parts": (DamagePart("physical", per_tick, count=_P_BLEED_TICKS),),
        "proc_count": count,
        "armed_procs": {
            "arming_slots": (),
            "max_stacks": max_stacks,
            "hits_required": max_stacks,
            "stacks_from_ability_hits": True,
            "consumed_by_swing": True,
            "stack_seconds": stack_seconds,
            "armed_at_start": False,
            "requested": requested,
        },
        "dot_duration": _P_BLEED_DURATION,
        "dot_tick_interval": _P_BLEED_TICK_INTERVAL,
        "event_phase": "effect",
        "damage_events": [
            {
                "time": float(ctx.option("fight_duration_seconds") or 0.0),
                "damage_type": "physical",
                "damage": total,
                "event_precision": "phase_order",
            }
            for _ in range(count)
        ],
        "detail": (
            f"{count} 3-stack consume(s): per-tick x{_P_BLEED_TICKS} == "
            f"the wiki total bleed ({sum_modifiers(total_leveling, ctx.level):g} "
            f"+ 210% bonus AD at level {ctx.level}) over "
            f"{_P_BLEED_DURATION:g}s"
        ),
    }

PACKET_SHA256 = "7a3d30a61866ada61c6491cf4aecec11630184dd05c83eba0b177309e54647fb"

MODULE_CC = {"Q": "none", "W": "slow", "R": "none", "P": "none", "E": "none"}

parse_abilities, SLOTS, ASSUMPTIONS, SOURCES, OPTIONS = build_packet_module(
    "Talon",
    PACKET_SHA256,
    single_hit_slots=frozenset({"Q", "W", "R"}),
    slot_parsers={"P": _blades_end},
    cc_kinds=MODULE_CC,
)

MODULE_COVERAGE = coverage(no_damage="E")

def derive_self_healing(ctx: SelfHealCtx) -> list[dict[str, Any]]:
    healing = []
    level = max(1, int(champion_stat(ctx.champion_stats, "level")))
    heal = _healing.leveling_value(_healing.ability_json(ctx.champion_data, "Q"), "Heal", level)
    for payment in ctx.payments(_healing.HealAnchor.CAST, "Q"):
        event = payment.event
        _healing.heal_from_damage(healing, event, heal, "Noxian Diplomacy")
    return healing

SELF_HEALING_RULE = self_healing_rule("Talon")(derive_self_healing)
