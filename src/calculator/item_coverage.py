from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any, Literal

from .data_fetcher import get_item_by_name
from .interpreters import INTERPRETERS, lanes_for
from .interpreters.stat_derivation import granted_stat
from .item_behavior import (
    DURABILITY_STATS, AllyPacketRule, BehaviorRule, CombatStateRule, DefenseExclusivity, DefenseMechanic, EngineLane,
    OpeningDefenseRule, PacketKind, RuleFamily, Subject, SustainStatRule, UtilityDimension,
)
from .item_behavior_catalog import (
    EVENT_CERTIFIED_MECHANICS, STAT_CHANNEL_TAGS, behavior_rules, declared_pricing_home, declares_runtime_behaviour,
    registry_entries,
)
from .item_effects import ALLY_ITEM_EFFECTS, ITEM_INPUT_OPTIONS
from .item_outcomes import UTILITY_OUTCOMES

ItemCoverageStatus = Literal["modeled_effect", "modeled_state", "stats_only", "withheld", "review_pending"]

_REFUSAL_STATUSES: frozenset[str] = frozenset({"withheld", "review_pending"})

_ELIGIBLE_STATUSES: frozenset[str] = frozenset({"modeled_effect", "modeled_state", "stats_only"})

_TARGET_ELIGIBLE_STATUSES: frozenset[str] = frozenset({"modeled", "modeled_event_certified", "not_target_relevant"})

_DEFENCE_FAMILIES: frozenset[RuleFamily] = frozenset(
    {RuleFamily.OPENING_DEFENSE, RuleFamily.THRESHOLD_DEFENSE, RuleFamily.COMBAT_STATE, RuleFamily.REACTIVE}
)

_STATE_FAMILIES: frozenset[RuleFamily] = frozenset({RuleFamily.ALLY_PACKET, RuleFamily.STAT_DERIVATION})

ATTACKER_LANES: frozenset[EngineLane] = frozenset({EngineLane.PAIR_ENGINE})
SCORING_LANES: frozenset[EngineLane] = ATTACKER_LANES | frozenset({EngineLane.DEFENSE_RESOLVER})
TARGET_LANES: frozenset[EngineLane] = frozenset({EngineLane.DEFENSE_RESOLVER})

@dataclass(frozen=True, slots=True)
class ItemCoverage:
    name: str
    status: ItemCoverageStatus
    reason: str
    outcome_dimensions: tuple[UtilityDimension, ...]
    review_issue_refs: tuple[int, ...]
    needed: frozenset[EngineLane]

    @property
    def optimizer_eligible(self) -> bool:
        return self.status in _ELIGIBLE_STATUSES

    @property
    def calculation_eligible(self) -> bool:
        return self.status in _ELIGIBLE_STATUSES

    def as_payload(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "status": self.status,
            "optimizer_eligible": self.optimizer_eligible,
            "calculation_eligible": self.calculation_eligible,
            "outcome_dimensions": [dimension.value for dimension in self.outcome_dimensions],
            "review_issue_refs": list(self.review_issue_refs),
            "reason": self.reason,
        }

NO_RUNTIME_BEHAVIOR: Mapping[str, str] = {
    "Doran's Helm": "Helping Hand's 5 bonus physical damage is restricted to minions "
    "(a minion-class fight arms it from the item's own restricted-channel "
    "declaration); the full Wiki entry has no champion-facing sustain branch.",
    "Scorchclaw Pup": ("The jungle companion and evolved Smite buff affect monsters, not the " "champion target model."),
    "Gustwalker Hatchling": ("The jungle companion and evolved Smite buff affect monsters, not the " "champion target model."),
    "Mosstomper Seedling": ("The jungle companion and evolved Smite buff affect monsters, not the " "champion target model."),
    "Refillable Potion": ("Potion charges restore the holder's health; they add no outgoing target " "damage."),
    "Executioner's Calling": "Grievous Wounds reduces recipient healing; it adds no direct damage.",
    "Oblivion Orb": "Grievous Wounds reduces recipient healing; it adds no direct damage.",
    "Chempunk Chainsword": "Hackshorn applies sourced three-second Grievous Wounds in the coupled "
    "timeline; it does not add direct damage.",
    "Cosmic Drive": "Spelldance grants movement speed, not direct damage.",
    "Morellonomicon": "Grievous Wounds reduces recipient healing in the coupled timeline; it "
    "does not add direct damage.",
    "Mortal Reminder": "Grievous Wounds reduces recipient healing in the coupled timeline; it "
    "does not add direct damage.",
    "Phantom Dancer": "Spectral Waltz grants ghosting.",
    "Rylai's Crystal Scepter": "Rimefrost slows without adding direct damage.",
    "Crimson Lucidity": "Its passives grant summoner haste and movement speed.",
    "Serylda's Grudge": "Bitter Cold slows without adding direct damage.",
    "Boots of Swiftness": "Fleetfooted grants slow resistance.",
    "Ionian Boots of Lucidity": "Ionian Insight grants summoner spell haste.",
    "Youmuu's Ghostblade": "Haunt and Wraith Step grant movement speed.",
}

