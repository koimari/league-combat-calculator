import re
from typing import Any

from ..ability_prose import CachedSentence
from ..ability_spec import DamagePart
from ..binary_roots import (calculation_coefficient, calculation_interpolation, data_value, spell_object,)
from .contract_vocabulary import coverage
from .engine import ONHIT, SlotCtx
from .module_helpers import ability_slot, no_damage_slot, ranked_slot
from .packet_module import build_packet_module
from .slot_cc import CC_PER_PART
from .slot_entries import damage_entry, on_hit_entry
from .slot_extract import (PER_LEVEL_SCALING, ability_name, extract_cooldown, extract_named, extract_value, find_named_leveling,)

PACKET_SHA256 = "4729cb0ee938dd410196bc3e6ea901bac4caf07fbe25859ce9532c9bf6648aea"

_R_DEFAULT_OVERWHELM_STACKS = 3
_R_PER_STACK_AP_RATIO = 0.04

_MEL_P_SPELL = spell_object("Mel", "MelPassive")
_P_MISSILES_PER_CAST = int(data_value(_MEL_P_SPELL, "PassiveBonusMissiles"))
_P_MAX_MISSILES = int(data_value(_MEL_P_SPELL, "MaxPassiveBonusMissiles"))
_P_WINDOW_DURATION = data_value(_MEL_P_SPELL, "BonusAttackDuration")
_P_MISSILE_AP_RATIO = calculation_coefficient(_MEL_P_SPELL, "PassiveBonusMissileDamage")
_P_MISSILE_LEVEL_1, _P_MISSILE_LEVEL_18 = calculation_interpolation(_MEL_P_SPELL, "PassiveBonusMissileDamage")
_P_PER_MISSILE_TOLERANCE = 0.01
_P_TOTAL_TOLERANCE = 0.06
_P_ARMED_BY = ("Q", "W", "E", "R")

_OVERWHELM_EXECUTE_BOUNDARY = (
    "Overwhelm (P mechanic 2) stores 50/60/70/80 (+ 10% AP) magic damage "
    "with the first stack and 2/3/4/5 (+ 0.75% AP) more per stack, and "
    "detonates only when 'the total POST-MITIGATION damage stored "
    "exceeds the target's current health and shields'.  It is a kill "
    "boundary, priced as neither damage nor an execute ratio: the "
    "engine's execute seam (execute_threshold_ratio, Zeri's Living "
    "Battery) takes a fraction of the target's MAXIMUM health, and "
    "Zeri's threshold is itself a health value.  Mel's threshold is a "
    "DAMAGE quantity whose post-mitigation size depends on the target's "
    "magic resistance and on Mel's own magic penetration at fight time; "
    "a champion module parses before mitigation exists and owns no "
    "mitigation function, so the only ratio it could stamp is the "
    "unmitigated one — strictly larger than the real threshold, i.e. "
    "invented kills.  The slot therefore documents the mechanic and "
    "prices Searing Brilliance only."
)

def _searing_brilliance_per_missile(ctx: SlotCtx, ability: dict[str, Any]) -> float:
    leveling = find_named_leveling(ability, PER_LEVEL_SCALING, occurrence=0)
    modifiers = (leveling or {}).get("modifiers") or []
    values = list(modifiers[0].get("values") or []) if modifiers else []
    if not values:
        raise ValueError(
            "Mel P (Searing Brilliance) is missing its cached "
            f"{PER_LEVEL_SCALING!r} row; the blazing-projectile damage "
            "cannot be sourced"
        )
    index = min(max(int(ctx.level), 1), len(values)) - 1
    cached = float(values[index])
    interpolated = _P_MISSILE_LEVEL_1 + (_P_MISSILE_LEVEL_18 - _P_MISSILE_LEVEL_1) * (index / 17.0)
    if abs(cached - interpolated) > _P_PER_MISSILE_TOLERANCE:
        raise ValueError(
            "Mel P (Searing Brilliance) projectile damage drifted: the game "
            f"file interpolates {interpolated:.6g} at level {index + 1}, the "
            f"cached wiki {PER_LEVEL_SCALING!r} row gives {cached:.6g}"
        )

    total_leveling = find_named_leveling(ability, PER_LEVEL_SCALING, occurrence=1)
    total_modifiers = (total_leveling or {}).get("modifiers") or []
    total_values = (list(total_modifiers[0].get("values") or []) if total_modifiers else [])
    if not total_values:
        raise ValueError(
            "Mel P (Searing Brilliance) is missing its cached maximum-stack "
            f"{PER_LEVEL_SCALING!r} row; the {_P_MAX_MISSILES}-projectile cap "
            "cannot be corroborated"
        )
    cached_total = float(total_values[min(index, len(total_values) - 1)])
    if abs(cached_total - _P_MAX_MISSILES * cached) > _P_TOTAL_TOLERANCE:
        raise ValueError(
            "Mel P (Searing Brilliance) stack cap drifted: the cached "
            f"maximum-stack row gives {cached_total:.6g} at level "
            f"{index + 1}, which is not {_P_MAX_MISSILES} x the cached "
            f"per-projectile {cached:.6g}"
        )
    return cached + _P_MISSILE_AP_RATIO * float(ctx.stat("ability_power") or 0.0)

