from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from ...capabilities import PRE_COMBAT_STATS
from ...survival.outcome_state import outcome_quantity
from ..build import Program
from ..precision import ROUNDING, round_field
from ..sums import sum_plan
from ..walk import WalkResult
from .breakdown import breakdown_leaves
from .leaf import _MEASURED_ENTRY_BY_TAG, LeafBlock, LeafWriter
from .survival import participant_paths, survival_leaves
from .tdd import tdd_leaves
from .view_tag import ViewTag

__all__ = ["receipt"]

def _outcome(leaf: LeafBlock, key: str, value: float, refusal: str | None) -> None:
    leaf.put(key, outcome_quantity(value, refusal))

def _refusal(event: Mapping[str, Any]) -> str | None:
    reason = event.get("skipped_reason")
    return str(reason) if reason else None

_SUPPORT_QUANTITY_KEYS = (
    "bonus_attack_speed_percent",
    "bonus_armor",
    "bonus_magic_resistance",
    "bonus_health",
    "permanent_bonus_health",
    "on_hit_magic_damage",
    "ability_power",
    "ability_haste",
    "bonus_move_speed_percent",
    "slow_resist_percent",
    "slow_percent",
    "chain_fraction",
    "multiplier",
    "cooldown",
    "charges_consumed",
    "beam_delay",
    "armor_reduction_percent",
    "mr_reduction_percent",
    "armor_reduction_flat",
    "mr_reduction_flat",
    "stack_count",
    "current_mana",
    "mana_threshold",
    "nearby_enemy_count",
    "multi_target_multiplier",
    "cooldown_until",
    "aftershock_duration",
    "aftershock_cooldown",
    "glacial_ray_count",
    "glacial_zone_radius_units",
    "glacial_zone_width_units",
    "glacial_zone_duration",
    "glacial_slow_percent",
    "glacial_damage_reduction_ratio",
    "stormraider_damage_threshold_ratio",
    "stormraider_damage_window_seconds",
    "stormraider_trigger_damage",
    "stormraider_target_max_health",
    "stormraider_cooldown_seconds",
    "fleet_starting_charges",
    "fleet_charge_cap",
    "fleet_move_speed_duration_seconds",
    "stacks_before",
    "stacks_after",
    "stacks_gained",
    "max_stacks",
    "adaptive_force",
    "shield_gate_time",
    "activation_delay",
    "on_block_heal_amount",
    "on_block_heal_delay",
    "gold_amount",
    "ward_uses",
    "quest_threshold",
    "minion_kills",
)

_SUPPORT_FLAG_KEYS = (
    "damage_reduction",
    "next_event_only",
    "all_sources",
    "cleanse",
    "persistent",
    "completion_granted",
    "requires_existing_shield",
    "shield_gate_assumed",
)

_SUPPORT_LABEL_KEYS = (
    "resistance_type",
    "owner",
    "aftershock_trigger_kind",
    "source_participant",
    "shield_gate_target",
    "range_assumption",
    "trigger_kind",
    "packet",
    "trigger_source",
    "source_url",
    "on_block_heal_source",
    "range_center",
    "range_input_status",
    "range_boundary_status",
    "cc_scope",
    "cc_scope_disclosure",
)

def _event_row(writer: LeafWriter, prefix: str, index: int, event: Mapping[str, Any], *, family: str,) -> tuple[dict[str, Any], Any, Any]:
    row: dict[str, Any] = {}
    leaf = writer.block(row, f"{prefix}[{index}]")
    leaf.measured("time", round_field(f"{family}.time", float(event["time"])))
    leaf.raw("attacker", event.get("attacker"))
    return row, leaf, _refusal(event)

