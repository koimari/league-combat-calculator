from typing import Any

from .. import healing_helpers as _healing
from ..ability_spec import DamagePart
from ..binary_roots import data_value, spell_object
from ..cast_event_row import cast_time as _row_cast_time
from .contract_vocabulary import coverage
from .engine import BUFF, SlotCtx, build_parser
from .healing_contract import SelfHealCtx, self_healing_rule
from .inputs import champion_stat
from .module_helpers import ranked_slot
from .shared_mechanics import capped_option
from .slot_entries import damage_entry
from .slot_extract import ability_name, extract_cooldown, extract_named, extract_value
from .slotlib import stat_buff

_MUNDO_W_SPELL = spell_object("Dr. Mundo", "DrMundoW")
W_CHARGE_TICKS = 12
W_DURATION = data_value(_MUNDO_W_SPELL, "Duration")
W_TICK_INTERVAL = 0.25
W_DETONATION_TIME = data_value(_MUNDO_W_SPELL, "Duration")

_MUNDO_E_SPELL = spell_object("Dr. Mundo", "DrMundoE")
_MUNDO_R_SPELL = spell_object("Dr. Mundo", "DrMundoR")
E_MAX_DAMAGE_AMP = 0.4
E_MAX_AMP_MISSING_HEALTH_PERCENT = (data_value(_MUNDO_E_SPELL, "MaxMissingHealthThreshold") * 100.0)

R_NEARBY_CHAMPION_BONUS = data_value(_MUNDO_R_SPELL, "BonusPerNearbyChampion")
R_NEARBY_BONUS_RANK = 3
R_MAX_NEARBY_CHAMPIONS = 4

_DEFAULT_MISSING_HEALTH_PERCENT = 30
_DEFAULT_NEARBY_CHAMPIONS = 0

def _missing_health_fraction(ctx: SlotCtx) -> float:
    percent = float(ctx.options.get("mundo_missing_health_percent", _DEFAULT_MISSING_HEALTH_PERCENT))
    return min(max(percent, 0.0), 100.0) / 100.0

def _nearby_champions(ctx: SlotCtx) -> int:
    return capped_option(ctx, "r_nearby_champions", R_MAX_NEARBY_CHAMPIONS)

@ranked_slot
def _maximum_dosage(ctx: SlotCtx, ability: dict[str, Any], rank: int) -> dict[str, Any] | None:

    percent = extract_value(ability, "Increased Base Health", rank) / 100.0
    if rank >= R_NEARBY_BONUS_RANK:
        percent *= 1.0 + R_NEARBY_CHAMPION_BONUS * _nearby_champions(ctx)

    max_health = ctx.stat("health")
    grant = percent * max_health * _missing_health_fraction(ctx)
    ctx.stats["health"] = max_health + grant
    ctx.stats["base_health"] = ctx.stat("base_health") + grant

    entry = damage_entry(ability_name(ability), rank, extract_cooldown(ability, rank), 0.0, "physical",)
    entry["stat_buff"] = {"base_health": grant}
    return entry

_maximum_dosage.phase = BUFF

_passive_bonus_ad = stat_buff(
    attr="Bonus Attack Damage",
    stat="bonus_attack_damage",
    mode="percent_of",
    percent_of="health",
    apply_to=("bonus_attack_damage", "attack_damage"),
)

def _damage_amp(ctx: SlotCtx) -> float:
    missing_percent = _missing_health_fraction(ctx) * 100.0
    ramp = min(missing_percent / E_MAX_AMP_MISSING_HEALTH_PERCENT, 1.0)
    return 1.0 + E_MAX_DAMAGE_AMP * ramp

def _blunt_force_trauma(ctx: SlotCtx) -> dict[str, Any] | None:
    entry = _passive_bonus_ad(ctx)
    if entry is None:
        return None
    ability = ctx.ability()
    if ability is None:
        return None

    bonus = extract_named(ability, "Minimum Bonus Physical Damage", entry["rank"], ctx.stats, ctx.target,)
    total = bonus * _damage_amp(ctx)
    entry["total_raw"] = total
    entry["parts"] = (DamagePart("physical", total),)
    entry["event_order_certified"] = "single_hit"
    if ctx.option("e_reset_throughput") is True:
        entry["empowers_next_auto"] = {"hits": 1, "attack_speed": float("inf")}
    else:
        entry["empowers_next_auto"] = True
    return entry

