from __future__ import annotations

from typing import Any

from ..ability_prose import extract_description_control_duration
from ..ability_spec import DamagePart
from ..binary_roots import data_value, spell_object
from .engine import DAMAGE, SlotCtx, SlotParser
from .module_helpers import ranked_slot
from .shared_option_keys import GATHERING_STORM_OPTION
from .slot_entries import damage_entry
from .slot_extract import ability_name, extract_cooldown, extract_named, extract_value

CRIT_CHANCE_MULTIPLIER = 2.0
EXCESS_CRIT_BONUS_AD_PER_PERCENT = 0.5

def _shared_crit_damage_mod() -> float:
    yasuo = data_value(spell_object("Yasuo", "YasuoPassive"), "CritDamageMod")
    yone = data_value(spell_object("Yone", "YonePassive"), "CritDamageMod")
    if yasuo != yone:
        raise RuntimeError(
            f"Yasuo and Yone CritDamageMod differ ({yasuo} vs {yone}); the "
            "shared crit conversion no longer holds for both"
        )
    return yasuo

CRIT_DAMAGE_MULTIPLIER_FACTOR = _shared_crit_damage_mod()

def crit_conversion_payload() -> dict[str, Any]:
    return {
        "crit_chance_multiplier": CRIT_CHANCE_MULTIPLIER,
        "crit_damage_multiplier_factor": CRIT_DAMAGE_MULTIPLIER_FACTOR,
        "excess_crit_bonus_ad_per_percent": EXCESS_CRIT_BONUS_AD_PER_PERCENT,
    }

def crit_conversion_certification(atom_hash: str,) -> tuple[dict[str, Any], dict[str, Any]]:
    cert = dict(crit_conversion_payload())
    atoms = {"crit_damage_multiplier_factor": {"atom_id": "stats.critical_strike_damage_modifier.flat", "hash": atom_hash}}
    return cert, atoms

Q3_KNOCKUP_BRANCH = "Gathering Storm Bonus"

def q3_knockup_duration(champion: str, ability: dict[str, Any]) -> float:
    for index, effect in enumerate(ability.get("effects") or []):
        if Q3_KNOCKUP_BRANCH not in str(effect.get("description") or ""):
            continue
        duration = extract_description_control_duration(ability, index)
        if duration:
            return float(duration)
        break
    raise ValueError(
        f"{champion} Q: the cached {Q3_KNOCKUP_BRANCH!r} branch states no "
        "knock-up duration, so the Q3 control fails closed rather than "
        "shipping an invented interval"
    )

def gathering_storm_thrust(champion: str) -> SlotParser:
    @ranked_slot
    def parse(ctx: SlotCtx, ability: dict[str, Any], rank: int) -> dict[str, Any] | None:
        stacks = min(max(int(ctx.option(GATHERING_STORM_OPTION)), 0), 2)
        damage = extract_named(ability, "Physical Damage", rank, ctx.stats, ctx.target)
        entry = damage_entry(ability_name(ability), rank, extract_cooldown(ability, rank), damage, "physical",)
        flat = extract_value(ability, "Physical Damage", rank, 0)
        ad_ratio = extract_value(ability, "Physical Damage", rank, 1) / 100.0
        ad_part = ctx.stat("attack_damage") * ad_ratio
        knockup = q3_knockup_duration(champion, ability) if stacks >= 2 else 0.0
        entry["parts"] = (
            DamagePart("physical", flat, time_offset=0.0, cc_kind="knockup" if stacks >= 2 else "none", cc_duration=knockup,),
            DamagePart("physical", ad_part, crit_effectiveness=1.0),
        )
        if stacks >= 2:
            entry["detail"] = (
                "Gathering Storm at 2 stacks: this cast is the Q3 whirlwind — "
                f"same sourced damage as a normal thrust, adding a {knockup:g}s "
                "knock-up (crowd-control state, not damage)."
            )
        else:
            entry["detail"] = (
                f"Gathering Storm {stacks}/2 stacks; the Q3 whirlwind at 2 "
                "stacks deals the same sourced damage (the empower is the "
                "knock-up, a crowd-control state)."
            )
        return entry

    parse.phase = DAMAGE
    return parse
