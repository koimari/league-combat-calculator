from typing import Any

from ..ability_spec import DamagePart
from ..binary_roots import data_value, spell_object
from ..cast_dependency import CastDependency, SuppressedInference
from .charge_cadence import ChargeRule
from .engine import BUFF, SlotCtx, build_parser
from .module_helpers import ranked_slot
from .shared_mechanics import capped_option
from .slot_entries import damage_entry
from .slot_extract import ability_name, extract_cast_time, extract_cooldown, extract_named, extract_resource_cost, extract_value
from .slotlib import simple_damage

_SYNDRA_P_SPELL = spell_object("Syndra", "SyndraPassive")
_SYNDRA_R_SPELL = spell_object("Syndra", "SyndraR")
TRANSCENDENT_AP_MULTIPLIER = data_value(_SYNDRA_P_SPELL, "CapstoneAPPerc")

W_TRUE_RATIO_BASE = 0.12
W_TRUE_RATIO_PER_100_AP = 0.02

SPLINTERS_Q_SECOND_CHARGE = int(data_value(_SYNDRA_P_SPELL, "Q1UpgradeThreshold"))
SPLINTERS_W_TRUE_DAMAGE = int(data_value(_SYNDRA_P_SPELL, "WUpgradeThreshold"))
SPLINTERS_R_EXECUTE = int(data_value(_SYNDRA_P_SPELL, "RUpgradeThreshold"))
SPLINTERS_FULL = int(data_value(_SYNDRA_P_SPELL, "MaxStackAmount"))
_MAX_SPLINTERS = SPLINTERS_FULL

R_EXECUTE_HEALTH_RATIO = data_value(_SYNDRA_R_SPELL, "UpgradeExecuteThreshold")

_DEFAULT_SPLINTERS = 120
_R_MIN_SPHERES = int(data_value(_SYNDRA_R_SPELL, "MinSpheresToUse"))
_R_MAX_SPHERES = int(data_value(_SYNDRA_R_SPELL, "MaxSpheresToUse"))
_DEFAULT_R_SPHERES = _R_MIN_SPHERES


def _splinters(ctx: SlotCtx) -> int:
    return capped_option(ctx, "splinters", _MAX_SPLINTERS)


def _transcendent(ctx: SlotCtx) -> dict[str, Any] | None:
    ability = ctx.ability()
    if ability is None or _splinters(ctx) < SPLINTERS_FULL:
        return None

    ap = ctx.stat("ability_power")
    delta = ap * TRANSCENDENT_AP_MULTIPLIER
    ctx.stats["ability_power"] = ap + delta

    return {"name": ability_name(ability), "damage_type": "magic", "total_raw": 0.0, "parts": (), "stat_buff": {"ability_power": delta}}


_transcendent.phase = BUFF

_q_damage = simple_damage(attr="Magic Damage", dmg_type="magic", event_order_certified="single_hit")


def _q_only_haste(ctx: SlotCtx) -> float:
    r_ability = ctx.ability("R")
    if r_ability is None:
        return 0.0
    r_rank = ctx.rank_for("R")
    if r_rank < 1:
        return 0.0
    return extract_value(r_ability, "Ability Haste", r_rank)


def _dark_sphere(ctx: SlotCtx) -> dict[str, Any] | None:
    entry = _q_damage(ctx)
    if entry is None:
        return None
    q_haste = _q_only_haste(ctx)
    if q_haste > 0:
        global_haste = ctx.stat("ability_haste") + ctx.stat("basic_ability_haste")
        entry["cooldown"] *= (100.0 + global_haste) / (100.0 + global_haste + q_haste)
    return entry


def _dark_sphere_second_charge(ctx: SlotCtx) -> dict[str, Any] | None:
    if _splinters(ctx) < SPLINTERS_Q_SECOND_CHARGE:
        return None
    ranked = ctx.ranked("Q")
    if ranked is None:
        return None
    ability, rank = ranked

    total = extract_named(ability, "Magic Damage", rank, ctx.stats, ctx.target)
    name = ability_name(ability)
    entry = damage_entry(f"{name} (2nd charge)", rank, 0.0, total, "magic", event_order_certified="single_hit")
    entry["recast_of"] = "Q"
    entry["resource_type"] = str(ability.get("resource", "NONE"))
    entry["resource_cost"] = extract_resource_cost(ability, rank, ctx.level)
    cast_time = extract_cast_time(ability)
    if cast_time > 0:
        entry["cast_time"] = cast_time
    return entry


@ranked_slot
def _force_of_will(ctx: SlotCtx, ability: dict[str, Any], rank: int) -> dict[str, Any] | None:

    magic = extract_named(ability, "Magic Damage", rank, ctx.stats, ctx.target)
    cooldown = extract_cooldown(ability, rank)
    name = ability_name(ability)
    if _splinters(ctx) < SPLINTERS_W_TRUE_DAMAGE:
        return damage_entry(name, rank, cooldown, magic, "magic", event_order_certified="single_hit")

    ap = ctx.stat("ability_power")
    true_bonus = (W_TRUE_RATIO_BASE + W_TRUE_RATIO_PER_100_AP * ap / 100.0) * magic
    return damage_entry(
        name,
        rank,
        cooldown,
        magic + true_bonus,
        "mixed",
        event_order_certified="single_hit",
        parts=(DamagePart("magic", magic), DamagePart("true", true_bonus)),
    )