_REVIEW_ISSUE_REFS: dict[str, tuple[int, ...]] = {
    "Stridebreaker": (43,),
    "Voltaic Cyclosword": (43,),
    "Runaan's Hurricane": (43,),
    "Fimbulwinter": (44, 46),
    "Endless Hunger": (44, 45),
    "Whispering Circlet": (44,),
    "Archangel's Staff": (44,),
    "Manamune": (44,),
    "Winter's Approach": (44,),
    "Zeke's Convergence": (44,),
    "Axiom Arc": (44,),
    "Hubris": (44,),
    "Doran's Helm": (45,),
    "Actualizer": (45,),
    "Catalyst of Aeons": (45,),
    "Immortal Path": (45,),
    "Ardent Censer": (48,),
    "Bandlepipes": (48,),
    "Imperial Mandate": (48,),
    "Redemption": (48,),
    "Mikael's Blessing": (48,),
    "Locket of the Iron Solari": (46, 48),
}

def review_issue_refs(item_name: str) -> list[int]:
    return list(_REVIEW_ISSUE_REFS.get(str(item_name), (40,)))

def _has_described_effect(item: Mapping[str, Any]) -> bool:
    return bool(item.get("passives") or item.get("active") or item.get("actives"))

def _cached_record(name: str) -> Mapping[str, Any]:
    try:
        return get_item_by_name(name)
    except KeyError:
        return {}

def _declared_families(name: str) -> frozenset[RuleFamily]:
    families = {family for _, family, entry in registry_entries(name) if str(entry.get("type", "")) not in STAT_CHANNEL_TAGS}
    families.update(rule.family for rule in behavior_rules(name) if declares_runtime_behaviour(rule))
    return frozenset(families)

def unserved_lanes(name: str, needed: frozenset[EngineLane]) -> tuple[str, ...]:
    return tuple(
        sorted(
            f"{family.value}/{lane.value}"
            for family in {rule.family for rule in behavior_rules(name)}
            for lane in lanes_for(family) & needed
            if (family, lane) not in INTERPRETERS
        )
    )

def declares_only_defence(name: str) -> bool:
    families = _declared_families(name)
    return bool(families) and families <= _DEFENCE_FAMILIES

def reviewed_as_inert(name: str) -> str | None:
    if name not in NO_RUNTIME_BEHAVIOR:
        return None
    if ITEM_INPUT_OPTIONS.get(name, {}).get("options"):
        return None
    return NO_RUNTIME_BEHAVIOR[name]

def declares_state(name: str) -> bool:
    families = _declared_families(name)
    if not families:
        return False
    return bool(name in ITEM_INPUT_OPTIONS or families & _STATE_FAMILIES)

_STATE_GATED_PAYLOADS: tuple[type, ...] = (CombatStateRule, OpeningDefenseRule)

def gated_state_reason(name: str) -> str | None:
    for rule in behavior_rules(name):
        payload = rule.payload
        if not isinstance(payload, _STATE_GATED_PAYLOADS):
            continue
        exclusivity, option = payload.exclusivity, payload.option
        if option is None or exclusivity is DefenseExclusivity.NONE:
            continue
        state = exclusivity.value
        control = option.value.removeprefix(f"{state}_").replace("_", "-")
        mechanic = payload.mechanic.value.replace("_", " ").title()
        return (
            f"{mechanic} is priced only from the explicit bounded {control} "
            f"scenario input; item presence alone never assumes {state}."
        )
    return None

