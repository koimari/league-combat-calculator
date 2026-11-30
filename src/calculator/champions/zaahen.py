"""Zaahen: full-entry-reviewed packet module.

Item on-hit application is attached as a post-process over the batch parser's
output, because that parser builds its slot map at build time and a declaration
cannot be injected into the slot dict afterwards.
W (Dreaded Return) extends the glaive and hits again at maximum range, so it
prices the cache's "Total Physical Damage", the Initial and Subsequent rows
summed.  Two legs are not one hit, so W declares its aggregate at the cast
boundary; the glaive's travel time is not in the entry, so the second leg has no
offset yet.
P (Cultivation of War) is the Determination stack buff: bonus attack damage per
stack as a per-level share of AD, doubled at maximum stacks, both percentages
cached per-level rows.  The stack count is an explicit option, default 12 for
the sourced maximum, because the request carries no stack state, and the BUFF
phase puts the bonus AD into the parse context so every %AD and %bonus-AD ratio
scales off it.  The passive's other half, a once-per-cooldown resurrection at
maximum stacks, is the revive axis, which ``starting_revive_defense`` states
only for a fight's opening health and not as a mid-fight trigger.
"""

from functools import partial
from typing import Any

from .. import healing_helpers as _healing
from ..ability_spec import DamagePart
from ..binary_roots import data_value, spell_object
from .engine import BUFF, SlotCtx
from .healing_contract import SelfHealCtx, self_healing_rule
from .inputs import champion_stat, int_option
from .module_helpers import ability_slot, ranked_slot, typed_damage
from .packet_module import build_packet_module
from .slot_cc import CC_PER_PART
from .slot_entries import STEROID_ZERO, damage_entry
from .slot_extract import (
    ability_name,
    extract_cooldown,
    extract_named,
    extract_value,
    find_named_leveling,
    sum_modifiers,
)
from .slotlib import with_item_on_hits

PACKET_SHA256 = "3f503513da5502ab7521ed9ad58c654c8729e4f4bc857719f6e74c8ed5cbabb8"

# Grim Deliverance's damage is the slam's, not the launch's: "He then slams
# his glaive down after a 0.6-second delay, unleashing a shockwave that
# deals physical damage to nearby enemies" (cached R prose).
_R_SLAM_DELAY_SECONDS = 0.6

# HARDCODED: verify on patch updates — Determination's 12-stack cap is
# cached P prose ("stacking up to 12 times"), and the two Per-Level
# Scaling rows are ordered per-stack first, filled-at-maximum second.
_P_MAX_STACKS = int(data_value(spell_object("Zaahen", "ZaahenPassive"), "MaxStacks"))
# FallOffDuration is how long one stack stands before the decay begins. The
# cache spells the decay itself as a staged one ("expire by 1 / 2 / 3 / 4 / 5
# (based on seconds elapsed) every 0.5 seconds"), which the ramp does not
# walk: each stack here simply expires its own five seconds after it lands.
_P_STACK_SECONDS = data_value(
    spell_object("Zaahen", "ZaahenPassive"), "FallOffDuration"
)
_P_PER_STACK_OCCURRENCE = 0
_P_MAX_STACK_OCCURRENCE = 1


def _determination_percent(ctx: SlotCtx, occurrence: int) -> float:
    """One of Cultivation of War's two Per-Level Scaling rows, in percent."""
    ability = ctx.ability("P")
    leveling = find_named_leveling(ability, "Per-Level Scaling", occurrence=occurrence)
    if leveling is None:
        # A silent zero would erase the passive — fail loudly instead.
        raise ValueError(
            f"Zaahen P: 'Per-Level Scaling' leveling entry #{occurrence} "
            "(per-stack / filled Determination) missing from the ability JSON"
        )
    return sum_modifiers(leveling, ctx.level, level=ctx.level)


