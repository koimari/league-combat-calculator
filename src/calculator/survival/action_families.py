from __future__ import annotations

from collections import namedtuple

from .typed_action import ACTION_FIELDS, ActionKind, SurvivalAction

CORE = (
    "sort_key",
    "time",
    "phase",
    "kind",
    "subject",
    "attacker",
    "aidx",
    "trigger",
    "trigger_slot",
    "event",
    "event_slot",
    "source_key",
    "source",
    "sequence",
    "amount",
    "redirected",
)

_GATED = frozenset(("rebinds_on_ability_hit", "defy_trigger_slot", "cast_blocked_by_attacker_control", "cast_while_disabled",))
_LATE = frozenset(("deferred", "deferred_batch_slot", "reactive", "cleanse", "cleanse_item", "cleanse_group",))
_DELIVERY = frozenset(
    (
        "is_ability",
        "basic_attack",
        "ability_instance",
        "cast_time",
        "immobilized",
        "cc_kind",
        "skillshot",
        "area_damage",
        "damage_over_time",
    )
)
_PACKET = frozenset(("damage_type", "declared", "live_amp", "baseline_effective_armor", "baseline_effective_mr",))

def _record(name: str, kind: ActionKind, extras: frozenset[str]) -> type:
    unknown = extras.difference(ACTION_FIELDS)
    if unknown:
        raise TypeError(f"{name} names undeclared fields {sorted(unknown)}")
    fields = CORE + tuple(f for f in ACTION_FIELDS if f in extras and f not in CORE)
    defaults = [kind if f == "kind" else getattr(SurvivalAction, f) for f in fields]
    return namedtuple(name, fields, defaults=defaults)

class DamageAction(
    _record(
        "DamageRecord",
        ActionKind.DAMAGE,
        _GATED
        | _LATE
        | _DELIVERY
        | _PACKET
        | frozenset(
            (
                "raw_formula",
                "raw_damage",
                "grievous",
                "wound",
                "execute_threshold_ratio",
                "execute_source",
                "redirect_holder_health_ratio",
                "redirect_original_damage",
                "cc_duration",
            )
        ),
    ),
    SurvivalAction,
):

    __slots__ = ()
    kinds = frozenset({ActionKind.PLAIN_DAMAGE, ActionKind.DAMAGE, ActionKind.EXECUTE, ActionKind.DEFER, ActionKind.REDIRECT})

class HealAction(
    _record(
        "HealRecord",
        ActionKind.HEAL,
        _GATED
        | _LATE
        | _DELIVERY
        | _PACKET
        | frozenset(
            (
                "healing_category",
                "amplified_recovery",
                "amount_formula",
                "requires_existing_shield",
                "requires_maw_lifeline_omnivamp",
                "shield_gate_subject",
                "shield_gate_time",
                "requires_holder_health_ratio",
                "requires_damage_free_seconds",
                "overheal_to_temporary_health",
                "temporary_health_duration",
                "overheal_to_shield",
                "overheal_shield_cap",
                "overheal_shield_duration",
            )
        ),
    ),
    SurvivalAction,
):

    __slots__ = ()
    kinds = frozenset({ActionKind.HEAL, ActionKind.OVERHEAL_SHIELD, ActionKind.ICHOR_CONVERT})

class BarrierAction(
    _record(
        "BarrierRecord",
        ActionKind.SHIELD,
        _GATED
        | _LATE
        | _DELIVERY
        | _PACKET
        | frozenset(("amount_formula", "duration", "shield_pool", "crowd_control_immunity_while_shield", "crowd_control_immunity_source",)),
    ),
    SurvivalAction,
):

    __slots__ = ()
    kinds = frozenset({ActionKind.SHIELD, ActionKind.TEMP_HEALTH})

class StatBuffAction(
    _record(
        "StatBuffRecord",
        ActionKind.STAT_BUFF,
        _GATED
        | frozenset(
            (
                "duration",
                "bonus_attack_speed_percent",
                "bonus_move_speed_percent",
                "bonus_armor",
                "bonus_magic_resistance",
                "bonus_health",
                "ability_power",
                "ability_haste",
                "on_hit_magic_damage",
            )
        ),
    ),
    SurvivalAction,
):

    __slots__ = ()
    kinds = frozenset({ActionKind.STAT_BUFF})

class ModifierAction(
    _record(
        "ModifierRecord",
        ActionKind.DAMAGE_MODIFIER,
        _GATED
        | frozenset(
            (
                "duration",
                "persistent",
                "multiplier",
                "damage_reduction",
                "next_event_only",
                "all_sources",
                "armor_reduction_percent",
                "mr_reduction_percent",
                "armor_reduction_flat",
                "mr_reduction_flat",
                "resistance_type",
                "holder",
                "damage_classes",
                "attack_classes",
                "source_participant",
            )
        ),
    ),
    SurvivalAction,
):

    __slots__ = ()
    kinds = frozenset({ActionKind.DAMAGE_MODIFIER})

class UtilityAction(
    _record(
        "UtilityRecord",
        ActionKind.UTILITY,
        _GATED
        | frozenset(("cleanse", "cleanse_item", "cleanse_group", "duration", "duration_set", "next_event_only", "utility_kind",)),
    ),
    SurvivalAction,
):

    __slots__ = ()
    kinds = frozenset({ActionKind.ON_HIT_MAGIC, ActionKind.UTILITY})

class ControlAction(
    _record(
        "ControlRecord",
        ActionKind.CROWD_CONTROL,
        _GATED
        | _LATE
        | _DELIVERY
        | frozenset(("damage_type", "baseline_effective_armor", "baseline_effective_mr", "cc_duration", "duration",)),
    ),
    SurvivalAction,
):

    __slots__ = ()
    kinds = frozenset({ActionKind.CROWD_CONTROL, ActionKind.CROWD_CONTROL_RESIST})

class StateAction(
    _record(
        "StateRecord",
        ActionKind.STASIS,
        frozenset(("duration", "delay", "health_ratio", "on_block_heal_amount", "on_block_heal_delay", "on_block_heal_source",)),
    ),
    SurvivalAction,
):

    __slots__ = ()
    kinds = frozenset({ActionKind.REVIVE, ActionKind.STASIS, ActionKind.INVULNERABLE, ActionKind.UNTARGETABLE, ActionKind.SPELL_SHIELD})

FAMILIES: tuple[type[SurvivalAction], ...] = (
    DamageAction,
    HealAction,
    BarrierAction,
    StatBuffAction,
    ModifierAction,
    UtilityAction,
    ControlAction,
    StateAction,
)
FAMILY_OF: dict[ActionKind, type[SurvivalAction]] = {kind: family for family in FAMILIES for kind in family.kinds}
