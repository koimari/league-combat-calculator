import re
from typing import Any

from .. import healing_helpers as _healing
from ..ability_atoms import ability_field, ability_payload
from ..ability_prose import CachedSentence
from ..binary_roots import data_value, spell_object
from ..damage_event_row import event_damage as _row_damage
from ..damage_event_row import event_time as _row_time
from .engine import BUFF, SlotCtx, SlotParser, build_parser
from .healing_contract import SelfHealCtx, self_healing_rule
from .inputs import champion_stat
from .module_helpers import ability_slot, delayed
from .shared_mechanics import per_level_row
from .shared_option_keys import PASSIVE_PROCS_OPTION
from .slot_entries import attach_self_shield
from .slot_extract import extract_cast_time, find_named_leveling, sum_modifiers
from .slotlib import by_option, proc_damage, simple_damage, stat_buff

_REPUDIATION_SHIELD_DURATION_SECONDS = data_value(spell_object("Ambessa", "AmbessaW"), "Shield_Duration")

_PASSIVE_BONUS_AD = CachedSentence(
    re.compile(r"\(\+\s*(?P<value>\d+(?:\.\d+)?)%\s+bonus\s+AD\)"),
    missing=("Ambessa P (Drakehound's Step): the cached innate no longer states " "the proc's bonus-AD ratio ('(+ N% bonus AD)')"),
)
_PASSIVE_ENERGY_RESTORE = CachedSentence(
    re.compile(
        r"restore\s+(?P<values>\d+(?:\.\d+)?\s*/\s*\d+(?:\.\d+)?\s*/\s*"
        r"\d+(?:\.\d+)?)\s*\(based on level\)\s*energy",
        re.IGNORECASE,
    ),
    missing="Ambessa passive energy restoration is unavailable",
)

def _repudiation(ctx: SlotCtx) -> dict[str, Any] | None:
    entry = _packet_w(ctx)
    rank = int(entry.get("rank", 0) or 0) if entry is not None else 0
    if entry is None or rank < 1:
        return entry
    shield = per_level_row(ctx, "Shield", champion="Ambessa")
    entry["event_order_certified"] = "single_hit"
    return attach_self_shield(
        entry,
        amount=shield,
        duration=_REPUDIATION_SHIELD_DURATION_SECONDS,
        source=entry.get("name", "Repudiation"),
        detail=(f"W also shields Ambessa for {shield:g} for " f"{_REPUDIATION_SHIELD_DURATION_SECONDS:g}s (self)"),
    )

def _parse_passive_damage(
    passive: dict[str, Any],
    level: int,
    champion_stats: dict[str, float] | None = None,
    total_ability_power: float = 0.0,
) -> float:
    stats_context = dict(champion_stats) if champion_stats else {}
    stats_context["ability_power"] = total_ability_power

    leveling = find_named_leveling(passive, "Per-Level Scaling")
    if leveling is None:
        return 0.0

    damage = sum_modifiers(leveling, level, stats_context)
    modifiers = leveling.get("modifiers", [])
    if len(modifiers) > 1:
        return damage

    ratio = _PASSIVE_BONUS_AD.value(passive) / 100.0
    return damage + ratio * champion_stat(stats_context, "bonus_attack_damage")

def _drakehounds_step_damage(ctx: SlotCtx, ability: dict[str, Any]) -> float:
    return _parse_passive_damage(ability, ctx.level, ctx.stats, ctx.stat("ability_power"))

_MAXIM_STACK = CachedSentence(
    re.compile(
        r"generates a stack of Medarda Maxim[^.]*?for (?P<seconds>\d+(?:\.\d+)?) "
        r"seconds[^.]*?stacking up to (?P<stacks>\d+) times"
    ),
    missing=(
        "Ambessa P: the cached innate no longer states the Medarda Maxim "
        "stack life and cap ('for N seconds ... stacking up to N times')"
    ),
)

def _maxim_stack_terms(ability: dict[str, Any] | None) -> tuple[float, int]:
    return _MAXIM_STACK.stack_terms(ability or {})