@ability_slot("P")
def _searing_brilliance(ctx: SlotCtx, ability: dict[str, Any]) -> dict[str, Any] | None:
    per_missile = _searing_brilliance_per_missile(ctx, ability)
    missiles = int(ctx.option("p_searing_brilliance_missiles"))
    missiles = max(0, min(missiles, _P_MAX_MISSILES))
    name = ability_name(ability)
    entry = on_hit_entry(name, per_missile * missiles, "magic")
    entry["on_hit"]["empower_window"] = {
        "armed_by": _P_ARMED_BY,
        "duration": _P_WINDOW_DURATION,
        "charges_per_arm": 1,
        "max_charges": 1,
        "consumed_by": ("auto",),
    }
    entry["certified_constants"] = {
        "missiles_per_cast": _P_MISSILES_PER_CAST,
        "max_missiles": _P_MAX_MISSILES,
        "window_duration": _P_WINDOW_DURATION,
        "missile_ap_ratio": _P_MISSILE_AP_RATIO,
        "missile_level_1": _P_MISSILE_LEVEL_1,
        "missile_level_18": _P_MISSILE_LEVEL_18,
    }
    entry["detail"] = (
        f"{missiles} blazing projectile(s) of {per_missile:.6g} magic damage "
        f"on the empowered attack (level {ctx.level}); an ability cast arms "
        f"one empowered attack for {_P_WINDOW_DURATION:g}s, stacking "
        f"{_P_MISSILES_PER_CAST} projectiles per cast up to {_P_MAX_MISSILES}. "
        + _OVERWHELM_EXECUTE_BOUNDARY
    )
    return entry

_searing_brilliance.phase = ONHIT

_rebuttal = no_damage_slot(
    "Rebuttal shields Mel (80-200 + 70% AP) and reflects enemy "
    "projectiles at 40-60% (+ 5% per 100 AP) of their original "
    "damage; no enemy projectile source is modeled — the target "
    "never casts — so the slot prices no damage. The game binary's "
    "MelW carries only DamagePercent and ShieldAmount, and no "
    "damage.* atom exists for MelW."
)

_OVERWHELM_STACK_LIFE = CachedSentence(
    re.compile(r"apply a stack of Overwhelm[^.]*?for (?P<value>\d+(?:\.\d+)?) seconds"),
    missing=("Mel P: the cached innate no longer states Overwhelm's stack life " "('apply a stack of Overwhelm ... for N seconds')"),
)
_R_MAX_OVERWHELM_STACKS = 50

def _overwhelm_window(ctx: SlotCtx) -> dict[str, Any]:
    return {
        "arming_slots": (),
        "max_stacks": _R_MAX_OVERWHELM_STACKS,
        "hits_required": _R_MAX_OVERWHELM_STACKS,
        "stacks_from_swings": True,
        "stacks_from_ability_hits": True,
        "stack_seconds": _OVERWHELM_STACK_LIFE.value(ctx.ability("P") or {}),
        "armed_at_start": False,
        "requested": False,
    }

