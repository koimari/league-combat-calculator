import random
from typing import Any

from ...ability_atoms import ability_field
from ...ability_spec import AttackClass
from ...interpreters import charged_strike
from ..ledger.event_rows import _ledger_total
from ..mitigation import _mitigate_basic_attack_swing
from ..resists import _mitigate, _resistance_met_fields
from ..results import AutoAttackResult
from ..rotation.shaped_charge import _strike_declaration
from ..state import FightState, _crit_profile
from .double_shot import _add_double_shot
from .swing_profile import (_auto_swing_bonus_ad, _basic_attack_rider, _critical_share, _CriticalStrikeRider, _find_auto_attack_override,)
from ...champions.armed_procs import armed_swing_count, declared_rule
from .empower_windows import _uniform_swing_schedule
from .swing_schedule import _auto_attack_timestamps

def _simulate_auto_attacks(state: FightState) -> AutoAttackResult:
    resists = state.resists
    breakdown = state.breakdown
    num_auto_attacks = state.num_auto_attacks
    empowered_autos = state.empowered_autos
    ultimate_auto_buff = state.declared.charged_strikes.empowered_auto_buff
    crit_chance = state.crit_chance
    crit_multiplier = state.crit_multiplier
    basic_amp = state.basic_amp
    deterministic = state.deterministic

    attack_damage = state.champion_stats["attack_damage"]

    auto_attack_override = _find_auto_attack_override(state.ability_damages)

    double_shot_info: dict[str, Any] | None = None
    for _ds_info in state.ability_damages.values():
        if "double_shot" in _ds_info:
            double_shot_info = _ds_info["double_shot"]
            break

    conversion_info: dict[str, Any] | None = None
    for _conversion_entry in state.ability_damages.values():
        if "auto_attack_conversion" in _conversion_entry:
            conversion_info = _conversion_entry["auto_attack_conversion"]
            break
    declared_count = (max(0, int(ability_field(conversion_info, "count", form="conversion"))) if conversion_info else 0)
    armed = declared_rule(state.ability_damages)
    if armed is not None and conversion_info is not None:
        rule = armed[1]
        if not rule.requested:
            declared_count = armed_swing_count(
                rule,
                state.ability_cast_times,
                _auto_attack_timestamps(state)
                or _uniform_swing_schedule(state, num_auto_attacks),
            )
    converted_auto_limit = min(num_auto_attacks, declared_count)
    converted_damage_type = (str(ability_field(conversion_info, "damage_type", form="conversion")) if conversion_info else "")

    fiendhunter_true_total = 0.0
    passive_true_total = 0.0
    num_crits = 0
    crit_damage_per_hit = 0.0
    non_crit_damage_per_hit = 0.0

    fh_reduced_crit = (ultimate_auto_buff.reduced_crit_ratio if ultimate_auto_buff is not None else 0.0)
    fh_true_ratio = (ultimate_auto_buff.natural_crit_true_damage_ratio if ultimate_auto_buff is not None else 0.0)

    first_auto_crit = _crit_profile(state).forced_crit
    ss_reduced_crit = (first_auto_crit.reduced_ratio if first_auto_crit is not None else 0.0)

    sundered_sky_damage_diff = 0.0

    override_ad_ratio = 1.0
    override_crit_as_bonus = False
    override_replace_raw: float | None = None
    override_damage_type = "physical"
    damage_ratio = 1.0
    passive_true_ratio, passive_true_name = _basic_attack_rider(state.ability_damages, "basic_attack_true_ratio")
    crit_magic = _CriticalStrikeRider(state.ability_damages)
    window_end = state.as_window_end
    if auto_attack_override:
        override_ad_ratio = ability_field(auto_attack_override, "ad_ratio", form="auto_attack_override")
        override_crit_as_bonus = ability_field(auto_attack_override, "crit_as_bonus", form="auto_attack_override")
        override_replace_raw = auto_attack_override.get("replace_raw")
        override_damage_type = ability_field(auto_attack_override, "damage_type", form="auto_attack_override")
        damage_ratio = ability_field(auto_attack_override, "damage_ratio", form="auto_attack_override")
        attack_damage *= damage_ratio

    swing_bonus_ad = _auto_swing_bonus_ad(state, damage_ratio)
    auto_times = _auto_attack_timestamps(state)
    auto_events: list[dict[str, Any]] = []
    fiendhunter_events: list[dict[str, Any]] = []
    passive_true_events: list[dict[str, Any]] = []
    converted_auto_events: list[dict[str, Any]] = []
    converted_natural_crits = 0

    def converted_swing_raw(raw_ad: float, *, critical: bool) -> float:
        assert conversion_info is not None
        adjusted_ad = raw_ad
        if critical:
            adjusted_ad *= state.target_critical_strike_damage_multiplier
        return (float(ability_field(conversion_info, "bonus_raw", form="conversion")) + adjusted_ad)

    def converted_swing_damage(raw_ad: float, *, critical: bool) -> float:
        return _mitigate_basic_attack_swing(state, converted_swing_raw(raw_ad, critical=critical), converted_damage_type,)

    def ordinary_swing_damage(raw_ad: float, *, critical: bool) -> float:
        return _mitigate_basic_attack_swing(state, raw_ad, critical_strike=critical)

    for i in range(num_auto_attacks):
        attack_time = auto_times[i] if i < len(auto_times) else 0.0
        swing_window_ratio = (override_ad_ratio if window_end <= 0.0 or (state.as_window_start <= attack_time < window_end) else 1.0)
        swing_ad = (attack_damage + swing_bonus_ad(i)) * swing_window_ratio
        if override_replace_raw is not None:
            mitigated = _mitigate(override_replace_raw, override_damage_type, resists, state.magic_amp)
            non_crit_damage_per_hit = mitigated
            auto_events.append(
                {
                    "time": attack_time,
                    "damage_type": override_damage_type,
                    "damage": mitigated,
                    "raw_damage": override_replace_raw,
                    **_resistance_met_fields(override_damage_type, resists),
                }
            )
            continue
        is_empowered = ultimate_auto_buff is not None and i < empowered_autos
        is_sundered = first_auto_crit is not None and i == 0
        natural_crit = False if deterministic else random.random() < crit_chance

        if natural_crit:
            num_crits += 1

        deterministic_outcomes: list[tuple[float, float, bool]] | None = None
        sundered_normal_raw: float | None = None

        if override_crit_as_bonus:
            bonus_crit_ratio = crit_multiplier - 1.0
            raw_phys = swing_ad * (1 + crit_chance * bonus_crit_ratio)
            raw_true = 0.0
        elif is_empowered:
            if deterministic:
                raw_phys_crit = swing_ad * crit_multiplier
                raw_true_crit = raw_phys_crit * fh_true_ratio
                raw_phys_no = swing_ad * crit_multiplier * fh_reduced_crit
                raw_phys = crit_chance * raw_phys_crit + (1 - crit_chance) * raw_phys_no
                raw_true = crit_chance * raw_true_crit
                deterministic_outcomes = [(crit_chance, raw_phys_crit, True), (1.0 - crit_chance, raw_phys_no, True)]
            elif natural_crit:
                raw_phys = swing_ad * crit_multiplier
                raw_true = raw_phys * fh_true_ratio
            else:
                raw_phys = swing_ad * crit_multiplier * fh_reduced_crit
                raw_true = 0.0
            fiendhunter_true_total += raw_true
        elif is_sundered:
            raw_phys = swing_ad * crit_multiplier * ss_reduced_crit
            if deterministic:
                normal_raw = swing_ad * (crit_chance * crit_multiplier + (1 - crit_chance))
            elif natural_crit:
                normal_raw = swing_ad * crit_multiplier
            else:
                normal_raw = swing_ad
            sundered_normal_raw = normal_raw
            raw_true = 0.0
        else:
            if deterministic:
                raw_phys = swing_ad * (crit_chance * crit_multiplier + (1 - crit_chance))
                deterministic_outcomes = [(crit_chance, swing_ad * crit_multiplier, True), (1.0 - crit_chance, swing_ad, False)]
            elif natural_crit:
                raw_phys = swing_ad * crit_multiplier
            else:
                raw_phys = swing_ad
            raw_true = 0.0

        is_converted = i < converted_auto_limit
        swing_damage = converted_swing_damage if is_converted else ordinary_swing_damage
        converted_raw: float | None = None
        if deterministic_outcomes is not None:
            mitigated = sum(
                weight * swing_damage(outcome_raw, critical=critical)
                for weight, outcome_raw, critical in deterministic_outcomes
            )
            if is_converted:
                converted_raw = sum(
                    weight * converted_swing_raw(outcome_raw, critical=critical)
                    for weight, outcome_raw, critical in deterministic_outcomes
                )
        else:
            converted_critical = not override_crit_as_bonus and (natural_crit or is_empowered or is_sundered)
            mitigated = swing_damage(raw_phys, critical=converted_critical)
            if is_converted:
                converted_raw = converted_swing_raw(raw_phys, critical=converted_critical)

        if sundered_normal_raw is not None:
            if deterministic:
                normal_mitigated = crit_chance * swing_damage(
                    swing_ad * crit_multiplier, critical=True
                ) + (1.0 - crit_chance) * swing_damage(swing_ad, critical=False)
            else:
                normal_mitigated = swing_damage(sundered_normal_raw, critical=natural_crit)
            sundered_sky_damage_diff = mitigated - normal_mitigated
        if is_converted:
            assert converted_raw is not None
            converted_natural_crits += int(natural_crit)
            converted_auto_events.append(
                {
                    "time": attack_time,
                    "damage_type": converted_damage_type,
                    "damage": mitigated,
                    "raw_damage": converted_raw,
                    **_resistance_met_fields(converted_damage_type, resists),
                }
            )
        else:
            auto_events.append(
                {
                    "time": attack_time,
                    "damage_type": "physical",
                    "damage": mitigated,
                    "raw_damage": raw_phys,
                    **_resistance_met_fields("physical", resists),
                    "critical_strike": natural_crit,
                }
            )
        if raw_true > 0:
            assert ultimate_auto_buff is not None
            fiendhunter_events.append(
                {
                    "time": attack_time,
                    "damage_type": "true",
                    "damage": raw_true * basic_amp,
                    "declared": _strike_declaration(
                        charged_strike.strike_mechanic_id(ultimate_auto_buff.item_name),
                        raw_true,
                        AttackClass.BASIC_ATTACK,
                    ),
                }
            )
        passive_true_total += raw_phys * passive_true_ratio
        if raw_phys * passive_true_ratio > 0:
            passive_true_events.append({"time": attack_time, "damage_type": "true", "damage": raw_phys * passive_true_ratio * basic_amp})
        crit_magic.pay(
            _critical_share(
                deterministic_outcomes,
                raw_phys,
                rolled_crit=not override_crit_as_bonus
                and (natural_crit or is_empowered or is_sundered),
            ),
            attack_time,
            state,
        )

        if deterministic:
            non_crit_damage_per_hit = mitigated
        elif natural_crit:
            crit_damage_per_hit = mitigated
        else:
            non_crit_damage_per_hit = mitigated

    fiendhunter_true_total *= basic_amp
    passive_true_total *= basic_amp

    auto_physical_total = _ledger_total(auto_events)
    converted_auto_total = _ledger_total(converted_auto_events)
    auto_total = auto_physical_total + converted_auto_total
    auto_damage_per_hit = auto_total / num_auto_attacks if num_auto_attacks > 0 else 0.0
    ordinary_auto_count = num_auto_attacks - converted_auto_limit
    ordinary_crits = max(0, num_crits - converted_natural_crits)
    num_non_crits = ordinary_auto_count - ordinary_crits

    auto_name = "Auto Attacks"
    auto_damage_type = "physical"
    if override_replace_raw is not None:
        auto_name = auto_attack_override.get("name", auto_name)
        auto_damage_type = override_damage_type

    breakdown["auto_attacks"] = {
        "name": auto_name,
        "count": ordinary_auto_count,
        "num_crits": ordinary_crits,
        "num_non_crits": num_non_crits,
        "crit_damage_per_hit": crit_damage_per_hit if ordinary_crits > 0 else None,
        "non_crit_damage_per_hit": (non_crit_damage_per_hit if num_non_crits > 0 else None),
        "damage_per_hit": (auto_physical_total / ordinary_auto_count if ordinary_auto_count > 0 else 0.0),
        "total_damage": auto_physical_total,
        "damage_type": auto_damage_type,
        "damage_events": auto_events[:ordinary_auto_count],
        "event_phase": "auto",
    }
    if conversion_info is not None and converted_auto_limit > 0:
        breakdown["on_hit_ability_passive"] = {
            "name": str(ability_field(conversion_info, "name", form="conversion")),
            "count": converted_auto_limit,
            "damage_per_hit": converted_auto_total / converted_auto_limit,
            "total_damage": converted_auto_total,
            "damage_type": str(ability_field(conversion_info, "damage_type", form="conversion")),
            "damage_events": converted_auto_events,
            "event_phase": "auto",
            "detail": (f"{converted_auto_limit} modified basic attack" f"{'' if converted_auto_limit == 1 else 's'}; includes the swing"),
        }
    if ultimate_auto_buff is not None and empowered_autos > 0:
        breakdown["auto_attacks"]["empowered_count"] = empowered_autos

    if (first_auto_crit is not None and num_auto_attacks > 0 and override_replace_raw is None):
        mitigated_diff = abs(sundered_sky_damage_diff)
        if sundered_sky_damage_diff > 0:
            ss_note = (f"+{mitigated_diff:.0f} bonus damage (non-crit turned into " f"{ss_reduced_crit * 100:.0f}% crit)")
        elif sundered_sky_damage_diff < 0:
            ss_note = (f"-{mitigated_diff:.0f} lost damage (normal crit overridden to " f"{ss_reduced_crit * 100:.0f}% crit)")
        else:
            ss_note = "No damage change"
        breakdown["sundered_sky"] = {
            "name": f"{first_auto_crit.owner} (Lightshield Strike)",
            "total_damage": mitigated_diff,
            "detail": ss_note,
            "informational": True,
        }

    if fiendhunter_true_total > 0:
        assert ultimate_auto_buff is not None
        breakdown["fiendhunter_true_damage"] = {
            "name": f"{ultimate_auto_buff.item_name} (true damage)",
            "count": empowered_autos,
            "total_damage": fiendhunter_true_total,
            "damage_type": "true",
            "pair_preview_of": charged_strike.strike_mechanic_id(ultimate_auto_buff.item_name),
            "declared": _strike_declaration(
                charged_strike.strike_mechanic_id(ultimate_auto_buff.item_name),
                fiendhunter_true_total / basic_amp,
                AttackClass.BASIC_ATTACK,
            ),
            "damage_events": fiendhunter_events,
            "event_phase": "auto",
        }

    if passive_true_total > 0:
        breakdown["auto_attacks_true_damage"] = {
            "name": f"{passive_true_name} (true damage)",
            "count": num_auto_attacks,
            "damage_per_hit": passive_true_total / num_auto_attacks,
            "total_damage": passive_true_total,
            "damage_type": "true",
            "damage_events": passive_true_events,
            "event_phase": "auto",
        }
    if crit_magic.total > 0:
        breakdown["auto_attacks_critical_magic"] = crit_magic.row()

    if basic_amp > 1.0:
        amp_name = state.basic_amp_owner
        basic_amp_bonus = (
            (auto_total + fiendhunter_true_total + passive_true_total)
            * (basic_amp - 1.0)
            / basic_amp
        ) + state.basic_amp_ability_bonus
        breakdown[f"basic_amp_{amp_name}"] = {
            "name": f"Damage Amplification ({amp_name})",
            "multiplier": basic_amp,
            "total_damage": basic_amp_bonus,
            "detail": "included in the auto attack / basic damage rows above",
            "informational": True,
        }

    double_shot_total = (
        _add_double_shot(state, double_shot_info, attack_damage, auto_times)
        if double_shot_info and num_auto_attacks > 0
        else 0.0
    )

    state.total_damage += (auto_total + fiendhunter_true_total + passive_true_total + crit_magic.total + double_shot_total)

    return AutoAttackResult(auto_damage_per_hit=auto_damage_per_hit, double_shot_info=double_shot_info,)
