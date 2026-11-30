from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from enum import Enum
from typing import Any

from ..ability_spec import Authority
from ..champions.inputs import champion_stat
from ..item_behavior import (
    SUBJECT_AUTHORITY,
    BehaviorRule,
    BuildContext,
    Compilability,
    Compilable,
    CooldownProcRule,
    DamageDeferralRule,
    DefenseOutcome,
    DefenseSubject,
    EngineLane,
    ForcedCritRule,
    KernelField,
    ReceiptOnly,
    ReceiptScope,
    RuleFamily,
    ShieldStacking,
    Subject,
    ThresholdRegenRule,
)
from ..item_behavior_catalog import behavior_rules, registry_entries, rule_owners
from ..trigger_stream import CAPABILITIES
from . import (
    active_cast,
    ally_packet,
    amp_magnitude,
    cast_proc,
    charged_strike,
    combat_state,
    crit_profile,
    damage_deferral,
    damage_routing,
    defense_state,
    on_hit_strike,
    opening_defense,
    periodic,
    reactive,
    resistance_shred,
    secondary_target,
    spellblade,
    stat_derivation,
    sustain,
    threshold_defense,
)
from .stat_derivation import declared_stat_derivations

FieldsFn = Callable[[BehaviorRule, BuildContext, EngineLane], tuple[KernelField, ...]]

ResolveFn = Callable[[BehaviorRule, DefenseSubject], DefenseOutcome]

_FAMILY_LANES: Mapping[RuleFamily, frozenset[EngineLane]] = {
    RuleFamily.ON_HIT_STRIKE: frozenset({EngineLane.PAIR_ENGINE, EngineLane.RECEIPT_WALK, EngineLane.COMPILED_SCORE_WALK}),
    RuleFamily.CHARGED_STRIKE: frozenset({EngineLane.PAIR_ENGINE, EngineLane.RECEIPT_WALK, EngineLane.COMPILED_SCORE_WALK}),
    RuleFamily.SPELLBLADE: frozenset({EngineLane.PAIR_ENGINE, EngineLane.RECEIPT_WALK, EngineLane.COMPILED_SCORE_WALK}),
    RuleFamily.CAST_PROC: frozenset({EngineLane.PAIR_ENGINE, EngineLane.RECEIPT_WALK, EngineLane.COMPILED_SCORE_WALK}),
    RuleFamily.PERIODIC: frozenset({EngineLane.PAIR_ENGINE, EngineLane.RECEIPT_WALK, EngineLane.COMPILED_SCORE_WALK}),
    RuleFamily.ACTIVE_CAST: frozenset({EngineLane.PAIR_ENGINE, EngineLane.RECEIPT_WALK, EngineLane.COMPILED_SCORE_WALK}),
    RuleFamily.SECONDARY_TARGET: frozenset({EngineLane.PAIR_ENGINE, EngineLane.RECEIPT_WALK}),
    RuleFamily.DELTA_AMP: frozenset({EngineLane.PAIR_ENGINE, EngineLane.RECEIPT_WALK, EngineLane.COMPILED_SCORE_WALK}),
    RuleFamily.RESISTANCE_SHRED: frozenset({EngineLane.PAIR_ENGINE, EngineLane.RECEIPT_WALK, EngineLane.COMPILED_SCORE_WALK}),
    RuleFamily.CRIT_PROFILE: frozenset({EngineLane.PAIR_ENGINE, EngineLane.COMPILED_SCORE_WALK}),
    RuleFamily.DAMAGE_ROUTING: frozenset(
        {EngineLane.PAIR_ENGINE, EngineLane.RECEIPT_WALK, EngineLane.COMPILED_SCORE_WALK, EngineLane.DEFENSE_RESOLVER}
    ),
    RuleFamily.OPENING_DEFENSE: frozenset({EngineLane.DEFENSE_RESOLVER, EngineLane.COMPILED_SCORE_WALK}),
    RuleFamily.THRESHOLD_DEFENSE: frozenset({EngineLane.DEFENSE_RESOLVER, EngineLane.COMPILED_SCORE_WALK}),
    RuleFamily.COMBAT_STATE: frozenset({EngineLane.DEFENSE_RESOLVER, EngineLane.COMPILED_SCORE_WALK}),
    RuleFamily.REACTIVE: frozenset({EngineLane.DEFENSE_RESOLVER, EngineLane.RECEIPT_WALK, EngineLane.COMPILED_SCORE_WALK}),
    RuleFamily.SUSTAIN: frozenset(
        {EngineLane.PAIR_ENGINE, EngineLane.RECEIPT_WALK, EngineLane.COMPILED_SCORE_WALK, EngineLane.DEFENSE_RESOLVER}
    ),
    RuleFamily.STAT_DERIVATION: frozenset({EngineLane.STAT_RESOLVER, EngineLane.PAIR_ENGINE}),
    RuleFamily.ALLY_PACKET: frozenset({EngineLane.RECEIPT_WALK, EngineLane.COMPILED_SCORE_WALK}),
}