@ranked_slot
def _golden_eclipse(ctx: SlotCtx, ability: dict[str, Any], rank: int) -> dict[str, Any] | None:
    flat_share = extract_named(ability, "Magic Damage", rank, ctx.stats, ctx.target)
    per_stack = extract_value(ability, "Magic Damage", rank, modifier_index=2)
    per_stack += _R_PER_STACK_AP_RATIO * float(ctx.stat("ability_power") or 0.0)
    requested = ctx.options.get("r_overwhelm_stacks")
    stacks = int(requested if requested is not None else _R_DEFAULT_OVERWHELM_STACKS)
    stacks = max(0, min(stacks, _R_MAX_OVERWHELM_STACKS))
    total = flat_share + per_stack * stacks
    entry = damage_entry(ability_name(ability), rank, extract_cooldown(ability, rank), total, "magic", event_order_certified="single_hit",)
    if requested is None:
        window = _overwhelm_window(ctx)
        entry["parts"] = (DamagePart("magic", total, stack_scaled_damage=lambda level: flat_share + per_stack * level,),)
        entry["stack_window"] = window
        entry["detail"] = (
            f"{flat_share:g} flat + {per_stack:g} per Overwhelm stack; the "
            "fight counts the damage instances that applied them inside "
            f"their {window['stack_seconds']:g}s window"
        )
    else:
        entry["detail"] = (f"{flat_share:g} flat + {per_stack:g} per Overwhelm stack x " f"{stacks} stack(s)")
    return entry

@ranked_slot
def _radiant_volley(ctx: SlotCtx, ability: dict[str, Any], rank: int) -> dict[str, Any] | None:
    initial = extract_named(ability, "Initial Explosion Magic Damage", rank, ctx.stats, ctx.target)
    subsequent = extract_named(ability, "Magic Damage per Subsequent Explosion", rank, ctx.stats, ctx.target)
    bolts = max(1, int(extract_value(ability, "Number of Bolts", rank)))
    total = initial + subsequent * (bolts - 1)
    entry = damage_entry(ability_name(ability), rank, extract_cooldown(ability, rank), total, "magic",)
    interval = 0.5 / bolts
    entry["parts"] = (
        DamagePart("magic", amount=initial, time_offset=0.0),
        DamagePart("magic", amount=subsequent, count=bolts - 1, time_offset=interval, hit_interval=interval,),
    )
    entry["detail"] = (f"{bolts} bolts: initial explosion {initial:g} + {bolts - 1} x " f"subsequent {subsequent:g} over the 0.5s volley")
    return entry

@ranked_slot
def _solar_snare(ctx: SlotCtx, ability: dict[str, Any], rank: int) -> dict[str, Any] | None:
    orb = extract_named(ability, "Orb Magic Damage", rank, ctx.stats, ctx.target)
    per_tick = extract_named(ability, "Field Magic Damage per Tick", rank, ctx.stats, ctx.target)
    total = orb + per_tick * 4
    entry = damage_entry(ability_name(ability), rank, extract_cooldown(ability, rank), total, "magic",)
    entry["parts"] = (
        DamagePart("magic", amount=orb, time_offset=0.0, cc_kind="root"),
        DamagePart("magic", amount=per_tick, count=4, time_offset=0.5, hit_interval=0.125, cc_kind="slow",),
    )
    entry["dot_duration"] = 0.5
    entry["detail"] = (f"orb {orb:g} + 4 field ticks of {per_tick:g} (0.5s DoT at " "8 ticks/s, game-file MelE DoTDuration)")
    return entry

MODULE_CC = {"P": "none", "Q": "none", "E": CC_PER_PART, "R": "none", "W": "none"}

parse_abilities, SLOTS, ASSUMPTIONS, SOURCES, OPTIONS = build_packet_module(
    "Mel",
    PACKET_SHA256,
    slot_parsers={"P": _searing_brilliance, "W": _rebuttal, "Q": _radiant_volley, "E": _solar_snare, "R": _golden_eclipse},
    cc_kinds=MODULE_CC,
)

MODULE_COVERAGE = coverage(no_damage="W")
