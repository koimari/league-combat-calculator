from __future__ import annotations

from collections.abc import Mapping
from types import MappingProxyType
from typing import Any, NamedTuple

from ..ability_spec import DamagePart
from ..binary_roots import calculation_coefficient, data_value_at_rank, spell_object
from .charge_cadence import ChargeRule
from .engine import SlotCtx, build_parser
from .module_helpers import (no_damage, no_damage_slot, ranked_slot, require_named_leveling,)
from .slot_control import extract_recharge
from .slot_entries import damage_entry
from .slot_extract import (ability_name, extract_cast_time, extract_cooldown, extract_named,)
from .source_receipts import state_receipt

_HEIMER_Q_SPELL = spell_object("Heimerdinger", "HeimerdingerQ")
_HEIMER_R_SPELL = spell_object("Heimerdinger", "HeimerdingerR")

def _turret_damage(ctx: SlotCtx) -> dict[str, Any] | None:
    ability = ctx.ability("Q", min(max(int(ctx.option("q_variant")), 0), 1))
    if ability is None:
        return None
    variant = min(max(int(ctx.option("q_variant")), 0), 1)
    rank = ctx.rank_for("Q")
    if rank < 1:
        return None
    turret_count = min(max(int(ctx.option("q_turrets")), 1), 3)
    attacks = min(max(int(ctx.option("q_turret_attacks")), 1), 12)
    ap = ctx.stat("ability_power")
    if variant == 0:
        shot = (data_value_at_rank(_HEIMER_Q_SPELL, "BaseDamage", rank) + data_value_at_rank(_HEIMER_Q_SPELL, "TurretAPRatio", rank) * ap)
        beam = (data_value_at_rank(_HEIMER_Q_SPELL, "BaseDamageBeam", rank) + data_value_at_rank(_HEIMER_Q_SPELL, "BeamAPRatio", rank) * ap)
        name = "H-28G Evolution Turret"
    else:
        r_rank = min(max(ctx.rank_for("R"), 1), 3)
        shot = (data_value_at_rank(_HEIMER_R_SPELL, "QUltBaseDamage", r_rank) + calculation_coefficient(_HEIMER_R_SPELL, "QUltDamage") * ap)
        beam = (
            data_value_at_rank(_HEIMER_R_SPELL, "QUltBaseDamageBeam", r_rank)
            + calculation_coefficient(_HEIMER_R_SPELL, "QUltDamageBeam") * ap
        )
        name = "H-28Q Apex Turret"
    total_shots = turret_count * attacks
    beam_count = min(max(int(ctx.option("q_beams")), 0), turret_count)
    parts = [DamagePart("magic", shot, count=total_shots, time_offset=0.0, hit_interval=1.0 if variant else 1.75,)]
    if beam_count:
        parts.append(DamagePart("magic", beam, count=beam_count, time_offset=2.0, hit_interval=1.0))
    cooldown = extract_recharge(ctx.ability("Q", 0), rank)
    entry = damage_entry(name, rank, cooldown, sum(p.amount * p.count for p in parts), "magic",)
    entry["parts"] = tuple(parts)
    entry["event_order_certified"] = "sourced turret attack and beam cadence"
    entry["detail"] = (f"{turret_count} {name} unit(s), {attacks} shot(s) each, {beam_count} charged beam(s).")
    return entry

_W_LATER_TIME_OFFSET = 0.35
_W_HIT_INTERVAL = 0.08
_E_TIME_OFFSET = 0.6
_E_UPGRADED_VALUES = (100.0, 200.0, 300.0)
_E_UPGRADED_AP_RATIO = 0.60

class _MicroRocketsRule(NamedTuple):
    first_row_attribute: str
    subsequent_row_attribute: str
    first_time_source: str
    subsequent_time_offset: float
    hit_interval: float
    default: int
    min: int
    max: int
    source: Mapping[str, Any]

    def public_receipt(self) -> dict[str, Any]:
        return state_receipt("Heimerdinger — Hextech Micro-Rockets (W)", self)

HEIMER_W_ROCKETS_RULE = _MicroRocketsRule(
    first_row_attribute="Initial Rocket Magic Damage",
    subsequent_row_attribute="Subsequent Rocket Magic Damage",
    first_time_source="cached W castTime",
    subsequent_time_offset=_W_LATER_TIME_OFFSET,
    hit_interval=_W_HIT_INTERVAL,
    default=5,
    min=1,
    max=5,
    source=MappingProxyType(
        {
            "label": "Local League Wiki cache — Heimerdinger W template",
            "url": "https://wiki.leagueoflegends.com/en-us/Template:Data_Heimerdinger/W",
            "revision_id": 2864243,
            "revision_timestamp": "2019-11-03T20:09:52Z",
            "parent_revision_id": 4025016,
            "note": "the first rocket lands on the cached W castTime; "
            "subsequent_time_offset/hit_interval are module-authored "
            "(no JSON home), flagged uncertified.",
        }
    ),
)

