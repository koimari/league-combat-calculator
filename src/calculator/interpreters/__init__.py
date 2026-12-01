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


@dataclass(frozen=True, slots=True)
class UnservedLane:

    reason: str
    via: tuple[EngineLane, ...]


_PACKET_FED = (
    "both walks consume this family as the pair engine's timed rows — "
    "participant_timeline._pair_run_fight prices the pair and "
    "survival/compile.py stages the resulting packets — so the declaration "
    "reaches them through the pair interpreter rather than through one of "
    "its own"
)
_COMPILED_PACKET_FED = (
    "the compiled score walk consumes this family as the pair engine's timed "
    "rows — participant_timeline._pair_run_fight prices the pair and "
    "survival/compile.py stages the resulting packets — so the declaration "
    "reaches it through the pair interpreter rather than through one of its "
    "own; the receipt walk reads the declaration itself since this family "
    "retired"
)
_COMPILED_PACKET_FED_PAIR_ONLY = (
    "the compiled score walk consumes this family as the pair engine's timed "
    "rows — participant_timeline._pair_run_fight prices the pair and "
    "survival/compile.py stages the resulting packets — so the declaration "
    "reaches it through the pair interpreter rather than through one of its "
    "own; the receipt walk is owed nothing by this family, whose declarations "
    "author no pair row and fold only into the holder's own"
)
_COMPILED_RESOLVER_FED = (
    "the compiled score walk stages what the defence resolver already built, "
    "so the declaration reaches it through the resolver interpreter; a "
    "walk-lane interpreter here would be a second producer of one number, "
    "which is why the receipt walk no longer declares a lane for this family "
    "at all"
)
_TEMPLATE_FED = (
    "the compiled kernel stages support templates from the packets "
    "item_support_effects emits, not from the declaration; the packet kinds "
    "it cannot stage are refused per rule by compilability_for"
)
_PROFILE_FED = (
    "the two reactive shields reach the compiled ledger as the resolved "
    "defensive state the resolver granted, and the strike-back reaches it as "
    "the profile participant_timeline compiled through this family's walk "
    "interpreter — survival/compile.py prices it against the striker's own "
    "resistances — so neither half arrives as the rule"
)
_COMPILED_PAIR_PRICED_OR_PACKET_FED = (
    "the compiled score walk reads no amp declaration: a holder-side amp "
    "reaches it already priced inside the pair engine's damage rows, and a "
    "cross-participant one as the damage_modifier packet item_support_effects "
    "emits, which survival/transitions stages as an ActionKind.DAMAGE_MODIFIER"
    " — two routes, neither of them the rule"
)

_AMP_LANE = UnservedLane(_COMPILED_PAIR_PRICED_OR_PACKET_FED, (EngineLane.PAIR_ENGINE,))

