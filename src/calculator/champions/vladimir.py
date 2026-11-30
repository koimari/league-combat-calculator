from collections.abc import Mapping
from types import MappingProxyType
from typing import Any

from .. import healing_helpers as _healing
from ..ability_atoms import (AbilityAtomQuery, ranked_ability_atom_value, required_ability_atom,)
from ..ability_spec import DamagePart
from ..binary_roots import data_value, spell_object
from .contract_vocabulary import coverage
from .engine import SlotCtx
from .healing_contract import SelfHealCtx, self_healing_rule
from .module_helpers import amp_slot, ranked_slot
from .packet_module import build_packet_module, repeat_damage_parser
from .slot_entries import damage_entry
from .slot_extract import ability_name, extract_named

PACKET_SHA256 = "03e211424b005b94fe9d0df6d90a10efc1aa4d935e306143b14b0b254bd3532d"

_VLAD_E_SPELL = spell_object("Vladimir", "VladimirE")
_VLAD_R_SPELL = spell_object("Vladimir", "VladimirHemoplague")

_R_INFECTION_SECONDS = data_value(_VLAD_R_SPELL, "Duration")

_E_CHARGE_RAMP_SECONDS = data_value(_VLAD_E_SPELL, "TimetoRampMaxDamage")
_E_CHANNEL_SECONDS = data_value(_VLAD_E_SPELL, "MaxChannelTime")

TIDES_OF_BLOOD_CHARGE_RECEIPT: Mapping[str, Any] = MappingProxyType(
    {
        "name": "Tides of Blood charge model",
        "ramp_seconds": _E_CHARGE_RAMP_SECONDS,
        "channel_seconds": _E_CHANNEL_SECONDS,
        "default_fraction": 1.0,
        "ramp_source": ("wiki prose (degraded 'charge time' parse — no atom): " "'increased based on charge time up to the first second'"),
        "atom_ids": {
            "channel_seconds": {"atom_id": "timing.active_duration", "hash": "367b90ae9fc5cf38"},
            "min_modifier_0": {"atom_id": "ability.minimum _magic _damage.modifier_0", "hash": "ed0a9a756a254ee9"},
            "max_modifier_0": {"atom_id": "ability.maximum _magic _damage.modifier_0", "hash": "1e9f85c82f8835bf"},
        },
    }
)

TIDES_OF_BLOOD_BOUNDARY_RECEIPT: Mapping[str, Any] = MappingProxyType(
    {
        "health_cost": {
            "name": "Tides of Blood health cost (boundary)",
            "priced": False,
            "cost_percent_at_min_charge": 2.0,
            "cost_percent_at_max_charge": 8.0,
            "free_below_fraction_of_max_health": 0.12,
            "source": {
                "wiki": {
                    "revision_id": 2864482,
                    "row": "the cached cost row units prose '2% / 4% / 6% / "
                    "8% (based on charge time)' (values zeroed) + effects[4] "
                    "prose",
                },
                "boundary": "no attacker current-health input exists",
            },
        },
        "slow": {
            "name": "Tides of Blood slow (utility boundary)",
            "priced": False,
            "slow_level_1": 40.0,
            "slow_level_5": 60.0,
            "duration_seconds": 0.5,
            "requires_full_ramp": True,
            "full_charge_only": True,
            "source": {
                "wiki": {
                    "revision_id": 2864482,
                    "row": "the cached Slow row [40..60]% + effects[2] "
                    "prose 'charged for at least 1 second'",
                },
                "boundary": "utility, not modeled",
            },
        },
    }
)

@ranked_slot
def _tides_of_blood(ctx: SlotCtx, ability: dict[str, Any], rank: int) -> dict[str, Any] | None:

    raw_fraction = ctx.option("e_charge_fraction")
    if isinstance(raw_fraction, bool):
        raise ValueError("e_charge_fraction must be a number, not a bool")
    fraction = min(max(float(raw_fraction), 0.0), 1.0)

    champion_data = {"name": ctx.champion_name, "abilities": ctx.abilities}

    def _row(attribute: str, modifier_index: int) -> float:
        atom = required_ability_atom(
            ctx.champion_name,
            champion_data,
            "E",
            query=AbilityAtomQuery(
                source=f"Vladimir.E[0].effects[1].leveling[{0 if 'Minimum' in attribute else 1}]"
                f".modifiers[{modifier_index}]",
                behavior="ability",
                evidence_prefix=f"{attribute}@effects[1]",
            ),
        )
        return ranked_ability_atom_value(atom, rank, source=f"E {attribute}")

    def _interp(attribute: str, modifier_index: int) -> float:
        minimum = _row(attribute, modifier_index)
        maximum = _row("Maximum Magic Damage" if "Minimum" in attribute else attribute, modifier_index,)
        return minimum + (maximum - minimum) * fraction

    flat = _interp("Minimum Magic Damage", 0)
    total = (
        flat
        + _interp("Minimum Magic Damage", 1) / 100.0 * float(ctx.stats["health"])
        + _interp("Minimum Magic Damage", 2) / 100.0 * float(ctx.stats["ability_power"])
    )
    cooldown_atom = required_ability_atom(
        ctx.champion_name,
        champion_data,
        "E",
        query=AbilityAtomQuery(source="Vladimir.E[0].cooldown", behavior="timing", evidence_prefix="cooldown.modifiers[0]",),
    )
    cooldown = ranked_ability_atom_value(cooldown_atom, rank, source="E cooldown")
    entry = damage_entry(ability_name(ability), rank, cooldown, total, "magic", event_order_certified="single_hit",)
    hp_percent = _interp("Minimum Magic Damage", 1)
    ap_percent = _interp("Minimum Magic Damage", 2)
    entry["detail"] = (
        f"{fraction * 100:g}% charge ({fraction * _E_CHARGE_RAMP_SECONDS:g}s of "
        f"the {_E_CHARGE_RAMP_SECONDS:g}s ramp; {_E_CHANNEL_SECONDS:g}s channel): "
        f"flat {flat:g} + {hp_percent:g}% maximum health + "
        f"{ap_percent:g}% AP"
    )
    return entry

