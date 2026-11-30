from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from enum import Enum
from typing import Any

from ..ability_spec import AttackClass, DamageClass
from .phases import TransitionRank
from .typed_action import ActionKind, SurvivalAction

_DAMAGE_CLASS_BY_TYPE = {member.value: member for member in DamageClass}


def damage_class_of(action: SurvivalAction) -> DamageClass | None:
    return _DAMAGE_CLASS_BY_TYPE.get(action.damage_type)


def attack_class_of(action: SurvivalAction) -> AttackClass:
    if action.basic_attack or action.source_key == "auto_attacks":
        return AttackClass.BASIC_ATTACK
    if action.is_ability:
        return AttackClass.ABILITY
    return AttackClass.OTHER


def declared_modifier_classes(action: SurvivalAction) -> tuple[frozenset[DamageClass], frozenset[AttackClass]]:
    if not action.damage_classes or not action.attack_classes:
        raise ValueError(
            f"{action.source or 'damage_modifier'} arms a damage modifier "
            "without a complete class declaration "
            f"(damage_classes={sorted(c.name for c in action.damage_classes)}, "
            f"attack_classes={sorted(c.name for c in action.attack_classes)}); "
            "both are required and empty-means-all is banned (D-04)"
        )
    return action.damage_classes, action.attack_classes


_NO_CLASSES: frozenset[Enum] = frozenset()

_CLASS_SETS: dict[frozenset[Enum], frozenset[Enum]] = {}


def declared_class_set(value: object, vocabulary: type[Enum]) -> frozenset[Enum]:
    if not value:
        return _NO_CLASSES
    declared = frozenset(value if isinstance(value, Iterable) else (value,))
    members = frozenset(item for item in declared if isinstance(item, vocabulary))
    if len(members) != len(declared):
        raise TypeError(f"a packet declared {sorted(map(str, declared))} where " f"{vocabulary.__name__} members are required")
    return _CLASS_SETS.setdefault(members, members)


_HEAL_KINDS = frozenset({"heal", "regen"})

UTILITY_KINDS = frozenset({"on_hit_magic", "movement", "cleanse", "slow", "economy", "vision"})

_STATE_GRANT_KINDS = frozenset({"stasis", "invulnerability", "untargetable", "spell_shield", "crowd_control_resist"})

BARRIER_GRANT_KINDS = frozenset({"shield", "temporary_health"})

_DEBUFF_ARM_KINDS = frozenset({"damage_modifier", "stat_buff"})

SUPPORT_RANK_KEY = "_rank"


def support_transition_rank(event: Mapping[str, Any]) -> TransitionRank:
    declared = event.get(SUPPORT_RANK_KEY)
    if declared is not None:
        return TransitionRank(declared)
    kind = str(event["kind"])
    if kind in _STATE_GRANT_KINDS:
        return TransitionRank.STATE_GRANT
    if kind in BARRIER_GRANT_KINDS:
        return TransitionRank.BARRIER_GRANT
    if kind in _HEAL_KINDS:
        return TransitionRank.RECOVERY
    if kind in _DEBUFF_ARM_KINDS:
        return TransitionRank.DEBUFF_ARM
    return TransitionRank.UTILITY_ARM


def _classify_heal(event: Mapping[str, Any]) -> ActionKind:
    if event.get("overheal_to_shield"):
        return ActionKind.OVERHEAL_SHIELD
    if event.get("healing_category"):
        return ActionKind.ICHOR_CONVERT
    return ActionKind.HEAL


_STANDALONE_KINDS = {
    "revive": ActionKind.REVIVE,
    "stasis": ActionKind.STASIS,
    "invulnerability": ActionKind.INVULNERABLE,
    "untargetable": ActionKind.UNTARGETABLE,
    "spell_shield": ActionKind.SPELL_SHIELD,
    "crowd_control": ActionKind.CROWD_CONTROL,
    "crowd_control_resist": ActionKind.CROWD_CONTROL_RESIST,
    "shield": ActionKind.SHIELD,
    "stat_buff": ActionKind.STAT_BUFF,
    "damage_modifier": ActionKind.DAMAGE_MODIFIER,
    "on_hit_magic": ActionKind.ON_HIT_MAGIC,
    "movement": ActionKind.UTILITY,
    "cleanse": ActionKind.UTILITY,
    "slow": ActionKind.UTILITY,
    "economy": ActionKind.UTILITY,
    "vision": ActionKind.UTILITY,
}

_RECOVERY_CLASSIFIED_RANKS = frozenset({TransitionRank.DEBUFF_ARM, TransitionRank.RECOVERY, TransitionRank.UTILITY_ARM})


def classify_prefetched(
    event: Mapping[str, Any],
    phase: TransitionRank,
    kind: str,
    execute_ratio_raw: float | None,
    *,
    deferred_raw: bool | None,
    redirected_raw: bool | None,
    raw_formula: Callable[..., float] | None,
    raw_damage: float,
    grievous_duration: float,
) -> ActionKind:
    standalone = _STANDALONE_KINDS.get(kind)
    if standalone is not None:
        return standalone
    if phase is TransitionRank.BARRIER_GRANT and kind == "temporary_health":
        return ActionKind.TEMP_HEALTH
    if phase is TransitionRank.BARRIER_GRANT and kind in _HEAL_KINDS:
        return _classify_heal(event)
    if phase in _RECOVERY_CLASSIFIED_RANKS:
        return _classify_heal(event)
    if phase < TransitionRank.DAMAGE:
        return ActionKind.UTILITY
    if execute_ratio_raw is not None:
        return ActionKind.EXECUTE
    if deferred_raw:
        return ActionKind.DEFER
    if redirected_raw:
        return ActionKind.REDIRECT
    if grievous_duration <= 0.0 and not (callable(raw_formula) and raw_damage > 0):
        return ActionKind.PLAIN_DAMAGE
    return ActionKind.DAMAGE


def classify_event_kind(event: Mapping[str, Any], phase: TransitionRank) -> ActionKind:
    get = event.get
    return classify_prefetched(
        event,
        phase,
        str(get("kind", "")),
        get("execute_threshold_ratio"),
        deferred_raw=get("_deferred"),
        redirected_raw=get("_redirected"),
        raw_formula=get("raw_formula"),
        raw_damage=float(get("raw_damage", 0.0) or 0.0),
        grievous_duration=float(get("grievous_duration", 0.0) or 0.0),
    )
