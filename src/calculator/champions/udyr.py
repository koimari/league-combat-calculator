from typing import Any

from .. import healing_helpers as _healing
from ..ability_spec import DamagePart
from ..binary_roots import data_value, spell_object
from ..cast_event_row import cast_time as _row_cast_time
from ..control_spec import ControlScope
from .contract_vocabulary import coverage
from .engine import ONHIT, SlotCtx
from .healing_contract import SelfHealCtx, self_healing_rule
from .inputs import target_stat
from .module_helpers import ranked_slot, with_detail
from .packet_module import build_packet_module, repeat_damage_parser
from .shared_mechanics import ranked_packet_slot
from .slot_control import with_control_event
from .slot_entries import ability_on_hit_entry
from .slot_extract import (ability_name, extract_named, extract_value, find_named_leveling, sum_modifiers,)
from .stat_grants import move_speed_grant

_UDYR_Q_SPELL = spell_object("Udyr", "UdyrQ")
_Q_EMPOWERED_ATTACKS_DEFAULT = 2
_Q_LIGHTNING_STRIKES_PER_ATTACK = int(data_value(_UDYR_Q_SPELL, "Bounces"))
_Q_LIGHTNING_HIT_INTERVAL = 0.2

_E_MOVE_SPEED_SECONDS = data_value(spell_object("Udyr", "UdyrE"), "MoveSpeedDuration")

PACKET_SHA256 = "468fd3bf2d2dd7e836b89c0ae6eff50d844990c0c03442f7f864a2032525dd9c"

def _target_max_health_percent(
    ability: dict[str, Any],
    attribute: str,
    level: int,
    stats: dict[str, float],
    target: dict[str, float],
    *,
    occurrence: int = 0,
) -> float:
    leveling = find_named_leveling(ability, attribute, occurrence)
    if leveling is None:
        raise ValueError(f"Udyr Q {attribute!r} leveling row is unavailable")

    def bare_percent(unit: str, value: float) -> float | None:
        if unit.strip() != "%":
            return None
        return value / 100.0 * float(target_stat(target, "target_max_health"))

    return sum_modifiers(leveling, level, stats, target, modifier_override=bare_percent, level=level)

@ranked_slot
def _wilding_claw(ctx: SlotCtx, ability: dict[str, Any], rank: int) -> dict[str, Any] | None:
    awaken = bool(ctx.option("q_awaken"))
    empowered = min(max(int(ctx.options.get("q_empowered_attacks", _Q_EMPOWERED_ATTACKS_DEFAULT)), 0), _Q_EMPOWERED_ATTACKS_DEFAULT,)

    stance_bonus = extract_named(ability, "Bonus Physical Damage", rank, ctx.stats, ctx.target)
    on_hit_flat = extract_named(ability, "Bonus Physical Damage On-Hit", rank, ctx.stats, ctx.target)
    per_hit = stance_bonus + on_hit_flat
    detail = (
        f"Claw Stance: {empowered} empowered basic attack(s) at "
        f"Bonus Physical Damage ({stance_bonus:g}, % max health + 3.5% per "
        f"100 bonus AD) + Bonus Physical Damage On-Hit ({on_hit_flat:g}, "
        "flat + 20% bonus AD + % bonus health)"
    )

    parts: tuple[DamagePart, ...] = ()
    if awaken:
        max_hp_bonus = _target_max_health_percent(ability, "Max Health Damage", ctx.level, ctx.stats, ctx.target)
        per_hit += max_hp_bonus
        lightning_per_strike = _target_max_health_percent(ability, "Per-Level Scaling", ctx.level, ctx.stats, ctx.target, occurrence=1,)
        strikes = _Q_LIGHTNING_STRIKES_PER_ATTACK * empowered
        parts = (DamagePart("magic", lightning_per_strike, count=strikes, time_offset=0.0, hit_interval=_Q_LIGHTNING_HIT_INTERVAL,),)
        detail += (
            f"; Awaken adds Max Health Damage ({max_hp_bonus:g}, per-level "
            f"% max health) and the lightning chain: {strikes} magic "
            f"strikes at {_Q_LIGHTNING_HIT_INTERVAL:g}s intervals "
            f"({lightning_per_strike:g} each, all chained to the single target)"
        )

    entry = ability_on_hit_entry(
        ability_name(ability),
        rank,
        "physical",
        {"name": "Wilding Claw (empowered attack)", "damage_per_hit": per_hit, "damage_type": "physical", "max_procs": empowered},
        cooldown=0.0,
    )
    entry["parts"] = parts
    entry["total_raw"] = per_hit * empowered + sum((part.amount or 0.0) * part.count for part in parts)
    entry["detail"] = detail
    return entry

_wilding_claw.phase = ONHIT

