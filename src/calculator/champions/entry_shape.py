from collections.abc import Mapping
from dataclasses import replace
from typing import Any, NamedTuple

from ..ability_spec import DamagePart

_ALLOWED_ENTRY_KEYS = frozenset(
    {
        "name",
        "rank",
        "cooldown",
        "cast_time",
        "charge_between_casts",
        "charge_pool",
        "resource_cost",
        "resource_type",
        "resource_restore",
        "resource_restore_per_proc",
        "resource_restore_per_auto",
        "mark_refund",
        "kill_refund",
        "resource_maximum_bonus",
        "resource_maximum_bonus_duration",
        "damage_type",
        "parts",
        "ferocity_parts",
        "cast_instances",
        "recast_of",
        "empowers_next_auto",
        "atom_ids",
        "certified_constants",
        "stat_buff",
        "off_rotation_grant",
        "innate_grant",
        "target_debuff",
        "post_hit_proc",
        "on_hit",
        "proc_count",
        "dot_duration",
        "dot_tick_interval",
        "deathfire_category",
        "stacking_dot",
        "stack_triggered_buff",
        "applies_dot_stack",
        "applies_item_on_hits",
        "basic_attack_true_ratio",
        "critical_strike_magic_ratio",
        "spellblade_true_ratio",
        "spellblade_bonus_true_ratio",
        "auto_attack_override",
        "auto_attack_conversion",
        "double_shot",
        "target_max_health_sensitive",
        "requires_auto_timeline_coupling",
        "stored_damage",
        "execute_threshold_ratio",
        "execute_source",
        "detail",
        "unit",
        "total_raw",
        "damage_per_tick",
        "total_ticks",
        "tibbers_aura",
        "initial_burst",
        "damage_events",
        "control_events",
        "control_scope",
        "control_source_atoms",
        "cc_reviewed",
        "event_phase",
        "event_order_certified",
        "auto_stack_every",
        "timeline_event_model",
        "dot_stack_count",
        "self_shield_events",
        "self_heal_share_of_damage",
        "self_heal_state",
        "self_state_events",
        "cast_resource_lockout",
        "armed_procs",
        "stack_window",
        "swing_ramp",
        "stat_ramp",
        "cast_requires_stacks",
        "heal_requires_stacks",
        "stack_scaled_cooldown",
        "swing_cooldown_refund",
        "crit_modifier",
        "skillshot",
        "area_damage",
        "cast_while_disabled",
        "defensive_interaction",
    }
)

_ALLOWED_DEBUFF_KEYS = frozenset(
    {"armor_reduction_percent", "mr_reduction_percent", "armor_reduction_flat", "mr_reduction_flat", "stacks", "threshold_hits", "duration"}
)

_ALLOWED_POST_HIT_PROC_KEYS = frozenset({"name", "breakdown_key", "parts", "target_debuff", "detail"})

_ALLOWED_EMPOWER_KEYS = frozenset(
    {"hits", "attack_speed", "authored_timing", "rides_scheduled_auto", "cooldown_starts_after_hits", "swing_parts"}
)

_ALLOWED_SWING_REFUND_KEYS = frozenset({"seconds_per_attack", "slots", "window_seconds"})

_VALIDATED_ENTRY_SHAPES: set[tuple[Any, ...]] = set()

class EmittedSlot(NamedTuple):
    champion_name: str
    result_key: str

    def refuse(self, message: str) -> ValueError:
        return ValueError(f"{self.champion_name} entry {self.result_key!r}: {message}")

def validate_entry_keys(emitted: EmittedSlot, entry: dict[str, Any],) -> None:
    post_hit_proc = entry.get("post_hit_proc") or {}
    empower = entry.get("empowers_next_auto")
    empower_keys = tuple(empower) if isinstance(empower, Mapping) else ()
    swing_refund = entry.get("swing_cooldown_refund")
    refund_keys = tuple(swing_refund) if isinstance(swing_refund, Mapping) else ()
    shape = (
        emitted,
        tuple(entry),
        tuple(entry.get("target_debuff", ())),
        tuple(post_hit_proc),
        tuple(post_hit_proc.get("target_debuff", ()) if post_hit_proc else ()),
        empower_keys,
        refund_keys,
    )
    if shape in _VALIDATED_ENTRY_SHAPES:
        return
    for keys, allowed, label, constant in (
        (set(entry), _ALLOWED_ENTRY_KEYS, "entry", "_ALLOWED_ENTRY_KEYS"),
        (set(entry.get("target_debuff", ())), _ALLOWED_DEBUFF_KEYS, "target_debuff", "_ALLOWED_DEBUFF_KEYS",),
        (set(entry.get("post_hit_proc", ())), _ALLOWED_POST_HIT_PROC_KEYS, "post_hit_proc", "_ALLOWED_POST_HIT_PROC_KEYS",),
        (
            set((entry.get("post_hit_proc") or {}).get("target_debuff", ())),
            _ALLOWED_DEBUFF_KEYS,
            "post_hit_proc.target_debuff",
            "_ALLOWED_DEBUFF_KEYS",
        ),
        (set(empower_keys), _ALLOWED_EMPOWER_KEYS, "empowers_next_auto", "_ALLOWED_EMPOWER_KEYS",),
        (set(refund_keys), _ALLOWED_SWING_REFUND_KEYS, "swing_cooldown_refund", "_ALLOWED_SWING_REFUND_KEYS",),
    ):
        unknown = keys - allowed
        if unknown:
            raise emitted.refuse(f"unknown {label} key(s) {sorted(unknown)} (allowed keys " f"are defined by engine.{constant})")
    if refund_keys:
        missing = sorted(_ALLOWED_SWING_REFUND_KEYS - set(refund_keys))
        if missing:
            raise emitted.refuse(
                f"swing_cooldown_refund declares no {missing}; every number of "
                "the rule is sourced by the module, so none may be defaulted"
            )
    _VALIDATED_ENTRY_SHAPES.add(shape)

def part_reaches_event_ledger(entry: Mapping[str, Any], part: DamagePart) -> bool:
    parts = entry["parts"]
    return bool(
        (entry.get("event_order_certified") == "single_hit" and len(parts) == 1 and part.count <= 1)
        or (part.time_offset is not None and (part.count <= 1 or part.hit_interval is not None))
        or any(other.hp_scaled_damage is not None for other in parts)
        or isinstance(entry.get("damage_events"), list)
        or entry.get("empowers_next_auto")
        or part.cc_duration > 0.0
        or part.skillshot
    )

_SHARED_INSTANT = 0.0

def certify_shared_instant(emitted: EmittedSlot, entry: dict[str, Any],) -> None:
    if entry.get("event_order_certified") != "single_hit":
        return
    parts = entry.get("parts") or ()
    if len(parts) <= 1:
        return
    for part in parts:
        if part.count > 1:
            raise emitted.refuse(
                "event_order_certified='single_hit' but a part hits "
                f"{part.count} times — a repeated part is a schedule, not "
                "one landing; author its time_offset and hit_interval "
                "instead of certifying"
            )
    offsets = {part.time_offset for part in parts if part.time_offset is not None}
    if len(offsets) > 1:
        raise emitted.refuse(
            "event_order_certified='single_hit' but its parts author "
            f"{sorted(offsets)} — a row whose parts sit at different "
            "instants is not one landing"
        )
    instant = offsets.pop() if offsets else _SHARED_INSTANT
    if any(part.time_offset is None for part in parts):
        entry["parts"] = tuple(replace(part, time_offset=instant) for part in parts)
