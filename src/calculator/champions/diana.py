from typing import Any

from ..ability_spec import DamagePart
from ..binary_roots import data_value, spell_object
from .engine import BUFF, SlotCtx, build_parser
from .module_helpers import ability_slot, ranked_slot
from .slot_entries import damage_entry
from .slot_extract import (ability_name, extract_cooldown, extract_named, find_named_leveling, sum_modifiers,)
from .slotlib import simple_damage

_DIANA_PASSIVE_SPELL = spell_object("Diana", "DianaPassive")
_CLEAVE_EVERY_N_ATTACKS = int(data_value(_DIANA_PASSIVE_SPELL, "AttackCount"))
_R_MAX_CHAMPIONS_PULLED = 5

_DIANA_R_SPELL = spell_object("Diana", "DianaR")
_R_BEAM_SECONDS = data_value(_DIANA_R_SPELL, "Delay")

_TRIPLED_AS_OCCURRENCE = 1

@ability_slot()
def _moonsilver_blade(ctx: SlotCtx, ability: dict[str, Any]) -> dict[str, Any] | None:
    leveling = find_named_leveling(ability, "Per-Level Scaling", occurrence=_TRIPLED_AS_OCCURRENCE)
    if leveling is None:
        raise ValueError("Diana P: second 'Per-Level Scaling' leveling entry (tripled " "attack speed) missing from the ability JSON")
    tripled_as = sum_modifiers(leveling, ctx.level)

    ctx.stats["bonus_attack_speed"] = ctx.stat("bonus_attack_speed") + tripled_as
    ctx.stats["attack_speed"] = ctx.stat("attack_speed") + ctx.stat("attack_speed_ratio") * (tripled_as / 100.0)

    entry = damage_entry(ability_name(ability), ctx.level, 0.0, 0.0, "magic")
    entry["stat_buff"] = {"bonus_attack_speed": tripled_as}
    entry["detail"] = (f"+{tripled_as:g}% bonus attack speed (tripled post-cast value, " f"assumed always active)")
    return entry

_moonsilver_blade.phase = BUFF

@ability_slot("P")
def _moonsilver_cleave(ctx: SlotCtx, ability: dict[str, Any]) -> dict[str, Any] | None:
    duration = ctx.options.get("fight_duration_seconds")
    if duration is None:
        return None

    swings = ctx.ambient_swings(float(duration))
    num_autos = len(swings)
    cleaves = num_autos // _CLEAVE_EVERY_N_ATTACKS
    if cleaves <= 0:
        return None

    per_cleave = extract_named(ability, "Bonus Magic Damage", ctx.level, ctx.stats, ctx.target)
    return {
        "name": "Moonsilver Blade (cleave)",
        "damage_type": "magic",
        "total_raw": per_cleave * cleaves,
        "parts": (DamagePart("magic", per_cleave),),
        "proc_count": cleaves,
        "damage_events": [
            {"time": time, "damage_type": "magic", "damage": per_cleave, "event_precision": "exact"}
            for time in swings[_CLEAVE_EVERY_N_ATTACKS - 1 :: _CLEAVE_EVERY_N_ATTACKS]
        ],
        "event_phase": "auto",
        "unit": "cleaves",
        "detail": (f"every 3rd basic attack: {cleaves} cleave(s) from " f"{num_autos} auto(s) over {float(duration):g}s"),
    }

@ranked_slot
def _lunar_rush(ctx: SlotCtx, ability: dict[str, Any], rank: int) -> dict[str, Any] | None:

    per_dash = extract_named(ability, "Magic Damage", rank, ctx.stats, ctx.target)
    dashes = 2 if ctx.option("moonlight_reset") else 1
    return {
        "name": ability_name(ability),
        "rank": rank,
        "cooldown": extract_cooldown(ability, rank),
        "damage_type": "magic",
        "total_raw": per_dash * dashes,
        "parts": (DamagePart("magic", per_dash, count=dashes),),
        "cast_instances": dashes,
    }

@ranked_slot
def _moonfall(ctx: SlotCtx, ability: dict[str, Any], rank: int) -> dict[str, Any] | None:

    pulled = int(ctx.option("champions_pulled"))
    pulled = min(max(pulled, 1), _R_MAX_CHAMPIONS_PULLED)
    total = extract_named(ability, "Magic Damage", rank, ctx.stats, ctx.target)
    total += (pulled - 1) * extract_named(ability, "Bonus Damage Per Champion", rank, ctx.stats, ctx.target)

    entry = damage_entry(ability_name(ability), rank, extract_cooldown(ability, rank), total, "magic",)
    entry["parts"] = (DamagePart("magic", total, time_offset=_R_BEAM_SECONDS),)
    if pulled > 1:
        entry["detail"] = f"beam vs {pulled} champions pulled"
    return entry

SLOTS = {
    "P": _moonsilver_blade,
    "Q": simple_damage(attr="Magic Damage", dmg_type="magic", event_order_certified="single_hit"),
    "W": simple_damage(attr="Total Magic Damage", dmg_type="magic"),
    "E": _lunar_rush,
    "R": _moonfall,
    "auto_attacks_moonsilver_cleave": _moonsilver_cleave,
}

MODULE_CC = {"Q": "none", "R": "pull", "P": "none", "W": "none", "E": "none"}

parse_abilities = build_parser(SLOTS, "Diana", cc_kinds=MODULE_CC)
