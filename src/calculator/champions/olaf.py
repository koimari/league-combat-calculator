from typing import Any

from ..binary_roots import data_value, spell_object
from .engine import BUFF, SlotCtx
from .module_helpers import ability_slot, buff_window_share, ranked_slot
from .packet_module import build_packet_module
from .slot_entries import STEROID_ZERO, damage_entry
from .slot_extract import (ability_name, extract_cooldown, extract_named, extract_value, find_named_leveling, sum_modifiers,)
from .stat_grants import attack_speed_steroid

PACKET_SHA256 = "abc0765ed94d66999d26bc7fe98c41c49c3d5e3631c4cca2a96a59de1ba776eb"

_P_ATTACK_SPEED_OCCURRENCE = 0
_P_LIFE_STEAL_OCCURRENCE = 1
_W_DURATION_SECONDS = 5.0
_R_DURATION_SECONDS = 3.0
_DEFAULT_MISSING_HEALTH_PERCENT = 30

def _per_level_row(ability: dict[str, Any], occurrence: int, level: int) -> float:
    leveling = find_named_leveling(ability, "Per-Level Scaling", occurrence=occurrence)
    if leveling is None:
        raise ValueError(
            f"Olaf P: 'Per-Level Scaling' leveling entry #{occurrence} "
            "(attack speed / life steal) missing from the ability JSON"
        )
    return sum_modifiers(leveling, level, level=level)

@ability_slot("P")
def _berserker_rage(ctx: SlotCtx, ability: dict[str, Any]) -> dict[str, Any] | None:
    missing = (min(max(float(ctx.option("olaf_missing_health_percent")), 0.0), 100.0) / 100.0)
    at_full_rage = _per_level_row(ability, _P_ATTACK_SPEED_OCCURRENCE, ctx.level)
    life_steal = _per_level_row(ability, _P_LIFE_STEAL_OCCURRENCE, ctx.level)
    bonus_as = at_full_rage * missing
    entry = damage_entry(ability_name(ability), ctx.level, 0.0, 0.0, "physical", zero_policy=STEROID_ZERO,)
    entry["stat_buff"] = {"bonus_attack_speed": bonus_as}
    entry["detail"] = (
        f"{missing * 100:g}% missing health of the +{at_full_rage:g}% "
        f"per-level row = +{bonus_as:g}% bonus attack speed; the row's "
        f"{life_steal:g}% life steal has no stat_buff key"
    )
    return entry

_berserker_rage.phase = BUFF

@ranked_slot
def _tough_it_out(ctx: SlotCtx, ability: dict[str, Any], rank: int) -> dict[str, Any] | None:

    return attack_speed_steroid(
        ctx,
        ability,
        rank,
        duration=_W_DURATION_SECONDS,
        aside="the cast's Shield Strength row is emitted by the ally-support scanner",
    )

_tough_it_out.phase = BUFF

@ranked_slot
def _ragnarok(ctx: SlotCtx, ability: dict[str, Any], rank: int) -> dict[str, Any] | None:

    share = buff_window_share(ctx, _R_DURATION_SECONDS)
    granted_ad = extract_named(ability, "Bonus Attack Damage", rank, ctx.stats, ctx.target)
    granted_resists = extract_value(ability, "Bonus Resistances", rank)
    movement = extract_value(ability, "Bonus Movement Speed", rank)
    bonus_ad = granted_ad * share
    resists = granted_resists * share
    ctx.stats["bonus_attack_damage"] = ctx.stat("bonus_attack_damage") + bonus_ad
    ctx.stats["attack_damage"] = ctx.stat("attack_damage") + bonus_ad
    entry = damage_entry(ability_name(ability), rank, extract_cooldown(ability, rank), 0.0, "physical", zero_policy=STEROID_ZERO,)
    entry["stat_buff"] = {"bonus_attack_damage": bonus_ad, "armor": resists, "magic_resistance": resists}
    entry["detail"] = (
        f"+{granted_ad:g} bonus attack damage and +{granted_resists:g} "
        f"armour/magic resistance for {_R_DURATION_SECONDS:g}s "
        f"(+{bonus_ad:g} AD over the fight window); the row's "
        f"+{movement:g}% movement speed, the crowd-control immunity and "
        "the takedown duration extension have no channel"
    )
    return entry

_ragnarok.phase = BUFF

MODULE_CC = {"Q": "slow", "E": "none", "P": "none", "W": "none", "R": "none"}

parse_abilities, SLOTS, ASSUMPTIONS, SOURCES, OPTIONS = build_packet_module(
    "Olaf",
    PACKET_SHA256,
    single_hit_slots=frozenset({"Q", "E"}),
    slot_parsers={"P": _berserker_rage, "W": _tough_it_out, "R": _ragnarok},
    cc_kinds=MODULE_CC,
)

_OLAF_W_SPELL = spell_object("Olaf", "OlafFrenziedStrikes")
TOUGH_IT_OUT_SHIELD_DURATION_SECONDS = data_value(_OLAF_W_SPELL, "ShieldDuration")
TOUGH_IT_OUT_MISSING_HEALTH_RATIO = data_value(_OLAF_W_SPELL, "ShieldPercMissingHP")
TOUGH_IT_OUT_MISSING_HEALTH_CAP = 0.70
