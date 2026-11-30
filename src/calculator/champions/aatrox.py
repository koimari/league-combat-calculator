import re
from collections.abc import Iterable
from typing import Any

from ..ability_atoms import ability_field, ability_payload
from ..ability_prose import CachedSentence, extract_description_duration
from ..ability_spec import DamagePart
from ..damage_event_row import event_damage as _row_damage
from ..damage_event_row import event_time as _row_time
from ..healing_helpers import (HealAnchor, ability_json, ledger_source_key, leveling_value, trigger_fields,)
from .engine import ONHIT, SlotCtx, build_parser
from .healing_contract import SelfHealCtx, self_healing_rule
from .inputs import champion_stat
from .module_helpers import ability_slot, no_damage_slot, ranked_slot
from .slot_cc import CC_PER_PART
from .slot_entries import damage_entry, on_hit_entry
from .slot_extract import (ability_name, extract_cooldown, extract_named, pct_health_per_hit,)
from .slotlib import stat_buff

_Q_SWEETSPOT_ATTRS = ["First Sweetspot Damage", "Second Sweetspot Damage", "Third Sweetspot Damage"]
_Q_NORMAL_ATTRS = ["First Cast Damage", "Second Cast Damage", "Third Cast Damage"]
_Q_VARIANT_ATTRS = [
    *_Q_NORMAL_ATTRS[:1],
    *_Q_SWEETSPOT_ATTRS[:1],
    *_Q_NORMAL_ATTRS[1:2],
    *_Q_SWEETSPOT_ATTRS[1:2],
    *_Q_NORMAL_ATTRS[2:3],
    *_Q_SWEETSPOT_ATTRS[2:3],
    "Maximum Non-Minion Non-Sweetspot Damage",
    "Maximum Non-Minion Sweetspot Damage",
]

_Q_STRIKE_INTERVAL_SECONDS = 1.0

_UMBRAL_DASH_RATIO = CachedSentence(
    re.compile(
        r"heals for\s+(?P<value>\d+(?:\.\d+)?)%\s*"
        r"\(\+\s*(?P<per_100>\d+(?:\.\d+)?)%\s*per\s*100\s*bonus health",
        re.IGNORECASE,
    ),
    missing=(
        "Aatrox E (Umbral Dash): the cached active no longer states the "
        "lifesteal share ('heals for N% (+ N% per 100 bonus health)')"
    ),
)

_Q_STRIKE_ORDINAL = {
    "First Cast Damage": 0,
    "First Sweetspot Damage": 0,
    "Second Cast Damage": 1,
    "Second Sweetspot Damage": 1,
    "Third Cast Damage": 2,
    "Third Sweetspot Damage": 2,
}
_Q_TRIAD_COMPONENTS = {
    "Maximum Non-Minion Non-Sweetspot Damage": _Q_NORMAL_ATTRS,
    "Maximum Non-Minion Sweetspot Damage": _Q_SWEETSPOT_ATTRS,
}

def _q_strike_parts(ctx: SlotCtx, ability: dict[str, Any], rank: int, attrs: Iterable[str]) -> tuple[DamagePart, ...]:
    return tuple(
        DamagePart(
            "physical",
            extract_named(ability, attr, rank, ctx.stats, ctx.target),
            time_offset=_Q_STRIKE_ORDINAL[attr] * _Q_STRIKE_INTERVAL_SECONDS,
            cc_kind="knockup" if attr in _Q_SWEETSPOT_ATTRS else "none",
        )
        for attr in attrs
    )

@ranked_slot
def _darkin_blade(ctx: SlotCtx, ability: dict[str, Any], rank: int) -> dict[str, Any] | None:

    detail = None
    if "q_variant" in ctx.options:
        try:
            variant = int(ctx.options["q_variant"])
        except (TypeError, ValueError):
            variant = len(_Q_VARIANT_ATTRS) - 1
        variant = max(0, min(variant, len(_Q_VARIANT_ATTRS) - 1))
        attribute = _Q_VARIANT_ATTRS[variant]
        attrs = _Q_TRIAD_COMPONENTS.get(attribute, [attribute])
        detail = f"Q variant: {attribute}."
    else:
        attrs = _Q_SWEETSPOT_ATTRS

    parts = _q_strike_parts(ctx, ability, rank, attrs)
    entry = damage_entry(ability_name(ability), rank, extract_cooldown(ability, rank), sum(part.amount for part in parts), "physical",)
    entry["parts"] = parts
    if detail is not None:
        entry["detail"] = detail
    return entry

