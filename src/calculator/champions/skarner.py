from typing import Any

from ..binary_roots import data_value, spell_object
from .engine import SlotCtx
from .module_helpers import ability_cast_times, named_damage, ranked_slot
from .packet_module import build_packet_module, repeat_damage_parser
from .shared_mechanics import with_self_shield
from .slot_entries import damage_entry
from .slot_extract import (ability_name, extract_cooldown, extract_value, find_named_leveling, sum_modifiers,)
from .slotlib import simple_damage

PACKET_SHA256 = "8cd0eacf4fa3f8ac9dc2353f0b6f6edb853a72c59b2dcf737d60980d28900c2c"

_SKARNER_W_SPELL = spell_object("Skarner", "SkarnerW")
_W_SHIELD_MAX_HEALTH_RATIO = data_value(_SKARNER_W_SPELL, "InitialShieldRatio")
_W_SHIELD_DURATION = data_value(_SKARNER_W_SPELL, "ShieldDuration")

_Q_EMPOWERED_ATTACKS = 3

def _shattered_earth_attack_speed(packet_q):
    def parse(ctx: SlotCtx) -> dict[str, Any] | None:
        entry = packet_q(ctx)
        if entry is None or int(ctx.option("q_variant")) != 0:
            return entry
        ability = ctx.ability("Q")
        rank = ctx.rank_for("Q")
        if ability is None or rank < 1:
            return entry
        granted = extract_value(ability, "Bonus Attack Speed", rank)
        duration = float(ctx.option("fight_duration_seconds"))
        if duration <= 0.0:
            share = 1.0
        else:
            buffed = float(ctx.stat("attack_speed")) + float(ctx.stat("attack_speed_ratio")) * (granted / 100.0)
            casts = len(ability_cast_times(ctx, duration, ("Q",)))
            share = min(1.0, casts * _Q_EMPOWERED_ATTACKS / buffed / duration)
        published = granted * share
        entry["stat_buff"] = {"bonus_attack_speed": published}
        inherited = str(entry["detail"]).strip() if "detail" in entry else ""
        entry["detail"] = (
            f"+{granted:g}% bonus attack speed on each cast's "
            f"{_Q_EMPOWERED_ATTACKS} empowered attacks ({published:g}% over the "
            "fight window, weighted by the mirrored casts' swings)."
            + (f" {inherited}" if inherited else "")
        )
        return entry

    return parse

_seismic_bastion = with_self_shield(
    named_damage("Magic Damage", "magic"),
    shield=lambda ctx: _W_SHIELD_MAX_HEALTH_RATIO * float(ctx.stat("health") or 0.0),
    window=_W_SHIELD_DURATION,
    source="Seismic Bastion",
    detail=lambda ctx, shield: (
        f"W also shields Skarner for {shield:g} "
        f"({_W_SHIELD_MAX_HEALTH_RATIO * 100:g}% of his maximum "
        f"health) for {_W_SHIELD_DURATION:g}s (self)"
    ),
)

@ranked_slot
def _ixtals_impact(ctx: SlotCtx, ability: dict[str, Any], rank: int) -> dict[str, Any] | None:
    leveling = find_named_leveling(ability, "Physical Damage")
    if leveling is None:
        return None

    def max_health_override(unit: str, value: float) -> float | None:
        if "of his maximum health" not in unit:
            return None
        return value / 100.0 * float(ctx.stat("health") or 0.0)

    damage = sum_modifiers(leveling, rank, ctx.stats, ctx.target, modifier_override=max_health_override)
    entry = damage_entry(ability_name(ability), rank, extract_cooldown(ability, rank), damage, "physical",)
    entry["detail"] = (
        "Terrain-collision damage (the charged target is assumed to "
        "collide): 30-150 + 120% bonus AD + 6% of Skarner's maximum "
        "health by rank"
    )
    entry["event_order_certified"] = "single_hit"
    return entry

MODULE_CC = {"P": "none", "Q": "slow", "W": "slow", "E": "stun", "R": "suppression"}

parse_abilities, SLOTS, ASSUMPTIONS, SOURCES, OPTIONS = build_packet_module(
    "Skarner",
    PACKET_SHA256,
    assumption_overrides=("Shattered Earth prices all three empowered basic attacks: per-hit x 3 == " "Total Bonus Physical Damage.",),
    single_hit_slots=frozenset({"R"}),
    variant_parsers={
        ("Q", 0): repeat_damage_parser(
            attr="Bonus Physical Damage per Hit",
            dmg_type="physical",
            count=3,
            time_offset=0.0,
            hit_interval=0.0,
            name="Shattered Earth",
        ),
        ("Q", 1): simple_damage(
            attr="Physical Damage",
            dmg_type="physical",
            ranks="rank",
            source=("Q", 1),
            event_order_certified="single_hit",
        ),
    },
    slot_parsers={"W": _seismic_bastion, "E": _ixtals_impact},
    slot_wrappers={"Q": _shattered_earth_attack_speed},
    cc_kinds=MODULE_CC,
)
