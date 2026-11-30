from typing import Any

from .. import attack_cadence
from ..ability_atoms import AbilityAtomQuery, ranked_ability_atom_value, required_ability_atom, required_ranked_attribute_atom
from ..ability_spec import DamagePart
from ..binary_roots import data_value, spell_object
from .contract_vocabulary import coverage
from .engine import SlotCtx
from .module_helpers import buff_window_share, ranked_slot
from .packet_module import build_packet_module
from .slot_control import atom_receipt
from .slot_entries import damage_entry
from .slot_extract import ability_name, extract_cooldown, extract_named
from .stat_grants import attack_speed_window

PACKET_SHA256 = "ac50a4316c8ffc3f6f326c6be14ec20867f6301066621ff49ec26c1fad1b97a7"


@ranked_slot
def _boomerang_blade(ctx: SlotCtx, ability: dict[str, Any], rank: int) -> dict[str, Any] | None:
    total = extract_named(ability, "Total Maximum Champion Damage", rank, ctx.stats, ctx.target)
    entry = damage_entry(ability_name(ability), rank, extract_cooldown(ability, rank), total, "physical")
    entry["parts"] = (DamagePart("physical", total / 2.0, count=2),)
    entry["detail"] = (
        "two-way Boomerang Blade: the crossblade hits out AND back for 2x "
        "(Total Maximum Champion Damage 120-320 + 140% bonus AD + 120% AP "
        "== 2 x the single-pass row)"
    )
    return entry


_W_DURATION_SOURCE = "Sivir.W[0].effects[0].description"


def _empowered_swings(ctx: SlotCtx, window: float, *, bonus_rate: float) -> int:
    attack_speed = ctx.stat("attack_speed") + bonus_rate
    rate = attack_speed * float(ctx.option("auto_attack_uptime"))
    if rate <= 0.0:
        return 1
    phase = ctx.impact_phase(attack_speed)
    return max(1, attack_cadence.impact_count(rate, window, phase))


@ranked_slot
def _ricochet(ctx: SlotCtx, ability: dict[str, Any], rank: int) -> dict[str, Any] | None:
    champion_data = {"name": ctx.champion_name, "abilities": ctx.abilities}
    ratio, _ = required_ranked_attribute_atom("Sivir", champion_data, "W", "Bounce Damage", rank, modifier_index=0)
    window_atom = required_ability_atom(
        "Sivir",
        champion_data,
        "W",
        query=AbilityAtomQuery(source=_W_DURATION_SOURCE, behavior="timing", evidence_prefix="active duration@"),
    )
    if window_atom.get("units") != ["s"]:
        raise ValueError("Sivir W empowered-window atom must use seconds")
    window = ranked_ability_atom_value(window_atom, 1, source=_W_DURATION_SOURCE)
    per_bounce = ratio / 100.0 * ctx.stat("attack_damage")
    entry = damage_entry(ability_name(ability), rank, extract_cooldown(ability, rank), 0.0, "physical")
    bonus_as = attack_speed_window(ctx, entry, ability, rank, duration=window)
    bounces = _empowered_swings(ctx, window, bonus_rate=ctx.stat("attack_speed_ratio") * bonus_as / 100.0)
    entry["total_raw"] = per_bounce * bounces
    entry["parts"] = (DamagePart("physical", per_bounce, count=bounces, crit_effectiveness=1.0),)
    entry["detail"] = (
        f"{bounces} bounce(s) of the cached Bounce Damage row "
        f"({ratio:g}% AD = {per_bounce:g}) — one per empowered basic attack "
        f"in the sourced {window:g}s window, each critting with the swing "
        "that triggered it (Bounce Critical Damage is exactly 2x the "
        f"Bounce Damage row); the window's +{bonus_as:g}% bonus attack speed "
        "is placed at the W cast and rates those swings."
    )
    return entry


_SPELL_SHIELD_HEAL_DELAY_SECONDS = 0.25