@ranked_slot
def _unleashed_power(ctx: SlotCtx, ability: dict[str, Any], rank: int) -> dict[str, Any] | None:

    per_sphere = extract_named(ability, "Magic Damage per Sphere", rank, ctx.stats, ctx.target)
    spheres = int(ctx.options.get("r_spheres", _DEFAULT_R_SPHERES))
    spheres = min(max(spheres, _R_MIN_SPHERES), _R_MAX_SPHERES)

    entry = damage_entry(ability_name(ability), rank, extract_cooldown(ability, rank), per_sphere * spheres, "magic")
    entry["parts"] = (DamagePart("magic", per_sphere, count=spheres),)
    if _splinters(ctx) >= SPLINTERS_R_EXECUTE:
        entry["execute_threshold_ratio"] = R_EXECUTE_HEALTH_RATIO
        entry["execute_source"] = entry["name"]
    return entry


SLOTS = {
    "P": _transcendent,
    "Q": _dark_sphere,
    "Q2": _dark_sphere_second_charge,
    "W": _force_of_will,
    "E": simple_damage(attr="Magic Damage", dmg_type="magic", event_order_certified="single_hit"),
    "R": _unleashed_power,
}

MODULE_CC = {"E": "stun", "Q": "none", "Q2": "none", "W": "slow", "P": "none", "R": "none"}

_WIKI_SOURCE = "https://wiki.leagueoflegends.com/en-us/Syndra@4024662"

_STUN_RIDES_A_SPHERE = (
    "Scatter the Weak's stun is the Dark Sphere's, not the cone's: the "
    "wave knocks a sphere through the target and only 'targets hit are "
    "also stunned for 1.25 seconds'. E carries cc_kind='stun' on exactly "
    "that assumption, so a sphere has to be on the field before E is cast "
    "or the authored stun has no referent — and an amplifier keyed on "
    "immobilizing CC would then price a stun that never happened."
)

_INFERENCE_READS_THE_STUN_BACKWARDS = (
    "The detector reads E's cc_kind and fans a cc_setup edge out to every "
    "castable damage row, Q among them, which would place E first. E's "
    "stun is the sphere's consumer, never its setup; the inference has "
    "the mechanic the wrong way round."
)

CAST_DEPENDENCIES = (
    CastDependency(
        slot="E",
        requires="Q",
        kind="cc_enabler",
        reason=_STUN_RIDES_A_SPHERE,
        source=_WIKI_SOURCE,
        suppresses=(SuppressedInference(setup="E", consume="Q", kind="cc_setup", reason=_INFERENCE_READS_THE_STUN_BACKWARDS),),
    ),
    CastDependency(
        slot="E",
        requires="Q2",
        kind="cc_enabler",
        reason=(
            "The 40-splinter second charge is another Dark Sphere ('causes "
            "Syndra to periodically stock a Dark Sphere charge, up to a "
            "maximum of 2'), so it is subject to the same rule as Q: the "
            "stored charge is spent before E, not after it. Load-bearing, "
            "not a restatement of E requires Q — without it the resolver's "
            "tie-break ranks E ahead of Q2, which has no outgoing edges, "
            "and the derived order changes (D-83)."
        ),
        source=_WIKI_SOURCE,
        suppresses=(
            SuppressedInference(
                setup="E",
                consume="Q2",
                kind="cc_setup",
                reason=_INFERENCE_READS_THE_STUN_BACKWARDS,
                latent_reason=(
                    "No E->Q2 cc_setup edge exists in this tree: the "
                    "detector's _castable() requires cooldown > 0 and Q2 "
                    "carries the 0.0 cast-exactly-once cooldown, so the "
                    "fan-out skips it. Declared latent rather than dropped "
                    "because a Q2 that ever gains a real charge cooldown "
                    "brings the reversed edge with it. This is the fact "
                    "the ('E','Q2') seed exception in "
                    "tests/test_rotation_derivation_every_champion.py claimed while silently "
                    "passing, moved where the audit can see it (D-84)."
                ),
            ),
        ),
    ),
)

CHARGE_RULES = {
    "Q": ChargeRule(
        why=(
            "Q (Dark Sphere) is a charge ability only under the "
            "Transcendent bonus, which this module does not model: base "
            "Q's cached cooldown and rechargeRate are both 7s, and this "
            "module prices that timer with R's Q-only ability haste "
            "folded in, so it owns the cadence and banks one cast."
        ),
        charges=1,
        authored_cadence=True,
    )
}
parse_abilities = build_parser(SLOTS, "Syndra", cc_kinds=MODULE_CC, charge_rules=CHARGE_RULES)
