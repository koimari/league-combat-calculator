from typing import Any

from ..ability_spec import DamagePart
from ..binary_roots import data_value, spell_object
from .contract_vocabulary import coverage
from .engine import BUFF, SlotCtx
from .module_helpers import buff_window_share, ranked_slot
from .packet_module import build_packet_module
from .slot_control import with_control_event
from .slot_entries import STEROID_ZERO, attach_self_shield, damage_entry
from .slot_extract import ability_name, extract_cooldown, extract_named, extract_value
from .slotlib import proc_damage

PACKET_SHA256 = "384ce3a01847e53d1b8cdaaa0d444174ecfba6cfb31d913a020a45fab7d189fa"

_RENATA_P_SPELL = spell_object("Renata", "RenataPassive")
_P_AP_RATIO_PER_100 = data_value(_RENATA_P_SPELL, "APToPercentRatio") * 10000.0
_E_SHIELD_DURATION = data_value(spell_object("Renata", "RenataE"), "ShieldDuration")
_W_DURATION_SECONDS = data_value(spell_object("Renata", "RenataW"), "Duration")
_W_SELF_CAST = "self"
_W_ALLY_CAST = "ally"

def _leverage_per_proc(ctx: SlotCtx, ability: dict[str, Any]) -> float:
    percent = extract_value(ability, "Per-Level Scaling", ctx.level, 0)
    ap = float(ctx.stat("ability_power") or 0.0)
    percent += _P_AP_RATIO_PER_100 * ap / 100.0
    target_max = float(ctx.target_stat("target_max_health") or 0.0)
    return percent / 100.0 * target_max

_leverage = proc_damage(
    _leverage_per_proc,
    "magic",
    count_option="p_leverage_procs",
    default_count=1,
    name="Leverage",
    phase_order_events=True,
)

@ranked_slot
def _bailout(ctx: SlotCtx, ability: dict[str, Any], rank: int) -> dict[str, Any] | None:
    on_self = str(ctx.option("w_bailout_target")) == _W_SELF_CAST
    start = extract_named(ability, "Bonus Attack Speed", rank, ctx.stats, {})
    end = extract_named(ability, "Maximum Bonus Attack Speed", rank, ctx.stats, {})
    ramp_mean = (start + end) / 2.0
    share = buff_window_share(ctx, _W_DURATION_SECONDS) if on_self else 0.0
    bonus_as = ramp_mean * share
    entry = damage_entry(ability_name(ability), rank, extract_cooldown(ability, rank), 0.0, "physical", zero_policy=STEROID_ZERO,)
    entry["stat_buff"] = {"bonus_attack_speed": bonus_as}
    entry["detail"] = (
        f"+{start:g}% ramping to +{end:g}% bonus attack speed over "
        f"{_W_DURATION_SECONDS:g}s — mean {ramp_mean:g}%, "
        f"{bonus_as:g}% applied"
        if on_self
        else (f"cast on an ally: the same +{start:g}% to +{end:g}% ramp is " "the roster's and reaches it through the ally-support scanner")
    )
    return entry

_bailout.phase = BUFF

def _loyalty_program(packet_e):
    def parse(ctx: SlotCtx) -> dict[str, Any] | None:
        entry = packet_e(ctx)
        if entry is None:
            return None
        entry["parts"] = tuple(
            DamagePart(
                part.damage_type,
                amount=part.amount,
                count=part.count,
                hp_scaled_damage=part.hp_scaled_damage,
                crit_effectiveness=part.crit_effectiveness,
                basic_damage=part.basic_damage,
                bonus_ad_ratio=part.bonus_ad_ratio,
                dot_stack_scaled=part.dot_stack_scaled,
                time_offset=0.0,
                hit_interval=part.hit_interval,
                cc_kind=part.cc_kind,
                cc_duration=part.cc_duration,
                skillshot=part.skillshot,
            )
            for part in entry["parts"]
        )
        ability = ctx.ability("E", 0)
        rank = ctx.rank_for("E")
        shield = (extract_named(ability, "Shield Strength", rank, ctx.stats, {}) if ability is not None else 0.0)
        if shield > 0.0:
            return attach_self_shield(
                entry,
                amount=shield,
                duration=_E_SHIELD_DURATION,
                source="Loyalty Program",
                detail=(
                    "Magic damage row plus the sourced Shield Strength "
                    "(50-110 + 50% AP) granted to Renata herself for 3s — "
                    "'Renata and allies struck are granted a shield'."
                ),
            )
        return entry

    return parse

MODULE_CC = {"Q": "root", "E": "slow", "R": "berserk", "P": "none", "W": "none"}

parse_abilities, SLOTS, ASSUMPTIONS, SOURCES, OPTIONS = build_packet_module(
    "Renata Glasc",
    PACKET_SHA256,
    single_hit_slots=frozenset({"Q"}),
    slot_parsers={"P": _leverage, "W": _bailout},
    slot_wrappers={"E": _loyalty_program, "R": lambda parser: with_control_event(parser, duration_attr="Berserk Duration",)},
    cc_kinds=MODULE_CC,
)

MODULE_COVERAGE = coverage(no_damage="R")
