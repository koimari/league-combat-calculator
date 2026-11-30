import math
import re
from typing import Any

from .. import healing_helpers as _healing
from ..ability_atoms import ability_field, ability_payload
from ..ability_prose import CachedSentence
from ..ability_spec import DamagePart
from ..binary_roots import (calculation_coefficient, calculation_constant, calculation_interpolation, data_value, spell_object,)
from .engine import ONHIT, SlotCtx
from .healing_contract import SelfHealCtx, self_healing_rule
from .module_helpers import ability_cast_times, ability_slot
from .packet_module import build_packet_module
from .slot_entries import damage_entry, on_hit_entry
from .slot_extract import ability_name
from .slotlib import simple_damage

PACKET_SHA256 = "62dd25de0191c8de67cec4f56eaebf7ad2bfa32cf704569b553e18049647d228"

_MORDEKAISER_P_SPELL = spell_object("Mordekaiser", "MordekaiserPassive")
_P_ON_HIT_AP_RATIO = data_value(_MORDEKAISER_P_SPELL, "PercentAPAddedToAutos")
_P_RISE_STACKS = int(data_value(_MORDEKAISER_P_SPELL, "MaximumStacks"))
_P_AURA_BASE = calculation_constant(_MORDEKAISER_P_SPELL, "AuraDamagePerStack")
_P_AURA_AP_RATIO = calculation_coefficient(_MORDEKAISER_P_SPELL, "AuraDamagePerStack")
_P_AURA_HEALTH_LEVEL_1, _P_AURA_HEALTH_LEVEL_18 = calculation_interpolation(_MORDEKAISER_P_SPELL, "PercentHealthForAura")
_P_AURA_TICK_SECONDS = 1.0

_E_CLAW_SECONDS = data_value(spell_object("Mordekaiser", "MordekaiserE"), "DelayBeforeMovement")

_R_DRAIN = CachedSentence(
    re.compile(r"healing himself for\s+(?P<value>\d+(?:\.\d+)?)%\s+of their maximum health", re.IGNORECASE,),
    missing=(
        "Mordekaiser R (Realm of Death): the cached active no longer states "
        "the soul drain ('healing himself for N% of their maximum health')"
    ),
)

@ability_slot("P")
def _darkness_rise_on_hit(ctx: SlotCtx, ability: dict[str, Any]) -> dict[str, Any] | None:
    per_hit = _P_ON_HIT_AP_RATIO * float(ctx.stat("ability_power"))
    entry = on_hit_entry(ability_name(ability), per_hit, "magic")
    entry["detail"] = (
        f"{per_hit:g} bonus magic damage on-hit ({_P_ON_HIT_AP_RATIO * 100:g}% AP) "
        "on every basic attack; the aura is the passive_darkness_rise row"
    )
    return entry

_darkness_rise_on_hit.phase = ONHIT

def _stacking_hit_times(ctx: SlotCtx, duration: float) -> list[float]:
    hits = list(ctx.ambient_swings(duration))
    hits.extend(time + (_E_CLAW_SECONDS if slot == "E" else 0.0) for time, slot in ability_cast_times(ctx, duration, ("Q", "E")))
    return sorted(hits)

def _darkness_rise_aura(ctx: SlotCtx) -> dict[str, Any] | None:
    ability = ctx.ability("P")
    duration = float(ctx.option("fight_duration_seconds"))
    if ability is None or duration <= 0.0:
        return None
    hits = _stacking_hit_times(ctx, duration)
    if len(hits) < _P_RISE_STACKS:
        return None
    rise_at = hits[_P_RISE_STACKS - 1]
    ticks = math.floor((duration - rise_at) / _P_AURA_TICK_SECONDS)
    if ticks <= 0:
        return None
    health_percent = (_P_AURA_HEALTH_LEVEL_1 + (_P_AURA_HEALTH_LEVEL_18 - _P_AURA_HEALTH_LEVEL_1) * (ctx.level - 1) / 17.0)
    per_tick = (
        _P_AURA_BASE
        + _P_AURA_AP_RATIO * float(ctx.stat("ability_power"))
        + health_percent / 100.0 * float(ctx.target_stat("target_max_health"))
    )
    entry = damage_entry(f"{ability_name(ability)} (aura)", ctx.level, 0.0, per_tick * ticks, "magic")
    entry["parts"] = (DamagePart("magic", per_tick, count=ticks),)
    entry["proc_count"] = 1
    entry["timeline_event_model"] = "module_walk"
    entry["damage_events"] = [
        {"time": rise_at + index * _P_AURA_TICK_SECONDS, "damage_type": "magic", "damage": per_tick, "event_precision": "exact"}
        for index in range(1, ticks + 1)
    ]
    entry["event_phase"] = "effect"
    entry["detail"] = (
        f"Darkness Rise from the {_P_RISE_STACKS}rd stacking hit at "
        f"{rise_at:.2f}s: {ticks} tick(s) of {per_tick:.1f} magic damage "
        f"({_P_AURA_BASE:g} + {_P_AURA_AP_RATIO * 100:g}% AP + "
        f"{health_percent:.2f}% of the target's maximum health) per second"
    )
    return entry

def _realm_of_death(compiled):
    def parse(ctx: SlotCtx) -> dict[str, Any] | None:
        entry = compiled(ctx)
        if entry is None or ctx.rank_for("R") < 1:
            return entry
        if int(ctx.target_stat("roster_target_index")) != 0:
            return entry
        percent = _R_DRAIN.value(ctx.ability("R") or {})
        amount = percent / 100.0 * float(ctx.target_stat("target_max_health"))
        if amount <= 0.0:
            return entry
        entry["self_heal_state"] = {"percent": percent, "amount": amount}
        entry["detail"] = (
            f"{str(entry.get('detail', '')).strip()} Soul drain: {percent:g}% "
            f"of the target's maximum health ({amount:.1f})."
        ).strip()
        return entry

    return parse

MODULE_CC = {"Q": "none", "E": "pull", "P": "none", "passive_darkness_rise": "none", "W": "none", "R": "slow"}

parse_abilities, SLOTS, ASSUMPTIONS, SOURCES, OPTIONS = build_packet_module(
    "Mordekaiser",
    PACKET_SHA256,
    packet_part_timings={"E": {"time_offset": _E_CLAW_SECONDS}},
    slot_parsers={
        "Q": simple_damage(attr="Magic Damage", dmg_type="magic", event_order_certified="single_hit",),
        "P": _darkness_rise_on_hit,
        "passive_darkness_rise": _darkness_rise_aura,
    },
    slot_wrappers={"R": _realm_of_death},
    cc_kinds=MODULE_CC,
)

def derive_self_healing(ctx: SelfHealCtx) -> list[dict[str, Any]]:
    healing: list[dict[str, Any]] = []
    realm = ability_payload(ctx.ability_damages, "R").get("self_heal_state")
    if isinstance(realm, dict):
        amount = float(ability_field(realm, "amount", form="self_heal_state"))
        healing.extend(
            {"time": cast_time, "amount": amount, "source": "Realm of Death", "kind": "champion_ability", "actor_wide": True}
            for cast_time in _healing.cast_slot_times(ctx.cast_timeline, "R")
        )
    return healing

SELF_HEALING_RULE = self_healing_rule("Mordekaiser")(derive_self_healing)
