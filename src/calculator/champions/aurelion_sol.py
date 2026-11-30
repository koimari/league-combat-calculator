from typing import Any

from ..ability_spec import DamagePart
from ..binary_roots import data_value, spell_object
from .aurelion_sol_stardust import (
    _E_EXECUTE_BASE_PCT, _E_EXECUTE_PCT_PER_100_STARDUST, _E_SPELL, _Q_BURST_MAXHP_PCT_PER_STARDUST, _Q_BURSTS_PER_CHANNEL,
    AURELION_SOL_STARDUST_RULE,
)
from .contract_vocabulary import coverage
from .engine import SlotCtx, build_parser
from .module_helpers import delayed_damage, no_damage_slot, ranked_slot
from .shared_option_keys import AURELION_SOL_STARDUST_STACKS
from .slot_cc import CC_PER_PART
from .slot_entries import damage_entry
from .slot_extract import ability_name, extract_cooldown, extract_named, extract_value
from .slotlib import by_option

_Q_CHANNEL_SECONDS = data_value(spell_object("Aurelion Sol", "AurelionSolQ"), "MaxChannelDuration")

_Q_CANCEL_LOCKOUT = 0.25
_RANK5_CHANNEL_CAP = 160.0

_R_FALLING_STAR_SECONDS = 1.25
_R_SKIES_DESCEND_SECONDS = 2.0

def _w_beam_modifier(ctx: SlotCtx) -> float:
    if not ctx.option("w_active"):
        return 1.0
    w_ability = ctx.ability("W")
    w_rank = ctx.rank_for("W")
    if w_ability is None or w_rank < 1:
        return 1.0
    modifier = extract_value(w_ability, "Breath of Light Flat Damage Modifier", w_rank, 0)
    if modifier <= 0:
        raise ValueError(
            "Aurelion Sol W: 'Breath of Light Flat Damage Modifier' is "
            "missing from the ability JSON — cannot scale Q's beam damage"
        )
    return modifier / 100.0

_Q_TICKS_PER_SECOND = 8
_Q_TICK_INTERVAL = 1.0 / _Q_TICKS_PER_SECOND

@ranked_slot
def _breath_of_light(ctx: SlotCtx, ability: dict[str, Any], rank: int) -> dict[str, Any] | None:

    ap = ctx.stat("ability_power")
    beam_per_second = _beam_per_second(ctx, ability, rank, ap)
    per_burst = _burst_damage(ctx, ability, rank, ap)

    seconds, bursts, cooldown = _channel_window(ctx, ability, rank)
    ticks = round(seconds / _Q_TICK_INTERVAL)
    per_tick = beam_per_second * _Q_TICK_INTERVAL
    total = per_tick * ticks + per_burst * bursts
    parts = [
        DamagePart("magic", per_tick, count=ticks, time_offset=_Q_TICK_INTERVAL, hit_interval=_Q_TICK_INTERVAL,),
        DamagePart("magic", per_burst, count=bursts, time_offset=1.0, hit_interval=1.0,),
    ]

    secondary_part = _secondary_beam_part(ctx, ability, rank, ap, ticks=ticks)
    if secondary_part is not None:
        parts.insert(0, secondary_part)
        total += _secondary_beam_per_second(ctx, ability, rank, ap) * seconds

    entry = damage_entry(ability_name(ability), rank, cooldown, total, "magic")
    entry["parts"] = tuple(parts)
    entry["detail"] = (f"{ticks} sourced beam tick(s) at 0.125s intervals; {bursts} burst(s) " f"at each full second.")
    if secondary_part is not None:
        entry["detail"] += (
            " secondary target(s) take the sourced 50%-strength beam "
            f"({_secondary_beam_per_second(ctx, ability, rank, ap):g}/s total, "
            "W-modified)"
        )
    return entry

def _channel_window(ctx: SlotCtx, ability: dict[str, Any], rank: int) -> tuple[float, int, float]:
    fight_seconds = ctx.options.get("fight_duration_seconds")
    if fight_seconds is not None:
        seconds = float(fight_seconds)
        if seconds <= _Q_CANCEL_LOCKOUT:
            return 0.0, 0, extract_cooldown(ability, rank)
        if rank >= 5 and seconds > _RANK5_CHANNEL_CAP:
            seconds = _RANK5_CHANNEL_CAP
        return seconds, int(seconds), 999.0
    return _Q_CHANNEL_SECONDS, _Q_BURSTS_PER_CHANNEL, extract_cooldown(ability, rank)

def _beam_per_second(ctx: SlotCtx, ability: dict[str, Any], rank: int, ap: float) -> float:
    return (
        extract_value(ability, "Magic Damage per Second", rank, 0)
        * _w_beam_modifier(ctx)
        + ap * extract_value(ability, "Magic Damage per Second", rank, 1) / 100.0
    )

