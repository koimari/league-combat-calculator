from typing import Any

from .. import healing_helpers as _healing
from ..ability_spec import DamagePart
from ..binary_roots import calculation_coefficient, data_value, spell_object
from .engine import BUFF, SlotCtx
from .healing_contract import SelfHealCtx, self_healing_rule
from .module_helpers import ability_slot, ranked_slot
from .packet_module import build_packet_module
from .slot_entries import attach_self_shield, damage_entry
from .slot_extract import (ability_name, extract_cast_time, extract_cooldown, extract_named,)

PACKET_SHA256 = "29b4dc9dac0b65fb99cbe14df3e85aebbb307f341cae112415f1b9504c9f3cce"

_R_IMPACT_SECONDS = 1.0

_VOLIBEAR_P_SPELL = spell_object("Volibear", "VolibearP")
_RELENTLESS_STORM_MAX_STACKS = int(data_value(_VOLIBEAR_P_SPELL, "BounceCounterMax"))
_STORM_AS_PER_STACK = data_value(_VOLIBEAR_P_SPELL, "PAttackSpeed") * 100.0
_STORM_AS_PER_100_AP = (calculation_coefficient(_VOLIBEAR_P_SPELL, "AttackSpeedCalc") * 10000.0)
_STORM_STACK_SECONDS = data_value(_VOLIBEAR_P_SPELL, "BuffDuration")
_VOLIBEAR_W_SPELL = spell_object("Volibear", "VolibearW")
_WOUNDED_BONUS_BASE = data_value(_VOLIBEAR_W_SPELL, "W2DamageMultiplier") - 1.0
_WOUNDED_BONUS_PER_100_BONUS_AD = (data_value(_VOLIBEAR_W_SPELL, "W2BonusADDamageMultiplier") * 100.0)
_VOLIBEAR_E_SPELL = spell_object("Volibear", "VolibearE")
_SKY_SPLITTER_SHIELD_MAX_HP_RATIO = data_value(_VOLIBEAR_E_SPELL, "ShieldAmount")
_SKY_SPLITTER_SHIELD_AP_RATIO = data_value(_VOLIBEAR_E_SPELL, "ShieldAPRatio")
_SKY_SPLITTER_SHIELD_DURATION_SECONDS = data_value(_VOLIBEAR_E_SPELL, "ShieldDuration")

@ability_slot()
def _relentless_storm(ctx: SlotCtx, ability: dict[str, Any]) -> dict[str, Any] | None:
    requested = ctx.options.get("relentless_storm_stacks")
    ap = ctx.stat("ability_power")
    per_stack = _STORM_AS_PER_STACK + _STORM_AS_PER_100_AP * ap / 100.0
    per_hit = extract_named(ability, "Bonus Magic Damage", ctx.level, ctx.stats, ctx.target)
    claws = {"name": "Lightning Claws (on-hit)", "damage_per_hit": per_hit, "damage_type": "magic"}
    entry: dict[str, Any] = {"name": ability_name(ability), "rank": ctx.level, "damage_type": "magic", "total_raw": 0.0, "parts": ()}
    if requested is None:
        entry["swing_ramp"] = {
            "per_stack": per_stack / 100.0,
            "max_stacks": _RELENTLESS_STORM_MAX_STACKS,
            "stack_duration": _STORM_STACK_SECONDS,
            "stacks_from_swings": True,
            "stacks_from_ability_casts": True,
        }
        entry["armed_procs"] = {
            "arming_slots": (),
            "max_stacks": _RELENTLESS_STORM_MAX_STACKS,
            "hits_required": _RELENTLESS_STORM_MAX_STACKS,
            "stacks_from_swings": True,
            "stacks_from_ability_hits": True,
            "stack_seconds": _STORM_STACK_SECONDS,
            "retained_at_threshold": True,
            "armed_at_start": False,
            "requested": False,
        }
        if per_hit > 0:
            entry["on_hit"] = claws
        entry["detail"] = (
            f"{per_stack:g}% bonus attack speed per stack, up to "
            f"{_RELENTLESS_STORM_MAX_STACKS} held for {_STORM_STACK_SECONDS:g}s "
            "each; the fight walks the attacks and casts that stack them, and "
            "Lightning Claws is live for as long as the last stack is"
        )
        return entry
    stacks = min(max(int(requested), 0), _RELENTLESS_STORM_MAX_STACKS)
    bonus_as = stacks * per_stack
    entry["stat_buff"] = {"bonus_attack_speed": bonus_as}
    entry["detail"] = (f"{stacks}/{_RELENTLESS_STORM_MAX_STACKS} stack(s); " f"{bonus_as:g}% bonus attack speed ({per_stack:g}% per stack)")
    if stacks >= _RELENTLESS_STORM_MAX_STACKS and per_hit > 0:
        entry["on_hit"] = claws
    return entry

