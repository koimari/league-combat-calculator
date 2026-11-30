from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from .. import healing_helpers as _healing
from ..ability_spec import DamagePart
from ..binary_roots import calculation_constant, data_value, spell_object
from ..damage_event_row import event_damage as _row_damage
from .engine import BUFF, ONHIT, SlotCtx, build_parser
from .healing_contract import SelfHealCtx, self_healing_rule
from .inputs import champion_stat
from .module_helpers import ability_slot, no_damage, no_damage_slot, ranked_slot
from .shared_option_keys import W_BLOCKED_SKILLSHOTS, W_WINDOW
from .slot_entries import damage_entry
from .slot_extract import ability_name, extract_cooldown, extract_named

_GWEN_Q_SPELL = spell_object("Gwen", "GwenQ")
_GWEN_E_SPELL = spell_object("Gwen", "GwenE")
_GWEN_P_SPELL = spell_object("Gwen", "GwenP")
_Q_CENTER_TRUE_FRACTION = data_value(_GWEN_Q_SPELL, "TrueDamageConversion")
_E_BASE_DAMAGE = data_value(_GWEN_E_SPELL, "BaseDamage")
_P_HEAL_SHARE = calculation_constant(_GWEN_P_SPELL, "HealingPercent")

@ability_slot()
def _thousand_cuts(ctx: SlotCtx, _ability: dict[str, Any]) -> dict[str, Any] | None:
    target_max = float(ctx.target_stat("target_max_health") or 0.0)
    damage = target_max * (0.01 + 0.006 * ctx.stat("ability_power") / 100.0)
    if target_max <= 0.0:
        return no_damage(
            ctx,
            name="A Thousand Cuts",
            reason="Target maximum health is required before the max-health on-hit can be priced.",
            slot="P",
        )
    entry = no_damage(ctx, name="A Thousand Cuts", reason="Basic attacks carry Gwen's sourced max-health magic on-hit.", slot="P",)
    if entry is not None:
        entry["on_hit"] = {"name": "A Thousand Cuts", "damage_per_hit": damage, "damage_type": "magic"}
        entry["detail"] = ("1% + 0.6% per 100 AP of target maximum health per qualifying hit; " "champion heal is sustain.")
    return entry

_thousand_cuts.phase = ONHIT

_Q_FIRST_SNIP_SECONDS = 0.13
_Q_BONUS_SNIP_SECONDS = (0.23, 0.35, 0.4, 0.45)

def _snip_times(ability: Mapping[str, Any], bonus: int) -> tuple[float, ...]:
    try:
        final = float(str(ability.get("castTime", "")).strip())
    except ValueError as exc:
        raise ValueError(
            "Gwen Q: the cached castTime is no longer a plain number, so "
            "the final snip's sourced instant ('the last one at the end "
            "of the cast time') cannot be read"
        ) from exc
    return (_Q_FIRST_SNIP_SECONDS, *tuple(sorted(_Q_BONUS_SNIP_SECONDS[:bonus])), final)

@ranked_slot
def _snip_snip(ctx: SlotCtx, ability: dict[str, Any], rank: int) -> dict[str, Any] | None:
    stacks = min(max(int(ctx.option("q_snippy_stacks")), 0), 4)
    center = bool(ctx.option("q_center"))
    bonus = 4 if stacks >= 4 else 0
    plain_attr = "Center Damage per Snip" if center else "Damage per Snip"
    final_attr = "Final Snip Center Damage" if center else "Final Snip Damage"
    plain = extract_named(ability, plain_attr, rank, ctx.stats, ctx.target)
    final = extract_named(ability, final_attr, rank, ctx.stats, ctx.target)
    times = _snip_times(ability, bonus)
    per_snip = tuple([plain] * (len(times) - 1) + [final])
    value = sum(per_snip)
    entry = damage_entry(ability_name(ability), rank, extract_cooldown(ability, rank), value, "mixed" if center else "magic",)
    parts: list[DamagePart] = []
    for time_offset, amount in zip(times, per_snip, strict=False):
        if center:
            parts.append(DamagePart("magic", amount * (1.0 - _Q_CENTER_TRUE_FRACTION), time_offset=time_offset,))
            parts.append(DamagePart("true", amount * _Q_CENTER_TRUE_FRACTION, time_offset=time_offset))
        else:
            parts.append(DamagePart("magic", amount, time_offset=time_offset))
    entry["parts"] = tuple(parts)
    entry["target_max_health_sensitive"] = True
    entry["detail"] = (
        f"{stacks} Snippy stack(s), {'center' if center else 'outer'} hit; "
        f"{len(times)} snips at "
        f"{', '.join(f'{time:g}s' for time in times)}; "
        "center converts 50% to true damage."
    )
    return entry

_hallowed_mist = no_damage_slot(
    "Mist untargetability and bonus resistances are defensive state; no "
    "outgoing damage.",
    name="Hallowed Mist",
)

_hallowed_mist.phase = BUFF

@ranked_slot
def _skip_n_slash(ctx: SlotCtx, ability: dict[str, Any], rank: int) -> dict[str, Any] | None:
    bonus = _E_BASE_DAMAGE + 0.20 * ctx.stat("ability_power")
    entry = damage_entry(ability_name(ability), rank, extract_cooldown(ability, rank), bonus, "magic",)
    entry["parts"] = (DamagePart("magic", bonus),)
    entry["empowers_next_auto"] = True
    entry["event_order_certified"] = "single_hit"
    entry["detail"] = ("One empowered attack carries 15 + 20% AP bonus magic damage; attack speed/range are state.")
    return entry

@ranked_slot
def _needlework(ctx: SlotCtx, ability: dict[str, Any], rank: int) -> dict[str, Any] | None:
    casts = min(max(int(ctx.option("r_casts")), 1), 3)
    attrs = ("Damage with A Thousand Cuts", "Second Cast Total Damage", "Third Cast Total Damage",)
    parts: list[DamagePart] = []
    total = 0.0
    for index in range(casts):
        value = extract_named(ability, attrs[index], rank, ctx.stats, ctx.target)
        total += value
        parts.append(DamagePart("magic", value, time_offset=0.25 + index))
    entry = damage_entry(ability_name(ability), rank, extract_cooldown(ability, rank), total, "magic",)
    entry["parts"] = tuple(parts)
    entry["detail"] = (f"{casts} Needlework cast(s), with 1/3/5 needles and the sourced A Thousand Cuts rider.")
    return entry

SLOTS = {"P": _thousand_cuts, "Q": _snip_snip, "W": _hallowed_mist, "E": _skip_n_slash, "R": _needlework}
MODULE_CC = {"E": "none", "Q": "none", "R": "slow", "P": "none", "W": "none"}

parse_abilities = build_parser(SLOTS, "Gwen", cc_kinds=MODULE_CC)

def derive_self_healing(ctx: SelfHealCtx) -> list[dict[str, Any]]:
    healing = []
    p_level = int(champion_stat(ctx.champion_stats, "level"))
    per_instance_cap = extract_named(_healing.ability_json(ctx.champion_data, "P"), "Bonus Damage", p_level, ctx.champion_stats,)
    for event in _healing.attributed_events(ctx.damage_events, lambda source, _event: source == "on_hit_ability_passive",):
        dealt = _row_damage(event)
        _healing.heal_from_damage(healing, event, min(_P_HEAL_SHARE * dealt, per_instance_cap), "A Thousand Cuts",)
    return healing

SELF_HEALING_RULE = self_healing_rule("Gwen")(derive_self_healing)