_AUTHORITY_GATE_SUFFIX = "_gate_status"
_AUTHORITY_UNAVAILABLE = "source_unavailable"

def authority_gap_reason(name: str) -> str | None:
    for _, _, entry in registry_entries(name):
        for key, value in sorted(entry.items()):
            if not key.endswith(_AUTHORITY_GATE_SUFFIX):
                continue
            if str(value) != _AUTHORITY_UNAVAILABLE:
                continue
            gate = key[: -len(_AUTHORITY_GATE_SUFFIX)].replace("_", " ")
            return (
                f"{name}'s {gate} gate is authorized by no current source, so "
                "every eligible trigger emits a named denial and the mechanic "
                "is withheld rather than priced at zero."
            )
    return None

_BOUNDARY_KEY_SUFFIX = "_unsourced"

def declared_boundaries(name: str) -> tuple[str, ...]:
    found: list[str] = []
    for _, _, entry in registry_entries(name):
        for key, value in sorted(entry.items()):
            if not key.endswith(_BOUNDARY_KEY_SUFFIX) or not value:
                continue
            stem = key[: -len(_BOUNDARY_KEY_SUFFIX)].rsplit("_", 1)[0]
            found.append(stem.replace("_", " ").title())
    return tuple(dict.fromkeys(found))

def _state_reason(name: str, families: frozenset[RuleFamily]) -> str:
    mechanics = _mechanic_list(behavior_rules(name))
    if name in ITEM_INPUT_OPTIONS:
        subject = mechanics or f"{name}'s damage-relevant state"
        sentence = (f"{subject} is supplied through an explicit bounded scenario " "control, and its declared behaviour reads it.")
    else:
        subject = mechanics or "The declared behaviour"
        sentence = (
            f"{subject} carries progression or cross-participant state that "
            "the shared participant ledger schedules: "
            + ", ".join(sorted(family.value for family in families & _STATE_FAMILIES))
            + "."
        )
    boundaries = declared_boundaries(name)
    if boundaries:
        sentence += (f"  {', '.join(boundaries)} stays out of scope: the entry declares " "its magnitude unsourced, so nothing prices it.")
    return sentence

def _declared_status(name: str, families: frozenset[RuleFamily]) -> tuple[ItemCoverageStatus, str]:
    inert = reviewed_as_inert(name)
    if inert is not None:
        return "stats_only", inert
    if declares_only_defence(name):
        gated = gated_state_reason(name)
        if gated is not None:
            return "stats_only", gated
        mechanics = _mechanic_list(behavior_rules(name))
        subject = mechanics or "Every declared family on this item"
        return ("stats_only", f"{subject} is a defence: the represented mechanic changes " "durability, not outgoing TDD.",)
    if declares_state(name):
        return "modeled_state", _state_reason(name, families)
    return (
        "modeled_effect",
        "Damage-relevant effects are declared and every declared family has an "
        "interpreter on the lanes this request needs.",
    )

def item_model_coverage(name: str, needed: frozenset[EngineLane]) -> ItemCoverage:
    record = _cached_record(name)
    unserved = unserved_lanes(name, needed)
    unauthorized = authority_gap_reason(name) if needed & ATTACKER_LANES else None
    if unserved:
        status: ItemCoverageStatus = "withheld"
        reason = (
            f"{name} declares {', '.join(unserved)} and no interpreter serves "
            "it there, so its contribution is withheld rather than priced as "
            "zero."
        )
    elif unauthorized is not None:
        status = "withheld"
        reason = unauthorized
    else:
        families = _declared_families(name)
        if families:
            status, reason = _declared_status(name, families)
        elif reviewed_as_inert(name) is not None:
            status = "stats_only"
            reason = NO_RUNTIME_BEHAVIOR[name]
        elif name in ITEM_INPUT_OPTIONS:
            status = "modeled_state"
            reason = "The item exposes its damage-relevant state as a scenario control."
        elif name in NO_RUNTIME_BEHAVIOR:
            status = "stats_only"
            reason = NO_RUNTIME_BEHAVIOR[name]
        elif not _has_described_effect(record):
            status = "stats_only"
            reason = ("The item has no separate passive or active in the cached Wiki data.")
        elif record.get("id") is not None or record.get("icon"):
            status = "withheld"
            reason = ("This cached passive or active is declared by no BehaviorRule " "and no registry entry; calculation is withheld.")
        else:
            status = "review_pending"
            reason = ("This passive or active has not yet been reviewed for outgoing TDD.")

    return ItemCoverage(
        name=name,
        status=status,
        reason=reason,
        outcome_dimensions=UTILITY_OUTCOMES.get(name, ()),
        review_issue_refs=(tuple(review_issue_refs(name)) if status in _REFUSAL_STATUSES else ()),
        needed=needed,
    )

