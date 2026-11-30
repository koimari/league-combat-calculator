from functools import partial
from typing import Any

from .. import healing_helpers as _healing
from ..ability_atoms import ability_payload
from ..ability_spec import DamageClass
from ..binary_roots import data_value, spell_object
from ..damage_event_row import event_damage as _row_damage
from .engine import BUFF, ONHIT, SlotCtx
from .healing_contract import SelfHealCtx, self_healing_rule
from .module_helpers import ability_slot, missing_hp_fraction, named_damage, ranked_slot
from .packet_module import build_packet_module
from .shared_mechanics import damage_reduction_window
from .shared_option_keys import TARGET_MISSING_HP_OPTION
from .slot_cc import CC_PER_PART
from .slot_entries import on_hit_entry
from .slot_extract import ability_name, extract_named
from .slotlib import stat_buff, with_item_on_hits

_R_CHANNEL_SECONDS = data_value(spell_object("Warwick", "WarwickR"), "RDuration")

_WARWICK_P_SPELL = spell_object("Warwick", "WarwickP")
_HUNGER_HEAL_HEALTH_PERCENT = data_value(_WARWICK_P_SPELL, "HealingThreshold") * 100.0
_HUNGER_HEAL_SHARE = data_value(_WARWICK_P_SPELL, "HealingRatio")
_HUNGER_RAGE_HEALTH_PERCENT = (data_value(_WARWICK_P_SPELL, "EmpoweredHealingThreshold") * 100.0)
_HUNGER_RAGE_SHARE = data_value(_WARWICK_P_SPELL, "EmpoweredHealingRatio")

_BLOOD_HUNT_DOUBLED_MISSING = 0.75

_infinite_duress = named_damage(
    "Total Magic Damage",
    "magic",
    time_offset=0.0,
    dot_duration=_R_CHANNEL_SECONDS,
    detail="Total Magic Damage 175/350/525 + 167% bonus AD over the "
    f"{_R_CHANNEL_SECONDS:g}s suppress channel (magic damage every "
    "0.25s; the wiki's 3 on-hit applications are item on-hit/on-"
    "attack riders, not extra ability damage, and are not "
    "multiplied — the cache publishes no per-tick row)",
)

def _hunger_heal_share(health_percent: float) -> float:
    if health_percent < _HUNGER_RAGE_HEALTH_PERCENT:
        return _HUNGER_RAGE_SHARE
    if health_percent < _HUNGER_HEAL_HEALTH_PERCENT:
        return _HUNGER_HEAL_SHARE
    return 0.0

@ability_slot()
def _eternal_hunger(ctx: SlotCtx, ability: dict[str, Any]) -> dict[str, Any] | None:
    per_hit = extract_named(ability, "Per-Level Scaling", ctx.level, ctx.stats, ctx.target, level=ctx.level)
    if per_hit <= 0:
        return None

    entry = on_hit_entry(ability_name(ability), per_hit, "magic")
    health_percent = min(max(float(ctx.option("p_self_health_percent")), 0.0), 100.0)
    share = _hunger_heal_share(health_percent)
    entry["self_heal_share_of_damage"] = share
    entry["detail"] = (
        f"{per_hit:.2f} bonus magic damage on-hit (6 : 60.76 based on level "
        "+ 15% bonus AD + 10% AP); Warwick at "
        f"{health_percent:g}% health heals for {share:.0%} of the "
        "post-mitigation damage it deals"
    )
    return entry

_eternal_hunger.phase = ONHIT

_BLOOD_HUNT_TIERS = {
    False: ("Bonus Attack Speed", stat_buff("Bonus Attack Speed", "bonus_attack_speed"),),
    True: ("Increased Attack Speed", stat_buff("Increased Attack Speed", "bonus_attack_speed"),),
}

def _blood_hunt(ctx: SlotCtx) -> dict[str, Any] | None:
    doubled = missing_hp_fraction(ctx) > _BLOOD_HUNT_DOUBLED_MISSING
    attribute, parser = _BLOOD_HUNT_TIERS[doubled]
    entry = parser(ctx)
    if entry is None:
        return None
    bonus = entry["stat_buff"]["bonus_attack_speed"]
    entry["detail"] = (
        f"{bonus:g}% bonus attack speed (the sourced {attribute} row"
        + (" — the target is below 25% maximum health)" if doubled else "; the active marks the target regardless of its health)")
        + "; Blood Hunt's movement speed has no engine channel"
    )
    return entry

