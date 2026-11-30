from __future__ import annotations

from typing import Any

from ..ability_spec import DamagePart
from ..binary_roots import calculation_coefficient, data_value_at_rank, spell_object
from .pet_window import derived_attack_count
from .charge_cadence import ChargeRule
from .engine import ONHIT, SlotCtx, build_parser
from .module_helpers import ability_slot, named_damage, no_damage, ranked_slot
from .slot_cc import CC_PER_PART
from .slot_control import with_control
from .slot_entries import damage_entry, on_hit_entry
from .slot_extract import ability_name, extract_cooldown, extract_named
from .slotlib import simple_damage

@ability_slot()
def _brushmaker(ctx: SlotCtx, ability: dict[str, Any]) -> dict[str, Any] | None:
    if not bool(ctx.option("w_in_brush")):
        return no_damage(ctx, name=ability_name(ability), reason="Brushmaker is active utility while not in brush.", slot="W",)
    value = extract_named(ability, "Additional Magic Damage", ctx.rank_for(), ctx.stats, ctx.target)
    entry = on_hit_entry(ability_name(ability), value, "magic")
    entry["detail"] = ("Brushmaker bonus attack magic damage; brush duration and allied-brush branch " "are explicit state.")
    return entry

_brushmaker.phase = ONHIT

_triggerseed = named_damage(
    "Magic Damage",
    "magic",
    time_offset=2.0,
    detail="Shield is granted immediately; the sourced explosion occurs after two seconds.",
)

_IVERN_R_SPELL = spell_object("Ivern", "IvernR")
_DAISY_AD_BY_RANK = tuple(data_value_at_rank(_IVERN_R_SPELL, "DaisyAD", rank) for rank in range(1, 4))
_DAISY_AD_AP_RATIO = calculation_coefficient(_IVERN_R_SPELL, "TotalDaisyAD")
_DAISY_AS_BONUS_BY_RANK = tuple(data_value_at_rank(_IVERN_R_SPELL, "DaisyAS", rank) / 100.0 for rank in range(1, 4))
_DAISY_BASE_AS = 0.75
_DAISY_FALLBACK_WINDOW = 5.0
_DAISY_MAX_ATTACKS = 20
_DAISY_SMASH_BY_RANK = tuple(data_value_at_rank(_IVERN_R_SPELL, "ShockwaveBaseDamage", rank) for rank in range(1, 4))
_DAISY_SMASH_AP_RATIO = calculation_coefficient(_IVERN_R_SPELL, "TotalShockwaveDamage")

@ranked_slot
def _daisy(ctx: SlotCtx, ability: dict[str, Any], rank: int) -> dict[str, Any] | None:
    index = min(rank - 1, len(_DAISY_AD_BY_RANK) - 1)
    daisy_attack_speed = _DAISY_BASE_AS * (1.0 + _DAISY_AS_BONUS_BY_RANK[index])
    attacks = derived_attack_count(
        ctx,
        "daisy_attacks",
        attack_speed=daisy_attack_speed,
        fallback_window=_DAISY_FALLBACK_WINDOW,
        maximum=_DAISY_MAX_ATTACKS,
    )
    if attacks <= 0:
        return no_damage(
            ctx,
            name="Daisy!",
            reason=(
                "daisy_attacks is 0: the request asked for none. Leave it "
                "unset and the count is derived from Daisy's cadence over "
                "the fight window."
            ),
        )
    ap = ctx.stat("ability_power")
    per_attack = _DAISY_AD_BY_RANK[index] + _DAISY_AD_AP_RATIO * ap
    per_smash = _DAISY_SMASH_BY_RANK[index] + _DAISY_SMASH_AP_RATIO * ap

    smashes = attacks // 3
    normals = attacks - smashes
    interval = 1.0 / (_DAISY_BASE_AS * (1.0 + _DAISY_AS_BONUS_BY_RANK[index]))
    entry = damage_entry(
        ability_name(ability),
        rank,
        extract_cooldown(ability, rank),
        per_attack * normals + per_smash * smashes,
        "physical",
    )
    entry["parts"] = (
        DamagePart("physical", per_attack, count=normals, time_offset=0.0, hit_interval=interval, cc_kind="none",),
        DamagePart("magic", per_smash, count=smashes, time_offset=2.0 * interval, hit_interval=3.0 * interval, cc_kind="knockup",),
    )
    entry["detail"] = (
        f"Daisy: {attacks} attacks ({normals} basic of {per_attack:.2f} physical "
        f"+ {smashes} Daisy Smash of {per_smash:.2f} magic) at "
        f"{_DAISY_BASE_AS * (1.0 + _DAISY_AS_BONUS_BY_RANK[index]):.2f} attack "
        "speed; the 3s smash lockout and knockup CC are state"
    )
    return entry

SLOTS = {
    "P": lambda ctx: no_damage(
        ctx,
        name="Friend of the Forest",
        reason=("Grove channel, health/mana cost, camp release and full bounty are jungle " "utility state."),
    ),
    "Q": with_control(
        simple_damage(attr="Magic Damage", dmg_type="magic", event_order_certified="single_hit"),
        duration_attr="Root Duration",
    ),
    "W": _brushmaker,
    "E": _triggerseed,
    "R": _daisy,
}

MODULE_CC = {"Q": "root", "E": "slow", "R": CC_PER_PART, "P": "none", "W": "none"}

CHARGE_RULES = {
    "W": ChargeRule(
        why=(
            "W (Brushmaker) banks brush on its cached 20s rechargeRate, "
            "not on the 0.5s gap between two banked casts. The cached "
            "stock of 3 is not spent here: the brush stays."
        ),
        charges=1,
    )
}
parse_abilities = build_parser(SLOTS, "Ivern", cc_kinds=MODULE_CC, charge_rules=CHARGE_RULES)