_DURABILITY_PACKET_KINDS: frozenset[PacketKind] = frozenset({PacketKind.HEAL, PacketKind.SHIELD, PacketKind.TEMPORARY_HEALTH})

_HOLDER_SURVIVAL_FIELDS: frozenset[str] = frozenset(
    {"heal", "self_heal_share", "self_heal_ap_ratio", "self_heal_bonus_health_ratio", "self_shield"}
)

def declared_defence(rule: BehaviorRule) -> DefenseMechanic | None:
    try:
        return DefenseMechanic(rule.mechanic_id.rsplit(".", 1)[-1])
    except ValueError:
        return None

def _prices_holder_durability(rule: BehaviorRule) -> bool:
    if declared_defence(rule) is not None:
        return True
    payload = rule.payload
    if rule.family is RuleFamily.SUSTAIN and not isinstance(payload, SustainStatRule):
        return True
    if rule.family is RuleFamily.STAT_DERIVATION and (granted_stat(payload) in DURABILITY_STATS or payload.subject is Subject.TARGET):
        return True
    if any(getattr(payload, field, None) is not None for field in _HOLDER_SURVIVAL_FIELDS):
        return True
    if not isinstance(payload, AllyPacketRule):
        return False
    return payload.redirects_incoming_damage or any(spec.kind in _DURABILITY_PACKET_KINDS for spec in payload.packets)

def target_lane_rules(name: str) -> tuple[BehaviorRule, ...]:
    return tuple(rule for rule in behavior_rules(name) if _prices_holder_durability(rule))

def certified_target_mechanics(name: str) -> tuple[DefenseMechanic, ...]:
    return tuple(
        mechanic
        for rule in behavior_rules(name)
        if (mechanic := declared_defence(rule)) in EVENT_CERTIFIED_MECHANICS
        and mechanic is not None
    )

def _mechanic_list(rules: tuple[BehaviorRule, ...]) -> str:
    return ", ".join(
        sorted({rule.mechanic_id.rsplit(".", 1)[-1].replace("_", " ").title() for rule in rules if declares_runtime_behaviour(rule)})
    )

def _derived_target_status(name: str) -> tuple[str, str]:
    certified = certified_target_mechanics(name)
    priced = target_lane_rules(name)
    if certified:
        return (
            "modeled_event_certified",
            f"{_mechanic_list(priced)} is scheduled from the exactly-timed "
            f"damage ledger — "
            + "; ".join(sorted(EVENT_CERTIFIED_MECHANICS[mechanic] for mechanic in certified))
            + " — so an uncertified timed fight is withheld rather than mis-timed.",
        )
    if priced:
        return (
            "modeled",
            f"{_mechanic_list(priced)} changes what this actor survives, and "
            "every rule behind it has an interpreter on the target lane.",
        )
    return (
        "not_target_relevant",
        "Nothing this item declares changes incoming damage, durability or "
        "combat healing in the passive-target model.",
    )

def is_unreviewed_fixture(item: Mapping[str, Any]) -> bool:
    return not _cached_record(str(item.get("name", ""))) and _has_described_effect(item)

def target_calculation_eligible(status: str) -> bool:
    return status in _TARGET_ELIGIBLE_STATUSES

