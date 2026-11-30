from typing import Any

from ..ability_spec import DamagePart
from ..binary_roots import (calculation_coefficient, calculation_constant, data_value, spell_object,)
from .engine import ONHIT, SlotCtx
from .module_helpers import (ability_slot, no_damage_slot, ranked_slot, require_named_leveling, steroid_entry,)
from .packet_module import build_packet_module
from .ranked_slots import ranked_at
from .slot_entries import damage_entry, on_hit_entry
from .slot_extract import ability_name, extract_cooldown, extract_named
from .stat_grants import ATTACK_SPEED_ROW

_W_LINGER_TICKS = 4
_W_LINGER_TICK_INTERVAL = 0.25
_YUNARA_P_SPELL = spell_object("Yunara", "YunaraPassive")
_YUNARA_Q_SPELL = spell_object("Yunara", "YunaraQ")
_YUNARA_R_SPELL = spell_object("Yunara", "YunaraR")
_P_CRIT_MAGIC_BASE = calculation_constant(_YUNARA_P_SPELL, "Calc_Damage_Amp")
_P_CRIT_MAGIC_PER_AP = calculation_coefficient(_YUNARA_P_SPELL, "Calc_Damage_Amp")
_Q_UNLEASH_DURATION = data_value(_YUNARA_Q_SPELL, "Buff_Duration")
_R_ARC_OF_RUIN_BONUS_AD_RATIO = data_value(_YUNARA_R_SPELL, "RW_ADRatio")
_R_ARC_OF_RUIN_AP_RATIO = data_value(_YUNARA_R_SPELL, "RW_APRatio")
_R_TRANSCENDENT_DURATION = data_value(_YUNARA_R_SPELL, "Buff_Duration")

_Q_PASSIVE_ROW = "Passive Bonus Magic Damage"
_Q_ACTIVE_ROW = "Active Bonus Magic Damage"
_Q_COMBINED_ROW = "Combined Bonus Magic Damage"

PACKET_SHA256 = "5ad671471e6280db293bcad126fc07d1f6a41c6f5916861a4a3b59278ea133be"

@ability_slot("P")
def _vow_of_the_first_lands(ctx: SlotCtx, ability: dict[str, Any]) -> dict[str, Any] | None:
    ratio = _P_CRIT_MAGIC_BASE + _P_CRIT_MAGIC_PER_AP * float(ctx.stat("ability_power"))
    return {
        "name": ability_name(ability),
        "damage_type": "magic",
        "total_raw": 0.0,
        "parts": (),
        "critical_strike_magic_ratio": ratio,
        "detail": (
            f"each critical strike deals {ratio * 100:.1f}% of its pre-mitigation "
            f"damage again as magic ({_P_CRIT_MAGIC_BASE * 100:g}% + "
            f"{_P_CRIT_MAGIC_PER_AP * 100 * 100:g}% per 100 AP)"
        ),
    }

_vow_of_the_first_lands.phase = ONHIT

def _q_row(ctx: SlotCtx, ability: dict[str, Any], row: str, rank: int) -> float:
    require_named_leveling("Yunara", ability, row)
    return extract_named(ability, row, rank, ctx.stats, ctx.target)

@ranked_slot
def _cultivation_of_spirit(ctx: SlotCtx, ability: dict[str, Any], rank: int) -> dict[str, Any] | None:
    bonus_as = _q_row(ctx, ability, ATTACK_SPEED_ROW, rank)
    transcendent = bool(ctx.option("r_transcendent"))
    if transcendent:
        return steroid_entry(
            ability,
            rank,
            {"bonus_attack_speed": bonus_as},
            f"Transcendent State keeps Unleash active: +{bonus_as:g}% bonus attack "
            f"speed for the whole fight (the {_R_TRANSCENDENT_DURATION:g}s state), "
            "and the Q passive row prices the combined on-hit",
            dmg_type="magic",
        )
    active = _q_row(ctx, ability, _Q_ACTIVE_ROW, rank)
    return steroid_entry(
        ability,
        rank,
        {"bonus_attack_speed": bonus_as},
        f"Unleash: +{bonus_as:g}% bonus attack speed for {_Q_UNLEASH_DURATION:g}s "
        f"from the Q cast, and every swing inside the window deals {active:g} "
        "more bonus magic damage on-hit",
        dmg_type="magic",
        auto_attack_override={"active_duration": _Q_UNLEASH_DURATION},
        on_hit={
            "name": "Cultivation of Spirit (Unleash on-hit)",
            "damage_per_hit": active,
            "damage_type": "magic",
            "proc_window": _Q_UNLEASH_DURATION,
        },
    )

