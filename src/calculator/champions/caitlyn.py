from typing import Any

from ..ability_spec import DamagePart
from ..binary_roots import data_value, spell_object
from ..stat_formulas import effective_cooldown
from .charge_cadence import ChargeRule
from .engine import SlotCtx, build_parser
from .module_helpers import ability_slot, at_level, ranked_slot
from .shared_mechanics import reduced_secondary_hits
from .slot_control import extract_recharge
from .slot_entries import damage_entry
from .slot_extract import ability_name, extract_cooldown, extract_named, extract_value
from .slotlib import simple_damage

_HEADSHOT_CADENCE = 6
_HEADSHOT_LEVEL_RATIOS = ((13, 1.00), (7, 0.80), (1, 0.60))
_R_CRIT_EFFECTIVENESS = data_value(spell_object("Caitlyn", "CaitlynR"), "CriticalStrikeModifier")


def _trap_headshot_increase(ctx: SlotCtx) -> float | None:
    ability = ctx.ability("W")
    if ability is None or ctx.rank_for("W") < 1:
        return None
    return extract_named(ability, "Headshot Damage Increase", ctx.rank_for("W"), ctx.stats, ctx.target)


def _trap_grants(ctx: SlotCtx) -> int:
    ability = ctx.ability("W")
    if ability is None or ctx.rank_for("W") < 1:
        return 0
    if ctx.option("auto_attacks_only"):
        return 0
    rank = ctx.rank_for("W")
    cap = max(1, int(extract_value(ability, "Maximum Number of Traps", rank) or 5))
    return min(max(int(ctx.option("w_traps")), 0), cap)


def _e_cast_count(ctx: SlotCtx, duration: float) -> int:
    ability = ctx.ability("E")
    rank = ctx.rank_for("E")
    if ability is None or rank < 1 or ctx.option("auto_attacks_only"):
        return 0
    haste = ctx.stat("ability_haste") + ctx.stat("basic_ability_haste")
    cd = effective_cooldown(extract_cooldown(ability, rank), haste)
    return 1 + int(duration / cd) if cd > 0 else 1


