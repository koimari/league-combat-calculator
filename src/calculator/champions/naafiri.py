from typing import Any

from .. import healing_helpers as _healing
from ..ability_spec import DamagePart
from ..binary_roots import data_value, spell_object
from .engine import BUFF, SlotCtx
from .healing_contract import SelfHealCtx, self_healing_rule
from .module_helpers import ability_slot, buff_window_share, ranked_slot
from .packet_module import build_packet_module
from .shared_mechanics import multi_pass_damage
from .slot_entries import STEROID_ZERO, damage_entry
from .slot_extract import ability_name, extract_cooldown, extract_named, extract_value

PACKET_SHA256 = "422062ecdd781eb5a57f34b7b9c3221288b03f12811cb2d0788a6a877afe4896"

_NAAFIRI_Q_SPELL = spell_object("Naafiri", "NaafiriQ")
_BLEED_TICK_INTERVAL = data_value(_NAAFIRI_Q_SPELL, "BleedInterval")
_BLEED_DURATION = data_value(_NAAFIRI_Q_SPELL, "BleedDuration")
_BLEED_TICKS = round(_BLEED_DURATION / _BLEED_TICK_INTERVAL)
_BLEED_FIRST_TICK = _BLEED_TICK_INTERVAL
_RECAST_TIME_OFFSET = _BLEED_TICK_INTERVAL

_NAAFIRI_R_SPELL = spell_object("Naafiri", "NaafiriR")
_HUNT_AD_PERCENT = data_value(_NAAFIRI_R_SPELL, "NaafiriADPercentBoost") * 100.0
_HUNT_DURATION = data_value(_NAAFIRI_R_SPELL, "Duration")

_PACKMATE_CAP_BY_LEVEL = ((15, 5, 7), (12, 4, 6), (9, 3, 5), (1, 2, 4))
_R_CHANNEL_TIME = 0.75
_PACKMATE_DAMAGE_ATTR = "Physical Damage per Packmate"

def _packmate_count(level: int, *, hunt: bool) -> int:
    for threshold, base_cap, hunt_cap in _PACKMATE_CAP_BY_LEVEL:
        if level >= threshold:
            return hunt_cap if hunt else base_cap
    raise ValueError(f"Naafiri: no sourced Packmate cap for level {level!r}")

@ranked_slot
def _call_of_the_pack(ctx: SlotCtx, ability: dict[str, Any], rank: int) -> dict[str, Any] | None:

    entry = damage_entry(ability_name(ability), rank, extract_cooldown(ability, rank), 0.0, "physical", zero_policy=STEROID_ZERO,)
    if not bool(ctx.option("w_hunt")):
        entry["detail"] = ("Hunt not priced (w_hunt off): the 20% AD bonus attack damage " "and the raised Packmate cap are both withheld.")
        return entry

    share = buff_window_share(ctx, _HUNT_DURATION)
    granted = _HUNT_AD_PERCENT / 100.0 * ctx.stat("attack_damage")
    bonus = granted * share
    movement = extract_value(ability, "Bonus Movement Speed", rank)
    ctx.stats["attack_damage"] = ctx.stat("attack_damage") + bonus
    ctx.stats["bonus_attack_damage"] = ctx.stat("bonus_attack_damage") + bonus
    entry["stat_buff"] = {"bonus_attack_damage": bonus, "move_speed_percent": movement * share}
    entry["detail"] = (
        f"+{granted:.1f} bonus attack damage for {_HUNT_DURATION:g}s "
        f"({_HUNT_AD_PERCENT:g}% of total AD, wiki W prose corroborated by "
        f"the game binary's NaafiriADPercentBoost); +{bonus:.1f} over the "
        "fight window.  The hunt also raises the Packmate cap (priced on "
        f"the We Are More row) and grants +{movement:g}% movement speed "
        f"({movement * share:g}% over the window), published as a "
        "move_speed_percent stat buff — a term in the shared "
        "movement-speed fold.  The untargetability and the Packmate "
        "vanish/reappear are state."
    )
    return entry

_call_of_the_pack.phase = BUFF

