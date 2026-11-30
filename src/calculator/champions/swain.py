from dataclasses import replace
from typing import Any

from .. import healing_helpers as _healing
from ..binary_roots import data_value, spell_object
from .engine import BUFF, SlotCtx
from .healing_contract import SelfHealCtx, self_healing_rule
from .inputs import champion_stat
from .module_helpers import ability_slot, typed_damage
from .packet_module import build_packet_module
from .slot_cc import CC_PER_PART
from .slot_entries import STEROID_ZERO, damage_entry
from .slot_extract import ability_name, find_named_leveling, sum_modifiers

PACKET_SHA256 = "fba3384adee7755ce0b4adcfad1f4abef6da73244cc511c141ce127b1b15de3a"

_P_HEALTH_PER_FRAGMENT = data_value(spell_object("Swain", "SwainPassive"), "HealthIncrement")
_P_MAX_FRAGMENTS = 30

@ability_slot("P")
def _ravenous_flock(ctx: SlotCtx, ability: dict[str, Any]) -> dict[str, Any] | None:
    fragments = min(max(int(ctx.option("p_soul_fragments")), 0), _P_MAX_FRAGMENTS)
    bonus_health = _P_HEALTH_PER_FRAGMENT * fragments
    ctx.stats["bonus_health"] = ctx.stat("bonus_health") + bonus_health
    ctx.stats["health"] = ctx.stat("health") + bonus_health
    entry = damage_entry(ability_name(ability), ctx.level, 0.0, 0.0, "magic", zero_policy=STEROID_ZERO,)
    entry["stat_buff"] = {"bonus_health": bonus_health}
    entry["detail"] = (
        f"{fragments} Soul Fragment(s) x {_P_HEALTH_PER_FRAGMENT:g} = "
        f"+{bonus_health:g} permanent bonus health; the 6%-maximum-health "
        "heal on claiming one is a claim event this rotation does not author"
    )
    return entry

_ravenous_flock.phase = BUFF

def _deaths_hand(ctx: SlotCtx) -> dict[str, Any] | None:
    return typed_damage(ctx, "Total Damage", "magic", time_offset=0.0)

MODULE_CC = {"Q": "none", "W": "slow", "E": "root", "R": CC_PER_PART, "P": "none"}

_R_VARIANT_CC = ("none", "slow")

def _ravenous_flock_ultimate(packet_r):
    def parse(ctx: SlotCtx) -> dict[str, Any] | None:
        entry = packet_r(ctx)
        if entry is None:
            return None
        try:
            index = int(ctx.option("r_variant"))
        except (TypeError, ValueError):
            index = 0
        kind = _R_VARIANT_CC[min(max(index, 0), len(_R_VARIANT_CC) - 1)]
        entry["parts"] = tuple(part if part.cc_kind is not None else replace(part, cc_kind=kind) for part in entry.get("parts") or ())
        return entry

    parse.phase = packet_r.phase
    return parse

parse_abilities, SLOTS, ASSUMPTIONS, SOURCES, OPTIONS = build_packet_module(
    "Swain",
    PACKET_SHA256,
    single_hit_slots=frozenset({"W", "E", "R"}),
    slot_parsers={"Q": _deaths_hand, "P": _ravenous_flock},
    assumption_overrides=(
        "Q (Death's Hand) prices the single-target total of all five bolts: the "
        "cached Total Damage row.",
        "That is 120/180/240/300/360 + 90% AP, one bolt plus four at the 25% Bonus "
        "Damage Per Bolt row.",
        "The 0.264-second cadence across the five bolts is not authored.",
        "R variant 0 (Demonic Ascension) prices one 0.5-second drain tick.",
        "The cache lists no total for the channel, whose length the Demonic Energy "
        "economy sets.",
        "The whole-channel price is withheld rather than guessed.",
    ),
    slot_wrappers={"R": _ravenous_flock_ultimate},
    cc_kinds=MODULE_CC,
)

def derive_self_healing(ctx: SelfHealCtx) -> list[dict[str, Any]]:
    healing = []
    r_ability = _healing.ability_json(ctx.champion_data, "R")
    r_rank = _healing.parsed_rank(ctx.ability_damages, "R")
    heal_leveling = find_named_leveling(r_ability, "Heal per Tick")

    def swain_bonus_health(unit: str, value: float) -> float | None:
        if unit == "% of his bonus health":
            return value / 100.0 * champion_stat(ctx.champion_stats, "bonus_health")
        return None

    heal_per_tick = (
        sum_modifiers(heal_leveling, r_rank, ctx.champion_stats, {}, modifier_override=swain_bonus_health,)
        if heal_leveling is not None
        else 0.0
    )
    for payment in ctx.payments(_healing.HealAnchor.DAMAGING_HIT, "R"):
        _healing.heal_from_damage(healing, payment.event, heal_per_tick, "Demonic Ascension", link_to_damage=False,)
    return healing

SELF_HEALING_RULE = self_healing_rule("Swain")(derive_self_healing)