_EV_TIME_D = ROUNDING["events.time"]
_EV_DMG_D = ROUNDING["events.damage"]
_EV_RAW_D = ROUNDING["events.raw_damage"]
_EV_PAIR_D = ROUNDING["events.pair_damage"]
_EV_OVER_D = ROUNDING["events.overkill"]
_EV_OPT_KEYS = frozenset({
    "cc_kind", "cc_duration", "cc_magnitude", "control_source_atoms", "damage_over_time",
    "skillshot", "area_damage", "_event_id", "_trigger_event_id", "sequence", "_reactive",
    "spell_shield_source", "threshold_shield_triggered", "reactive_shield_triggered",
    "maw_lifeline_omnivamp_activated", "threshold_shield_expires_at", "threshold_health_triggered",
    "live_amp_source", "execute_triggered", "_redirected_amount", "_redirected_from",
    "_redirect_fraction", "redirect_source", "redirect_pre_mitigation", "redirect_attributed_to",
    "redirect_range_units", "redirect_skipped_reason", "incoming_damage_multiplier",
    "incoming_damage_source", "incoming_damage_reduction", "support_damage_multiplier",
    "support_damage_reduction", "support_resistance_reduction", "support_on_hit_magic",
    "crowd_control", "crowd_control_blocked", "projectile_defense", "targeting", "_deferred_from",
    "_wound_source", "grievous_duration", "healing_reduction", "venom", "skipped_reason",
    "grey_health_stored",
})