UNSERVED_LANE_RECEIPTS: Mapping[tuple[RuleFamily, EngineLane], UnservedLane] = {
    (RuleFamily.CRIT_PROFILE, EngineLane.COMPILED_SCORE_WALK): UnservedLane(_COMPILED_PACKET_FED_PAIR_ONLY, (EngineLane.PAIR_ENGINE,)),
    **{
        (family, EngineLane.COMPILED_SCORE_WALK): UnservedLane(_COMPILED_PACKET_FED, (EngineLane.PAIR_ENGINE,))
        for family in (
            RuleFamily.ACTIVE_CAST,
            RuleFamily.CAST_PROC,
            RuleFamily.CHARGED_STRIKE,
            RuleFamily.DAMAGE_ROUTING,
            RuleFamily.ON_HIT_STRIKE,
            RuleFamily.PERIODIC,
            RuleFamily.RESISTANCE_SHRED,
            RuleFamily.SPELLBLADE,
        )
    },
    (RuleFamily.SUSTAIN, EngineLane.COMPILED_SCORE_WALK): UnservedLane(_PACKET_FED, (EngineLane.PAIR_ENGINE,)),
    **{
        (family, EngineLane.COMPILED_SCORE_WALK): UnservedLane(reason=_COMPILED_RESOLVER_FED, via=(EngineLane.DEFENSE_RESOLVER,))
        for family in (RuleFamily.OPENING_DEFENSE, RuleFamily.THRESHOLD_DEFENSE, RuleFamily.COMBAT_STATE)
    },
    (RuleFamily.REACTIVE, EngineLane.COMPILED_SCORE_WALK): UnservedLane(
        reason=_PROFILE_FED, via=(EngineLane.DEFENSE_RESOLVER, EngineLane.RECEIPT_WALK)
    ),
    (RuleFamily.ALLY_PACKET, EngineLane.COMPILED_SCORE_WALK): UnservedLane(reason=_TEMPLATE_FED, via=(EngineLane.RECEIPT_WALK,)),
    (RuleFamily.DELTA_AMP, EngineLane.COMPILED_SCORE_WALK): _AMP_LANE,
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


@dataclass(frozen=True, slots=True)
class ReachabilityReport:

    unreached_declarations: tuple[str, ...]
    orphan_branches: tuple[str, ...]


def reachability_report(owners: frozenset[str] | None = None) -> ReachabilityReport:
    subjects = rule_owners() if owners is None else owners
    unreached: list[str] = []
    reached: set[tuple[RuleFamily, EngineLane]] = set()
    for owner in sorted(subjects):
        for rule in behavior_rules(owner):
            for lane in lanes_for(rule.family):
                pair = (rule.family, lane)
                if pair in INTERPRETERS:
                    reached.add(pair)
                else:
                    unreached.append(f"{rule.mechanic_id} declares {rule.family.value} and no " f"interpreter serves lane {lane.value}")
    orphans = [
        f"{family.value}/{lane.value} is registered and no declaration reaches it"
        for family, lane in sorted(INTERPRETERS, key=_pair_key)
        if (family, lane) not in reached
    ]
    return ReachabilityReport(unreached_declarations=tuple(unreached), orphan_branches=tuple(orphans))


def _validate_declared_lanes() -> tuple[str, ...]:
    return tuple(
        f"{family.value} declares no {lane.value} lane, so an interpreter " "registered there can never be reached"
        for family, lane in sorted(INTERPRETERS, key=_pair_key)
        if lane not in lanes_for(family)
    )


def _validate_authority_agreement(owners: frozenset[str]) -> tuple[str, ...]:
    failures: list[str] = []
    for owner in sorted(owners):
        for rule in behavior_rules(owner):
            subject = getattr(rule.payload, "subject", None)
            if subject is None:
                continue
            allowed = SUBJECT_AUTHORITY[subject]
            capability = CAPABILITIES.get(rule.mechanic_id)
            if capability is None:
                if allowed != frozenset(Authority):
                    failures.append(
                        f"{rule.mechanic_id} acts on {subject.value} but declares "
                        "no MechanicCapability, so no engine has claimed its "
                        "roster inputs"
                    )
                continue
            if capability.authority not in allowed:
                failures.append(
                    f"{rule.mechanic_id} acts on {subject.value} under authority " f"{capability.authority.value}, which cannot see it"
                )
    return tuple(failures)


def _validate_unserved_lanes(owners: frozenset[str]) -> tuple[str, ...]:
    failures: list[str] = []
    reached: set[tuple[RuleFamily, EngineLane]] = set()
    for owner in sorted(owners):
        for rule in behavior_rules(owner):
            for lane in lanes_for(rule.family):
                pair = (rule.family, lane)
                if pair in INTERPRETERS:
                    continue
                if lane is EngineLane.COMPILED_SCORE_WALK and isinstance(rule.compilability, ReceiptOnly):
                    continue
                if pair in UNSERVED_LANE_RECEIPTS:
                    reached.add(pair)
                    continue
                failures.append(
                    f"{rule.mechanic_id} declares {rule.family.value} and no "
                    f"interpreter serves lane {lane.value}; neither the rule's "
                    "own compilability nor UNSERVED_LANE_RECEIPTS names the "
                    "gap, so its contribution would be an unreceipted zero"
                )
    failures.extend(
        f"UNSERVED_LANE_RECEIPTS names {family.value}/{lane.value}, which no "
        "declaration reaches — a dated gap for a lane nobody asks about is a "
        "receipt for nothing"
        for family, lane in sorted(set(UNSERVED_LANE_RECEIPTS) - reached, key=_pair_key)
    )
    return tuple(failures)


def _validate_unserved_routes() -> tuple[str, ...]:
    failures: list[str] = []
    for (family, lane), row in sorted(UNSERVED_LANE_RECEIPTS.items(), key=lambda item: (item[0][0].value, item[0][1].value)):
        pair = f"{family.value}/{lane.value}"
        if not row.via:
            failures.append(
                f"UNSERVED_LANE_RECEIPTS[{pair}] names no route, so its reason " "is a sentence and the gap is excused by nothing"
            )
            continue
        declared = lanes_for(family)
        for route in row.via:
            if route is lane:
                failures.append(f"UNSERVED_LANE_RECEIPTS[{pair}] routes the lane to itself")
            elif route not in declared:
                failures.append(f"UNSERVED_LANE_RECEIPTS[{pair}] routes to {route.value}, " f"which {family.value} does not declare")
            elif (family, route) not in INTERPRETERS:
                failures.append(
                    f"UNSERVED_LANE_RECEIPTS[{pair}] routes to {route.value}, "
                    "which no interpreter serves — the route is a claim about "
                    "a number nobody produces"
                )
    return tuple(failures)


def _validate_resolvers() -> tuple[str, ...]:
    failures = [
        f"{family.value} declares the defense_resolver lane and no resolver "
        "answers for it, so its defence would be withheld at every build"
        for family in sorted(DEFENSE_FAMILIES - frozenset(RESOLVERS), key=lambda f: f.value)
    ]
    failures.extend(
        f"RESOLVERS answers for {family.value}, which declares no " "defense_resolver lane, so nothing ever calls it"
        for family in sorted(frozenset(RESOLVERS) - DEFENSE_FAMILIES, key=lambda f: f.value)
    )
    return tuple(failures)


def validate_registrations() -> None:
    owners = rule_owners()
    failures = list(_validate_declared_lanes())
    failures.extend(_validate_resolvers())
    failures.extend(_validate_unserved_lanes(owners))
    failures.extend(_validate_unserved_routes())
    failures.extend(_validate_authority_agreement(owners))
    failures.extend(reachability_report(owners).orphan_branches)
    if failures:
        raise RuntimeError("; ".join(failures))


validate_registrations()


__all__ = [
    "DEFENSE_FAMILIES",
    "INTERPRETERS",
    "RESOLVERS",
    "UNSERVED_LANE_RECEIPTS",
    "FieldsFn",
    "ReachabilityReport",
    "ResolveFn",
    "UnservedLane",
    "compilability_for",
    "declared_pairs",
    "lanes_for",
    "reachability_report",
    "resolve_defense",
    "uncompilable_item_receipt",
    "uninterpreted_pairs",
    "validate_registrations",
]