@ranked_at("Q")
def _cultivation_passive(ctx: SlotCtx, ability: dict[str, Any], rank: int) -> dict[str, Any] | None:
    transcendent = bool(ctx.option("r_transcendent"))
    row = _Q_COMBINED_ROW if transcendent else _Q_PASSIVE_ROW
    per_hit = _q_row(ctx, ability, row, rank)
    entry = on_hit_entry("Cultivation of Spirit (passive)", per_hit, "magic")
    entry["detail"] = f"{per_hit:g} bonus magic damage on every basic attack" + (
        " (Transcendent State: the passive and Unleash rows combined)"
        if transcendent
        else ""
    )
    return entry

_cultivation_passive.phase = ONHIT

@ranked_slot
def _arc_of_judgment(ctx: SlotCtx, ability: dict[str, Any], rank: int) -> dict[str, Any] | None:
    transcendent = bool(ctx.option("r_transcendent"))
    if transcendent:
        r_rank = ctx.rank_for("R")
        base = extract_named(ctx.ability("R", 0), "Arc of Ruin Base Damage", r_rank, ctx.stats, ctx.target,)
        bonus_ad = float(ctx.stat("bonus_attack_damage"))
        ap = float(ctx.stat("ability_power"))
        initial = (base + _R_ARC_OF_RUIN_BONUS_AD_RATIO * bonus_ad + _R_ARC_OF_RUIN_AP_RATIO * ap)
        name = "Arc of Ruin"
        linger_per_tick = 0.0
        linger_total = 0.0
        detail = (f"Transcendent State: Arc of Ruin base {base:g} (R rank {r_rank}) " f"+ 120% bonus AD + 75% AP")
    else:
        initial = extract_named(ability, "Initial Magic Damage", rank, ctx.stats, ctx.target)
        linger_per_tick = extract_named(ability, "Linger Magic Damage per Tick", rank, ctx.stats, ctx.target)
        linger_total = extract_named(ability, "Total Expanded Damage", rank, ctx.stats, ctx.target)
        name = ability_name(ability)
        detail = (
            f"initial impact {initial:g} + {_W_LINGER_TICKS} linger ticks at "
            f"{_W_LINGER_TICK_INTERVAL:g}s intervals (total {linger_total:g})"
        )
    entry = damage_entry(name, rank, extract_cooldown(ability, rank), initial + linger_total, "magic",)
    parts: list[DamagePart] = [DamagePart("magic", initial, time_offset=0.0)]
    parts.extend(
        DamagePart("magic", linger_per_tick, time_offset=index * _W_LINGER_TICK_INTERVAL,)
        for index in range(1, _W_LINGER_TICKS + 1)
    )
    entry["parts"] = tuple(parts)
    entry["detail"] = detail
    return entry

_transcend_one_self = no_damage_slot(
    f"Transcendent State ({_R_TRANSCENDENT_DURATION:g}s): a buff that "
    "keeps Unleash active and empowers W into Arc of Ruin; with "
    "r_transcendent=True the Q rows price the combined on-hit and the "
    "whole-fight attack speed, and the W row prices the empowered base "
    "160/320/480 by R rank + 120% bonus AD + 75% AP"
)

MODULE_CC = {"Q": "none", "W": "slow", "P": "none", "E": "none", "R": "none"}

parse_abilities, SLOTS, ASSUMPTIONS, SOURCES, OPTIONS = build_packet_module(
    "Yunara",
    PACKET_SHA256,
    slot_parsers={
        "P": _vow_of_the_first_lands,
        "Q": _cultivation_of_spirit,
        "Q_passive": _cultivation_passive,
        "W": _arc_of_judgment,
        "R": _transcend_one_self,
    },
    cc_kinds=MODULE_CC,
)

OPTIONS.append(
    {
        "key": "r_transcendent",
        "type": "bool",
        "default": False,
        "label": "R Transcendent State (Unleash stays active, W becomes Arc of Ruin)",
        "rotation": {"role": "self_state", "slot": "R"},
    }
)