def _damage_event_rows(events: Sequence[Mapping[str, Any]], writer: LeafWriter, prefix: str) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    records = writer.records
    entries = writer._entries
    measured_entry = _MEASURED_ENTRY_BY_TAG[ViewTag.APPLIED]
    for index, event in enumerate(events):
        get = event.get
        dmg_f = float(event["damage"])
        refusal = _refusal(event)
        p = f"{prefix}[{index}]"
        row: dict[str, Any] = {
            "time": round(float(event["time"]), _EV_TIME_D),
            "attacker": get("attacker"),
            "target": get("target"),
            "source": str(event["source_key"]),
            "damage_type": str(event["damage_type"]),
            "raw_damage": round(float(get("raw_damage", dmg_f)), _EV_RAW_D),
            "pair_damage": round(float(get("pair_damage", dmg_f)), _EV_PAIR_D),
            "event_precision": get("event_precision", "exact"),
        }
        if records:
            entries[f"{p}.time"] = measured_entry
            entries[f"{p}.raw_damage"] = measured_entry
            entries[f"{p}.pair_damage"] = measured_entry
        dmg_r = round(dmg_f, _EV_DMG_D)
        over_r = round(float(get("overkill", 0.0)), _EV_OVER_D)
        if refusal is None:
            row["damage"] = dmg_r
            row["overkill"] = over_r
            if records:
                entries[f"{p}.damage"] = measured_entry
                entries[f"{p}.overkill"] = measured_entry
        else:
            leaf = writer.block(row, p)
            _outcome(leaf, "damage", dmg_r, refusal)
            _outcome(leaf, "overkill", over_r, refusal)

        # Fast-path common optional keys
        v = get("_event_id")
        if v is not None:
            row["event_id"] = str(v)
        v = get("sequence")
        if v is not None:
            row["sequence"] = int(v)
        v = get("cc_kind")
        if v is not None:
            row["cc_kind"] = str(v)

        # Only inspect rare optional keys if present
        extra_present = event.keys() & _EV_OPT_KEYS
        if len(extra_present) > (("_event_id" in extra_present) + ("sequence" in extra_present) + ("cc_kind" in extra_present)):
            leaf = writer.block(row, p)
            if get("cc_duration") is not None:
                leaf.measured("cc_duration", round_field("events.cc_duration", float(event["cc_duration"])))
            if get("cc_magnitude"):
                leaf.measured("cc_magnitude", round_field("events.cc_magnitude", float(event["cc_magnitude"])))
            if get("control_source_atoms"):
                leaf.structure("control_source_atoms", [dict(atom) for atom in event["control_source_atoms"]])
            if get("damage_over_time"):
                row["damage_over_time"] = True
            if get("skillshot"):
                row["skillshot"] = True
            if get("area_damage"):
                row["area_damage"] = True
            if get("_trigger_event_id") is not None:
                row["trigger_event_id"] = str(event["_trigger_event_id"])
            if get("_reactive"):
                row["reactive"] = True
            if get("spell_shield_source"):
                row["spell_shield_source"] = str(event["spell_shield_source"])
            if get("threshold_shield_triggered"):
                row["threshold_shield_triggered"] = True
            if get("reactive_shield_triggered"):
                leaf.structure("reactive_shield_triggered", dict(event["reactive_shield_triggered"]))
            if get("maw_lifeline_omnivamp_activated") is not None:
                leaf.measured("maw_lifeline_omnivamp_activated", round_field("events.maw_lifeline_omnivamp_activated", float(event["maw_lifeline_omnivamp_activated"])))
            if get("threshold_shield_expires_at") is not None:
                leaf.measured("threshold_shield_expires_at", round_field("events.threshold_shield_expires_at", float(event["threshold_shield_expires_at"])))
            if get("threshold_health_triggered"):
                row["threshold_health_triggered"] = True
            if get("live_amp_source"):
                amp: dict[str, Any] = {"mechanic": str(event["live_amp_source"])}
                row["live_amp"] = amp
                leaf.nested(amp, "live_amp").measured("bonus", round_field("events.live_amp_bonus", float(event["live_amp_bonus"])))
            if get("execute_triggered"):
                row["execute_triggered"] = True
            if get("_redirected_amount") is not None:
                leaf.measured("redirected_amount", round_field("events.redirected_amount", float(event["_redirected_amount"])))
            if get("_redirected_from"):
                row["redirected_from"] = str(event["_redirected_from"])
            if get("_redirect_fraction") is not None:
                leaf.measured("redirect_fraction", round_field("events.redirect_fraction", float(event["_redirect_fraction"])))
            if get("redirect_source"):
                row["redirect_source"] = str(event["redirect_source"])
            if get("redirect_pre_mitigation"):
                row["redirect_pre_mitigation"] = True
            if get("redirect_attributed_to"):
                row["redirect_attributed_to"] = str(event["redirect_attributed_to"])
            if get("redirect_range_units") is not None:
                row["redirect_range_units"] = int(event["redirect_range_units"])
            if get("redirect_skipped_reason"):
                row["redirect_skipped_reason"] = str(event["redirect_skipped_reason"])
            if get("incoming_damage_multiplier") is not None:
                leaf.measured("incoming_damage_multiplier", round_field("events.incoming_damage_multiplier", float(event["incoming_damage_multiplier"])))
            if get("incoming_damage_source"):
                row["incoming_damage_source"] = str(event["incoming_damage_source"])
            if get("incoming_damage_reduction") is not None:
                leaf.measured("incoming_damage_reduction", round_field("events.incoming_damage_reduction", float(event["incoming_damage_reduction"])))
            if get("support_damage_multiplier"):
                leaf.structure("support_damage_multiplier", dict(event["support_damage_multiplier"]))
            if get("support_damage_reduction"):
                leaf.structure("support_damage_reduction", dict(event["support_damage_reduction"]))
            if get("support_resistance_reduction"):
                leaf.structure("support_resistance_reduction", list(event["support_resistance_reduction"]))
            if get("support_on_hit_magic"):
                leaf.structure("support_on_hit_magic", list(event["support_on_hit_magic"]))
            if get("crowd_control"):
                leaf.structure("crowd_control", dict(event["crowd_control"]))
            if get("crowd_control_blocked"):
                leaf.structure("crowd_control_blocked", dict(event["crowd_control_blocked"]))
            if get("projectile_defense"):
                leaf.structure("projectile_defense", dict(event["projectile_defense"]))
            if isinstance(get("targeting"), Mapping):
                leaf.structure("targeting", dict(event["targeting"]))
            if get("_deferred_from"):
                row["deferred_from"] = str(event["_deferred_from"])
            if get("_wound_source"):
                row["wound_source"] = str(event["_wound_source"])
            if get("grievous_duration") is not None:
                leaf.measured("wound_duration", round_field("events.wound_duration", float(event["grievous_duration"])))
                leaf.measured("wound_until", round_field("events.wound_until", float(event["_wound_until"])))
            if get("healing_reduction"):
                leaf.structure("healing_reduction", dict(event["healing_reduction"]))
            if get("venom") is not None:
                leaf.structure("venom", dict(event["venom"]))
            if get("skipped_reason"):
                row["skipped_reason"] = str(event["skipped_reason"])
            if get("grey_health_stored") is not None:
                leaf.measured("grey_health_stored", round_field("events.grey_health_stored", float(event["grey_health_stored"])))
        rows.append(row)
    return rows