INTERPRETERS: Mapping[tuple[RuleFamily, EngineLane], FieldsFn] = {
    (RuleFamily.ACTIVE_CAST, EngineLane.PAIR_ENGINE): active_cast.active_fields,
    (RuleFamily.ACTIVE_CAST, EngineLane.RECEIPT_WALK): active_cast.active_fields,
    (RuleFamily.ALLY_PACKET, EngineLane.RECEIPT_WALK): ally_packet.packet_fields,
    (RuleFamily.CAST_PROC, EngineLane.PAIR_ENGINE): cast_proc.proc_fields,
    (RuleFamily.CAST_PROC, EngineLane.RECEIPT_WALK): cast_proc.proc_fields,
    (RuleFamily.CHARGED_STRIKE, EngineLane.PAIR_ENGINE): charged_strike.strike_fields,
    (RuleFamily.CHARGED_STRIKE, EngineLane.RECEIPT_WALK): charged_strike.strike_fields,
    (RuleFamily.COMBAT_STATE, EngineLane.DEFENSE_RESOLVER): defense_state.compiled_shape,
    (RuleFamily.CRIT_PROFILE, EngineLane.PAIR_ENGINE): crit_profile.crit_fields,
    (RuleFamily.DAMAGE_ROUTING, EngineLane.DEFENSE_RESOLVER): defense_state.compiled_shape,
    (RuleFamily.DAMAGE_ROUTING, EngineLane.PAIR_ENGINE): damage_routing.pair_fields,
    (RuleFamily.DAMAGE_ROUTING, EngineLane.RECEIPT_WALK): damage_routing.walk_fields,
    (RuleFamily.DELTA_AMP, EngineLane.PAIR_ENGINE): amp_magnitude.amp_fields,
    (RuleFamily.DELTA_AMP, EngineLane.RECEIPT_WALK): amp_magnitude.amp_fields,
    (RuleFamily.ON_HIT_STRIKE, EngineLane.PAIR_ENGINE): on_hit_strike.strike_fields,
    (RuleFamily.ON_HIT_STRIKE, EngineLane.RECEIPT_WALK): on_hit_strike.strike_fields,
    (RuleFamily.OPENING_DEFENSE, EngineLane.DEFENSE_RESOLVER): defense_state.compiled_shape,
    (RuleFamily.PERIODIC, EngineLane.PAIR_ENGINE): periodic.cadence_fields,
    (RuleFamily.PERIODIC, EngineLane.RECEIPT_WALK): periodic.cadence_fields,
    (RuleFamily.REACTIVE, EngineLane.DEFENSE_RESOLVER): defense_state.compiled_shape,
    (RuleFamily.REACTIVE, EngineLane.RECEIPT_WALK): reactive.thorns_fields,
    (RuleFamily.RESISTANCE_SHRED, EngineLane.PAIR_ENGINE): resistance_shred.ramp_fields,
    (RuleFamily.RESISTANCE_SHRED, EngineLane.RECEIPT_WALK): resistance_shred.ramp_fields,
    (RuleFamily.SECONDARY_TARGET, EngineLane.PAIR_ENGINE): secondary_target.routing_fields,
    (RuleFamily.SECONDARY_TARGET, EngineLane.RECEIPT_WALK): secondary_target.routing_fields,
    (RuleFamily.SPELLBLADE, EngineLane.PAIR_ENGINE): spellblade.spellblade_fields,
    (RuleFamily.SPELLBLADE, EngineLane.RECEIPT_WALK): spellblade.spellblade_fields,
    (RuleFamily.STAT_DERIVATION, EngineLane.PAIR_ENGINE): stat_derivation.reference_fields,
    (RuleFamily.STAT_DERIVATION, EngineLane.STAT_RESOLVER): stat_derivation.reference_fields,
    (RuleFamily.SUSTAIN, EngineLane.DEFENSE_RESOLVER): defense_state.compiled_shape,
    (RuleFamily.SUSTAIN, EngineLane.PAIR_ENGINE): sustain.sustain_fields,
    (RuleFamily.SUSTAIN, EngineLane.RECEIPT_WALK): sustain.walk_fields,
    (RuleFamily.THRESHOLD_DEFENSE, EngineLane.DEFENSE_RESOLVER): defense_state.compiled_shape,
}

