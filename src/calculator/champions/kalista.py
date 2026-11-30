import re
from collections.abc import Mapping
from typing import Any

from ..ability_prose import CachedSentence
from ..ability_spec import DamagePart
from .charge_cadence import ChargeRule
from .contract_vocabulary import coverage
from .engine import SlotCtx, build_parser
from .module_helpers import named_damage, no_damage_slot, ranked_slot
from .slot_control import with_control_event
from .slot_entries import damage_entry
from .slot_extract import ability_name, extract_cooldown, extract_named

_pierce = named_damage("Physical Damage", "physical", time_offset=0.0)

def _soul_marked(ctx: SlotCtx) -> dict[str, Any] | None:
    if not bool(ctx.option("soul_mark_proc")):
        return None
    ranked = ctx.ranked("W")
    if ranked is None:
        return None
    ability, rank = ranked
    total = extract_named(ability, "Bonus Magic Damage", rank, ctx.stats, ctx.target)
    entry = damage_entry("Soul-Marked", rank, extract_cooldown(ability, rank), total, "magic")
    entry["parts"] = (DamagePart("magic", total, time_offset=0.0),)
    entry["detail"] = "Oathsworn and Kalista marks consumed"
    return entry

_REND_WINDOW = CachedSentence(
    re.compile(r"apply a stack of Rend to enemies for (?P<seconds>\d+(?:\.\d+)?) seconds" r"[^.]*?stacking up to (?P<stacks>\d+) times"),
    missing=(
        "Kalista E: the cached entry no longer states Rend's stack life and "
        "cap ('apply a stack of Rend to enemies for N seconds ... stacking "
        "up to N times')"
    ),
)

def _rend_window(ability: Mapping[str, Any]) -> dict[str, Any]:
    seconds, stacks = _REND_WINDOW.stack_terms(ability)
    return {
        "arming_slots": (),
        "max_stacks": stacks,
        "hits_required": stacks,
        "stacks_from_swings": True,
        "stacks_from_ability_hits": True,
        "stack_seconds": seconds,
        "armed_at_start": False,
        "requested": False,
    }

@ranked_slot
def _rend(ctx: SlotCtx, ability: dict[str, Any], rank: int) -> dict[str, Any] | None:
    requested = ctx.options.get("rend_stacks")
    window = _rend_window(ability)
    stacks = (min(max(int(requested), 1), window["max_stacks"]) if requested is not None else 1)
    first = extract_named(ability, "Physical Damage", rank, ctx.stats, ctx.target)
    additional = extract_named(ability, "Bonus Damage per Additional Stack", rank, ctx.stats, ctx.target)
    total = first + max(0, stacks - 1) * additional
    entry = damage_entry(ability_name(ability), rank, extract_cooldown(ability, rank), total, "physical",)
    if requested is None:
        entry["parts"] = (
            DamagePart(
                "physical",
                total,
                time_offset=0.0,
                stack_scaled_damage=(lambda level: first + max(0, max(level, 1) - 1) * additional),
            ),
        )
        entry["stack_window"] = window
        entry["detail"] = (
            f"Rend consumes the spears her hits lodged: {first:.2f} for the "
            f"first and {additional:.2f} for each additional, over the "
            f"{window['stack_seconds']:g}s a stack holds"
        )
    else:
        entry["parts"] = (DamagePart("physical", total, time_offset=0.0),)
        entry["detail"] = f"{stacks} Rend stack(s)"
    return entry

_martial_poise = no_damage_slot(
    "Martial Poise is the windup-dash mechanic and the Oathsworn "
    "Bond declaration; all four cached effect rows carry empty "
    "leveling (data/champions.json Kalista P) and the game "
    "binary's dash spells (KalistaPassiveDashSpell(Actual)) carry "
    "no mSpellCalculations table — only dash duration/speed/range "
    "parameters. P prices nothing."
)

_fates_call = no_damage_slot(
    "Fate's Call retrieves and holds the Oathsworn ally (cleanse, "
    "invulnerability, untargetable), lets them dash with "
    "displacement immunity, then knocks back and keeps nearby "
    "enemies airborne on landing — no damage sentence anywhere in "
    "the cached entry (data/champions.json Kalista R); its only "
    "leveling row is 'Airborne Duration' (1/1.5/2s), a CC "
    "duration. Corroborated by the game binary (KalistaRx and its "
    "child spells): the only named DataValues entry is "
    "KnockupDuration [0, 1, 1.5, 2, ...], matching the wiki "
    "value, and no spell record carries a mSpellCalculations "
    "table. R prices nothing; its effects land on the Oathsworn "
    "ally or as pure enemy CC."
)

SLOTS = {
    "P": _martial_poise,
    "Q": _pierce,
    "W": _soul_marked,
    "E": _rend,
    "R": with_control_event(_fates_call, duration_attr="Airborne Duration",),
}

MODULE_CC = {"Q": "none", "W": "none", "E": "slow", "R": "airborne", "P": "none"}

CHARGE_RULES = {
    "W": ChargeRule(
        why=(
            "W (Sentinel) banks sentinels on its cached rechargeRate "
            "(50s at rank 5), not on the 30s gap between two banked "
            "casts. The cached stock of 2 is not spent here: a sentinel "
            "stays posted."
        ),
        charges=1,
    )
}
parse_abilities = build_parser(SLOTS, "Kalista", cc_kinds=MODULE_CC, charge_rules=CHARGE_RULES)

MODULE_COVERAGE = coverage(no_damage="PR")
