from typing import Any

from ..ability_spec import DamagePart
from ..binary_roots import calculation_coefficient, data_value, spell_object
from .contract_vocabulary import coverage
from .engine import BUFF, SlotCtx
from .module_helpers import ranked_slot
from .packet_module import build_packet_module
from .ranked_slots import ranked_at
from .slot_entries import STEROID_ZERO, damage_entry
from .slot_extract import ability_name, extract_cooldown, extract_named, extract_value
from .slotlib import with_item_on_hits

_VIEGO_Q_SPELL = spell_object("Viego", "ViegoQ")
_VIEGO_R_SPELL = spell_object("Viego", "ViegoR")
_Q_SECOND_STRIKE_AD_RATIO = calculation_coefficient(_VIEGO_Q_SPELL, "SecondAttackDamage")
_Q_SECOND_STRIKE_AP_RATIO = data_value(_VIEGO_Q_SPELL, "SecondAttackAPRatio")
_R_BASE_AD_RATIO = data_value(_VIEGO_R_SPELL, "ADRatio")

PACKET_SHA256 = "d0f43663666c21a592a44a6a4ee267b0e18e355d9908363bf4f8aa866160756b"

@ranked_at("Q")
def _blade_of_the_ruined_king(ctx: SlotCtx, ability: dict[str, Any], rank: int) -> dict[str, Any] | None:
    active = extract_named(ability, "Physical Damage", rank, ctx.stats, ctx.target)
    second_strikes = min(max(int(ctx.option("q_second_strike")), 0), 20)
    second_damage = (
        second_strikes
        * (_Q_SECOND_STRIKE_AD_RATIO * float(ctx.stat("attack_damage")) + _Q_SECOND_STRIKE_AP_RATIO * float(ctx.stat("ability_power")))
        if second_strikes > 0
        else 0.0
    )
    entry = damage_entry(ability_name(ability), rank, extract_cooldown(ability, rank), active + second_damage, "physical",)
    entry["parts"] = (DamagePart("physical", active + second_damage),)
    entry["event_order_certified"] = "single_hit"
    pct = extract_value(ability, "Bonus Physical Damage", rank, 0)
    floor = extract_value(ability, "Minimum Bonus Damage", rank, 0)
    entry["on_hit"] = {
        "name": "Blade of the Ruined King (on-hit)",
        "damage_type": "physical",
        "current_health_percent": pct,
        "min_damage": floor,
        "proc_cooldown": 0.0,
    }
    detail = (f"active thrust {active:.2f} + {second_strikes} mark-consuming second strike(s)")
    if second_strikes > 0:
        detail += (f" ({second_damage:.2f} = 20% AD + 15% AP each); the passive " "%current-health on-hit rides every auto")
    else:
        detail += (
            "; the passive %current-health on-hit rides every auto; set "
            "q_second_strike to price the mark-consuming second strike"
        )
    entry["detail"] = detail
    return entry

@ranked_at("R")
def _heartbreaker(ctx: SlotCtx, ability: dict[str, Any], rank: int) -> dict[str, Any] | None:
    ad = float(ctx.stat("attack_damage"))
    base = _R_BASE_AD_RATIO * ad
    missing_pct = extract_value(ability, "Physical Damage", rank, 0)
    per_100_bad = extract_value(ability, "Physical Damage", rank, 1)
    bonus_ad = float(ctx.stat("bonus_attack_damage"))
    target_max = float(ctx.target_stat("target_max_health"))

    def missing_health_bonus(missing_ratio: float) -> float:
        return ((missing_pct / 100.0 + per_100_bad / 100.0 * bonus_ad / 100.0) * target_max * missing_ratio)

    entry = damage_entry(ability_name(ability), rank, extract_cooldown(ability, rank), base, "physical",)
    entry["parts"] = (
        DamagePart("physical", base, time_offset=0.0),
        DamagePart("physical", hp_scaled_damage=missing_health_bonus, time_offset=0.0),
    )
    entry["detail"] = (
        f"{_R_BASE_AD_RATIO * 100:g}% AD base strike ({base:.2f}) + "
        f"{missing_pct}% (+ {per_100_bad}% per 100 bonus AD) of the "
        "target's missing health, evaluated at the strike"
    )
    return entry

MODULE_CC = {"Q": "none", "W": "stun", "R": "slow", "P": "none", "E": "none"}

@ranked_slot
def _harrowed_path(ctx: SlotCtx, ability: dict[str, Any], rank: int) -> dict[str, Any] | None:
    granted = extract_value(ability, "Bonus Attack Speed", rank)
    uptime = min(max(float(ctx.option("e_mist_uptime")), 0.0), 100.0) / 100.0
    bonus_as = granted * uptime
    entry = damage_entry(ability_name(ability), rank, extract_cooldown(ability, rank), 0.0, "physical", zero_policy=STEROID_ZERO,)
    entry["stat_buff"] = {"bonus_attack_speed": bonus_as}
    entry["detail"] = (
        f"+{granted:g}% bonus attack speed inside the mist at "
        f"{uptime * 100:g}% uptime ({bonus_as:g}% applied); the trail's "
        "movement speed and camouflage have no channel"
    )
    return entry

_harrowed_path.phase = BUFF

parse_abilities, SLOTS, ASSUMPTIONS, SOURCES, OPTIONS = build_packet_module(
    "Viego",
    PACKET_SHA256,
    single_hit_slots=frozenset({"W"}),
    slot_parsers={
        "E": _harrowed_path,
        "Q": with_item_on_hits(_blade_of_the_ruined_king, effectiveness=1.0, hits=1, triggers=("on_hit",)),
        "R": with_item_on_hits(_heartbreaker, effectiveness=1.0, hits=1, triggers=("on_hit",)),
    },
    cc_kinds=MODULE_CC,
)

MODULE_COVERAGE = coverage(no_damage="P")