@ability_slot("P")
def _we_are_more(ctx: SlotCtx, ability: dict[str, Any]) -> dict[str, Any] | None:
    name = ability_name(ability)
    hunt = bool(ctx.option("w_hunt"))
    count = _packmate_count(ctx.level, hunt=hunt)
    r_ability = ctx.ability("R", 0)
    r_rank = ctx.rank_for("R")
    if r_ability is None or r_rank < 1 or count < 1:
        return {
            "name": name,
            "damage_type": "physical",
            "total_raw": 0.0,
            "parts": (),
            "detail": (
                f"{count} Packmate(s) active; Hounds' Pursuit is unlearned, "
                "so the pack has no sourced damage row (their basic attacks "
                "are documented-not-modeled — see ASSUMPTIONS)."
            ),
        }

    per_packmate = extract_named(r_ability, _PACKMATE_DAMAGE_ATTR, r_rank, ctx.stats, ctx.target)
    return {
        "name": name,
        "damage_type": "physical",
        "total_raw": per_packmate * count,
        "parts": (DamagePart("physical", per_packmate, count=1, time_offset=_R_CHANNEL_TIME, hit_interval=0.0,),),
        "proc_count": count,
        "unit": "Packmate hits",
        "event_phase": "effect",
        "damage_events": [
            {"time": _R_CHANNEL_TIME, "damage_type": "physical", "damage": per_packmate, "event_precision": "phase_order"}
            for _ in range(count)
        ],
        "detail": (
            f"{count} Packmate(s) land Hounds' Pursuit with her at "
            f"{per_packmate:.2f} physical each (sourced 'Physical Damage per "
            f"Packmate' row at R rank {r_rank}); the count is the "
            + ("hunt-raised" if hunt else "We Are More")
            + " cap at level "
            f"{ctx.level}.  Packmate basic attacks are not priced."
        ),
    }

@ranked_slot
def _darkin_daggers(ctx: SlotCtx, ability: dict[str, Any], rank: int) -> dict[str, Any] | None:

    initial = extract_named(ability, "Initial Physical Damage", rank, ctx.stats, ctx.target)
    per_tick = extract_named(ability, "Bleed Physical Damage per Tick", rank, ctx.stats, ctx.target)
    parts: list[DamagePart] = [
        DamagePart("physical", initial, time_offset=0.0),
        DamagePart("physical", per_tick, count=_BLEED_TICKS, time_offset=_BLEED_FIRST_TICK, hit_interval=_BLEED_TICK_INTERVAL,),
    ]
    total = initial + per_tick * _BLEED_TICKS

    if bool(ctx.option("q_recast")):
        minimum = extract_named(ability, "Minimum Bonus Physical Damage", rank, ctx.stats, ctx.target)
        maximum = extract_named(ability, "Maximum Bonus Physical Damage", rank, ctx.stats, ctx.target)

        def recast_bonus(missing_ratio: float) -> float:
            return minimum + (maximum - minimum) * missing_ratio

        parts.append(DamagePart("physical", hp_scaled_damage=recast_bonus, time_offset=_RECAST_TIME_OFFSET,))
        total += minimum

    entry = damage_entry(ability_name(ability), rank, extract_cooldown(ability, rank), total, "physical",)
    entry["parts"] = tuple(parts)
    entry["dot_duration"] = _BLEED_DURATION
    entry["detail"] = (
        f"Initial hit + {_BLEED_TICKS} sourced 0.5s-interval bleed ticks "
        f"(Bleed Physical Damage per Tick x{_BLEED_TICKS} = Total Bleed "
        "Physical Damage)"
        + (
            "; recast bonus damage interpolated between the Minimum/Maximum "
            "Bonus Physical Damage rows by target missing health"
            if bool(ctx.option("q_recast"))
            else "; recast bonus not priced (q_recast off)"
        )
    )
    return entry

_eviscerate = multi_pass_damage(
    "physical",
    passes=(("Dash Physical Damage", 0.0), ("Flurry Physical Damage", 0.5)),
    detail=(
        "Dash Physical Damage + Flurry Physical Damage == Total Physical "
        "Damage (the flurry explodes on arrival, 0.5s cadence authored)."
    ),
)

MODULE_CC = {"P": "none", "Q": "none", "E": "none", "R": "slow", "W": "none"}

parse_abilities, SLOTS, ASSUMPTIONS, SOURCES, OPTIONS = build_packet_module(
    "Naafiri",
    PACKET_SHA256,
    single_hit_slots=frozenset({"R"}),
    packet_tick_fixes={
        "Darkin Daggers": {
            "initial_tick": 0.0,
            "extra_part": {
                "attribute": "Bleed Physical Damage per Tick",
                "count": 10,
                "damage_type": "physical",
                "first_tick": 0.5,
                "tick_interval": 0.5,
                "dot_duration": 5.0,
            },
        }
    },
    slot_parsers={"P": _we_are_more, "Q": _darkin_daggers, "E": _eviscerate, "W": _call_of_the_pack},
    cc_kinds=MODULE_CC,
)

def derive_self_healing(ctx: SelfHealCtx) -> list[dict[str, Any]]:
    healing = []
    q_rank = _healing.parsed_rank(ctx.ability_damages, "Q")
    q_heal = extract_named(_healing.ability_json(ctx.champion_data, "Q"), "Heal", q_rank, ctx.champion_stats,)
    for payment in ctx.payments(_healing.HealAnchor.CAST, "Q"):
        _healing.heal_from_damage(healing, payment.event, q_heal, "Darkin Daggers", link_to_damage=False,)
    return healing

SELF_HEALING_RULE = self_healing_rule("Naafiri")(derive_self_healing)
