from dataclasses import replace
from typing import Any

from .. import healing_helpers as _healing
from ..ability_atoms import ability_field, ability_payload
from ..ability_prose import extract_description_duration
from ..ability_spec import DamagePart
from ..binary_roots import (calculation_stat_coefficient, data_value, data_value_at_rank, spell_object,)
from ..damage_event_row import event_damage as _row_damage
from .aphelios_weapons import (_Q_CC_BY_WEAPON, _R_CC_BY_WEAPON, _WEAPON_INDEX, _WEAPON_LABELS, OPTION_KEYS, _main_weapon, _weapon_master,)
from .contract_vocabulary import coverage
from .engine import SlotCtx
from .healing_contract import SelfHealCtx, self_healing_rule
from .inputs import champion_stat
from .packet_module import build_packet_module
from .slot_cc import CC_PER_PART
from .slot_entries import damage_entry
from .slot_extract import (ability_name, extract_cooldown, find_named_leveling, sum_modifiers,)

PACKET_SHA256 = "8a0a5d9fa966d29c754a5e4bc8ca56d541a843bb2af95c3266438556aebf499c"

_Q_ONSLAUGHT_SECONDS = data_value(spell_object("Aphelios", "ApheliosSeverumQ"), "Duration")

def _phase(ctx: SlotCtx) -> dict[str, Any] | None:
    ability = ctx.ability("W")
    if not ability:
        return None
    swap_seconds = extract_description_duration(ability)
    if swap_seconds is None:
        raise ValueError("Aphelios W: the cached Phase description states no swap " "duration, so the row has no sourced number to publish")
    entry = damage_entry(ability_name(ability), 1, extract_cooldown(ability, 1), 0.0, "physical")
    entry["detail"] = (
        f"Swap main and off-hand weapons over {swap_seconds:g} s; the fight "
        f"holds one main weapon ({_WEAPON_LABELS[_main_weapon(ctx)]})"
    )
    return entry

def _q(packet_q):
    def parse(ctx: SlotCtx) -> dict[str, Any] | None:
        ability = ctx.ability("Q", 0)
        if not ability:
            return None
        weapon = _main_weapon(ctx)
        rank = ctx.level
        if weapon != "severum":
            original = ctx.options.get("q_variant")
            ctx.options["q_variant"] = _WEAPON_INDEX[weapon]
            try:
                result = packet_q(ctx)
                if result is not None and weapon == "infernum":
                    result["applies_item_on_hits"] = {"effectiveness": 1.0, "hits": 1, "triggers": ("on_hit",)}
                if result is not None:
                    result["parts"] = tuple(replace(part, cc_kind=_Q_CC_BY_WEAPON[weapon]) for part in result.get("parts", ()))
                    result["event_order_certified"] = "single_hit"
                return result
            finally:
                if original is None:
                    ctx.options.pop("q_variant", None)
                else:
                    ctx.options["q_variant"] = original

        values = (0.20, 0.235, 0.27, 0.305, 0.34, 0.375, 0.41)
        ratio = values[min(max(rank, 1), len(values)) - 1]
        bonus_as = max(0.0, float(ctx.stat("bonus_attack_speed")))
        count = max(1, int(6 + 2 * bonus_as / 100.0))
        per_hit = ratio * float(ctx.stat("attack_damage"))
        entry = damage_entry(ability_name(ability), rank, 10.0, per_hit * count, "physical",)
        entry["parts"] = (
            DamagePart(
                "physical",
                amount=per_hit,
                count=count,
                time_offset=0.0,
                hit_interval=_Q_ONSLAUGHT_SECONDS / count,
                cc_kind=_Q_CC_BY_WEAPON["severum"],
            ),
        )
        entry["detail"] = f"Onslaught: {count} weapon attacks at {ratio:.1%} AD each"
        entry["applies_item_on_hits"] = {"effectiveness": 0.25, "hits": count, "triggers": ("on_hit",)}
        return entry

    return parse

