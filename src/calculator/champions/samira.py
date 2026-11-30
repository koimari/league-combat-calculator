from __future__ import annotations

from typing import Any

from ..binary_roots import data_value, spell_object
from .contract_vocabulary import REQUIRED_CHAMPION_SLOTS
from .engine import ONHIT, SlotCtx
from .module_helpers import ability_slot, at_level, no_damage
from .packet_module import build_packet_module
from .shared_mechanics import capped_option
from .shared_option_keys import W_BLOCKED_SKILLSHOTS, W_WINDOW
from .slot_cc import CC_PER_PART
from .slot_entries import HitRider, with_hit_rider
from .slot_extract import PER_LEVEL_SCALING, ability_name, extract_value
from .stat_grants import with_attack_speed_window

PACKET_SHA256 = "f6bfaf95646670e30bbc7d87d92690acdfb06e59894bcaee20172d25fba4fbf2"

_E_ATTACK_SPEED_SECONDS = data_value(spell_object("Samira", "SamiraE"), "AttackSpeedDuration")

_STYLE_MAX = 6
_STYLE_MS_BRACKETS = ((16, 3.5), (11, 3.25), (6, 3.0), (1, 2.75))

def _style_stacks(ctx: SlotCtx) -> int:
    return capped_option(ctx, "p_style_stacks", _STYLE_MAX)

_RIDER_FLAT_ATTRIBUTE = "Bonus Magic Damage"
RIDER_MISSING_HEALTH_AMP = 1.0

def _blade_rider(ctx: SlotCtx) -> HitRider | None:
    ability = ctx.ability("P")
    if ability is None:
        return None
    level = ctx.level
    flat = extract_value(ability, _RIDER_FLAT_ATTRIBUTE, level, level=level)
    ad_percent = extract_value(ability, PER_LEVEL_SCALING, level, level=level)
    amount = flat + ad_percent / 100.0 * ctx.stat("attack_damage")
    if amount <= 0:
        return None
    return HitRider(name=ability_name(ability), damage_type="magic", amount=amount, missing_health_amp=RIDER_MISSING_HEALTH_AMP,)

def _blade_zone_rider(ctx: SlotCtx) -> HitRider | None:
    return _blade_rider(ctx) if bool(ctx.option("p_blade_zone")) else None

def _style_state(ctx: SlotCtx) -> str:
    stacks = _style_stacks(ctx)
    per_stack = at_level(_STYLE_MS_BRACKETS, ctx.level)
    unlock = (
        "Inferno Trigger is available and consumes them all at the end of " "the effect"
        if stacks >= _STYLE_MAX
        else f"Inferno Trigger requires S rank ({_STYLE_MAX} stacks)"
    )
    return (
        f"Style {stacks}/{_STYLE_MAX}: each stack grants {per_stack:.2f}% "
        f"bonus movement speed (up to {per_stack * _STYLE_MAX:.1f}% at "
        f"maximum stacks); {unlock}"
    )

@ability_slot("P")
def _daredevil_impulse(ctx: SlotCtx, ability: dict[str, Any]) -> dict[str, Any] | None:
    rider = _blade_zone_rider(ctx)
    if rider is None:
        return no_damage(
            ctx,
            name=ability_name(ability),
            reason=("Samira attacks from outside the 200-unit blade zone, so no " f"basic attack carries the rider.  {_style_state(ctx)}."),
        )
    entry = rider.auto_entry()
    entry["detail"] = (
        f"blade attacks (inside 200 units) each deal {rider.amount:.2f} "
        "bonus magic damage, doubled at the target's full missing health.  "
        f"{_style_state(ctx)}."
    )
    return entry

_daredevil_impulse.phase = ONHIT

def _inferno_trigger(packet_r):
    def parse(ctx: SlotCtx) -> dict[str, Any] | None:
        entry = packet_r(ctx)
        if entry is not None and _style_stacks(ctx) >= _STYLE_MAX:
            entry["detail"] = (
                f"{entry.get('detail', '')} Requires S rank ({_STYLE_MAX} "
                "Style stacks); Style stacks are consumed at the end of the "
                "effect."
            )
        return entry

    return parse

MODULE_CC = {"Q": "none", "W": "none", "E": "none", "R": "none", "P": CC_PER_PART}

parse_abilities, SLOTS, ASSUMPTIONS, SOURCES, OPTIONS = build_packet_module(
    "Samira",
    PACKET_SHA256,
    assumption_overrides=(
        "Style caps at 6 stacks; its 6s expiry and unique-hit generation are not "
        "modeled.",
        "p_style_stacks is the explicit pre-stack state.",
        "At 6 stacks (S rank) Inferno Trigger is available and consumes all stacks at the end of "
        "the effect",
        "Style's bonus movement speed (2.75/3/3.25/3.5% per stack by level) is state, not damage",
        "Daredevil Impulse's blade rider is 2 to 21 by level + 3.5 to 11.32% total AD "
        "bonus magic.",
        "It rises by 0 to 100% of the target's missing health.",
        "It rides every carrier the cached sentence names: blade autos, Blade Whirl, "
        "Wild Rush and Flair.",
        "Inferno Trigger is not named and carries none.",
        "p_blade_zone (default on) gates the rider: Q takes the blade or the ranged "
        "shot, Wild Rush and Blade Whirl always.",
        "Inside 200 units her attacks use the blade, and Flair slashes with a "
        "targetable enemy in front.",
        "Position is not a request input, and in this duel the two conditions are one "
        "posture.",
        "With it off no attack carries the rider, though Blade Whirl and Wild Rush "
        "still do.",
        "Q/W/E and R damage keep the reviewed packet pricing (R: 10 sourced 0.2s shots)",
        "E (Wild Rush) places its bonus attack speed as a 5-second window at the "
        "first E cast.",
        "The takedown reset and the second window a longer fight earns are not "
        "placed.",
        "W (Blade Whirl) destroys selected champion projectiles during its sourced "
        "0.75s window.",
        "The source selection is an explicit incoming-event contract.",
    ),
    packet_tick_fixes={
        "Blade Whirl": {"count": 2, "first_tick": 0.0, "tick_interval": 0.75},
        "Inferno Trigger": {"count": 10, "first_tick": 0.0, "tick_interval": 0.2, "dot_duration": 2.013},
    },
    single_hit_slots=frozenset({"Q", "E"}),
    slot_parsers={"P": _daredevil_impulse},
    slot_wrappers={
        "Q": lambda packet_q: with_hit_rider(packet_q, _blade_zone_rider),
        "W": lambda packet_w: with_hit_rider(packet_w, _blade_rider),
        "E": lambda packet_e: with_attack_speed_window(
            with_hit_rider(packet_e, _blade_rider),
            duration=_E_ATTACK_SPEED_SECONDS,
            aside="granted with the dash.",
        ),
        "R": _inferno_trigger,
    },
    slot_order=REQUIRED_CHAMPION_SLOTS,
    cc_kinds=MODULE_CC,
)