_HEAL_TIME_D = ROUNDING["healing_events.time"]
_HEAL_AMT_D = ROUNDING["healing_events.amount"]
_HEAL_RAW_D = ROUNDING["healing_events.raw_amount"]
_HEAL_APP_D = ROUNDING["healing_events.applied_amount"]
_HEAL_OVR_D = ROUNDING["healing_events.overheal"]
_HEAL_TMP_D = ROUNDING["healing_events.temporary_health"]
_HEAL_RED_D = ROUNDING["healing_events.reduced_amount"]
_HEAL_FAC_D = ROUNDING["healing_events.healing_reduction_factor"]


def _healing_event_rows(events: Sequence[Mapping[str, Any]], writer: LeafWriter, prefix: str) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    records = writer.records
    entries = writer._entries
    measured_entry = _MEASURED_ENTRY_BY_TAG[ViewTag.APPLIED]
    for index, event in enumerate(events):
        get = event.get
        amt_f = float(event["amount"])
        refusal = _refusal(event)
        p = f"{prefix}[{index}]"
        row: dict[str, Any] = {
            "time": round(float(event["time"]), _HEAL_TIME_D),
            "attacker": get("attacker"),
            "source": str(event["source"]),
            "amount": round(amt_f, _HEAL_AMT_D),
            "raw_amount": round(float(get("raw_amount", amt_f)), _HEAL_RAW_D),
            "overheal": round(float(event["overheal"]), _HEAL_OVR_D),
            "temporary_health": round(float(get("temporary_health", 0.0)), _HEAL_TMP_D),
            "reduced_amount": round(float(get("reduced_amount", amt_f)), _HEAL_RED_D),
            "healing_reduction_factor": round(float(get("healing_reduction_factor", 1.0)), _HEAL_FAC_D),
        }
        if records:
            entries[f"{p}.time"] = measured_entry
            entries[f"{p}.amount"] = measured_entry
            entries[f"{p}.raw_amount"] = measured_entry
            entries[f"{p}.overheal"] = measured_entry
            entries[f"{p}.temporary_health"] = measured_entry
            entries[f"{p}.reduced_amount"] = measured_entry
            entries[f"{p}.healing_reduction_factor"] = measured_entry
        app_r = round(float(get("applied_amount", amt_f)), _HEAL_APP_D)
        if refusal is None:
            row["applied_amount"] = app_r
            if records:
                entries[f"{p}.applied_amount"] = measured_entry
        else:
            _outcome(writer.block(row, p), "applied_amount", app_r, refusal)
        if (v := get("_event_id")) is not None:
            row["event_id"] = str(v)
        if (v := get("_trigger_event_id")) is not None:
            row["trigger_event_id"] = str(v)
        if (v := get("trigger_target")) is not None:
            row["trigger_target"] = str(v)
        if (v := get("temporary_health_expires_at")) is not None:
            row["temporary_health_expires_at"] = round_field("healing_events.temporary_health_expires_at", float(v))
            if records:
                entries[f"{p}.temporary_health_expires_at"] = measured_entry
        if (v := get("skipped_reason")):
            row["skipped_reason"] = str(v)
        if get("_grey_health"):
            row["grey_health"] = True
        if (v := get("charges")) is not None:
            row["charges"] = int(v)
        if (v := get("ichorshield_generated")) is not None:
            row["ichorshield_generated"] = round_field("healing_events.ichorshield_generated", float(v))
            if records:
                entries[f"{p}.ichorshield_generated"] = measured_entry
        if (v := get("ichorshield_total")) is not None:
            row["ichorshield_total"] = round_field("healing_events.ichorshield_total", float(v))
            if records:
                entries[f"{p}.ichorshield_total"] = measured_entry
        rows.append(row)
    return rows

