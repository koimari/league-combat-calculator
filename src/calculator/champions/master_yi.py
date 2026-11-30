from typing import Any

from .. import healing_helpers as _healing
from ..binary_roots import calculation_coefficient, data_value, spell_object
from .engine import BUFF, ONHIT, SlotCtx
from .healing_contract import SelfHealCtx, self_healing_rule
from .module_helpers import ability_slot, buff_window_share, no_damage_slot, ranked_slot, steroid_entry
from .packet_module import build_packet_module
from .slot_entries import ability_on_hit_entry
from .slot_extract import ability_name, extract_cooldown, extract_named, extract_value

PACKET_SHA256 = "a6d43d11733ede3c9a2f3daa2d2f6afb754fc83e580b27dff8e8ffeb76783164"

_Q_REAPPEAR_SECONDS = 1.087

_DOUBLE_STRIKE_STACKS = 3
_MASTER_YI_PASSIVE_SPELL = spell_object("Master Yi", "MasterYiPassive")
_SECOND_STRIKE_AD_RATIO = calculation_coefficient(_MASTER_YI_PASSIVE_SPELL, "TotalDamage")
_SECOND_STRIKE_CRIT_EFFECTIVENESS = 1.0

_R_DURATION_SECONDS = data_value(spell_object("Master Yi", "Highlander"), "RDuration")
_E_DURATION_SECONDS = data_value(spell_object("Master Yi", "WujuStyle"), "Duration")


@ability_slot()
def _double_strike(ctx: SlotCtx, ability: dict[str, Any]) -> dict[str, Any] | None:
    ad = ctx.stat("attack_damage")
    per_proc = _SECOND_STRIKE_AD_RATIO * ad
    return ability_on_hit_entry(
        ability_name(ability),
        ctx.level,
        "physical",
        {
            "name": "Double Strike (second strike)",
            "damage_per_hit": per_proc / _DOUBLE_STRIKE_STACKS,
            "damage_type": "physical",
            "stacks_required": _DOUBLE_STRIKE_STACKS,
            "crit_effectiveness": _SECOND_STRIKE_CRIT_EFFECTIVENESS,
        },
    )


_double_strike.phase = ONHIT

_meditate = no_damage_slot(
    "4-second channel: the self-heal (Minimum/Maximum Heal Per Tick, "
    "missing-health scaled) is authored by healing.py; the damage-"
    "reduction window is a defensive state not staged by the damage "
    "model",
    dmg_type="physical",
)


@ranked_slot
def _wuju_style(ctx: SlotCtx, ability: dict[str, Any], rank: int) -> dict[str, Any] | None:

    per_hit = extract_named(ability, "Bonus True Damage", rank, ctx.stats, ctx.target)
    entry = ability_on_hit_entry(
        ability_name(ability),
        rank,
        "true",
        {"name": "Wuju Style (on-hit)", "damage_per_hit": per_hit, "damage_type": "true", "proc_window": _E_DURATION_SECONDS},
        cooldown=extract_cooldown(ability, rank),
    )
    entry["detail"] = (
        f"{per_hit:g} bonus true damage on-hit on every basic attack for "
        f"{_E_DURATION_SECONDS:g}s from the E cast (one window per fight)"
    )
    return entry


@ranked_slot
def _highlander(ctx: SlotCtx, ability: dict[str, Any], rank: int) -> dict[str, Any] | None:

    granted = extract_value(ability, "Bonus Attack Speed", rank)
    movement = extract_value(ability, "Bonus Movement Speed", rank)
    bonus_as = granted * buff_window_share(ctx, _R_DURATION_SECONDS)
    return steroid_entry(
        ability,
        rank,
        {"bonus_attack_speed": bonus_as},
        (
            f"+{granted:g}% bonus attack speed for {_R_DURATION_SECONDS:g}s "
            f"({bonus_as:g}% over the fight window); the row's "
            f"+{movement:g}% movement speed, the crowd-control immunities and "
            "the takedown cooldown refund have no channel"
        ),
    )


_highlander.phase = BUFF

MODULE_CC = {"Q": "none", "P": "none", "W": "none", "E": "none", "R": "none"}

parse_abilities, SLOTS, ASSUMPTIONS, SOURCES, OPTIONS = build_packet_module(
    "Master Yi",
    PACKET_SHA256,
    packet_part_timings={"Q": {"time_offset": _Q_REAPPEAR_SECONDS}},
    slot_parsers={"P": _double_strike, "W": _meditate, "E": _wuju_style, "R": _highlander},
    cc_kinds=MODULE_CC,
)


def derive_self_healing(ctx: SelfHealCtx) -> list[dict[str, Any]]:
    healing = []
    w_rank = _healing.parsed_rank(ctx.ability_damages, "W")
    w_ability = _healing.ability_json(ctx.champion_data, "W")
    min_tick = extract_named(w_ability, "Minimum Heal Per Tick", w_rank, ctx.champion_stats)
    max_tick = extract_named(w_ability, "Maximum Heal Per Tick", w_rank, ctx.champion_stats)
    if min_tick > 0.0:
        for cast_time in _healing.cast_slot_times(ctx.cast_timeline, "W"):
            start = float(cast_time)
            healing.extend(
                {
                    "time": start + index * 0.5,
                    "amount": 0.0,
                    "amount_formula": _healing.missing_health_scaled_heal(min_tick, max_tick),
                    "source": "Meditate",
                    "kind": "champion_ability",
                    "actor_wide": True,
                }
                for index in range(1, 9)
            )
    return healing


SELF_HEALING_RULE = self_healing_rule("Master Yi")(derive_self_healing)