_relentless_storm.phase = BUFF

@ranked_slot
def _frenzied_maul(ctx: SlotCtx, ability: dict[str, Any], rank: int) -> dict[str, Any] | None:

    base = extract_named(ability, "Physical Damage", rank, ctx.stats, ctx.target)
    cooldown = extract_cooldown(ability, rank)
    name = ability_name(ability)
    bite = extract_cast_time(ability)

    if not ctx.option("w_wounded"):
        entry = damage_entry(name, rank, cooldown, base, "physical")
        entry["parts"] = (DamagePart("physical", base, time_offset=bite),)
        return entry

    bonus_ad = ctx.stat("bonus_attack_damage")
    extra_ratio = (_WOUNDED_BONUS_BASE + _WOUNDED_BONUS_PER_100_BONUS_AD * bonus_ad / 100.0)
    extra = base * extra_ratio
    entry = damage_entry(name, rank, cooldown, base + extra, "physical")
    entry["parts"] = (DamagePart("physical", base, time_offset=bite), DamagePart("physical", extra, time_offset=bite),)
    entry["detail"] = (f"Wounded 2nd bite: +{extra_ratio * 100:g}% increased damage " f"(+{extra:g} over the {base:g} base)")
    return entry

def _sky_splitter(packet_e):
    def parse(ctx: SlotCtx) -> dict[str, Any] | None:
        entry = packet_e(ctx)
        rank = int(entry.get("rank", 0) or 0) if entry is not None else 0
        if entry is None or rank < 1:
            return entry
        shield = _SKY_SPLITTER_SHIELD_MAX_HP_RATIO * ctx.stat("health") + _SKY_SPLITTER_SHIELD_AP_RATIO * ctx.stat("ability_power")
        return attach_self_shield(
            entry,
            amount=shield,
            duration=_SKY_SPLITTER_SHIELD_DURATION_SECONDS,
            source=entry.get("name", "Sky Splitter"),
            detail=(f"E also shields Volibear for {shield:g} for " f"{_SKY_SPLITTER_SHIELD_DURATION_SECONDS:g}s " f"(14% max HP + 75% AP)"),
        )

    return parse

MODULE_CC = {"Q": "stun", "W": "none", "E": "slow", "R": "slow", "P": "none"}

parse_abilities, SLOTS, ASSUMPTIONS, SOURCES, OPTIONS = build_packet_module(
    "Volibear",
    PACKET_SHA256,
    single_hit_slots=frozenset({"Q", "E"}),
    packet_part_timings={"R": {"time_offset": _R_IMPACT_SECONDS}},
    slot_parsers={"P": _relentless_storm, "W": _frenzied_maul},
    slot_wrappers={"E": _sky_splitter},
    cc_kinds=MODULE_CC,
)

def derive_self_healing(ctx: SelfHealCtx) -> list[dict[str, Any]]:
    w_rank = _healing.parsed_rank(ctx.ability_damages, "W")
    (w_flat,) = ctx.ranked_rows("W", "Heal")
    w_missing_pct = _healing.leveling_modifier(_healing.ability_json(ctx.champion_data, "W"), "Heal", w_rank, 1)
    return _healing.cast_heals(
        "W",
        "Frenzied Maul",
        ctx.damage_events,
        ctx.cast_timeline,
        amount_formula=_healing.flat_plus_missing_heal(w_flat, w_missing_pct),
        skip_casts=1,
    )

SELF_HEALING_RULE = self_healing_rule("Volibear")(derive_self_healing)
