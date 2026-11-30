from typing import Any

from ..binary_roots import data_value, spell_object
from ..cast_event_row import cast_time as _row_cast_time
from ..healing_helpers import (HealAnchor, ability_json, ledger_source_key, parsed_rank, payments,)
from .contract_vocabulary import coverage
from .engine import SlotCtx
from .healing_contract import SelfHealCtx, self_healing_rule
from .inputs import champion_stat
from .packet_module import build_packet_module, first_plus_repeats_parser
from .shared_mechanics import ranked_packet_slot
from .slot_extract import (extract_cooldown, extract_named, extract_value, find_named_leveling,)
from .stat_grants import with_attack_speed_window

PACKET_SHA256 = "1795828f6486a1da27c639b301d6ebca7047735f17a173075d41d59369c82942"

_E_ZOOMIES_SECONDS = data_value(spell_object("Yuumi", "YuumiE"), "MSDuration")

MODULE_CC = {"Q": "slow", "R": "slow", "P": "none", "W": "none", "E": "none"}

_P_TRIGGER_SOURCES = frozenset({"auto_attacks", "Q"})

def _you_and_me(packet_w):
    def body(_ctx: SlotCtx, entry: dict[str, Any], ability: dict[str, Any], rank: int) -> dict[str, Any]:
        for attribute in ("Heal and Shield Power", "Healing On-Hit"):
            if find_named_leveling(ability, attribute) is None:
                raise ValueError(
                    f"Yuumi W (You and Me!) has no cached {attribute!r} "
                    "leveling row; the slot's receipt cites that row, so it "
                    "is refused rather than restated from a stale literal."
                )
        power = extract_value(ability, "Heal and Shield Power", rank)
        on_hit = extract_value(ability, "Healing On-Hit", rank)
        on_hit_ratio = extract_value(ability, "Healing On-Hit", rank, modifier_index=1)
        entry["detail"] = (
            "Attachment and the Best Friend Bonus: no damage row exists in "
            "the slot. The active dashes to a target ALLIED champion and "
            "attaches, so a 1v1 surface cannot cast it at all. Its Best "
            f"Friend Bonus grants Yuumi {power:g}% heal and shield power and "
            f"her Best Friend {on_hit:g} (+{on_hit_ratio:g}% AP) healing "
            "on-hit at this "
            "rank. Neither is published: the heal-and-shield-power channel "
            "EXISTS (heal_and_shield_power_percent, folded back for the "
            "caster by healing_reduction.heal_and_shield_power_factor), but "
            "the grant is gated on being attached to a Best Friend, which no "
            "module-visible state can establish; the on-hit half goes to the "
            "ally. Attached Yuumi is also untargetable and casts from her "
            "anchor, which the engine has no participant state to express."
        )
        return entry

    return ranked_packet_slot(packet_w, body)

parse_abilities, SLOTS, ASSUMPTIONS, SOURCES, OPTIONS = build_packet_module(
    "Yuumi",
    PACKET_SHA256,
    assumption_overrides=(
        "Final Chapter prices all 5 waves (Magic Damage per Hit + 4 x "
        "Reduced Damage per Hit == Total Magic Damage).",
    ),
    single_hit_slots=frozenset({"Q"}),
    cc_kinds=MODULE_CC,
    slot_parsers={
        "R": first_plus_repeats_parser(
            first_attr="Magic Damage per Hit",
            repeat_attr="Reduced Damage per Hit",
            repeats=4,
            time_offset=0.7,
            hit_interval=0.7,
            dot_duration=3.5,
        )
    },
    slot_wrappers={
        "W": _you_and_me,
        "E": lambda packet_e: with_attack_speed_window(
            packet_e,
            duration=_E_ZOOMIES_SECONDS,
            aside="Yuumi's own grant on the 1v1 surface, where she is unattached.",
        ),
    },
)
MODULE_COVERAGE = coverage(no_damage="W")
COVERAGE_CHANNELS = {"P": ("self_healing_rule",)}

def derive_self_healing(ctx: SelfHealCtx) -> list[dict[str, Any]]:
    healing: list[dict] = []
    r_rank = parsed_rank(ctx.ability_damages, "R")
    per_wave = extract_named(ability_json(ctx.champion_data, "R"), "Heal per Hit", r_rank, ctx.champion_stats)
    if per_wave > 0.0:
        for cast in ctx.cast_timeline or []:
            if cast.get("slot") != "R":
                continue
            start = _row_cast_time(cast)
            healing.extend(
                {
                    "time": start + index * 0.7,
                    "amount": float(per_wave),
                    "source": "Final Chapter",
                    "kind": "champion_ability",
                    "actor_wide": True,
                }
                for index in range(5)
            )
    healing.extend(_feline_friendship_heals(ctx.champion_data, ctx.champion_stats, ctx.damage_events))
    return healing

def _feline_friendship_heals(champion_data: dict[str, Any], champion_stats: dict[str, float], damage_events: list[dict[str, Any]],):
    level = max(1, int(champion_stat(champion_stats, "level")))
    passive = ability_json(champion_data, "P")
    if find_named_leveling(passive, "Heal") is None:
        raise ValueError(
            "Yuumi P (Feline Friendship) has no cached 'Heal' leveling row; "
            "the slot is declared modeled through this rule, so the heal is "
            "refused rather than silently paid as zero."
        )
    heal = extract_named(passive, "Heal", level, champion_stats, level=level)
    recharge = extract_cooldown(passive, level, level=level)
    if recharge <= 0.0:
        raise ValueError(
            "Yuumi P (Feline Friendship) has a cached 'Heal' row but no "
            f"per-level cooldown row at level {level}; the on-hit heal "
            "cannot be gated and is refused rather than paid unbounded."
        )
    paid: list[dict] = []
    ready = 0.0
    for payment in sorted(
        payments(HealAnchor.DAMAGING_HIT, _P_TRIGGER_SOURCES, damage_events),
        key=lambda pay: (pay.cast_time, ledger_source_key(pay.event)),
    ):
        if payment.cast_time + 1e-9 < ready:
            continue
        paid.append(
            {
                "time": payment.cast_time,
                "amount": float(heal),
                "source": "Feline Friendship",
                "kind": "champion_passive",
                "actor_wide": True,
            }
        )
        ready = payment.cast_time + recharge
    return paid

SELF_HEALING_RULE = self_healing_rule("Yuumi")(derive_self_healing)