RESOLVERS: Mapping[RuleFamily, ResolveFn] = {
    RuleFamily.COMBAT_STATE: combat_state.resolve_combat_state,
    RuleFamily.DAMAGE_ROUTING: damage_deferral.resolve_deferral,
    RuleFamily.OPENING_DEFENSE: opening_defense.resolve_opening_defense,
    RuleFamily.REACTIVE: reactive.resolve_reactive,
    RuleFamily.SUSTAIN: sustain.resolve_received_healing,
    RuleFamily.THRESHOLD_DEFENSE: threshold_defense.resolve_threshold_defense,
}

DEFENSE_FAMILIES: frozenset[RuleFamily] = frozenset(
    family for family, lanes in _FAMILY_LANES.items() if EngineLane.DEFENSE_RESOLVER in lanes
)


def resolve_defense(rule: BehaviorRule, subject: DefenseSubject) -> DefenseOutcome:
    resolver = RESOLVERS.get(rule.family)
    if resolver is None:
        raise RuntimeError(
            f"{rule.mechanic_id} declares {rule.family.value} and no "
            "interpreter serves the defense_resolver lane, so its defence is "
            "withheld rather than resolved"
        )
    return resolver(rule, subject)


def lanes_for(family: RuleFamily) -> frozenset[EngineLane]:
    lanes = _FAMILY_LANES.get(family)
    if lanes is None:
        raise RuntimeError(f"{family.value} declares no lanes; every family says which engines " "have to answer for it")
    return lanes


def declared_pairs() -> frozenset[tuple[RuleFamily, EngineLane]]:
    return frozenset((family, lane) for family in RuleFamily for lane in lanes_for(family))


def _pair_key(pair: tuple[RuleFamily, EngineLane]) -> tuple[str, str]:
    return (pair[0].value, pair[1].value)


def uninterpreted_pairs() -> tuple[tuple[RuleFamily, EngineLane], ...]:
    return tuple(sorted((pair for pair in declared_pairs() if pair not in INTERPRETERS), key=_pair_key))


def compilability_for(owner: str, scope: ReceiptScope) -> Compilability:
    rules = behavior_rules(owner)
    if not rules:
        if registry_entries(owner):
            return ReceiptOnly(
                f"{owner}: the registry declares behaviour that no BehaviorRule "
                "models, so the compiled kernel has nothing to represent it with",
                scope=scope,
            )
        return Compilable()
    reasons = [
        rule.compilability.reason for rule in rules if isinstance(rule.compilability, ReceiptOnly) and rule.compilability.scope is scope
    ]
    if reasons:
        return ReceiptOnly("; ".join(reasons), scope=scope)
    return Compilable()


def _threshold_regeneration_thresholds(names: Sequence[str]) -> dict[str, float]:
    return {
        slot.owner: slot.value("bonus_health_threshold") for slot in declared_stat_derivations(sorted(frozenset(names)), ThresholdRegenRule)
    }