_R_HEMOPLAGUE_INCREASE = data_value(_VLAD_R_SPELL, "DamageAmp") / 100.0

def _apply_hemoplague(result: dict[str, Any]) -> None:
    parts = result.get("parts", ())
    if not parts:
        return
    scaled = []
    for part in parts:
        amount = float(part.amount) * (1.0 + _R_HEMOPLAGUE_INCREASE)
        scaled.append(
            DamagePart(
                part.damage_type,
                amount=amount,
                count=part.count,
                hp_scaled_damage=part.hp_scaled_damage,
                crit_effectiveness=part.crit_effectiveness,
                basic_damage=part.basic_damage,
                bonus_ad_ratio=part.bonus_ad_ratio,
                dot_stack_scaled=part.dot_stack_scaled,
                time_offset=part.time_offset,
                hit_interval=part.hit_interval,
                cc_kind=part.cc_kind,
                cc_duration=part.cc_duration,
                skillshot=part.skillshot,
            )
        )
    result["parts"] = tuple(scaled)
    total = sum(float(part.amount) * max(1, int(part.count)) for part in scaled)
    result["total_raw"] = total
    if "damage_by_type" in result:
        result["damage_by_type"] = {dtype: amount * (1.0 + _R_HEMOPLAGUE_INCREASE) for dtype, amount in result["damage_by_type"].items()}

_hemoplague_amp = amp_slot("r_hemoplague_debuff", _apply_hemoplague)

MODULE_CC = {"Q": "none", "W": "slow", "E": "slow", "R": "none", "P": "none"}

parse_abilities, SLOTS, ASSUMPTIONS, SOURCES, OPTIONS = build_packet_module(
    "Vladimir",
    PACKET_SHA256,
    assumption_overrides=(
        "Sanguine Pool prices all 4 pool ticks, per-tick x 4 == Total Magic Damage.",
        "They land at 0.5-second intervals over 2 seconds.",
    ),
    single_hit_slots=frozenset({"Q"}),
    packet_part_timings={"R": {"time_offset": _R_INFECTION_SECONDS}},
    slot_parsers={
        "W": repeat_damage_parser(
            attr="Magic Damage Per Tick",
            dmg_type="magic",
            count=4,
            time_offset=0.5,
            hit_interval=0.5,
            dot_duration=2.0,
        ),
        "E": _tides_of_blood,
        "hemoplague": _hemoplague_amp,
    },
    cc_kinds=MODULE_CC,
)

MODULE_COVERAGE = coverage(no_damage="P")

def derive_self_healing(ctx: SelfHealCtx) -> list[dict[str, Any]]:
    healing = []
    q_rank = _healing.parsed_rank(ctx.ability_damages, "Q")
    q_heal = extract_named(_healing.ability_json(ctx.champion_data, "Q"), "Heal", q_rank, ctx.champion_stats,)
    for payment in ctx.payments(_healing.HealAnchor.CAST, "Q"):
        event = payment.event
        _healing.heal_from_damage(healing, event, q_heal, "Transfusion", link_to_damage=False)
    for event in _healing.attributed_events(ctx.damage_events, lambda source, _event: source == "W"):
        dealt = _healing.ledger_pre_mitigation_damage(event)
        _healing.heal_from_damage(healing, event, 0.30 * dealt, "Sanguine Pool")
    r_rank = _healing.parsed_rank(ctx.ability_damages, "R")
    r_heal = extract_named(_healing.ability_json(ctx.champion_data, "R"), "Heal", r_rank, ctx.champion_stats,)
    r_reduced = extract_named(_healing.ability_json(ctx.champion_data, "R"), "Reduced Heal", r_rank, ctx.champion_stats,)
    for payment in ctx.payments(_healing.HealAnchor.CAST, "R"):
        event = payment.event
        _healing.heal_from_damage(healing, event, r_heal, "Hemoplague", later_target_amount=r_reduced, link_to_damage=False,)
    return healing

SELF_HEALING_RULE = self_healing_rule("Vladimir")(derive_self_healing)