_W_TETHER_EFFECT_INDEX = 1
_W_HITS = 2

@ranked_slot
def _infernal_chains(ctx: SlotCtx, ability: dict[str, Any], rank: int) -> dict[str, Any] | None:
    tether_seconds = extract_description_duration(ability, _W_TETHER_EFFECT_INDEX)
    if tether_seconds is None:
        raise ValueError(
            "Aatrox W: the cached Infernal Chains effect "
            f"{_W_TETHER_EFFECT_INDEX} states no tether duration, so the "
            "pull-back hit has no sourced time"
        )
    per_hit = extract_named(ability, "Physical Damage", rank, ctx.stats, ctx.target)
    entry = damage_entry(ability_name(ability), rank, extract_cooldown(ability, rank), per_hit * _W_HITS, "physical",)
    entry["parts"] = (
        DamagePart("physical", per_hit, time_offset=0.0, cc_kind="slow"),
        DamagePart("physical", per_hit, time_offset=tether_seconds, cc_kind="pull"),
    )
    return entry

@ability_slot()
def _deathbringer_stance(ctx: SlotCtx, ability: dict[str, Any]) -> dict[str, Any] | None:
    per_hit = pct_health_per_hit(ability, "Max Health Damage", ctx.level, ctx.target,)
    if per_hit is None:
        return None
    return on_hit_entry(ability_name(ability), per_hit, "magic")

_deathbringer_stance.phase = ONHIT

_umbral_dash = no_damage_slot(
    "Umbral Dash is a self-heal-amp dash with no enemy-damage "
    "attribute of its own (data/champions.json Aatrox E carries "
    "damageType: None and no effect row has a leveling entry); "
    "its heal is priced through derive_self_healing."
)

SLOTS = {
    "R": stat_buff(
        "Bonus Attack Damage",
        "bonus_attack_damage",
        mode="percent_of",
        percent_of="attack_damage",
        apply_to=("attack_damage", "bonus_attack_damage"),
    ),
    "Q": _darkin_blade,
    "W": _infernal_chains,
    "P": _deathbringer_stance,
    "E": _umbral_dash,
}

MODULE_CC: dict[str, str] = {"P": "none", "Q": CC_PER_PART, "W": CC_PER_PART, "E": "none", "R": "none"}

parse_abilities = build_parser(SLOTS, "Aatrox", cc_kinds=MODULE_CC)

def _is_persistent(event: dict[str, Any]) -> bool:
    source = ledger_source_key(event).lower()
    return (source.startswith(("burn_", "stacking_dot_", "immolate_")) or "tibbers_aura" in source)

def derive_self_healing(ctx: SelfHealCtx) -> list[dict[str, Any]]:
    healing: list[dict[str, Any]] = []
    passive_payments = ctx.payments(HealAnchor.DAMAGING_HIT, lambda source: "passive" in source.lower())
    dash_terms = _UMBRAL_DASH_RATIO.match(ability_json(ctx.champion_data, "E"))
    base_ratio = float(dash_terms.group("value")) / 100.0
    per_100 = float(dash_terms.group("per_100")) / 100.0
    e_ratio = base_ratio + per_100 * (float(champion_stat(ctx.champion_stats, "bonus_health")) / 100.0)
    r_rank = int(ability_field(ability_payload(ctx.ability_damages, "R"), "rank"))
    r_inc = leveling_value(ability_json(ctx.champion_data, "R"), "Increased Healing", r_rank)
    healing_amp = 1.0 + r_inc / 100.0 if r_rank > 0 else 1.0

    for payment in passive_payments:
        event = payment.event
        amount = max(0.0, _row_damage(event)) * healing_amp
        if amount > 0:
            healing.append(
                {
                    "time": _row_time(event),
                    "amount": amount,
                    "source": "Deathbringer Stance",
                    "kind": "champion_passive",
                    **trigger_fields(event),
                }
            )

    for payment in ctx.payments(HealAnchor.DAMAGING_HIT, lambda _source: True):
        event = payment.event
        if _is_persistent(event):
            continue
        amount = max(0.0, _row_damage(event)) * e_ratio * healing_amp
        if amount > 0:
            healing.append(
                {"time": _row_time(event), "amount": amount, "source": "Umbral Dash", "kind": "champion_passive", **trigger_fields(event)}
            )
    return healing

SELF_HEALING_RULE = self_healing_rule("Aatrox")(derive_self_healing)

COVERAGE_CHANNELS = {"E": ("self_healing_rule",)}