_R_FOLLOWUP_CRIT_EXTRA = data_value(spell_object("Aphelios", "ApheliosR"), "CritDamageMod")
_R_FOLLOWUP_CRIT_CHANCE_BONUS = 0.09
_R_FOLLOWUP_DELAY = 0.3

def _r_followup_expected_crit(ctx: SlotCtx) -> float:
    crit = min(max(ctx.stat("critical_strike_chance") / 100.0, 0.0), 1.0)
    return 1.0 + (_R_FOLLOWUP_CRIT_EXTRA + _R_FOLLOWUP_CRIT_CHANCE_BONUS) * (crit * crit)

def _r_followup_part(ctx: SlotCtx, followups: int) -> tuple[DamagePart, float]:
    per_followup = ctx.stat("attack_damage") * _r_followup_expected_crit(ctx)
    return (
        DamagePart(
            "physical",
            amount=per_followup,
            count=followups,
            time_offset=_R_FOLLOWUP_DELAY,
            hit_interval=0.0,
            basic_damage=True,
            cc_kind="none",
        ),
        per_followup * followups,
    )

_APHELIOS_R_SPELL = spell_object("Aphelios", "ApheliosR")
_R_BONUS_AD_RATIO = calculation_stat_coefficient(_APHELIOS_R_SPELL, "MaxDamage", 2)

def _r(ctx: SlotCtx) -> dict[str, Any] | None:
    ability = ctx.ability("R")
    if not ability:
        return None
    r_rank = 1 if ctx.level < 11 else (2 if ctx.level < 16 else 3)
    base = data_value_at_rank(_APHELIOS_R_SPELL, "RBaseDamage", r_rank)
    ad = float(ctx.stat("bonus_attack_damage"))
    ap = float(ctx.stat("ability_power"))
    initial = base + _R_BONUS_AD_RATIO * ad + ap
    total = initial
    followups = min(max(int(ctx.option("r_followup_targets")), 0), 5)
    blast = DamagePart("physical", amount=initial, cc_kind=_R_CC_BY_WEAPON[_main_weapon(ctx)], time_offset=0.0 if followups else None,)
    parts = [blast]
    if followups:
        followup_part, followup_total = _r_followup_part(ctx, followups)
        parts.append(followup_part)
        total += followup_total
    entry = damage_entry(ability["name"], r_rank, extract_cooldown(ability, r_rank), total, "physical",)
    entry["parts"] = tuple(parts)
    detail = f"Moonlight Vigil initial blast · {_WEAPON_LABELS[_main_weapon(ctx)]}"
    if followups:
        detail += (
            f" + {followups} locked-on target follow-up attack(s) at 100% AD "
            f"(expected crit {_r_followup_expected_crit(ctx):.3f}x)"
        )
        entry["applies_item_on_hits"] = {"effectiveness": 1.0, "hits": followups, "triggers": ("on_hit",)}
    else:
        entry["event_order_certified"] = "single_hit"
        detail += " follow-up is event-ordered separately"
    if _main_weapon(ctx) == "severum" and bool(ctx.option("aphelios_overheal_shield")):
        detail += " · overheal shield on"
    entry["detail"] = detail
    return entry

MODULE_CC = {"Q": CC_PER_PART, "E": "none", "R": CC_PER_PART, "P": CC_PER_PART, "W": "none"}

