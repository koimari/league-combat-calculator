from typing import Any

from ..binary_roots import data_value, spell_object
from .engine import BUFF, SlotCtx, SlotParser, build_parser
from .module_helpers import ability_slot, ranked_slot
from .ranked_slots import ranked_at
from .slot_entries import damage_entry
from .slot_extract import ability_name, extract_cooldown, extract_named
from .slotlib import simple_damage

_EZ_P_SPELL = spell_object("Ezreal", "EzrealPassive")
_EZ_Q_SPELL = spell_object("Ezreal", "EzrealQ")
_EZ_W_SPELL = spell_object("Ezreal", "EzrealW")
PASSIVE_AS_PER_STACK = data_value(_EZ_P_SPELL, "AttackSpeedPerStack") * 100.0
PASSIVE_MAX_STACKS = int(data_value(_EZ_P_SPELL, "MaxStacks"))
PASSIVE_STACK_SECONDS = data_value(_EZ_P_SPELL, "StackDuration")
Q_REFUND_SECONDS = data_value(_EZ_Q_SPELL, "CDRefund")
Q_MIN_PERIOD = 1.0

W_MARK_REFUND_FLAT = data_value(_EZ_W_SPELL, "ManaReturn")

W_MARK_WINDOW_SECONDS = data_value(_EZ_W_SPELL, "DetonationTimeout")


def _haste_factor(ctx: SlotCtx) -> float:
    return 1.0 + ctx.stat("ability_haste") / 100.0


@ranked_at("Q")
def _q_hasted_period(ctx: SlotCtx, ability: dict[str, Any], rank: int) -> float | None:
    hasted = extract_cooldown(ability, rank) / _haste_factor(ctx)
    return max(Q_MIN_PERIOD, hasted - Q_REFUND_SECONDS)


def _refund_rate_factor(ctx: SlotCtx) -> float:
    period = _q_hasted_period(ctx)
    if period is None:
        return 1.0
    return 1.0 + Q_REFUND_SECONDS / period


def _with_q_refund(parser: SlotParser) -> SlotParser:
    def parse(ctx: SlotCtx) -> dict[str, Any] | None:
        entry = parser(ctx)
        if entry is not None:
            entry["cooldown"] /= _refund_rate_factor(ctx)
        return entry

    parse.phase = parser.phase
    return parse


@ability_slot()
def _rising_spell_force(ctx: SlotCtx, ability: dict[str, Any]) -> dict[str, Any] | None:
    entry = damage_entry(ability_name(ability), ctx.level, 0.0, 0.0, "physical")
    requested = ctx.options.get("passive_stacks")
    if requested is None:
        entry["swing_ramp"] = {
            "per_stack": PASSIVE_AS_PER_STACK / 100.0,
            "max_stacks": PASSIVE_MAX_STACKS,
            "stack_duration": PASSIVE_STACK_SECONDS,
            "stacks_from_swings": False,
            "stacks_from_ability_casts": True,
        }
        entry["detail"] = (
            f"+{PASSIVE_AS_PER_STACK:.0f}% bonus attack speed per stack, up to "
            f"{PASSIVE_MAX_STACKS} held for {PASSIVE_STACK_SECONDS:g}s each; the "
            "fight walks the casts that stack them"
        )
        return entry
    stacks = min(max(int(requested), 0), PASSIVE_MAX_STACKS)
    bonus_as = PASSIVE_AS_PER_STACK * stacks
    entry["stat_buff"] = {"bonus_attack_speed": bonus_as}
    entry["detail"] = f"+{bonus_as:.0f}% bonus attack speed ({stacks} stacks)"
    return entry


_rising_spell_force.phase = BUFF


@ranked_slot
def _mystic_shot(ctx: SlotCtx, ability: dict[str, Any], rank: int) -> dict[str, Any] | None:
    total = extract_named(ability, "Physical Damage", rank, ctx.stats, ctx.target)
    period = _q_hasted_period(ctx)
    entry = damage_entry(ability_name(ability), rank, (period if period is not None else 0.0) * _haste_factor(ctx), total, "physical")
    entry["applies_item_on_hits"] = {"effectiveness": 1.0, "hits": 1, "triggers": ("on_hit", "on_attack")}
    entry["event_order_certified"] = "single_hit"
    return entry


def _essence_flux(ctx: SlotCtx) -> dict[str, Any] | None:
    entry = _with_q_refund(simple_damage(attr="Bonus Magic Damage", dmg_type="magic", event_order_certified="single_hit"))(ctx)
    if entry is None:
        return None
    detonation = str(ctx.option("w_mark_detonation"))
    if detonation not in {"ability", "basic_attack"}:
        raise ValueError(f"unknown w_mark_detonation {detonation!r}; supported: " "ability, basic_attack")
    entry["mark_refund"] = {
        "flat": W_MARK_REFUND_FLAT,
        "window_seconds": W_MARK_WINDOW_SECONDS,
        "source": "Ezreal W (Essence Flux) mark refund",
        "atoms": (),
        "detonation": detonation,
    }
    return entry


SLOTS = {
    "P": _rising_spell_force,
    "Q": _mystic_shot,
    "W": _essence_flux,
    "E": _with_q_refund(simple_damage(attr="Magic Damage", dmg_type="magic", event_order_certified="single_hit")),
    "R": _with_q_refund(simple_damage(attr="Magic Damage", dmg_type="magic", event_order_certified="single_hit")),
}

MODULE_CC = {"Q": "none", "W": "none", "E": "none", "R": "none", "P": "none"}

parse_abilities = build_parser(SLOTS, "Ezreal", cc_kinds=MODULE_CC)