def uncompilable_item_receipt(
    items: Iterable[Mapping[str, Any]], *, loadout_stats: Mapping[str, float] | None = None, threshold_ticks_compiled: bool = False
) -> str | None:
    names = [str(item.get("name", "")) for item in items]
    conditional = _threshold_regeneration_thresholds(names)
    for name in names:
        if name in conditional:
            threshold = conditional[name]
            if threshold_ticks_compiled:
                continue
            if loadout_stats is None:
                return f"item_mechanic={name}"
            if float(champion_stat(loadout_stats, "bonus_health") or 0.0) >= threshold:
                return f"item_mechanic={name}"
            continue
        if isinstance(compilability_for(name, ReceiptScope.SURVIVAL_LEDGER_TRANSITION), ReceiptOnly):
            return f"item_mechanic={name}"
    return None


class SurvivalLedgerContribution(Enum):
    SELF_SHIELD = "self_shield"
    DEFERRED_DAMAGE = "deferred_damage"
    STRIKE_HEAL = "strike_heal"


_LEDGER_CONTRIBUTION_NOTES: Mapping[SurvivalLedgerContribution, str] = {
    SurvivalLedgerContribution.SELF_SHIELD: (
        "{mechanic} declares a self shield on its proc; the ordered event walk "
        "stamps the shield, with its sourced amount and its declared expiry, "
        "into the holder's survival ledger."
    ),
    SurvivalLedgerContribution.DEFERRED_DAMAGE: (
        "{mechanic} declares post-mitigation damage stored and repaid as "
        "declared ticks; the ledger carries the deferral and its recovery "
        "rather than reducing the hit, so effective health counts both."
    ),
    SurvivalLedgerContribution.STRIKE_HEAL: (
        "{mechanic} declares a heal on its forced strike; the ordered event "
        "walk stamps the heal, and any declared temporary health it overflows "
        "into, onto the holder's survival ledger."
    ),
}

_SHIELD_STACKING_DISCLOSURES: Mapping[ShieldStacking, str] = {
    ShieldStacking.ADDITIVE: ("Overlapping grants add; the strongest-shield rule is not modelled.")
}


@dataclass(frozen=True, slots=True)
class SurvivalLedgerEntry:
    owner: str
    mechanic_id: str
    contribution: SurvivalLedgerContribution
    disclosure: str | None

    @property
    def note(self) -> str:
        sentence = _LEDGER_CONTRIBUTION_NOTES[self.contribution].format(mechanic=self.mechanic_id)
        return sentence if self.disclosure is None else f"{sentence} {self.disclosure}"


def _ledger_disclosure(rule: BehaviorRule) -> str | None:
    payload = rule.payload
    if isinstance(payload, CooldownProcRule) and payload.self_shield is not None:
        return _SHIELD_STACKING_DISCLOSURES[payload.self_shield.stacking]
    return None


def survival_ledger_contribution(rule: BehaviorRule) -> SurvivalLedgerContribution | None:
    payload = rule.payload
    if isinstance(payload, CooldownProcRule) and payload.self_shield is not None:
        return SurvivalLedgerContribution.SELF_SHIELD
    if isinstance(payload, DamageDeferralRule):
        return SurvivalLedgerContribution.DEFERRED_DAMAGE
    if isinstance(payload, ForcedCritRule) and payload.heal is not None and payload.subject is Subject.HOLDER:
        return SurvivalLedgerContribution.STRIKE_HEAL
    return None


def survival_ledger_entries(owner: str) -> tuple[SurvivalLedgerEntry, ...]:
    return tuple(
        SurvivalLedgerEntry(owner, rule.mechanic_id, contribution, _ledger_disclosure(rule))
        for rule in behavior_rules(owner)
        if (contribution := survival_ledger_contribution(rule)) is not None
    )


def survival_ledger_note(owner: str) -> str | None:
    entries = survival_ledger_entries(owner)
    if not entries:
        return None
    return " ".join(entry.note for entry in entries)


def survival_ledger_certifications() -> Mapping[str, str]:
    return {owner: note for owner in sorted(rule_owners()) if (note := survival_ledger_note(owner)) is not None}


__all__ = [
    "DEFENSE_FAMILIES",
    "INTERPRETERS",
    "RESOLVERS",
    "FieldsFn",
    "ResolveFn",
    "compilability_for",
    "declared_pairs",
    "lanes_for",
    "resolve_defense",
    "uncompilable_item_receipt",
    "uninterpreted_pairs",
]