@ability_slot("P")
def _cultivation_of_war(ctx: SlotCtx, ability: dict[str, Any]) -> dict[str, Any] | None:
    """P: Determination's bonus AD, doubled once the 12th stack lands."""

    requested = ctx.options.get("p_determination_stacks")
    per_stack = _determination_percent(ctx, _P_PER_STACK_OCCURRENCE)
    filled = _determination_percent(ctx, _P_MAX_STACK_OCCURRENCE)
    entry = damage_entry(
        ability_name(ability),
        ctx.level,
        0.0,
        0.0,
        "physical",
        zero_policy=STEROID_ZERO,
    )
    if requested is None:
        # A stack per damaging basic attack or ability, each standing its
        # cached seconds. The grant is attack damage, which no swing walker
        # can carry, so the fight serves the level's time-weighted mean
        # (champions/stat_ramp.py states why that is the reading).
        entry["stat_ramp"] = {
            "per_stack": {
                "bonus_attack_damage": per_stack / 100.0 * ctx.stat("attack_damage")
            },
            "max_stacks": _P_MAX_STACKS,
            "stack_duration": _P_STACK_SECONDS,
            "stacks_from_swings": True,
            "stacks_from_ability_casts": True,
            "filled_multiplier": filled / (per_stack * _P_MAX_STACKS),
            "requested": False,
        }
        entry["detail"] = (
            f"{per_stack:g}% AD per Determination stack, up to {_P_MAX_STACKS} "
            f"held for {_P_STACK_SECONDS:g}s each, and {filled:g}% AD once "
            "filled; the fight walks the attacks and abilities that stack "
            "them.  The maximum-stack resurrection is the revive axis, which "
            "has no mid-fight channel"
        )
        return entry
    stacks = min(max(int(requested), 0), _P_MAX_STACKS)
    percent = filled if stacks >= _P_MAX_STACKS else per_stack * stacks
    bonus_ad = percent / 100.0 * ctx.stat("attack_damage")
    ctx.stats["bonus_attack_damage"] = ctx.stat("bonus_attack_damage") + bonus_ad
    ctx.stats["attack_damage"] = ctx.stat("attack_damage") + bonus_ad
    entry["stat_buff"] = {"bonus_attack_damage": bonus_ad}
    entry["detail"] = (
        f"{stacks}/{_P_MAX_STACKS} Determination stack(s) = {percent:g}% "
        f"AD (+{bonus_ad:.2f} bonus attack damage); at maximum stacks the "
        f"per-stack {per_stack:g}% row is replaced by the filled "
        f"{filled:g}% row.  The maximum-stack resurrection is the revive "
        "axis, which has no mid-fight channel"
    )
    return entry


_cultivation_of_war.phase = BUFF


@ranked_slot
def _darkin_glaive(
    ctx: SlotCtx, ability: dict[str, Any], rank: int
) -> dict[str, Any] | None:
    """Price the selected Q row from Zaahen's three sourced Q variants."""

    try:
        variant = int(ctx.option("q_variant"))
    except (TypeError, ValueError):
        variant = 0
    variant = max(0, min(variant, 2))
    attributes = (
        "Total Physical Damage",
        "Physical Damage per Hit",
        "Bonus Physical Damage",
    )
    attribute = attributes[variant]
    sourced_amount = extract_named(ability, attribute, rank, ctx.stats, ctx.target)
    count = 2 if variant < 2 else 1
    amount = sourced_amount / 2.0 if variant == 0 else sourced_amount
    entry = damage_entry(
        ability_name(ability),
        rank,
        extract_cooldown(ability, rank),
        sourced_amount if variant != 1 else sourced_amount * count,
        "physical",
    )
    # The knock-up is a property of the variant, not of the slot, so it is
    # authored here rather than in MODULE_CC: variants 0 and 1 price the
    # first cast, whose two strikes only "deal modified physical damage",
    # while variant 2's "Bonus Physical Damage" is the recast, which alone
    # "knock[s] up the target for 0.75 seconds".
    entry["parts"] = (
        DamagePart(
            "physical",
            amount=amount,
            count=count,
            time_offset=0.0,
            hit_interval=0.0,
            cc_kind="knockup" if variant == 2 else "none",
        ),
    )
    entry["detail"] = f"Q variant: {attribute}."
    return entry


_darkin_glaive.phase = "damage"


def _dreaded_return(ctx: SlotCtx) -> dict[str, Any] | None:
    """W: the extension plus the maximum-range hit, declared at the cast."""
    return typed_damage(ctx, "Total Physical Damage", "physical", time_offset=0.0)


# Dreaded Return's glaive reaches its end and "all enemies hit are dealt
# physical damage, stunned for 0.25 seconds, and pulled 225 units toward
# Zaahen" — the cast stuns the target it damages, and the row now prices
# both of the cast's legs.  Aureate Rush only flourishes, and Grim
# Deliverance's shockwave only slams.  Q is not here: its knock-up belongs
# to the recast variant, so the kind is authored per part in
# ``_darkin_glaive``.  P is the Determination stack buff and authors no
# damage part.
MODULE_CC = {"Q": CC_PER_PART, "W": "stun", "E": "none", "R": "none", "P": "none"}


def _with_r_armor_pen(parser: Any) -> Any:
    """Attach Grim Deliverance's sourced passive armor penetration to Zaahen R."""

    def parse(ctx: SlotCtx) -> dict[str, Any] | None:
        entry = parser(ctx)
        if entry is None:
            return None
        ability = ctx.ability()
        rank = int(entry["rank"])
        if ability is not None and rank > 0:
            pen = extract_value(ability, "Armor Penetration", rank)
            if pen > 0:
                entry["stat_buff"] = {"armor_penetration_percent": pen}
                entry["innate_grant"] = True
        return entry

    return parse


