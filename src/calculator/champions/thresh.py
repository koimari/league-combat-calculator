from typing import Any

from ..binary_roots import data_value, spell_object
from .engine import BUFF, ONHIT, SlotCtx
from .module_helpers import ability_slot
from .packet_module import build_packet_module
from .ranked_slots import ranked_at
from .slot_entries import ability_on_hit_entry
from .slot_extract import ability_name, extract_value

PACKET_SHA256 = "73d6faf368aec7c57d302a065771b4a343b530aeb9da36b99913f298ad06c1be"

_THRESH_PASSIVE_SOULS = spell_object("Thresh", "ThreshPassiveSouls")
_AP_PER_SOUL = data_value(_THRESH_PASSIVE_SOULS, "StatValuePerSoul")
_ARMOR_PER_SOUL = data_value(_THRESH_PASSIVE_SOULS, "StatValuePerSoul")
_DEFAULT_SOULS = 40
_MAX_SOULS = 500

@ability_slot()
def _damnation(ctx: SlotCtx, ability: dict[str, Any]) -> dict[str, Any] | None:
    souls = int(ctx.options.get("souls", _DEFAULT_SOULS))
    souls = min(max(souls, 0), _MAX_SOULS)
    bonus_ap = _AP_PER_SOUL * souls
    bonus_armor = _ARMOR_PER_SOUL * souls

    ctx.stats["ability_power"] = ctx.stat("ability_power") + bonus_ap

    return {
        "name": ability_name(ability),
        "rank": ctx.level,
        "damage_type": "magic",
        "total_raw": 0.0,
        "parts": (),
        "stat_buff": {"ability_power": bonus_ap, "bonus_armor": bonus_armor},
        "detail": (f"{souls} Soul stack(s): +{bonus_ap:g} ability power, " f"+{bonus_armor:g} bonus armor"),
    }

_damnation.phase = BUFF

@ranked_at("E")
def _flay_rows(ctx: SlotCtx, ability: dict[str, Any], rank: int) -> tuple[dict[str, Any], int, float] | None:
    per_soul = extract_value(ability, "Minimum Bonus Magic Damage", rank)
    souls = min(max(int(ctx.options.get("souls", _DEFAULT_SOULS)), 0), _MAX_SOULS)
    return ability, rank, per_soul * souls

def _flay_passive(ctx: SlotCtx) -> dict[str, Any] | None:
    rows = _flay_rows(ctx)
    if rows is None:
        return None
    ability, rank, per_hit = rows
    entry = ability_on_hit_entry(
        f"{ability_name(ability)} (passive)",
        rank,
        "magic",
        {"name": "Flay (on-hit)", "damage_per_hit": per_hit, "damage_type": "magic"},
    )
    entry["innate_grant"] = True
    entry["detail"] = (
        f"{per_hit:g} bonus magic damage on-hit on every basic attack (the "
        "Minimum Bonus Magic Damage row: 1.7 per Soul, 0% AD while attacking)"
    )
    return entry

def _flay_opener(ctx: SlotCtx) -> dict[str, Any] | None:
    rows = _flay_rows(ctx)
    if rows is None:
        return None
    ability, rank, _per_soul = rows
    ratio = extract_value(ability, "Maximum Bonus Magic Damage", rank, modifier_index=1)
    charged = ratio / 100.0 * float(ctx.stat("attack_damage"))
    entry = ability_on_hit_entry(
        f"{ability_name(ability)} (charged opener)",
        rank,
        "magic",
        {"name": "Flay (charged opener)", "damage_per_hit": charged, "damage_type": "magic", "max_procs": 1},
    )
    entry["innate_grant"] = True
    entry["detail"] = (
        f"the first basic attack carries the fully charged {ratio:g}% AD "
        f"({charged:g}) on top of the per-Soul term: the fight opens after 10 "
        "seconds without basic attacking"
    )
    return entry

_flay_passive.phase = ONHIT
_flay_opener.phase = ONHIT

MODULE_CC = {"Q": "immobilize", "E": "knockback", "R": "slow", "P": "none", "W": "none"}

parse_abilities, SLOTS, ASSUMPTIONS, SOURCES, OPTIONS = build_packet_module(
    "Thresh",
    PACKET_SHA256,
    single_hit_slots=frozenset({"Q", "E", "R"}),
    slot_parsers={"P": _damnation, "E_passive": _flay_passive, "E_opener": _flay_opener},
    cc_kinds=MODULE_CC,
)
