from typing import Any

from .. import healing_helpers as _healing
from ..ability_atoms import ability_field, ability_payload
from ..ability_spec import DamagePart
from ..binary_roots import data_value, spell_object
from ..damage_event_row import event_damage as _row_damage
from .engine import ONHIT, SlotCtx
from .healing_contract import SelfHealCtx, self_healing_rule
from .inputs import champion_stat
from .module_helpers import ability_slot, at_level, ranked_slot
from .packet_module import build_packet_module
from .slot_cc import CC_PER_PART
from .slot_entries import ability_on_hit_entry, damage_entry
from .slot_extract import ability_name, extract_cooldown, extract_named
from .stat_grants import with_attack_speed_window

PACKET_SHA256 = "c39efd0eac006d4b59799a0b3c5de44ef6ec31f9f9a23bea7ab8a25d2f4ccf64"

DETERMINATION_STACKS = 3
W_DETERMINATION_STACKS = {"W": 2}
_DAMAGE_BANDS: tuple[tuple[int, tuple[float, float]], ...] = ((16, (0.60, 0.20)), (11, (0.45, 0.15)), (6, (0.30, 0.10)), (1, (0.15, 0.05)))


@ability_slot()
def _determination(ctx: SlotCtx, ability: dict[str, Any]) -> dict[str, Any] | None:
    ad_ratio, ap_ratio = at_level(_DAMAGE_BANDS, ctx.level)
    per_proc = ad_ratio * ctx.stat("attack_damage") + ap_ratio * ctx.stat("ability_power")
    if per_proc <= 0:
        return None

    name = ability_name(ability)
    entry = ability_on_hit_entry(
        name,
        ctx.level,
        "physical",
        {
            "name": name,
            "damage_per_hit": per_proc / DETERMINATION_STACKS,
            "damage_type": "physical",
            "stacks_required": DETERMINATION_STACKS,
            "ability_stack_slots": W_DETERMINATION_STACKS,
        },
    )
    entry["detail"] = (
        f"every {DETERMINATION_STACKS}rd basic attack consumes the stacks "
        f"for {per_proc:.2f} bonus physical damage ({ad_ratio:.0%} AD + "
        f"{ap_ratio:.0%} AP at level {ctx.level}) and the sourced "
        "maximum-health heal; Wind Becomes Lightning's first slash and "
        "thrust each feed the counter one stack"
    )
    return entry


_determination.phase = ONHIT

_Q_CRIT_EFFECTIVENESS = 1.0

_XIN_ZHAO_W_SPELL = spell_object("Xin Zhao", "XinZhaoW")
_W_THRUST_CRIT_CHANCE_AMP = data_value(_XIN_ZHAO_W_SPELL, "CritChanceAmp")
_E_ATTACK_SPEED_SECONDS = data_value(spell_object("Xin Zhao", "XinZhaoE"), "ASDuration")


@ability_slot("W")
def _wind_becomes_lightning(ctx: SlotCtx, ability: dict[str, Any]) -> dict[str, Any] | None:
    rank = ctx.rank_for("W")
    if rank < 1:
        return None
    total = extract_named(ability, "Total Physical Damage", rank, ctx.stats, ctx.target)
    thrust = extract_named(ability, "Thrust Physical Damage", rank, ctx.stats, ctx.target)
    crit_chance = min(1.0, max(0.0, float(ctx.stat("critical_strike_chance") or 0.0) / 100.0))
    amplified = thrust * _W_THRUST_CRIT_CHANCE_AMP * crit_chance
    total += amplified
    entry = damage_entry(ability_name(ability), rank, extract_cooldown(ability, rank), total, "physical")
    entry["parts"] = (DamagePart("physical", total, time_offset=0.0),)
    entry["detail"] = (
        "four slashes plus the thrust as one hit at the cast; the thrust's "
        f"sourced 0% : {_W_THRUST_CRIT_CHANCE_AMP:.1%} crit-chance amplifier "
        f"adds {amplified:.2f} at {crit_chance:.0%} crit chance"
    )
    return entry


@ranked_slot
def _three_talon_strike(ctx: SlotCtx, ability: dict[str, Any], rank: int) -> dict[str, Any] | None:
    total = extract_named(ability, "Total Bonus Physical Damage", rank, ctx.stats, ctx.target)
    per_hit = total / 3.0
    entry = damage_entry(ability_name(ability), rank, extract_cooldown(ability, rank), total, "physical")
    entry["parts"] = (
        DamagePart(
            "physical", per_hit, count=2, time_offset=0.0, hit_interval=0.0, crit_effectiveness=_Q_CRIT_EFFECTIVENESS, cc_kind="none"
        ),
        DamagePart("physical", per_hit, count=1, time_offset=0.0, crit_effectiveness=_Q_CRIT_EFFECTIVENESS, cc_kind="knockup"),
    )
    return entry


