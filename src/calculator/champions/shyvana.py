import re
from typing import Any

from .. import healing_helpers as _healing
from ..ability_atoms import ability_payload
from ..ability_prose import CachedSentence
from ..ability_spec import DamagePart
from ..binary_roots import data_value, spell_object
from ..damage_event_row import event_damage as _row_damage
from ..damage_event_row import event_time as _row_time
from .contract_vocabulary import coverage
from .engine import BUFF, SlotCtx, build_parser
from .healing_contract import SelfHealCtx, self_healing_rule
from .inputs import champion_stat
from .module_helpers import ability_slot, ranked_slot
from .slot_entries import STEROID_ZERO, attach_self_shield, damage_entry
from .slot_extract import ability_name, extract_cooldown, extract_named
from .slotlib import simple_damage

_W_SHIELD_DURATION_SECONDS = data_value(spell_object("Shyvana", "ShyvanaW"), "Duration")
_W_RECAST_WINDOW_SECONDS = 1.0


def _inferno_aegis_shield(ctx: SlotCtx) -> float:
    ability = ctx.ability("W")
    if ability is None:
        return 0.0
    rank = ctx.rank_for("W")
    nearby = min(max(int(ctx.option("w_nearby_champions")), 0), 5)
    base = extract_named(ability, "Shield Strength", rank, ctx.stats, ctx.target)
    per_champion = extract_named(ability, "Increased shield per champion", rank, ctx.stats, ctx.target)
    return base + nearby * per_champion


_SCALEMAIL = CachedSentence(
    re.compile(
        r"Scalemail:.*?For each stack,\s*Shyvana gains\s+"
        r"(?P<armor>\d+(?:\.\d+)?)\s+bonus armor\s+and\s+"
        r"(?P<mr>\d+(?:\.\d+)?)\s+bonus magic resistance",
        re.IGNORECASE | re.DOTALL,
    ),
    missing=(
        "Shyvana P (Scalemail): the cached passive description no longer "
        "states 'For each stack, Shyvana gains <n> bonus armor and <n> "
        "bonus magic resistance' — the per-stack resists cannot be sourced"
    ),
)
_SCALEMAIL_MAX_STACKS = 100


def _scalemail_per_stack(passive: dict[str, Any] | None) -> tuple[float, float]:
    match = _SCALEMAIL.match(passive or {})
    return float(match.group("armor")), float(match.group("mr"))


@ability_slot("P")
def _scalemail(ctx: SlotCtx, ability: dict[str, Any]) -> dict[str, Any] | None:
    armor_per_stack, mr_per_stack = _scalemail_per_stack(ability)
    stacks = min(max(int(ctx.option("scalemail_stacks")), 0), _SCALEMAIL_MAX_STACKS)
    bonus_armor = stacks * armor_per_stack
    bonus_mr = stacks * mr_per_stack
    entry = damage_entry(ability_name(ability), ctx.level, 0.0, 0.0, "physical", zero_policy=STEROID_ZERO)
    entry["stat_buff"] = {"armor": bonus_armor, "magic_resistance": bonus_mr}
    entry["detail"] = (
        f"{stacks} Scalemail stack(s) x {armor_per_stack:g} armor / "
        f"{mr_per_stack:g} magic resistance: +{bonus_armor:.2f} armor, "
        f"+{bonus_mr:.2f} magic resistance"
    )
    return entry


_scalemail.phase = BUFF


@ranked_slot
def _emberstrike(ctx: SlotCtx, ability: dict[str, Any], rank: int) -> dict[str, Any] | None:
    casts = min(max(int(ctx.option("q_casts")), 1), 3)
    dragon = bool(ctx.option("dragon_form"))
    human = extract_named(ability, "Area Physical Damage", rank, ctx.stats, ctx.target)
    dragon_third = extract_named(ability, "True Damage", rank, ctx.stats, ctx.target)
    parts: list[DamagePart] = []
    for index in range(casts):
        amount = dragon_third if dragon and index == 2 else human
        dtype = "true" if dragon and index == 2 else "physical"
        parts.append(DamagePart(dtype, amount, time_offset=0.0, hit_interval=0.0))
    total = sum(part.amount for part in parts)
    entry = damage_entry(
        ability_name(ability),
        rank,
        extract_cooldown(ability, rank),
        total,
        ("mixed" if len({part.damage_type for part in parts}) > 1 else parts[0].damage_type),
    )
    entry["parts"] = tuple(parts)
    entry["detail"] = f"{casts} Emberstrike cast(s), {'dragon' if dragon else 'human'} form"
    entry["empowers_next_auto"] = True
    return entry