def target_item_model_coverage(item: dict[str, Any]) -> dict[str, Any]:
    name = str(item.get("name", ""))
    refusal = item_model_coverage(name, TARGET_LANES)
    if refusal.status in _REFUSAL_STATUSES:
        status, reason = refusal.status, refusal.reason
    elif is_unreviewed_fixture(item):
        status = "review_pending"
        reason = "This passive or active has not been reviewed for target durability."
    else:
        status, reason = _derived_target_status(name)
    return {
        "name": name,
        "status": status,
        "calculation_eligible": target_calculation_eligible(status),
        "outcome_dimensions": [dimension.value for dimension in UTILITY_OUTCOMES.get(name, ())],
        "review_issue_refs": (review_issue_refs(name) if status in _REFUSAL_STATUSES else []),
        "reason": reason,
    }

def target_build_coverage(items: Iterable[dict[str, Any]]) -> dict[str, Any]:
    entries = [target_item_model_coverage(item) for item in items]
    withheld = [entry for entry in entries if not entry["calculation_eligible"]]
    return {
        "complete": not withheld,
        "model": "passive_target",
        "items": entries,
        "withheld": withheld,
        "note": (
            "Every equipped item is supported by the passive-target model."
            if not withheld
            else "Calculation is withheld until the named target mechanic is modelled."
        ),
    }

def require_target_item_coverage(items: list[dict[str, Any]]) -> None:
    coverage = target_build_coverage(items)
    if coverage["withheld"]:
        withheld = coverage["withheld"][0]
        raise ValueError(f"Enemy item {withheld['name']} is not supported yet: " f"{withheld['reason']}")

def require_certified_target_timeline(items: Iterable[dict[str, Any]], timeline_coverage: Mapping[str, Any]) -> None:
    if bool(timeline_coverage["complete"]):
        return
    conditional = next((str(item.get("name", "")) for item in items if certified_target_mechanics(str(item.get("name", "")))), None,)
    if conditional is None:
        return
    coarse = [str(source) for source in timeline_coverage["coarse_sources"]]
    named = ", ".join(coarse) if coarse else "at least one damage source"
    verb = "is" if len(coarse) <= 1 else "are"
    raise ValueError(
        f"Result withheld: enemy item {conditional} needs a "
        f"certified event timeline, but {named} {verb} not event-certified."
    )

def optimizer_candidate_coverage(items: Iterable[dict[str, Any]]) -> dict[str, Any]:
    classified = [item_model_coverage(str(item.get("name", "")), SCORING_LANES) for item in items]
    included = [entry for entry in classified if entry.optimizer_eligible]
    withheld = [entry for entry in classified if not entry.optimizer_eligible]
    return {
        "eligible_candidates": len(classified),
        "scored_candidates": len(included),
        "withheld_count": len(withheld),
        "complete": not withheld,
        "withheld": [entry.as_payload() for entry in withheld],
        "note": (
            "Every legal candidate is fully modelled."
            if not withheld
            else (
                f"{len(withheld)} legal item candidate"
                f"{' is' if len(withheld) == 1 else 's are'} withheld because "
                "a damage-relevant mechanic is not yet modelled."
            )
        ),
    }

def optimizer_supported_items(items: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    return [item for item in items if item_model_coverage(str(item.get("name", "")), SCORING_LANES).optimizer_eligible]

def require_optimizer_item_coverage(item: Mapping[str, Any]) -> None:
    coverage = item_model_coverage(str(item.get("name", "")), SCORING_LANES)
    if not coverage.optimizer_eligible:
        raise ValueError(f"{coverage.name} cannot be locked into BIS search yet: " f"{coverage.reason}")

def require_calculation_item_coverage(items: Iterable[dict[str, Any]], *, participant: str, allow_ally_effects: bool = False,) -> None:
    for item in items:
        coverage = item_model_coverage(str(item.get("name", "")), SCORING_LANES)
        if (allow_ally_effects and coverage.status == "withheld" and coverage.name in ALLY_ITEM_EFFECTS):
            continue
        if coverage.calculation_eligible:
            continue
        raise ValueError(f"{participant} item {coverage.name} cannot be used in a " f"calculation yet: {coverage.reason}")

__all__ = [
    'ItemCoverage', 'item_model_coverage', 'target_item_model_coverage', 'require_certified_target_timeline',
    'require_supported_calculation_items', 'optimizer_candidate_coverage',
]
