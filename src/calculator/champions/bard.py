from collections.abc import Mapping
from types import MappingProxyType
from typing import Any, NamedTuple

from ..binary_roots import data_value, spell_object
from .charge_cadence import ChargeRule
from .contract_vocabulary import coverage
from .engine import ONHIT, SlotCtx, build_parser
from .module_helpers import ability_slot, no_damage_slot
from .shared_option_keys import BARD_CHIMES
from .slot_cc import CC_PER_PART
from .slot_control import with_control, with_control_event
from .slot_entries import ability_on_hit_entry, support_cast
from .slot_extract import ability_name
from .slotlib import simple_damage
from .source_receipts import load_champion_sources, state_receipt

_BARD_P_SPELL = spell_object("Bard", "BardPTooltip_D_nS")
_MEEP_BASE = data_value(_BARD_P_SPELL, "BaseMeepDamage")
_MEEP_PER_TIER = data_value(_BARD_P_SPELL, "DamagePerCheckpoint")
_CHIMES_PER_TIER = int(data_value(_BARD_P_SPELL, "TooltipChimeDamageCheckpoint"))
_MEEP_AP_RATIO = data_value(_BARD_P_SPELL, "MeepAPRatio")
_MEEP_BASE_RECHARGE = data_value(_BARD_P_SPELL, "BaseMeepSpawnCD")

_MEEP_STOCK_TIERS = ((100, 9), (95, 8), (90, 7), (80, 6), (65, 5), (50, 4), (30, 3), (10, 2), (0, 1),)
_MEEP_RECHARGE_TIERS = ((70, 4.0), (55, 5.0), (40, 6.0), (20, 7.0), (0, _MEEP_BASE_RECHARGE),)

_DEFAULT_CHIMES = 35

class _TravelersCallRule(NamedTuple):
    meep_base: float
    meep_per_tier: float
    chimes_per_tier: int
    meep_ap_ratio: float
    stock_tiers: tuple[tuple[int, int], ...]
    recharge_tiers: tuple[tuple[int, float], ...]
    permanent: bool
    source: Mapping[str, Any]

    def public_receipt(self) -> dict[str, Any]:
        return state_receipt("Bard — Traveler's Call (Chimes + Meeps)", self)

BARD_TRAVELERS_CALL_RULE = _TravelersCallRule(
    meep_base=_MEEP_BASE,
    meep_per_tier=_MEEP_PER_TIER,
    chimes_per_tier=_CHIMES_PER_TIER,
    meep_ap_ratio=_MEEP_AP_RATIO,
    stock_tiers=_MEEP_STOCK_TIERS,
    recharge_tiers=_MEEP_RECHARGE_TIERS,
    permanent=True,
    source=MappingProxyType({**load_champion_sources("Bard")[0], "label": "Local League Wiki cache — Bard P (Traveler's Call) prose"}),
)

def _tier_value(tiers: tuple, chimes: int) -> Any:
    return next(value for threshold, value in tiers if chimes >= threshold)

@ability_slot()
def _travelers_call(ctx: SlotCtx, ability: dict[str, Any]) -> dict[str, Any] | None:
    chimes = max(0, int(ctx.options.get(BARD_CHIMES, _DEFAULT_CHIMES)))
    ap = ctx.stat("ability_power")
    per_meep = (_MEEP_BASE + _MEEP_PER_TIER * (chimes // _CHIMES_PER_TIER) + _MEEP_AP_RATIO * ap)

    stock = _tier_value(_MEEP_STOCK_TIERS, chimes)
    recharge = _tier_value(_MEEP_RECHARGE_TIERS, chimes)
    fight_duration = ctx.options.get("fight_duration_seconds")
    recharges = int(float(fight_duration) // recharge) if fight_duration else 0

    name = ability_name(ability)
    return ability_on_hit_entry(
        name,
        ctx.level,
        "magic",
        {"name": f"{name} (Meep)", "damage_per_hit": per_meep, "damage_type": "magic", "max_procs": stock + recharges},
    )

_travelers_call.phase = ONHIT

_magical_journey = no_damage_slot(
    "Magical Journey opens a one-way terrain portal; every effect "
    "row in the cached entry carries empty leveling and the "
    "ability has no damage type (data/champions.json Bard E). "
    "Confirmed zero numeric combat effect."
)

_tempered_fate = no_damage_slot(
    "Tempered Fate puts struck units into 2.5s stasis and stuns "
    "enemy champions/minions/turrets for the same duration; the "
    "cached entry's own notes state Tempered Fate deals 0 proc "
    "true damage (data/champions.json Bard R notes). "
    "Atoms-confirmed zero numeric combat effect."
)

SLOTS = {
    "P": _travelers_call,
    "Q": with_control(
        simple_damage(attr="Magic Damage", dmg_type="magic", event_order_certified="single_hit"),
        duration_attr="Disable Duration",
    ),
    "W": support_cast(
        default_name="Caretaker's Shrine",
        detail="Ally heal (sourced by the support scanner) at the "
        "fully-charged shrine; the 5s charge ramp is not modeled.",
    ),
    "E": _magical_journey,
    "R": with_control_event(_tempered_fate, duration_source="active"),
}

MODULE_CC = {"Q": "slow", "R": "stasis", "P": CC_PER_PART, "W": "none", "E": "none"}

CHARGE_RULES = {
    "W": ChargeRule(
        why=(
            "W (Caretaker's Shrine) banks shrines on its cached 18s "
            "rechargeRate; the cached cooldown is the gap between "
            "placing two. The cached stock of 2 is not spent here: a "
            "shrine's heal is priced AT THE CAST, so the cast is the hit "
            "and the persistent-object exemption does not reach it: that "
            "exemption is for a cast whose object the module prices "
            "separately. The sourced stock is spent here. The field cap is "
            "cached too, 'Up to 3 shrines may be active at a time', and it "
            "is the stock of 2 that binds below it."
        ),
        charges=2,
    )
}
parse_abilities = build_parser(SLOTS, "Bard", cc_kinds=MODULE_CC, charge_rules=CHARGE_RULES)

MODULE_COVERAGE = coverage(no_damage="ER")