@ability_slot("W")
def _inferno_aegis(ctx: SlotCtx, ability: dict[str, Any]) -> dict[str, Any] | None:
    rank = ctx.rank_for("W")
    recast = bool(ctx.option("w_recast"))
    dragon = bool(ctx.option("dragon_form"))
    shield = _inferno_aegis_shield(ctx)
    total = extract_named(ability, "Magic Damage", rank, ctx.stats, ctx.target)
    if recast:
        name = "Inferno Aegis (recast)"
        detail = (
            f"recast consumes the shield after the sourced "
            f"{_W_RECAST_WINDOW_SECONDS:g}-second window; the shield "
            f"({shield:g}) rides the explosion event"
        )
        detail += "; dragon form" if dragon else ""
        return attach_self_shield(
            damage_entry(name, rank, extract_cooldown(ability, rank), total, "magic")
            | {"parts": (DamagePart("magic", total, time_offset=_W_RECAST_WINDOW_SECONDS),)},
            amount=shield,
            duration=_W_RECAST_WINDOW_SECONDS,
            source="Inferno Aegis",
            detail=detail,
        )
    name = "Inferno Aegis"
    detail = (
        f"no recast: the shield ({shield:g}) holds its full "
        f"{_W_SHIELD_DURATION_SECONDS:g}-second window and the "
        f"auto-explosion fires at expiry (+{_W_SHIELD_DURATION_SECONDS:g}s)"
    )
    detail += "; dragon form" if dragon else ""
    return attach_self_shield(
        damage_entry(name, rank, extract_cooldown(ability, rank), total, "magic")
        | {"parts": (DamagePart("magic", total, time_offset=_W_SHIELD_DURATION_SECONDS),)},
        amount=shield,
        duration=_W_SHIELD_DURATION_SECONDS,
        source="Inferno Aegis",
        detail=detail,
    )


@ability_slot("E")
def _molten_burst(ctx: SlotCtx, ability: dict[str, Any]) -> dict[str, Any] | None:
    rank = ctx.rank_for("E")
    dragon = bool(ctx.option("dragon_form"))
    attr = "Increased/Explosion Magic Damage" if dragon else "Magic Damage"
    total = extract_named(ability, attr, rank, ctx.stats, ctx.target)
    parts = [DamagePart("magic", total, time_offset=0.0)]
    if dragon and bool(ctx.option("e_second_explosion")):
        second = extract_named(ability, "Subsequent Explosion Damage", rank, ctx.stats, ctx.target)
        parts.append(DamagePart("magic", second, time_offset=0.0))
        total += second
    entry = damage_entry(ability_name(ability), rank, extract_cooldown(ability, rank), total, "magic")
    entry["parts"] = tuple(parts)
    entry["detail"] = "dragon-form explosion" if dragon else "human-form fireball"
    return entry


SLOTS = {
    "P": _scalemail,
    "Q": _emberstrike,
    "W": _inferno_aegis,
    "E": _molten_burst,
    "R": simple_damage(attr="Magic Damage", dmg_type="magic", event_order_certified="single_hit"),
}

MODULE_CC = {"Q": "none", "W": "none", "E": "slow", "R": "fear", "P": "none"}

parse_abilities = build_parser(SLOTS, "Shyvana", cc_kinds=MODULE_CC)

MODULE_COVERAGE = coverage(no_damage="P")


def derive_self_healing(ctx: SelfHealCtx) -> list[dict[str, Any]]:
    healing = []
    w_row = ability_payload(ctx.ability_damages, "W")
    if "dragon form" in str(w_row.get("detail", "")).lower():
        level = max(1, int(champion_stat(ctx.champion_stats, "level")))
        w = _healing.ability_json(ctx.champion_data, "W")
        flat = extract_named(w, "Heal", level, ctx.champion_stats, {})
        missing_pct = _healing.leveling_modifier(w, "Missing Health Damage", level, 0)

        inferno_aegis_heal = _healing.flat_plus_missing_heal(flat, missing_pct)
        for payment in ctx.payments(_healing.HealAnchor.CAST, "W"):
            event = payment.event
            if _row_damage(event) <= 0.0:
                continue
            healing.append(
                {
                    "time": _row_time(event),
                    "amount": 0.0,
                    "amount_formula": inferno_aegis_heal,
                    "source": "Inferno Aegis",
                    "kind": "champion_ability",
                    **_healing.trigger_fields(event),
                }
            )
    return healing


SELF_HEALING_RULE = self_healing_rule("Shyvana")(derive_self_healing)
