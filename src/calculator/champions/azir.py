from typing import Any

from ..binary_roots import data_value, spell_object
from .charge_cadence import ChargeRule
from .contract_vocabulary import coverage
from .engine import SlotCtx, build_parser
from .slot_extract import ability_name, extract_cooldown, extract_value
from .slotlib import simple_damage

_AZIR_W_SPELL = spell_object("Azir", "AzirW")
SOLDIER_EXTRA_DAMAGE = (data_value(_AZIR_W_SPELL, "SubsequentDamageMod") / 100.0)
SOLDIER_ON_HIT_EFFECTIVENESS = data_value(_AZIR_W_SPELL, "OnHitMultiplier")

def _soldier_attack_damage(ability: dict[str, Any], rank: int, level: int, ability_power: float,) -> float:
    flat_level = extract_value(ability, "Magic Damage", level, modifier_index=0)
    rank_base = extract_value(ability, "Magic Damage", rank, modifier_index=1)
    ap_ratio = extract_value(ability, "Magic Damage", rank, modifier_index=2)
    return flat_level + rank_base + ap_ratio / 100.0 * ability_power

def _arise(ctx: SlotCtx) -> dict[str, Any] | None:
    if not bool(ctx.option("soldier_autos")):
        return None
    ranked = ctx.ranked()
    if ranked is None:
        return None
    ability, rank = ranked

    per_soldier = _soldier_attack_damage(ability, rank, ctx.level, ctx.stat("ability_power"))
    soldiers = max(1, int(ctx.option("soldier_count")))
    per_attack = per_soldier * (1.0 + SOLDIER_EXTRA_DAMAGE * (soldiers - 1))

    rates = ability.get("rechargeRate") or []
    cooldown = (float(rates[min(rank - 1, len(rates) - 1)]) if rates else extract_cooldown(ability, rank))

    return {
        "name": ability_name(ability),
        "rank": rank,
        "cooldown": cooldown,
        "damage_type": "magic",
        "total_raw": 0.0,
        "parts": (),
        "detail": (f"Soldier attacks replace autos: {per_attack:.0f} magic per attack"),
        "auto_attack_override": {
            "name": "Sand Soldier Attacks",
            "replace_raw": per_attack,
            "damage_type": "magic",
            "on_hit_effectiveness": SOLDIER_ON_HIT_EFFECTIVENESS,
        },
    }

SLOTS = {
    "Q": simple_damage(attr="Magic Damage", dmg_type="magic", event_order_certified="single_hit"),
    "W": _arise,
    "E": simple_damage(attr="Magic Damage", dmg_type="magic", event_order_certified="single_hit"),
    "R": simple_damage(attr="Magic Damage", dmg_type="magic", event_order_certified="single_hit"),
}

MODULE_CC = {"Q": "slow", "E": "none", "R": "knockback", "W": "none"}

CHARGE_RULES = {
    "W": ChargeRule(
        why=(
            "W (Arise!) banks soldiers on its cached rechargeRate (6s "
            "at rank 5), which this slot already prices. The cached "
            "stock of 2 is not spent here: a soldier stays on the field "
            "and attacks, and no cached field states how many may stand "
            "at once, so spending the stock would summon soldiers the "
            "field cannot hold."
        ),
        charges=1,
    )
}
parse_abilities = build_parser(SLOTS, "Azir", cc_kinds=MODULE_CC, charge_rules=CHARGE_RULES)

MODULE_COVERAGE = coverage(no_damage="P")