def _support_event_rows(events: Sequence[Mapping[str, Any]], writer: LeafWriter, prefix: str) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for index, event in enumerate(events):
        row, leaf, refusal = _event_row(writer, prefix, index, event, family="support_events")
        leaf.raw("target", event.get("target"))
        leaf.raw("recipient", event.get("target"))
        if event.get("_event_id") is not None:
            leaf.raw("event_id", str(event["_event_id"]))
        if event.get("_trigger_event_id") is not None:
            leaf.raw("trigger_event_id", str(event["_trigger_event_id"]))
        if event.get("_source_event_id") is not None:
            leaf.raw("source_event_id", str(event["_source_event_id"]))
        leaf.raw("source", event.get("source", ""))
        leaf.raw("kind", event.get("kind", ""))
        leaf.measured("amount", round_field("support_events.amount", float(event.get("amount", 0.0))),)
        leaf.measured("raw_amount", round_field("support_events.raw_amount", float(event.get("raw_amount", event.get("amount", 0.0))),),)
        _outcome(
            leaf,
            "applied_amount",
            round_field("support_events.applied_amount", float(event.get("applied_amount", event.get("amount", 0.0))),),
            refusal,
        )
        if event.get("dedupe"):
            leaf.raw("dedupe", event["dedupe"])
        leaf.measured(
            "reduced_amount",
            round_field("support_events.reduced_amount", float(event.get("reduced_amount", event.get("amount", 0.0))),),
        )
        if event.get("overheal") is not None:
            leaf.measured("overheal", round_field("support_events.overheal", float(event["overheal"])),)
        if event.get("healing_reduction_factor") is not None:
            leaf.measured(
                "healing_reduction_factor",
                round_field("support_events.healing_reduction_factor", float(event["healing_reduction_factor"]),),
            )
        leaf.raw("target_scope", event.get("target_scope", ""))
        leaf.raw("target_policy", event.get("target_policy", ""))
        leaf.raw("target_selection_key", event.get("target_selection_key", ""))
        if event.get("shield_pool"):
            leaf.raw("shield_pool", str(event["shield_pool"]))
        if event.get("crowd_control_immunity_while_shield"):
            leaf.raw("crowd_control_immunity_while_shield", True)
            leaf.raw("crowd_control_immunity_source", str(event.get("crowd_control_immunity_source", event.get("source", ""))),)
        for key in ("source_atom", "duration_atom", "activation_delay_atom"):
            if event.get(key) is not None:
                leaf.structure(key, dict(event[key]))
        if event.get("amount_formula_atom") is not None:
            leaf.structure("amount_formula_atom", dict(event["amount_formula_atom"]))
        if event.get("source_atoms"):
            leaf.structure("source_atoms", [dict(atom) for atom in event["source_atoms"]])
        if event.get("aftershock") is not None:
            leaf.structure("aftershock", dict(event["aftershock"]))
        if event.get("crowd_control_blocked") is not None:
            leaf.structure("crowd_control_blocked", dict(event["crowd_control_blocked"]))
        for key in _SUPPORT_QUANTITY_KEYS:
            if event.get(key) is not None:
                leaf.measured(key, round_field(f"support_events.{key}", float(event[key])),)
        for key in _SUPPORT_FLAG_KEYS:
            if event.get(key) is not None:
                leaf.raw(key, bool(event[key]))
        if event.get("trigger") is not None:
            leaf.raw("trigger", str(event["trigger"]))
        for key in _SUPPORT_LABEL_KEYS:
            if event.get(key) is not None:
                leaf.raw(key, str(event[key]))
        if event.get("duration") is not None:
            leaf.measured("duration", round_field("support_events.duration", float(event["duration"])),)
        if event.get("expires_at") is not None:
            leaf.measured("expires_at", round_field("support_events.expires_at", float(event["expires_at"])),)
        if event.get("venom") is not None:
            leaf.structure("venom", dict(event["venom"]))
        if event.get("source_revision_id") is not None:
            leaf.raw("source_revision_id", int(event["source_revision_id"]))
        if event.get("skipped_reason"):
            leaf.raw("skipped_reason", str(event["skipped_reason"]))
        rows.append(row)
    return rows