class _GrenadeRule(NamedTuple):
    base_row_attribute: str
    upgraded_values: tuple[float, ...]
    upgraded_ap_ratio: float
    time_offset: float
    one_instance: bool
    source: Mapping[str, Any]

    def public_receipt(self) -> dict[str, Any]:
        return state_receipt("Heimerdinger — CH-2/CH-3X Electron Storm Grenade (E)", self)

HEIMER_E_GRENADE_RULE = _GrenadeRule(
    base_row_attribute="Magic Damage",
    upgraded_values=_E_UPGRADED_VALUES,
    upgraded_ap_ratio=_E_UPGRADED_AP_RATIO,
    time_offset=_E_TIME_OFFSET,
    one_instance=True,
    source=MappingProxyType(
        {
            "label": "Local League Wiki cache — Heimerdinger E template",
            "url": "https://wiki.leagueoflegends.com/en-us/Template:Data_Heimerdinger/E",
            "revision_id": 2864389,
            "revision_timestamp": "2019-11-03T20:12:23Z",
            "parent_revision_id": 4025016,
            "note": "upgraded_values/upgraded_ap_ratio come from the "
            "half-parsed E[1] attribute string (no modifiers/atoms); "
            "time_offset is module-authored (no JSON home) — flagged "
            "uncertified.",
        }
    ),
)

@ranked_slot
def _micro_rockets(ctx: SlotCtx, ability: dict[str, Any], rank: int) -> dict[str, Any] | None:
    rockets = min(max(int(ctx.option("w_rockets")), 1), 5)
    require_named_leveling("Heimerdinger", ability, "Initial Rocket Magic Damage")
    require_named_leveling("Heimerdinger", ability, "Subsequent Rocket Magic Damage")
    first = extract_named(ability, "Initial Rocket Magic Damage", rank, ctx.stats, ctx.target)
    later = extract_named(ability, "Subsequent Rocket Magic Damage", rank, ctx.stats, ctx.target)
    parts = [DamagePart("magic", first, time_offset=extract_cast_time(ability))]
    if rockets > 1:
        parts.append(DamagePart("magic", later, count=rockets - 1, time_offset=_W_LATER_TIME_OFFSET, hit_interval=_W_HIT_INTERVAL,))
    entry = damage_entry(ability_name(ability), rank, extract_cooldown(ability, rank), first + later * (rockets - 1), "magic",)
    entry["parts"] = tuple(parts)
    entry["detail"] = (f"{rockets} authored rockets; subsequent rockets use the reduced champion damage row.")
    return entry

def _grenade(ctx: SlotCtx) -> dict[str, Any] | None:
    variant = min(max(int(ctx.option("e_upgrade")), 0), 1)
    ranked = ctx.ranked("E", variant)
    if ranked is None:
        return None
    ability, rank = ranked
    if variant == 0:
        require_named_leveling("Heimerdinger", ability, "Magic Damage")
        value = extract_named(ability, "Magic Damage", rank, ctx.stats, ctx.target)
    else:
        r_rank = min(max(ctx.rank_for("R"), 1), 3)
        value = _E_UPGRADED_VALUES[r_rank - 1] + _E_UPGRADED_AP_RATIO * ctx.stat("ability_power")
    entry = damage_entry(ability_name(ability), rank, extract_cooldown(ctx.ability("E", 0), rank), value, "magic",)
    entry["parts"] = (DamagePart("magic", value, time_offset=_E_TIME_OFFSET),)
    entry["detail"] = ("One champion damage instance; bounces, stun and slow are sourced control state.")
    return entry

_upgrade = no_damage_slot(
    "The ultimate is an empowerment toggle; its selected Q/W/E variant "
    "carries the outgoing damage.",
    name="UPGRADE!!!",
)

SLOTS = {
    "P": lambda ctx: no_damage(ctx, name="Hextech Affinity", reason="The passive is movement speed near allied structures or turrets.",),
    "Q": _turret_damage,
    "W": _micro_rockets,
    "E": _grenade,
    "R": _upgrade,
}
MODULE_CC = {"Q": "none", "W": "none", "E": "slow", "P": "none", "R": "none"}

CHARGE_RULES = {
    "Q": ChargeRule(
        why=(
            "Q (H-28G Evolution Turret) banks turrets on its cached 20s "
            "rechargeRate, which this slot already prices; pricing the "
            "1s inter-deploy cooldown instead scheduled 9 deploys in a "
            "10s fight. The cached stock of 3 is not spent here: a "
            "turret stays and attacks rather than landing a hit, so the "
            "deploys are not casts to bank. The field cap IS cached, "
            "'Up to 3 H-28G Evolution Turrets can be deployed at a time', "
            "and the q_turrets option already prices exactly that many, "
            "which is why this slot banks one deploy and not three."
        ),
        charges=1,
    )
}
parse_abilities = build_parser(SLOTS, "Heimerdinger", cc_kinds=MODULE_CC, charge_rules=CHARGE_RULES)