@ranked_slot
def _spell_shield(ctx: SlotCtx, ability: dict[str, Any], rank: int) -> dict[str, Any] | None:
    champion_data = {"name": ctx.champion_name, "abilities": ctx.abilities}
    duration_atom = required_ability_atom(
        "Sivir",
        champion_data,
        "E",
        query=AbilityAtomQuery(source="Sivir.E[0].effects[0].description", behavior="timing", evidence_prefix="active duration@"),
    )
    if duration_atom.get("units") != ["s"]:
        raise ValueError("Sivir E spell-shield duration atom must use seconds")
    duration = ranked_ability_atom_value(duration_atom, 1, source="Sivir.E[0].effects[0].description")
    ad_ratio, ad_atom = required_ranked_attribute_atom("Sivir", champion_data, "E", "Heal", rank, modifier_index=0)
    ap_ratio, ap_atom = required_ranked_attribute_atom("Sivir", champion_data, "E", "Heal", rank, modifier_index=1)
    heal = ad_ratio * ctx.stat("attack_damage") / 100.0 + ap_ratio * ctx.stat("ability_power") / 100.0
    return {
        "name": ability_name(ability),
        "rank": rank,
        "cooldown": extract_cooldown(ability, rank),
        "total_raw": 0.0,
        "damage_type": "magic",
        "parts": (),
        "self_state_events": [
            {
                "kind": "spell_shield",
                "duration": duration,
                "source": ability_name(ability),
                "on_block_heal_amount": heal,
                "on_block_heal_delay": _SPELL_SHIELD_HEAL_DELAY_SECONDS,
                "on_block_heal_source": "Spell Shield · Heal",
                "source_atoms": [atom_receipt(duration_atom), atom_receipt(ad_atom), atom_receipt(ap_atom)],
            }
        ],
        "detail": (
            "Spell Shield blocks one hostile effect during the sourced "
            f"{duration:g}s window and heals Sivir for {heal:g} after the "
            "sourced 0.25s delay."
        ),
    }


_R_REFUNDED_SLOTS = ("Q", "W", "E")


def _r_attack_cooldown_refund() -> float:
    return data_value(spell_object("Sivir", "SivirR"), "AttackCooldownRefund")


def _on_the_hunt(packet_r):
    def parse(ctx: SlotCtx) -> dict[str, Any] | None:
        entry = packet_r(ctx)
        if entry is None:
            return None
        rank = ctx.rank_for("R")
        if rank < 1:
            return entry
        champion_data = {"name": ctx.champion_name, "abilities": ctx.abilities}
        percent, _ = required_ranked_attribute_atom("Sivir", champion_data, "R", "Bonus Movement Speed", rank, modifier_index=0)
        duration, _ = required_ranked_attribute_atom("Sivir", champion_data, "R", "Buff Duration", rank, modifier_index=0)
        published = percent * buff_window_share(ctx, duration)
        entry["stat_buff"] = {"move_speed_percent": published}
        refund = _r_attack_cooldown_refund()
        entry["swing_cooldown_refund"] = {"seconds_per_attack": refund, "slots": _R_REFUNDED_SLOTS, "window_seconds": duration}
        entry["detail"] = (
            f"On the Hunt grants {percent:g}% bonus movement speed for "
            f"{duration:g}s ({published:g}% over the fight window), "
            "published as a move_speed_percent stat buff, and every basic "
            f"attack inside the {duration:g}s window pays {refund:g}s off "
            f"{', '.join(_R_REFUNDED_SLOTS)}'s live cooldowns. The ally "
            "share stays unmodeled."
        )
        return entry

    return parse


MODULE_CC = {"P": "none", "E": "none", "R": "none", "Q": "none", "W": "none"}

parse_abilities, SLOTS, ASSUMPTIONS, SOURCES, OPTIONS = build_packet_module(
    "Sivir",
    PACKET_SHA256,
    slot_parsers={"Q": _boomerang_blade, "W": _ricochet, "E": _spell_shield},
    slot_wrappers={"R": _on_the_hunt},
    cc_kinds=MODULE_CC,
)

MODULE_COVERAGE = coverage(no_damage="PR")