def _burst_damage(ctx: SlotCtx, ability: dict[str, Any], rank: int, ap: float) -> float:
    stacks = float(ctx.option(AURELION_SOL_STARDUST_STACKS))
    max_hp = ctx.target_stat("target_max_health")
    return (
        extract_value(ability, "Bonus Magic Damage", rank, 0)
        + ap * extract_value(ability, "Bonus Magic Damage", rank, 1) / 100.0
        + (_Q_BURST_MAXHP_PCT_PER_STARDUST * stacks / 100.0) * max_hp
    )

def _secondary_beam_part(ctx: SlotCtx, ability: dict[str, Any], rank: int, ap: float, *, ticks: int) -> DamagePart | None:
    per_second = _secondary_beam_per_second(ctx, ability, rank, ap)
    if per_second <= 0.0:
        return None
    return DamagePart("magic", per_second * _Q_TICK_INTERVAL, count=ticks, time_offset=_Q_TICK_INTERVAL, hit_interval=_Q_TICK_INTERVAL,)

def _secondary_beam_per_second(ctx: SlotCtx, ability: dict[str, Any], rank: int, ap: float) -> float:
    secondary_targets = min(max(int(ctx.option("q_secondary_targets")), 0), 5)
    if not secondary_targets:
        return 0.0
    return (
        extract_value(ability, "Secondary Magic Damage per Second", rank, 0)
        * _w_beam_modifier(ctx)
        + ap
        * extract_value(ability, "Secondary Magic Damage per Second", rank, 1)
        / 100.0
    ) * secondary_targets

_E_TICKS = 20
_E_DURATION = data_value(_E_SPELL, "Duration")
_E_TICK_INTERVAL = _E_DURATION / _E_TICKS

@ranked_slot
def _singularity(ctx: SlotCtx, ability: dict[str, Any], rank: int) -> dict[str, Any] | None:

    total = extract_named(ability, "Total Magic Damage", rank, ctx.stats, ctx.target)
    entry = damage_entry(ability_name(ability), rank, extract_cooldown(ability, rank), total, "magic",)
    entry["parts"] = (DamagePart("magic", total / _E_TICKS, count=_E_TICKS, time_offset=_E_TICK_INTERVAL, hit_interval=_E_TICK_INTERVAL,),)
    entry["dot_duration"] = _E_DURATION

    stacks = float(ctx.option(AURELION_SOL_STARDUST_STACKS))
    threshold_pct = _E_EXECUTE_BASE_PCT + _E_EXECUTE_PCT_PER_100_STARDUST * (stacks / 100.0)
    detail = f"Executes below {threshold_pct:.1f}% max HP"
    max_hp = ctx.target_stat("target_max_health")
    if max_hp > 0:
        detail += f" ({threshold_pct / 100.0 * max_hp:.0f} HP)"
    entry["detail"] = detail
    return entry

_cosmic_creator = no_damage_slot(
    "Cosmic Creator grants Aurelion Sol permanent Stardust stacks "
    "from his damaging abilities; the cached entry's own leveling "
    "is empty (data/champions.json AurelionSol P) and the game "
    "binary's passive spell record carries no damage-type field "
    "(data/bin/characters/aurelionsol.bin.json, "
    "AurelionSolPassiveAbility) — its only mSpellCalculations "
    "(QPassiveScaling, EPassiveScalingExecute) are the shared "
    "scaling formulas Q's burst and E's execute threshold already "
    "read via stardust_stacks. P itself prices nothing."
)

_astral_flight = no_damage_slot(
    "Astral Flight is a damage-less dash; its only cached "
    "leveling row is the 'Breath of Light Flat Damage Modifier' "
    "(108-112%) already consumed as Q's beam multiplier "
    "(_w_beam_modifier, gated by w_active) — no damage attribute "
    "belongs to W itself. Corroborated by the game binary "
    "(AurelionSolWAbility): its mSpellCalculations are DashSpeed "
    "and dash-speed/level-interpolation helpers only."
)

SLOTS = {
    "P": _cosmic_creator,
    "Q": _breath_of_light,
    "W": _astral_flight,
    "E": _singularity,
    "R": by_option(
        "r_empowered",
        {
            False: delayed_damage(delay=_R_FALLING_STAR_SECONDS, attr="Magic Damage", dmg_type="magic", cc_kind="stun",),
            True: delayed_damage(
                delay=_R_SKIES_DESCEND_SECONDS,
                attr="Empowered Magic Damage",
                dmg_type="magic",
                source=("R", 1),
                cooldown_from=("R", 0),
                cc_kind="knockup",
            ),
        },
        default=False,
    ),
}

MODULE_CC = {"Q": "none", "E": "none", "R": CC_PER_PART, "P": "none", "W": "none"}

parse_abilities = build_parser(SLOTS, "Aurelion Sol", cc_kinds=MODULE_CC)

MODULE_COVERAGE = coverage(no_damage="PW")
