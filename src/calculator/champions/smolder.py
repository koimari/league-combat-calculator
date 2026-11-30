from dataclasses import replace
from typing import Any

from .. import healing_helpers as _healing
from ..ability_spec import DamagePart
from ..binary_roots import calculation_coefficient, data_value, spell_object
from .contract_vocabulary import coverage
from .engine import SlotCtx
from .healing_contract import SelfHealCtx, self_healing_rule
from .module_helpers import ability_slot, typed_damage
from .packet_module import build_packet_module
from .slot_entries import damage_entry
from .slot_extract import ability_name, extract_named
from .slotlib import with_item_on_hits

PACKET_SHA256 = "25b414368fa8e3421c2471eff320f299ef82d9d07ce34f3a7af74a5db21b8d25"

_Q_CRIT_INCREASE_PER_CRIT = 0.975
_SMOLDER_Q_SPELL = spell_object("Smolder", "SmolderQ")
_BURN_BONUS_AD_PER_100 = calculation_coefficient(_SMOLDER_Q_SPELL, "Tier3_Burn") * 10000.0
_BURN_STACKS_PER_100 = data_value(_SMOLDER_Q_SPELL, "Tier3_Burn_Stack_Mult") * 10000.0
_TIER3_STACKS = int(data_value(_SMOLDER_Q_SPELL, "StackTier3"))
_BURN_DURATION = data_value(_SMOLDER_Q_SPELL, "Tier3_DotLength")


@ability_slot("P")
def _dragon_practice(ctx: SlotCtx, ability: dict[str, Any]) -> dict[str, Any] | None:
    stacks = max(0, int(ctx.options.get("p_stacks", _TIER3_STACKS)))
    return damage_entry(
        ability_name(ability),
        ctx.level,
        0.0,
        0.0,
        "true",
        parts=(),
        detail=(
            f"{stacks} Dragon Practice stack(s).  At 225 stacks (tier 3) "
            "Q hits set the enemy on fire for 3s, dealing true damage "
            "equal to 2.5% per 100 bonus AD (+ 0.5% per 100 stacks) of "
            "the target's maximum health — priced as Q's post-hit burn.  "
            "The 25% : 55% (+ 0% : 9% crit) stack-scaled bonus magic "
            "damage on basic abilities and the 6.5% burn execution are "
            "documented boundaries."
        ),
    )


def _super_scorcher_breath(packet_q):
    def parse(ctx: SlotCtx) -> dict[str, Any] | None:
        entry = packet_q(ctx)
        if entry is None:
            return None

        crit_chance = min(1.0, max(0.0, float(ctx.stat("critical_strike_chance") or 0.0) / 100.0))
        factor = 1.0 + _Q_CRIT_INCREASE_PER_CRIT * crit_chance
        if abs(factor - 1.0) > 1e-12:
            entry["parts"] = tuple(replace(part, amount=part.amount * factor) for part in entry["parts"])
            entry["total_raw"] = float(entry.get("total_raw", 0.0)) * factor

        stacks = max(0, int(ctx.options.get("p_stacks", _TIER3_STACKS)))
        if stacks >= _TIER3_STACKS:
            target_max = float(ctx.target_stat("target_max_health") or 0.0)
            bonus_ad = float(ctx.stat("bonus_attack_damage") or 0.0)
            burn_total = target_max * (_BURN_BONUS_AD_PER_100 * bonus_ad / 100.0 / 100.0 + _BURN_STACKS_PER_100 * stacks / 100.0 / 100.0)
            if burn_total > 0.0:
                entry["post_hit_proc"] = {
                    "name": "Dragon Practice · Tier 3 Burn",
                    "breakdown_key": "dragon_practice_burn",
                    "parts": (DamagePart("true", burn_total, time_offset=0.0),),
                    "detail": (
                        f"{stacks} Dragon Practice stacks: 3s burn of "
                        f"{burn_total:g} true damage (2.5% per 100 bonus AD "
                        "+ 0.5% per 100 stacks of the target's maximum "
                        "health)"
                    ),
                }
                entry["dot_duration"] = _BURN_DURATION
                entry["total_raw"] = float(entry.get("total_raw", 0.0)) + burn_total
        return entry

    return with_item_on_hits(parse, effectiveness=1.0, hits=1, triggers=("on_hit", "on_attack"))


def _achooo(ctx: SlotCtx) -> dict[str, Any] | None:
    return typed_damage(ctx, "Total Physical Damage On Champion Hit", "physical", time_offset=0.0)


def _flap_flap_flap(ctx: SlotCtx) -> dict[str, Any] | None:
    return typed_damage(ctx, "Minimum Total Physical Damage", "physical", time_offset=0.0)


MODULE_CC = {"Q": "none", "W": "slow", "E": "none", "R": "none", "P": "none"}

parse_abilities, SLOTS, ASSUMPTIONS, SOURCES, OPTIONS = build_packet_module(
    "Smolder",
    PACKET_SHA256,
    single_hit_slots=frozenset({"Q", "R"}),
    slot_parsers={"P": _dragon_practice, "W": _achooo, "E": _flap_flap_flap},
    slot_wrappers={"Q": _super_scorcher_breath},
    cc_kinds=MODULE_CC,
)

MODULE_COVERAGE = coverage(no_damage="P")


def derive_self_healing(ctx: SelfHealCtx) -> list[dict[str, Any]]:
    healing = []
    r = _healing.ability_json(ctx.champion_data, "R")
    r_rank = _healing.parsed_rank(ctx.ability_damages, "R")
    r_heal = extract_named(r, "Self Heal", r_rank, ctx.champion_stats)
    for payment in ctx.payments(_healing.HealAnchor.CAST, "R"):
        _healing.heal_from_damage(healing, payment.event, r_heal, "MMOOOMMMM!", link_to_damage=False)
    return healing


SELF_HEALING_RULE = self_healing_rule("Smolder")(derive_self_healing)