_blood_hunt.phase = BUFF

_E_REDUCTION_SOURCE = "Warwick.E[0].effects[0].description"

@ranked_slot
def _primal_howl(ctx: SlotCtx, ability: dict[str, Any], rank: int) -> dict[str, Any] | None:

    return damage_reduction_window(
        ctx,
        ability,
        rank,
        duration_source=_E_REDUCTION_SOURCE,
        damage_classes=frozenset(DamageClass),
        detail=lambda percent, duration: (
            f"Primal Howl reduces incoming damage by {percent:g}% for "
            f"{duration:g}s (the automatic recast ends it at the duration; a "
            "manual recast — and its fear plus 90% slow — is not modeled)"
        ),
    )

PACKET_SHA256 = "2c91dcf27a641c6a177969744e204b672765d8fc7291214c069ecacc64511a19"

MODULE_CC = {"Q": "none", "R": "suppression", "P": "none", "W": "none", "E": CC_PER_PART}

parse_abilities, SLOTS, ASSUMPTIONS, SOURCES, OPTIONS = build_packet_module(
    "Warwick",
    PACKET_SHA256,
    assumption_overrides=(
        "Warwick Q's sourced 0.264-second bite delay is applied to the hit "
        "event without inventing a channel lockout.",
    ),
    single_hit_slots=frozenset({"Q"}),
    packet_part_timings={"Q": {"time_offset": 0.264}},
    slot_parsers={"P": _eternal_hunger, "W": _blood_hunt, "E": _primal_howl, "R": _infinite_duress},
    slot_wrappers={"Q": partial(with_item_on_hits, effectiveness=1.0, hits=1, triggers=("on_hit", "on_attack"),)},
    cc_kinds=MODULE_CC,
)

OPTIONS.append(
    {
        "key": "p_self_health_percent",
        "type": "int",
        "default": 100,
        "min": 0,
        "max": 100,
        "label": ("Warwick's own health % (Eternal Hunger heals for 100% of its " "damage below 50%, 250% below 25%)"),
        "rotation": {"role": "self_state", "slot": "P"},
    }
)
OPTIONS.append(
    {
        "key": TARGET_MISSING_HP_OPTION,
        "type": "int",
        "default": 50,
        "min": 0,
        "max": 100,
        "label": "Target missing health % (Blood Hunt doubles above 75%)",
        "rotation": {"role": "execute", "slot": "W", "condition": "execute", "kind": "execute"},
    }
)

def derive_self_healing(ctx: SelfHealCtx) -> list[dict[str, Any]]:
    healing = []
    q = _healing.ability_json(ctx.champion_data, "Q")
    q_rank = _healing.parsed_rank(ctx.ability_damages, "Q")
    q_ratio = extract_named(q, "Healing Percentage", q_rank, ctx.champion_stats, {})
    for event in ctx.damage_events:
        source = _healing.ledger_source_key(event)
        if source == "Q":
            _healing.heal_from_damage(healing, event, _row_damage(event) * q_ratio / 100.0, "Jaws of the Beast",)
        elif source == "R":
            _healing.heal_from_damage(healing, event, _row_damage(event), "Infinite Duress")
    _p_payload = ability_payload(ctx.ability_damages, "passive")
    if "self_heal_share_of_damage" in _p_payload:
        hunger_share = float(_p_payload["self_heal_share_of_damage"])
    else:
        hunger_share = 0.0
    if hunger_share > 0.0:
        for payment in ctx.payments(_healing.HealAnchor.DAMAGING_HIT, "on_hit_ability_passive"):
            event = payment.event
            _healing.heal_from_damage(healing, event, _row_damage(event) * hunger_share, "Eternal Hunger",)
    return healing

SELF_HEALING_RULE = self_healing_rule("Warwick")(derive_self_healing)