def _headshot_counts(ctx: SlotCtx, trap_grants: int) -> tuple[int, int, int, int, str]:
    pre_stacks = min(max(int(ctx.option("p_pre_stacks")), 0), 5)
    duration = ctx.options.get("fight_duration_seconds")
    if duration is not None:
        num_autos = len(ctx.ambient_swings(float(duration)))
        if num_autos > 0:
            remaining = num_autos
            trap_used = min(trap_grants, remaining)
            remaining -= trap_used
            e_used = min(_e_cast_count(ctx, float(duration)), remaining)
            remaining -= e_used
            cadence_used = min((pre_stacks + num_autos) // _HEADSHOT_CADENCE, remaining)
            detail = (
                f"{trap_used + e_used + cadence_used} headshot(s) over "
                f"{float(duration):g}s: {cadence_used} cadence + {e_used} "
                f"E-granted + {trap_used} trap"
            )
            return trap_used, e_used, cadence_used, 0, detail
        trap_used = trap_grants
        e_used = _e_cast_count(ctx, float(duration))
        swings = trap_used + e_used
        detail = (
            f"{swings} forced headshot attack(s) over {float(duration):g}s: "
            f"{e_used} E-granted + {trap_used} trap; each includes the "
            f"base swing"
        )
        return trap_used, e_used, 0, swings, detail

    trap_used = trap_grants
    e_used = 1 if ctx.rank_for("E") >= 1 else 0
    swings = trap_used + e_used
    detail = f"{swings} forced headshot attack(s): {e_used} E-granted + " f"{trap_used} trap; each row includes the base swing"
    return trap_used, e_used, 0, swings, detail


@ability_slot()
def _headshot(ctx: SlotCtx, ability: dict[str, Any]) -> dict[str, Any] | None:
    total_ad = ctx.stat("attack_damage")
    crit_chance = min(ctx.stat("critical_strike_chance") / 100.0, 1.0)
    bonus_crit_damage = ctx.stat("crit_damage_bonus")
    bonus = total_ad * (at_level(_HEADSHOT_LEVEL_RATIOS, ctx.level) + crit_chance * (1.0 + bonus_crit_damage))
    trap_increase = _trap_headshot_increase(ctx)
    trap_grants = _trap_grants(ctx)

    trap_used, e_used, cadence_used, swings, detail = _headshot_counts(ctx, 0 if trap_increase is None else trap_grants)
    if trap_used + e_used + cadence_used == 0:
        return None

    swing = total_ad * (1.0 + crit_chance * (1.0 + bonus_crit_damage))
    parts = tuple(
        DamagePart("physical", amount, count=count, basic_damage=True)
        for amount, count in ((swing, swings), (bonus, e_used + cadence_used), (bonus + (trap_increase or 0.0), trap_used))
        if count > 0
    )
    return {
        "name": ability_name(ability),
        "damage_type": "physical",
        "total_raw": sum(part.amount * part.count for part in parts),
        "parts": parts,
        "proc_count": 1,
        "detail": detail,
    }


@ranked_slot
def _piltover_peacemaker(ctx: SlotCtx, ability: dict[str, Any], rank: int) -> dict[str, Any] | None:

    return reduced_secondary_hits(
        ctx,
        ability,
        rank,
        dmg_type="physical",
        primary_row="Physical Damage",
        reduced_row="Reduced Damage",
        option="q_secondary_targets",
        lead="primary hit",
        noun="secondary target(s)",
    )


_ace_base = simple_damage(attr="Physical damage", dmg_type="physical")


def _ace_in_the_hole(ctx: SlotCtx) -> dict[str, Any] | None:
    entry = _ace_base(ctx)
    if entry is not None:
        entry["parts"] = (DamagePart("physical", entry["total_raw"], crit_effectiveness=_R_CRIT_EFFECTIVENESS),)
        entry["event_order_certified"] = "single_hit"
    return entry


def _yordle_snap_trap(ctx: SlotCtx) -> dict[str, Any] | None:
    ability = ctx.ability("W")
    if ability is None or ctx.rank_for("W") < 1:
        return None
    rank = ctx.rank_for("W")
    traps = _trap_grants(ctx)
    if traps <= 0:
        return None
    return damage_entry(
        ability_name(ability),
        rank,
        extract_recharge(ability, rank),
        0.0,
        "magic",
        parts=(),
        detail=(
            f"{traps} sprung Yordle Snap Trap(s): root 1.5s + reveal 3s; "
            "each grants one trap Headshot whose W damage increase is "
            "priced by the passive row (the trap deals no direct damage)."
        ),
    )


SLOTS = {
    "Q": _piltover_peacemaker,
    "W": _yordle_snap_trap,
    "E": simple_damage(attr="Magic Damage", dmg_type="magic", event_order_certified="single_hit"),
    "R": _ace_in_the_hole,
    "P": _headshot,
}

MODULE_CC = {"Q": "none", "E": "slow", "R": "none", "P": "none", "W": "root"}

CHARGE_RULES = {
    "W": ChargeRule(
        why=(
            "W (Yordle Snap Trap) banks traps on its cached "
            "rechargeRate (10s at rank 5), which this slot already "
            "prices. A stock IS sourced, just not from the wiki: the "
            "binary's CaitlynW mMaxAmmo is 2/3/3/4/4/5/5 by rank, where "
            "no Maximum charges row and no stocking sentence exists. It "
            "is not spent here all the same, and for the Heimerdinger "
            "reason rather than an absent number: the trap stands and "
            "arms, this row prices no damage at the cast, and what binds "
            "is how many traps may hold at once, which neither source "
            "states."
        ),
        charges=1,
    )
}
parse_abilities = build_parser(SLOTS, "Caitlyn", cc_kinds=MODULE_CC, charge_rules=CHARGE_RULES)