parse_abilities, SLOTS, ASSUMPTIONS, SOURCES, OPTIONS = build_packet_module(
    "Aphelios",
    PACKET_SHA256,
    assumption_overrides=(
        "The main weapon is the form axis for P, Q and R, and Weapon Master points "
        "are scenario inputs.",
        "Weapon Master's AD, AS and lethality grants read the cached rows indexed by "
        "points spent.",
        "P prices two of the five weapon innates on the basic-attack channel.",
        "Calibrum's mark adds 15 + 15% bonus AD on one empowered attack, at "
        "aphelios_calibrum_marks (default 0).",
        "Infernum's primary attack is 110% AD, the extra 10% on the same swing; the "
        "cone's secondaries stay unpriced.",
        "Severum prices as healing, Gravitum damages nothing, Crescendum's Chakram "
        "bonus is prose over empty leveling.",
        "That prose is '0% : 138.5% (based on number of Chakrams) AD additional "
        "physical damage'.",
        "Phase (W) is a weapon swap, not a damage cast: cached 0.8s cooldown, cached "
        "0.25s swap.",
        "One main weapon holds for the whole fight, with no mid-fight swap.",
        "Onslaught (severum Q) applies cached item on-hits at 25% per attack, "
        "Duskwave (infernum Q) at 100%.",
        "Duskwave's own 100% AD comes from the off-hand weapon and stays unpriced.",
        "Moonlight Vigil (R) prices the sourced initial blast.",
        "Each r_followup_targets (default 0) champion takes one 100% AD sky attack "
        "applying on-hit at 100% (cached R prose).",
        "Its sourced crit row is '100% : 130% (+ 0% : 9%) based on critical strike "
        "chance'.",
        "It is baked in as an expected-value multiplier 1 + 0.39 x crit^2, weaker "
        "than a 200% attack.",
        "Severum overheal becomes a shield capped at the cached Heal row (10 to 160 "
        "by level + 6% maximum health) for 30s.",
        "aphelios_overheal_shield (default True) stamps each Severum heal, and the "
        "timeline converts the excess at its time.",
        "E (Weapon Queue System) has damageType None and empty leveling rows in "
        "data/champions.json, so its slot is no_damage.",
    ),
    slot_parsers={"P": _weapon_master, "W": _phase, "R": _r},
    slot_wrappers={"Q": _q},
    slot_order=("P", "W", "Q", "R", "E"),
    cc_kinds=MODULE_CC,
)

MODULE_COVERAGE = coverage(no_damage="E")

def derive_self_healing(ctx: SelfHealCtx) -> list[dict[str, Any]]:
    healing = []
    r_detail = str(ability_field(ability_payload(ctx.ability_damages, "R"), "detail"))
    if "Severum" in r_detail:
        severum = next(
            (
                entry
                for entry in ctx.champion_data.get("abilities", {}).get("P", [])
                if isinstance(entry, dict) and entry.get("name") == "Severum"
            ),
            {},
        )
        level = int(champion_stat(ctx.champion_stats, "level"))
        basic_scaling = find_named_leveling(severum, "Per-Level Scaling", 0)
        ability_scaling = find_named_leveling(severum, "Per-Level Scaling", 1)
        basic_ratio = (sum_modifiers(basic_scaling, level, ctx.champion_stats, {}) / 100.0 if basic_scaling is not None else 0.0)
        ability_ratio = (sum_modifiers(ability_scaling, level, ctx.champion_stats, {}) / 100.0 if ability_scaling is not None else 0.0)
        heal_leveling = find_named_leveling(severum, "Heal")
        shield_cap = (sum_modifiers(heal_leveling, level, ctx.champion_stats, {}) if heal_leveling is not None else 0.0)
        overheal_shield = "overheal shield on" in r_detail
        for payment in ctx.payments(_healing.HealAnchor.DAMAGING_HIT, lambda source: source in {"auto_attacks", "Q"},):
            event = payment.event
            ratio = (basic_ratio if _healing.ledger_source_key(event) == "auto_attacks" else ability_ratio)
            amount = max(0.0, _row_damage(event)) * ratio
            _healing.heal_from_damage(healing, event, amount, "Severum")
            if overheal_shield and amount > 0.0 and shield_cap > 0.0:
                healing[-1]["overheal_to_shield"] = True
                healing[-1]["overheal_shield_cap"] = shield_cap
                healing[-1]["overheal_shield_duration"] = 30.0
    return healing

SELF_HEALING_RULE = self_healing_rule("Aphelios")(derive_self_healing)