def _blazing_stampede(packet_e):
    def body(ctx: SlotCtx, entry: dict[str, Any], ability: dict[str, Any], rank: int) -> dict[str, Any]:
        burst_ms = extract_value(ability, "Bonus Movement Speed", rank)
        decayed_ms = extract_value(ability, "Decayed Bonus Movement Speed", rank)
        granted_ms = extract_named(ability, "Bonus Movement Speed", rank, ctx.stats, ctx.target)
        return move_speed_grant(
            ctx,
            entry,
            granted=granted_ms,
            duration=_E_MOVE_SPEED_SECONDS,
            detail=lambda published_ms: (
                "Stampede Stance: no damage row exists in the slot. Ghosting "
                f"plus {burst_ms:g}% bonus movement speed (+5% per 100 bonus AD) "
                f"for 4s, decaying to {decayed_ms:g}% (+1.5% per 100 bonus AD) "
                "over 1.5s; the Awaken recast adds 75 bonus attack range, a "
                "per-level 30% : 41.18% (+10% per 100 bonus AD) movement bonus "
                "and 1.5s of crowd-control immunity. The empowered attack's "
                "0.75s stun IS priced, as a sourced control event. The stance's "
                f"own grant ({granted_ms:g}% at this build, {published_ms:g}% "
                f"over the fight window) is published as a move_speed_percent "
                "stat buff, which is a term in the shared movement-speed fold; "
                "the decayed row and the Awaken recast's per-level bonus are "
                "not published."
            ),
        )

    return ranked_packet_slot(packet_e, body)

_bridge_between = with_detail(
    "Awakened Spirit (stance swaps, a 1.5s global cooldown and the "
    "Awaken recast window) carries no damage instance. Monk "
    "Training does move damage and is NOT modeled: after any cast, "
    "the next two basic attacks within 4s gain 30% bonus attack "
    "speed and refund 5% of Awakened Spirit's cooldown (wiki prose "
    "plus the binary's UdyrPassive AttackSpeed calculation 0.30, "
    "AttackSpeedDuration 4.0 and UltCDReduction 0.05). Withheld, "
    "not called no_damage, on three counts. The engine's only "
    "WINDOWED attack-speed path resolves its window start by "
    "walking cast_order to the Q slot, so it is Q-slot-only (the "
    "Miss Fortune W precedent) and a P-slot steroid cannot reach "
    "it. The unwindowed self-buff channel "
    "(module_helpers.buff_window_share) weights a bonus purely by "
    "TIME, while this window is bounded by attack count as well as "
    "time — it closes on the second empowered attack or at 4s, "
    "whichever comes first — so a time-weighted share would "
    "over-credit it whenever the attacks land early. And the "
    "cooldown refund has no channel that fits: a champion CAN "
    "author one (Ezreal's _with_q_refund divides each emitted "
    "entry's cooldown by a refund rate factor), but every such "
    "rewrite is static and parse-time, sound only because "
    "Ezreal's refund stream is always on, while this one is "
    "bounded by the same 4s/2-attack window — nothing mutates a "
    "cooldown mid-fight (item_effects' CooldownProcEffect is read "
    "only by the item-proc scheduler)."
)

MODULE_CC = {"E": "stun", "R": "slow", "P": "none", "Q": "none", "W": "none"}

parse_abilities, SLOTS, ASSUMPTIONS, SOURCES, OPTIONS = build_packet_module(
    "Udyr",
    PACKET_SHA256,
    assumption_overrides=(
        "Wingborne Storm prices all 8 blizzard ticks, per-tick x 8 == Total Magic "
        "Damage.",
        "They land at 0.5-second intervals over 4 seconds.",
    ),
    slot_parsers={
        "R": repeat_damage_parser(
            attr="Magic Damage per Tick",
            dmg_type="magic",
            count=8,
            time_offset=0.5,
            hit_interval=0.5,
            dot_duration=4.0,
        ),
        "Q": _wilding_claw,
    },
    slot_wrappers={
        "E": lambda parser: with_control_event(
            _blazing_stampede(parser),
            duration_attr="Stun Duration",
            time_offset=None,
            scope=ControlScope.ONE_TARGET,
        ),
        "P": _bridge_between,
    },
    cc_kinds=MODULE_CC,
)

OPTIONS.append(
    {
        "key": "q_awaken",
        "type": "bool",
        "default": False,
        "label": "Q Awaken recast (empowered attacks + lightning)",
        "rotation": {"role": "self_state", "slot": "Q"},
    }
)
OPTIONS.append(
    {
        "key": "q_empowered_attacks",
        "type": "int",
        "default": _Q_EMPOWERED_ATTACKS_DEFAULT,
        "min": 0,
        "max": _Q_EMPOWERED_ATTACKS_DEFAULT,
        "label": "Q empowered basic attacks",
        "rotation": {"role": "self_state", "slot": "Q"},
    }
)
MODULE_COVERAGE = coverage(no_damage="E", out_of_scope="P")

def derive_self_healing(ctx: SelfHealCtx) -> list[dict[str, Any]]:
    healing = []
    w_rank = _healing.parsed_rank(ctx.ability_damages, "W")
    per_tick = extract_named(_healing.ability_json(ctx.champion_data, "W"), "Heal per Tick", w_rank, ctx.champion_stats,)
    if per_tick > 0.0:
        for cast in ctx.cast_timeline or []:
            if cast.get("slot") != "W":
                continue
            start = _row_cast_time(cast)
            healing.extend(
                {
                    "time": start + index * 0.25,
                    "amount": float(per_tick),
                    "source": "Iron Mantle",
                    "kind": "champion_ability",
                    "actor_wide": True,
                }
                for index in range(1, 17)
            )
    return healing

SELF_HEALING_RULE = self_healing_rule("Udyr")(derive_self_healing)