_blunt_force_trauma.phase = BUFF

@ranked_slot
def _infected_bonesaw(ctx: SlotCtx, ability: dict[str, Any], rank: int) -> dict[str, Any] | None:

    percent = extract_value(ability, "Magic Damage", rank) / 100.0
    minimum = extract_value(ability, "Minimum Damage", rank)
    target_max = float(ctx.target_stat("target_max_health"))

    def current_health_damage(missing_ratio: float, live_target_max_health: float | None = None,) -> float:
        live_max = (target_max if live_target_max_health is None else live_target_max_health)
        current = max(0.0, live_max * (1.0 - missing_ratio))
        return max(percent * current, minimum)

    entry = damage_entry(ability_name(ability), rank, extract_cooldown(ability, rank), max(percent * target_max, minimum), "magic",)
    entry["parts"] = (DamagePart("magic", hp_scaled_damage=current_health_damage, time_offset=0.0),)
    entry["target_max_health_sensitive"] = True
    entry["detail"] = "Current-health damage with rank-scaled minimum floor"
    return entry

@ranked_slot
def _heart_zapper(ctx: SlotCtx, ability: dict[str, Any], rank: int) -> dict[str, Any] | None:

    per_tick = extract_named(ability, "Magic Damage per Tick", rank, ctx.stats, ctx.target)
    detonation = extract_named(ability, "Magic Damage", rank, ctx.stats, ctx.target)

    entry = damage_entry(ability_name(ability), rank, extract_cooldown(ability, rank), per_tick * W_CHARGE_TICKS + detonation, "magic",)
    entry["parts"] = (
        DamagePart("magic", per_tick, count=W_CHARGE_TICKS, time_offset=W_TICK_INTERVAL, hit_interval=W_TICK_INTERVAL,),
        DamagePart("magic", detonation, time_offset=W_DETONATION_TIME),
    )
    entry["dot_duration"] = W_DURATION
    return entry

SLOTS = {"R": _maximum_dosage, "E": _blunt_force_trauma, "Q": _infected_bonesaw, "W": _heart_zapper}

MODULE_CC = {"Q": "slow", "W": "none", "E": "none", "R": "none"}

parse_abilities = build_parser(SLOTS, "Dr. Mundo", cc_kinds=MODULE_CC)

MODULE_COVERAGE = coverage()
COVERAGE_CHANNELS = {"P": ("self_healing_rule",)}

def derive_self_healing(ctx: SelfHealCtx) -> list[dict[str, Any]]:
    healing = []
    r = _healing.ability_json(ctx.champion_data, "R")
    r_rank = _healing.parsed_rank(ctx.ability_damages, "R")
    per_tick = extract_named(r, "Health Regenerated per 0.5 Seconds", r_rank, ctx.champion_stats, {})
    duration = max(0.0, float(ctx.fight_duration_seconds or 0.0))
    if per_tick > 0.0 and duration > 0.0:
        for cast in ctx.cast_timeline or []:
            if cast.get("slot") != "R":
                continue
            start = _row_cast_time(cast) + 0.5
            end = min(duration, start - 0.5 + 10.0)
            tick = start
            while tick <= end + 1e-9:
                healing.append(
                    {"time": tick, "amount": float(per_tick), "source": "Maximum Dosage", "kind": "champion_ability", "actor_wide": True}
                )
                tick += 0.5

    level = int(champion_stat(ctx.champion_stats, "level"))
    regen_percent = extract_value(_healing.ability_json(ctx.champion_data, "P"), "Max Health Damage", level, level=level, occurrence=1,)
    per_half_second = (regen_percent / 100.0 * champion_stat(ctx.champion_stats, "health"))
    if per_half_second > 0.0 and duration > 0.0:
        tick = 0.5
        while tick <= duration + 1e-9:
            healing.append(
                {"time": tick, "amount": per_half_second, "source": "Goes Where He Pleases", "kind": "champion_passive", "actor_wide": True}
            )
            tick += 0.5
    return healing

SELF_HEALING_RULE = self_healing_rule("Dr. Mundo")(derive_self_healing)