parse_abilities, SLOTS, ASSUMPTIONS, SOURCES, OPTIONS = build_packet_module(
    "Zaahen",
    PACKET_SHA256,
    assumption_overrides=(
        "The Darkin Glaive prices both strikes (Physical Damage per Hit x 2 "
        "== Total Physical Damage).",
        "Dreaded Return prices both legs: the cached Total Physical Damage row, "
        "70/110/150/190/230.",
        "It adds 80% bonus AD and equals Initial + Subsequent Physical Damage.",
        "W's aggregate is declared at the cast boundary; the glaive's travel to "
        "maximum range is not authored.",
    ),
    # E's flourish is one hit at the cast; its packet carries no travel or
    # tick phase to place.  W prices two legs and declares their aggregate
    # at the cast instead.
    single_hit_slots=frozenset({"E"}),
    # "He then slams his glaive down after a 0.6-second delay, unleashing a
    # shockwave that deals physical damage" — R's hit is the slam's.
    packet_part_timings={"R": {"time_offset": _R_SLAM_DELAY_SECONDS}},
    slot_parsers={
        "Q": _darkin_glaive,
        "W": _dreaded_return,
        "P": _cultivation_of_war,
    },
    slot_wrappers={
        "Q": partial(
            with_item_on_hits, effectiveness=1.0, hits=1, triggers=("on_hit",)
        ),
        "R": _with_r_armor_pen,
    },
    cc_kinds=MODULE_CC,
)

OPTIONS = [
    *list(OPTIONS),
    int_option(
        "q_variant",
        0,
        minimum=0,
        maximum=2,
        label="Q damage variant",
        rotation={"role": "irrelevant", "slot": "Q"},
    ),
    int_option(
        "p_determination_stacks",
        _P_MAX_STACKS,
        minimum=0,
        maximum=_P_MAX_STACKS,
        label=(
            "Determination stacks (12 = filled, which doubles the bonus); "
            "unset walks the ramp and serves its fight mean"
        ),
        rotation={
            "role": "self_state",
            "slot": "P",
            "note": "Stacks Zaahen's own attacks and abilities generate; the "
            "buff is self-state, not a consumed setup.",
        },
        derives=True,
    ),
]

ASSUMPTIONS = [
    *list(ASSUMPTIONS),
    "P (Cultivation of War) grants bonus AD of the cached per-level Determination row "
    "per stack.",
    "That is 1.5% to 2.95% AD, replaced at the 12-stack cap by the filled 36% to "
    "70.87% AD row.",
    "p_determination_stacks (default 12, the sourced maximum) feeds Q, W, E and R "
    "before they parse.",
    "The buff reaches the parse context first, so their AD ratios scale off it.",
    "The passive's maximum-stack resurrection is 4s of invulnerability restoring 30 "
    "to 75% health.",
    "It is not priced: the revive axis states a fight's opening health, not a "
    "mid-fight trigger.",
]


# No MODULE_COVERAGE: every one of the five slots emits a priced row now.


def derive_self_healing(ctx: SelfHealCtx) -> list[dict[str, Any]]:
    """Resolve Zaahen self-healing events from its authored packet."""
    healing = []
    # The Darkin Glaive (Q): the empowered attack heals him for "Champion
    # Healing" — 5/6/7/8/9% of his maximum health (halved against
    # minions/monsters; champion targets assumed).  The Wiki unit ("% of
    # his maximum health") is not a slotlib-recognised unit, so the percent
    # is read raw and priced against the sourced max health.
    q_rank = _healing.parsed_rank(ctx.ability_damages, "Q")
    q_heal_pct = _healing.leveling_value(
        _healing.ability_json(ctx.champion_data, "Q"), "Champion Healing", q_rank
    )
    q_heal = q_heal_pct / 100.0 * champion_stat(ctx.champion_stats, "health")
    # One payment per cast: the empowered attack strikes twice and the
    # cache grants one heal, and the heal lands on-attack even when the
    # paired strike packet was fully blocked.
    for payment in ctx.payments(_healing.HealAnchor.CAST, "Q"):
        _healing.heal_from_damage(
            healing,
            payment.event,
            q_heal,
            "The Darkin Glaive",
            link_to_damage=False,
        )
    # Grim Deliverance (R): flat heal per champion hit
    # ("Healing per Champion hit": 82.5 / 132 / 181.5 (+ 66% bonus
    # AD)); the 1v1 pair fight sees exactly one hit per R cast.
    r_rank = _healing.parsed_rank(ctx.ability_damages, "R")
    r_heal = extract_named(
        _healing.ability_json(ctx.champion_data, "R"),
        "Healing per Champion hit",
        r_rank,
        ctx.champion_stats,
        {},
    )
    for payment in ctx.payments(_healing.HealAnchor.CAST, "R"):
        _healing.heal_from_damage(
            healing,
            payment.event,
            r_heal,
            "Grim Deliverance",
            link_to_damage=False,
        )
    return healing


SELF_HEALING_RULE = self_healing_rule("Zaahen")(derive_self_healing)