MODULE_CC = {"W": "slow", "E": "slow", "R": "none", "P": "none", "Q": CC_PER_PART}

parse_abilities, SLOTS, ASSUMPTIONS, SOURCES, OPTIONS = build_packet_module(
    "Xin Zhao",
    PACKET_SHA256,
    single_hit_slots=frozenset({"E", "R"}),
    slot_parsers={"P": _determination, "Q": _three_talon_strike, "W": _wind_becomes_lightning},
    assumption_overrides=(
        "Q (Three Talon Strike) prices all three empowered attacks: the cached Total " "Bonus Physical row.",
        "That is 45/90/135/180/225 + 120% bonus AD, three times the per-attack row.",
        "Their spacing across the 5-second window is not authored.",
        "The row declares crit_effectiveness 1.0: cached Q effect 2 says the bonus " "takes crit modifiers.",
        "W (Wind Becomes Lightning) prices the whole cast: the cached Total Physical " "Damage row.",
        "That is 80/125/170/215/260 + 120% AD + 65% AP, four slashes plus the thrust.",
        "W's row is declared as one aggregate hit at the cast boundary; the slash " "cadence stays unpriced.",
        "W's thrust is 'increased by 0% : 33.3% (based on critical strike chance)', " "cached W effect 0.",
        "That is a deterministic amplifier, not a crit roll, so it is not " "crit_effectiveness.",
        "That key would route through the crit multiplier and misprice an Infinity " "Edge build.",
        "The module scales the cached Thrust Physical Damage row alone by 1 + 0.333 x " "crit chance.",
        "It is exact at both sourced endpoints and linear between, the Nilah Q and " "Zeri E precedent.",
        "The four slashes take no amplifier.",
        "P (Determination) prices the third-stack bonus at 15/30/45/60% AD by level + " "5/10/15/20% AP.",
        "The level breakpoints are 1/6/11/16, module constants: the cached P entry " "has no leveling row.",
        "Stacks come from basic attacks and from Wind Becomes Lightning's first slash " "hit and thrust.",
        "They are declared per slot as ability_stack_slots {'W': 2}, not through the " "kit-wide counter.",
        "That counter would also count E and R, which generate none; the Challenged " "mark is state.",
        "E (Audacious Charge) places its bonus attack speed as a 5-second window at " "the first E cast.",
        "That is the cached row's base plus its AP term.",
        "E's third term, 1% per 5% bonus attack speed from non-buff sources, is not " "priced: no cached unit.",
        "The second window a longer fight earns is not placed.",
    ),
    slot_wrappers={
        "E": lambda packet_e: with_attack_speed_window(
            packet_e, duration=_E_ATTACK_SPEED_SECONDS, aside="granted after the dash, placed at the cast."
        )
    },
    cc_kinds=MODULE_CC,
)

_HEAL_BANDS: tuple[tuple[int, tuple[float, float]], ...] = ((11, (0.05, 0.70)), (6, (0.035, 0.50)), (1, (0.02, 0.40)))


def derive_self_healing(ctx: SelfHealCtx) -> list[dict[str, Any]]:
    healing = []
    lifesteal = champion_stat(ctx.champion_stats, "lifesteal_percent")
    if lifesteal > 0.0:
        for event in _healing.attributed_events(ctx.damage_events, lambda source, _event: source == "W"):
            amount = 0.333 * max(0.0, _row_damage(event)) * lifesteal / 100.0
            _healing.heal_from_damage(healing, event, amount, "Wind Becomes Lightning")
    determination = ability_field(ability_payload(ctx.ability_damages, "passive"), "on_hit")
    if determination:
        xin_level = max(1, int(champion_stat(ctx.champion_stats, "level")))
        health_share, heal_ap_ratio = at_level(_HEAL_BANDS, xin_level)
        per_proc_heal = health_share * float(champion_stat(ctx.champion_stats, "health")) + heal_ap_ratio * champion_stat(
            ctx.champion_stats, "ability_power"
        )
        stacks = max(1, int(ability_field(determination, "stacks_required", form="on_hit")))
        for event in _healing.attributed_events(ctx.damage_events, lambda source, _event: source == "on_hit_ability_passive"):
            _healing.heal_from_damage(healing, event, per_proc_heal / stacks, "Determination")
    return healing


SELF_HEALING_RULE = self_healing_rule("Xin Zhao")(derive_self_healing)