def _drakehounds_step(ctx: SlotCtx) -> dict[str, Any] | None:
    entry = proc_damage(_drakehounds_step_damage, "physical")(ctx)
    if entry is None:
        return None
    entry["requires_auto_timeline_coupling"] = True
    entry["event_order_certified"] = "auto_stack_proc"
    entry["auto_stack_every"] = 1
    stack_seconds, max_stacks = _maxim_stack_terms(ctx.ability())
    entry["armed_procs"] = {
        "arming_slots": ("Q", "Q2", "W", "E", "R"),
        "max_stacks": max_stacks,
        "per_cast": 1,
        "stack_seconds": stack_seconds,
        "armed_at_start": False,
        "requested": ctx.options.get(PASSIVE_PROCS_OPTION) is not None,
    }
    values = _PASSIVE_ENERGY_RESTORE.level_values(ctx.ability() or {})
    index = 0 if ctx.level < 7 else 1 if ctx.level < 13 else 2
    entry["resource_restore_per_proc"] = values[index]
    return entry

def _q_cast(index: int) -> SlotParser:
    return by_option(
        "sweetspot",
        {
            True: simple_damage(
                attr="Increased Physical Damage",
                dmg_type="physical",
                source=("Q", index),
                cooldown_from=("Q", 0),
                event_order_certified="single_hit",
            ),
            False: simple_damage(
                attr="Physical Damage",
                dmg_type="physical",
                source=("Q", index),
                cooldown_from=("Q", 0),
                event_order_certified="single_hit",
            ),
        },
        default=True,
    )

_q2_damage = _q_cast(1)

def _sundering_slam(ctx: SlotCtx) -> dict[str, Any] | None:
    entry = _q2_damage(ctx)
    if entry is None:
        return None
    entry["recast_of"] = "Q"
    return entry

_R_SUPPRESSION_S = 0.75

_r_stat_buff = stat_buff("Armor Penetration", "armor_penetration_percent", damage_attr="Physical Damage",)

@ability_slot()
def _public_execution(ctx: SlotCtx, ability: dict[str, Any]) -> dict[str, Any] | None:
    landing = extract_cast_time(ability) + _R_SUPPRESSION_S
    return delayed(_r_stat_buff, delay=landing)(ctx)

_public_execution.phase = BUFF

SLOTS = {
    "R": _public_execution,
    "Q": _q_cast(0),
    "Q2": _sundering_slam,
    "W": simple_damage(attr="Increased Physical Damage", dmg_type="physical"),
    "E": simple_damage(attr="Total Physical Damage", dmg_type="physical"),
    "P": _drakehounds_step,
}

SLOTS = dict(SLOTS)
_packet_w = SLOTS["W"]
SLOTS["W"] = _repudiation
MODULE_CC = {"Q": "none", "Q2": "none", "W": "none", "R": "stun", "P": "none", "E": "slow"}

parse_abilities = build_parser(SLOTS, "Ambessa", cc_kinds=MODULE_CC)

def derive_self_healing(ctx: SelfHealCtx) -> list[dict[str, Any]]:
    healing = []
    r_rank = int(ability_field(ability_payload(ctx.ability_damages, "R"), "rank"))
    ratio = _healing.leveling_value(_healing.ability_json(ctx.champion_data, "R"), "Healing Percentage", r_rank)
    if ratio > 0:
        for payment in ctx.payments(_healing.HealAnchor.DAMAGING_HIT, lambda source: source in {"Q", "Q2", "W", "E", "R"},):
            event = payment.event
            amount = max(0.0, _row_damage(event)) * ratio / 100.0
            if amount > 0:
                healing.append(
                    {
                        "time": _row_time(event),
                        "amount": amount,
                        "source": "Public Execution",
                        "kind": "champion_passive",
                        **_healing.trigger_fields(event),
                    }
                )
    return healing

SELF_HEALING_RULE = self_healing_rule("Ambessa")(derive_self_healing)
