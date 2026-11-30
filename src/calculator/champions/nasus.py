from typing import Any

from ..ability_atoms import ability_payload
from ..ability_spec import DamagePart
from ..binary_roots import data_value, spell_object
from ..control_spec import ControlScope
from ..damage_event_row import event_damage as _row_damage
from ..healing_helpers import HealAnchor, heal_from_damage
from .contract_vocabulary import coverage
from .engine import SlotCtx, build_parser
from .healing_contract import SelfHealCtx, self_healing_rule
from .inputs import champion_stat
from .module_helpers import ability_slot, ranked_slot
from .shared_mechanics import innate_zero_row, ticked_channel
from .slot_control import with_control_event
from .slot_entries import damage_entry
from .slot_extract import ability_name, extract_cooldown, extract_named

_NASUS_R_SPELL = spell_object("Nasus", "NasusR")
_NASUS_E_SPELL = spell_object("Nasus", "NasusE")
_R_Q_COOLDOWN_MULTIPLIER = data_value(_NASUS_R_SPELL, "QCDR")
_E_INITIAL_DELAY = 0.264
_E_TICKS = 10
_E_TICK_INTERVAL = 0.5
_E_DOT_DURATION = data_value(_NASUS_E_SPELL, "Duration")
_R_TICK_INTERVAL = data_value(_NASUS_R_SPELL, "TickRate")
_R_DOT_DURATION = data_value(_NASUS_R_SPELL, "Duration")
_R_TICKS = int(_R_DOT_DURATION / _R_TICK_INTERVAL)

@ranked_slot
def _siphoning_strike(ctx: SlotCtx, ability: dict[str, Any], rank: int) -> dict[str, Any] | None:

    stacks = max(0, int(ctx.option("q_stacks")))
    bonus = (extract_named(ability, "Bonus Physical Damage", rank, ctx.stats, ctx.target) + stacks)
    entry = damage_entry(
        ability_name(ability),
        rank,
        extract_cooldown(ability, rank),
        bonus,
        "physical",
        event_order_certified="single_hit",
    )
    if ctx.rank_for("R") >= 1 and ctx.option("r_q_cooldown_halved"):
        entry["cooldown"] *= _R_Q_COOLDOWN_MULTIPLIER
    entry["parts"] = (DamagePart("physical", bonus),)
    entry["empowers_next_auto"] = True
    entry["detail"] = (
        f"flat {bonus - stacks:.2f} + {stacks} permanent Siphoning Strike "
        f"stack(s); Q cooldown halved during Fury of the Sands"
    )
    return entry

@ranked_slot
def _spirit_fire(ctx: SlotCtx, ability: dict[str, Any], rank: int) -> dict[str, Any] | None:

    initial = extract_named(ability, "Magic Damage", rank, ctx.stats, ctx.target)
    per_tick = extract_named(ability, "Magic Damage Per Tick", rank, ctx.stats, ctx.target)
    total = initial + per_tick * _E_TICKS
    entry = damage_entry(ability_name(ability), rank, extract_cooldown(ability, rank), total, "magic",)
    entry["parts"] = (
        DamagePart("magic", initial, time_offset=_E_INITIAL_DELAY),
        DamagePart("magic", per_tick, count=_E_TICKS, time_offset=_E_INITIAL_DELAY + _E_TICK_INTERVAL, hit_interval=_E_TICK_INTERVAL,),
    )
    entry["dot_duration"] = _E_DOT_DURATION
    entry["detail"] = (
        f"initial hit + {_E_TICKS} sourced {_E_TICK_INTERVAL:g}s-interval "
        f"ticks (Magic Damage Per Tick x{_E_TICKS} = Spirit Fire total)"
    )
    return entry

@ranked_slot
def _fury_of_the_sands(ctx: SlotCtx, ability: dict[str, Any], rank: int) -> dict[str, Any] | None:

    return ticked_channel(
        ctx,
        ability,
        rank,
        attr="Magic Damage Per Tick",
        dmg_type="magic",
        ticks=_R_TICKS,
        interval=_R_TICK_INTERVAL,
        dot_duration=_R_DOT_DURATION,
        detail=(
            f"{_R_TICKS} sourced {_R_TICK_INTERVAL:g}s-interval ticks "
            f"(Magic Damage Per Tick x{_R_TICKS} = Fury of the Sands total)"
        ),
    )

def _soul_eater(ctx: SlotCtx) -> dict[str, Any] | None:
    return innate_zero_row(
        ctx,
        detail=(
            "Innate lifesteal: heals for 12% / 18% / 24% (based on level; "
            "game-file breakpoints 7/13) of the post-mitigation physical "
            "basic-attack/on-hit damage dealt — authored by the Soul Eater "
            "heal rule (HEALING_RULE_CHAMPIONS), no enemy damage."
        ),
        dmg_type="physical",
    )

@ability_slot()
def _wither(ctx: SlotCtx, ability: dict[str, Any]) -> dict[str, Any] | None:
    return damage_entry(
        ability_name(ability),
        ctx.rank_for(),
        extract_cooldown(ability, ctx.rank_for()),
        0.0,
        "magic",
        parts=(),
        detail="Slow and attack-speed cripple: CC only, no damage.",
    )

SLOTS = {
    "Q": _siphoning_strike,
    "W": with_control_event(_wither, duration_source="active", magnitude_attr="Maximum Slow", scope=ControlScope.ONE_TARGET,),
    "E": _spirit_fire,
    "R": _fury_of_the_sands,
    "P": _soul_eater,
}

MODULE_CC = {"Q": "none", "W": "slow", "E": "none", "R": "none", "P": "none"}

parse_abilities = build_parser(SLOTS, "Nasus", cc_kinds=MODULE_CC)

MODULE_COVERAGE = coverage(no_damage="W")
COVERAGE_CHANNELS = {"P": ("self_healing_rule",)}

_SOUL_EATER_BREAKPOINTS = ((13, 0.24), (7, 0.18), (1, 0.12))

def derive_self_healing(ctx: SelfHealCtx) -> list[dict[str, Any]]:
    healing: list[dict[str, Any]] = []
    level = max(1, int(champion_stat(ctx.champion_stats, "level")))
    ratio = next(share for threshold, share in _SOUL_EATER_BREAKPOINTS if level >= threshold)
    empowered = bool(ability_payload(ctx.ability_damages, "Q").get("empowers_next_auto"))

    def is_swing(source: str) -> bool:
        if source == "auto_attacks" or source.startswith("on_hit_"):
            return True
        return empowered and source == "Q"

    for payment in ctx.payments(HealAnchor.DAMAGING_HIT, is_swing):
        event = payment.event
        if event.get("damage_type") != "physical":
            continue
        amount = max(0.0, _row_damage(event)) * ratio
        heal_from_damage(healing, event, amount, "Soul Eater")
    return healing

SELF_HEALING_RULE = self_healing_rule("Nasus")(derive_self_healing)