def receipt(program: Program, result: WalkResult) -> dict[str, Any]:
    writer = LeafWriter()
    payload: dict[str, Any] = {}
    root = writer.block(payload, "")
    rows = survival_leaves(program, result, writer, participant_paths(program))
    root.measured("duration", float(result.duration))
    root.raw("participants", _participant_rows(program, rows, writer))
    root.raw("breakdown", breakdown_leaves(program, result, writer))
    events = _damage_event_rows(result.damage_events, writer, "events")
    healing_events = _healing_event_rows(result.healing_events, writer, "healing_events")
    support_events = _support_event_rows(result.support_events, writer, "support_events")
    sum_plan({"events": events, "healing_events": healing_events, "support_events": support_events})
    root.raw("events", events)
    root.raw("healing_events", healing_events)
    root.raw("support_events", support_events)
    root.raw("utility_outcomes", _utility_block(program, result, writer))
    root.structure("target_allocation", result.target_allocation)
    root.structure(
        "item_denial_receipts",
        sorted(
            (dict(receipt) for receipt in result.item_denial_receipts),
            key=lambda row: (float(row.get("time", 0.0) or 0.0), str(row.get("reason", "")),),
        ),
    )
    root.raw("objective", tdd_leaves(program, result, writer, rows))
    root.structure("timeline_coverage", result.timeline_coverage)
    payload["dispositions"] = writer.entries()
    return payload

def _participant_rows(program: Program, rows: Mapping[str, dict[str, Any]], writer: LeafWriter) -> list[dict[str, Any]]:
    published: list[dict[str, Any]] = []
    for index, actor in enumerate(program.actors):
        row: dict[str, Any] = {}
        published.append(row)
        block = writer.block(row, f"participants[{index}]")
        block.raw("participant_id", actor.participant_id)
        block.raw("team", actor.team)
        block.raw("champion", actor.champion_data.get("name", ""))
        block.raw("level", actor.level)
        block.structure("stats", dict(actor.stats))
        block.raw("stats_state", PRE_COMBAT_STATS)
        block.raw("items", [item.get("name", "") for item in actor.items])
        block.raw("survival", rows[actor.participant_id])
    return published

def _utility_block(program: Program, result: WalkResult, writer: LeafWriter) -> dict[str, Any]:
    block: dict[str, Any] = {}
    leaf = writer.block(block, "utility_outcomes")
    leaf.raw("contract", "utility_outcomes_v1")
    leaf.structure("participants", {actor.participant_id: result.utility_by_actor[actor.participant_id] for actor in program.actors},)
    leaf.structure("focus", result.utility_by_actor.get(program.focus, {}))
    leaf.raw(
        "metric_note",
        "Utility dimensions are reported in their native units. The "
        "calculator does not convert movement, cleanse, vision, or "
        "economy into TDD or a guessed common scalar.",
    )
    return block
