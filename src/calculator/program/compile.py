from __future__ import annotations

import math
from collections import defaultdict
from collections.abc import Callable, Iterable, Mapping, MutableMapping, Sequence
from enum import Enum
from operator import itemgetter
from typing import Any, NamedTuple

from ..ability_spec import AttackClass, DamageClass
from ..cast_event_row import cast_slot as _row_cast_slot
from ..cast_event_row import cast_time as _row_cast_time
from ..defensive_effects import armed_revive
from ..delivery_facts import CombatantFacts
from ..event_row_field import build_stat_field as _stat
from ..event_row_field import optional_field
from ..fight_result_row import result_breakdown as _row_breakdown
from ..fight_result_row import result_cast_timeline as _row_cast_timeline
from ..fight_result_row import result_control_events as _row_control_events
from ..fight_result_row import result_damage_events as _row_damage_events
from ..fight_result_row import result_self_healing_events as _row_self_heals
from ..fight_result_row import result_timeline_coverage as _row_timeline_coverage
from ..fight_result_row import result_total_damage as _row_total_damage
from ..heal_event_row import healed_amount, healed_category, healed_source, healed_time
from ..healing_reduction import amplifies_recovery
from ..interpreters.part_amp import StaticHolderAmps
from ..item_effects import ThornsEffect
from ..ledger_inputs import LightRow
from .. import rust_kernel
from ..resistance import apply_armor_penetration, apply_magic_penetration, apply_resistance
from ..survival.action_families import CORE, FAMILY_OF, BarrierAction, DamageAction, HealAction, ModifierAction, StateAction
from ..survival.actions import action_key, event_sequence, participant_order
from ..survival.classify import UTILITY_KINDS, classify_event_kind, classify_prefetched, declared_class_set, support_transition_rank
from ..survival.compile import (
    UncompilableActionError,
    champion_wound_tuple,
    heal_trigger_key,
    thorns_return_damage,
    trigger_time_key,
    unrepresentable_damage_receipt,
    unrepresentable_heal_receipt,
    unrepresentable_template_receipt,
)
from ..survival.event_slots import EVENT_SLOTS, NO_SLOT
from ..survival.phases import TransitionRank, ordering_slot
from ..survival.pricing import AuthoredDeclaration, DeclaredPacket, RoutingProvenance, route_declared_packet
from ..survival.typed_action import ActionKind, SurvivalAction
from ..trigger_stream import HolderStacking, is_immobilizing_event
from .amp import NO_AMPS, AmpRiders, live_amp_for
from .capability import arming_stacking, dropped_pair_previews, pair_preview_sources


class PairFight(NamedTuple):
    result: Mapping[str, Any]
    attacker_id: str
    defender_id: str
    defender_index: int = 0
    champion_wounds: Mapping[str, Any] | None = None
    amps: AmpRiders = NO_AMPS


class WalkSlots(NamedTuple):
    attacker_i: int
    defender_i: int
    grievous_by_dtype: Mapping[str, Any]
    duration: float
    heal_dedup: dict[tuple[str, float], float]
    id_strings: list[str]
    suppress_actor_wide_heals: bool = False


def projection_only() -> WalkSlots:
    return WalkSlots(-1, -1, {}, 0.0, {}, [])


class PairView:
    __slots__ = ("amps", "engine", "event_id_by_aidx", "events", "heals", "result", "source_names", "support", "support_denials")

    def __init__(self, result: Mapping[str, Any], amps: AmpRiders = NO_AMPS) -> None:
        self.engine: Mapping[str, Any] = result
        self.result: Mapping[str, Any] = result
        self.amps = amps
        self.events: list[dict[str, Any]] = []
        self.heals: list[dict[str, Any]] = []
        self.source_names: dict[str, dict[str, Any]] = {}
        self.support: Any = None
        self.support_denials: Any = None
        self.event_id_by_aidx: dict[int, str] = {}


def _enriched_damage_event(
    row: Mapping[str, Any],
    attacker_id: str,
    defender_id: str,
    event_id: str,
    *,
    is_ability: bool,
    ability_instance: Any,
    cast_time: float | None,
    basic_attack: bool,
    wound: tuple[float, str] | None,
    time_value: float,
    source_row: Any,
    baseline_fields: Mapping[str, float],
    live_amp: Any,
    declared: Any,
    sort_key: tuple[Any, ...],
) -> dict[str, Any]:
    enriched = {
        **row,
        "attacker": attacker_id,
        "target": defender_id,
        "_event_id": event_id,
        "is_ability": is_ability,
        "ability_instance": ability_instance,
    }
    if cast_time is not None:
        enriched["_cast_time"] = cast_time
    if basic_attack:
        enriched["basic_attack"] = True
    if wound is not None:
        enriched["grievous_duration"] = wound[0]
        enriched["_wound_source"] = wound[1]
        enriched["_wound_until"] = time_value + wound[0]
    if isinstance(source_row, Mapping) and isinstance(source_row.get("targeting"), Mapping):
        enriched["targeting"] = dict(source_row["targeting"])
    enriched.update(baseline_fields)
    if live_amp is not None:
        enriched["_live_amp"] = live_amp
    if declared is not None:
        enriched["_declared"] = declared
    enriched["_sk"] = sort_key
    return enriched


def _without_pair_previews(result: Mapping[str, Any], result_breakdown: Mapping[str, Any], previewed: frozenset[str]) -> Mapping[str, Any]:
    if not previewed:
        return result
    removed = sum(optional_field(result_breakdown[source], "total_damage", float) or 0.0 for source in previewed)
    return {
        **result,
        "total_damage": _row_total_damage(result) - removed,
        "breakdown": {source: entry for source, entry in result_breakdown.items() if source not in previewed},
    }


def pair_view(
    result: Mapping[str, Any],
    attacker_id: str,
    defender_id: str,
    defender_index: int = 0,
    *,
    champion_wounds: Mapping[str, Any] | None = None,
    amps: AmpRiders = NO_AMPS,
) -> PairView:
    view = PairView(result, amps)
    WalkCompiler(0).project_pair_view(
        PairFight(result, attacker_id, defender_id, defender_index, champion_wounds=champion_wounds, amps=amps), view
    )
    return view


_CAST_SLOTS = frozenset({"Q", "W", "E", "R"})
_CAST_MATCH_EPS = 5e-4 + 1e-9


def is_authored_ability_event(event: Mapping[str, Any]) -> bool:
    if "is_ability" in event:
        return bool(event["is_ability"])
    return optional_field(event, "source_key", str) in _CAST_SLOTS


def cast_time_for_event(event: Mapping[str, Any], cast_timeline: Iterable[Mapping[str, Any]]) -> float | None:
    if not is_authored_ability_event(event):
        return None
    slot = optional_field(event, "source_key", str) or ""
    try:
        event_time = optional_field(event, "time", float) or 0.0
    except (TypeError, ValueError):
        return None
    times = [
        float(_row_cast_time(cast))
        for cast in cast_timeline
        if str(_row_cast_slot(cast)) == slot and float(_row_cast_time(cast)) <= event_time + _CAST_MATCH_EPS
    ]
    return min(max(times), event_time) if times else None


def ability_instance_for_event(event: Mapping[str, Any], cast_timeline: Iterable[Mapping[str, Any]]) -> str | None:
    if not is_authored_ability_event(event):
        return None
    slot = optional_field(event, "source_key", str) or ""
    try:
        event_time = optional_field(event, "time", float) or 0.0
    except (TypeError, ValueError):
        return None
    candidates = [
        cast for cast in cast_timeline if str(_row_cast_slot(cast)) == slot and float(_row_cast_time(cast)) <= event_time + _CAST_MATCH_EPS
    ]
    if not candidates:
        return f"{slot}:{trigger_time_key(event_time)}"
    cast = max(candidates, key=_row_cast_time)
    ordinal = cast.get("ordinal")
    return f"{slot}:{ordinal}" if ordinal is not None else f"{slot}:{trigger_time_key(float(_row_cast_time(cast)))}"


def declared_packet_of(declaration: Any, damage_type: str, source_key: str, holder_amps: StaticHolderAmps | None) -> DeclaredPacket:
    if not isinstance(declaration, tuple) or not 3 <= len(declaration) <= len(AuthoredDeclaration._fields):
        raise ValueError(
            f"pair row {source_key!r} is stamped as a re-priced preview and "
            "carries no declaration; the walk has nothing to price and the "
            "pair engine's number has already left the roster total"
        )
    authored = AuthoredDeclaration(*declaration)
    packet = DeclaredPacket(
        raw_amount=float(authored.raw_amount),
        damage_type=damage_type,
        rule_id=str(authored.rule_id),
        holder_amp=holder_amps.factor_for(damage_type, AttackClass(authored.attack_class)),
        effective_resistance=authored.effective_resistance,
        swing=authored.swing,
    )
    routing = authored.routing
    if routing is None:
        return packet
    return route_declared_packet(packet, routing)


_Reader = Callable[[Mapping[str, Any], Mapping[str, int]], Any]


def _flag(key: str) -> _Reader:
    return lambda event, _index_of: bool(event.get(key))


def _text(key: str) -> _Reader:
    return lambda event, _index_of: str(event.get(key, ""))


def _label(key: str) -> _Reader:
    return lambda event, _index_of: str(event.get(key) or "")


def _number(key: str) -> _Reader:
    return lambda event, _index_of: float(event.get(key, 0.0) or 0.0)


def _share(key: str) -> _Reader:
    return lambda event, _index_of: max(0.0, float(event.get(key, 0.0) or 0.0))


def _value(key: str) -> _Reader:
    return lambda event, _index_of: event.get(key)


def _optional_number(key: str) -> _Reader:
    def read(event: Mapping[str, Any], _index_of: Mapping[str, int]) -> Any:
        value = event.get(key)
        return float(value) if value is not None else None

    return read


def _classes(key: str, vocabulary: type[Enum]) -> _Reader:
    return lambda event, _index_of: declared_class_set(event.get(key), vocabulary)


def _wound(event: Mapping[str, Any], _index_of: Mapping[str, int]) -> Any:
    duration = float(event.get("grievous_duration", 0.0) or 0.0)
    if duration <= 0.0:
        return None
    return (duration, str(event.get("_wound_source", "Grievous Wounds")))


def _immobilized(event: Mapping[str, Any], _index_of: Mapping[str, int]) -> bool:
    return is_immobilizing_event(event) or bool(event.get("crowd_control"))


def _amplified_recovery(event: Mapping[str, Any], _index_of: Mapping[str, int]) -> bool:
    return amplifies_recovery(str(event.get("kind", "")), str(event.get("healing_category", "")))


def _shield_gate_subject(event: Mapping[str, Any], index_of: Mapping[str, int]) -> int:
    target = event.get("shield_gate_target")
    if target == "attacker":
        target = event.get("attacker")
    return index_of.get(str(target), -1) if target is not None else -1


def _defy_trigger_slot(event: Mapping[str, Any], _index_of: Mapping[str, int]) -> int:
    slot = event.get("_defy_trigger_slot")
    return int(slot) if slot is not None else NO_SLOT


def _batch_slot(event: Mapping[str, Any], _index_of: Mapping[str, int]) -> int:
    batch_id = event.get("_deferred_batch_id")
    return EVENT_SLOTS.slot(str(batch_id)) if batch_id else NO_SLOT


def _cc_kind(event: Mapping[str, Any], _index_of: Mapping[str, int]) -> str:
    return str(event.get("cc_kind", ""))


def _utility_kind(event: Mapping[str, Any], _index_of: Mapping[str, int]) -> str:
    kind = str(event.get("kind", ""))
    return kind if kind in UTILITY_KINDS else ""


_FROM_EVENT: Mapping[str, _Reader] = {
    "rebinds_on_ability_hit": _flag("_rebind_on_ability_hit"),
    "damage_type": _text("damage_type"),
    "declared": _value("_declared"),
    "raw_formula": _value("raw_formula"),
    "raw_damage": _number("raw_damage"),
    "grievous": lambda _event, _index_of: None,
    "wound": _wound,
    "reactive": _flag("_reactive"),
    "live_amp": _value("_live_amp"),
    "execute_threshold_ratio": _share("execute_threshold_ratio"),
    "execute_source": _text("execute_source"),
    "deferred": _flag("_deferred"),
    "deferred_batch_slot": _batch_slot,
    "redirect_holder_health_ratio": _share("redirect_holder_health_ratio"),
    "redirect_original_damage": _share("_redirect_original_damage"),
    "is_ability": _flag("is_ability"),
    "basic_attack": _flag("basic_attack"),
    "ability_instance": _value("ability_instance"),
    "cast_time": _optional_number("_cast_time"),
    "immobilized": _immobilized,
    "cc_kind": _cc_kind,
    "cc_duration": _share("cc_duration"),
    "skillshot": _flag("skillshot"),
    "area_damage": _flag("area_damage"),
    "damage_over_time": _flag("damage_over_time"),
    "baseline_effective_armor": _optional_number("_baseline_effective_armor"),
    "baseline_effective_mr": _optional_number("_baseline_effective_mr"),
    "healing_category": _text("healing_category"),
    "amplified_recovery": _amplified_recovery,
    "amount_formula": _value("amount_formula"),
    "requires_existing_shield": _flag("requires_existing_shield"),
    "cast_while_disabled": _flag("cast_while_disabled"),
    "cast_blocked_by_attacker_control": _flag("cast_blocked_by_attacker_control"),
    "cleanse_group": _label("cleanse_group"),
    "requires_maw_lifeline_omnivamp": _flag("requires_maw_lifeline_omnivamp"),
    "shield_gate_subject": _shield_gate_subject,
    "shield_gate_time": _optional_number("shield_gate_time"),
    "requires_holder_health_ratio": _share("requires_holder_health_ratio"),
    "requires_damage_free_seconds": _share("requires_damage_free_seconds"),
    "overheal_to_temporary_health": _flag("overheal_to_temporary_health"),
    "temporary_health_duration": _share("temporary_health_duration"),
    "overheal_to_shield": _flag("overheal_to_shield"),
    "overheal_shield_cap": _share("overheal_shield_cap"),
    "overheal_shield_duration": _share("overheal_shield_duration"),
    "defy_trigger_slot": _defy_trigger_slot,
    "duration": _share("duration"),
    "delay": _share("delay"),
    "health_ratio": _share("health_ratio"),
    "on_block_heal_amount": _share("on_block_heal_amount"),
    "on_block_heal_delay": _share("on_block_heal_delay"),
    "on_block_heal_source": _label("on_block_heal_source"),
    "bonus_attack_speed_percent": _number("bonus_attack_speed_percent"),
    "bonus_move_speed_percent": _number("bonus_move_speed_percent"),
    "bonus_armor": _number("bonus_armor"),
    "bonus_magic_resistance": _number("bonus_magic_resistance"),
    "bonus_health": _number("bonus_health"),
    "ability_power": _number("ability_power"),
    "ability_haste": _number("ability_haste"),
    "on_hit_magic_damage": _number("on_hit_magic_damage"),
    "shield_pool": _label("shield_pool"),
    "crowd_control_immunity_while_shield": _flag("crowd_control_immunity_while_shield"),
    "crowd_control_immunity_source": _label("crowd_control_immunity_source"),
    "persistent": _flag("persistent"),
    "multiplier": lambda event, _index_of: float(event.get("multiplier", 1.0) or 1.0),
    "damage_reduction": _flag("damage_reduction"),
    "next_event_only": _flag("next_event_only"),
    "all_sources": _flag("all_sources"),
    "armor_reduction_percent": _number("armor_reduction_percent"),
    "mr_reduction_percent": _number("mr_reduction_percent"),
    "armor_reduction_flat": _number("armor_reduction_flat"),
    "mr_reduction_flat": _number("mr_reduction_flat"),
    "resistance_type": _text("resistance_type"),
    "holder": lambda event, index_of: index_of.get(str(event.get("owner", "")), -1),
    "damage_classes": _classes("damage_classes", DamageClass),
    "attack_classes": _classes("attack_classes", AttackClass),
    "source_participant": _text("source_participant"),
    "utility_kind": _utility_kind,
    "duration_set": lambda event, _index_of: "duration" in event,
    "cleanse": _flag("cleanse"),
    "cleanse_item": _label("cleanse_item"),
}

_EVENT_READERS: Mapping[type[SurvivalAction], tuple[_Reader, ...]] = {
    family: tuple(_FROM_EVENT[field] for field in family._fields[len(CORE) :]) for family in set(FAMILY_OF.values())
}


def action_from_event(
    event: Mapping[str, Any],
    phase: TransitionRank,
    subject_index: int,
    index_of: Mapping[str, int],
    *,
    subject_id: str = "",
    aidx: int = -1,
) -> SurvivalAction:
    get = event.get
    execute_ratio_raw = get("execute_threshold_ratio")
    redirected_raw = get("_redirected")
    deferred_raw = get("_deferred")
    raw_formula = get("raw_formula")
    raw_damage_val = float(get("raw_damage", 0.0) or 0.0)
    grievous_dur = float(get("grievous_duration", 0.0) or 0.0)
    kind_str = str(get("kind", ""))
    kind = classify_prefetched(
        event,
        phase,
        kind_str,
        execute_ratio_raw,
        deferred_raw=deferred_raw,
        redirected_raw=redirected_raw,
        raw_formula=raw_formula,
        raw_damage=raw_damage_val,
        grievous_duration=grievous_dur,
    )
    attacker_id = get("attacker")
    event_id = get("_event_id")
    time_value = float(get("time", 0.0))
    if not math.isfinite(time_value):
        raise ValueError(f"action_from_event: non-finite time {time_value!r} (event_id={event_id!r})")
    trigger_id = get("_trigger_event_id")
    sk = get("_sk") or action_key(time_value, phase, subject_id or str(get("target", "") or ""), event)
    att_idx = index_of.get(str(attacker_id), -1) if attacker_id else -1
    trig_slot = EVENT_SLOTS.slot(str(trigger_id)) if trigger_id else NO_SLOT
    ev_slot = EVENT_SLOTS.slot(str(event_id)) if event_id is not None else NO_SLOT
    src_key = str(get("source_key", ""))
    src_val = str(get("source", src_key))
    seq_val = get("sequence")
    amt_val = max(0.0, float(get("damage", get("amount", 0.0)) or 0.0))
    redir_flag = bool(redirected_raw)
    family = FAMILY_OF[kind]
    if family is DamageAction:
        batch_id = get("_deferred_batch_id")
        ct = get("_cast_time")
        ba = get("_baseline_effective_armor")
        bm = get("_baseline_effective_mr")
        dts = get("_defy_trigger_slot")
        return DamageAction(
            sk,
            time_value,
            phase,
            kind,
            subject_index,
            att_idx,
            aidx,
            -1,
            trig_slot,
            event,
            ev_slot,
            src_key,
            src_val,
            seq_val,
            amt_val,
            redir_flag,
            bool(get("_rebind_on_ability_hit")),
            str(get("damage_type", "")),
            get("_declared"),
            raw_formula,
            raw_damage_val,
            None,
            (grievous_dur, str(get("_wound_source", "Grievous Wounds"))) if grievous_dur > 0.0 else None,
            bool(get("_reactive")),
            get("_live_amp"),
            max(0.0, float(execute_ratio_raw or 0.0)),
            str(get("execute_source", "")),
            bool(deferred_raw),
            EVENT_SLOTS.slot(str(batch_id)) if batch_id else NO_SLOT,
            max(0.0, float(get("redirect_holder_health_ratio", 0.0) or 0.0)),
            max(0.0, float(get("_redirect_original_damage", 0.0) or 0.0)),
            bool(get("is_ability")),
            bool(get("basic_attack")),
            get("ability_instance"),
            float(ct) if ct is not None else None,
            is_immobilizing_event(event) or bool(get("crowd_control")),
            str(get("cc_kind", "")),
            max(0.0, float(get("cc_duration", 0.0) or 0.0)),
            bool(get("skillshot")),
            bool(get("area_damage")),
            bool(get("damage_over_time")),
            float(ba) if ba is not None else None,
            float(bm) if bm is not None else None,
            bool(get("cast_while_disabled")),
            bool(get("cast_blocked_by_attacker_control")),
            str(get("cleanse_group") or ""),
            int(dts) if dts is not None else NO_SLOT,
            bool(get("cleanse")),
            str(get("cleanse_item") or ""),
        )
    if family is HealAction:
        batch_id = get("_deferred_batch_id")
        ct = get("_cast_time")
        ba = get("_baseline_effective_armor")
        bm = get("_baseline_effective_mr")
        dts = get("_defy_trigger_slot")
        hcat = str(get("healing_category", ""))
        sg_tgt = get("shield_gate_target")
        if sg_tgt == "attacker":
            sg_tgt = attacker_id
        sgt = get("shield_gate_time")
        return HealAction(
            sk,
            time_value,
            phase,
            kind,
            subject_index,
            att_idx,
            aidx,
            -1,
            trig_slot,
            event,
            ev_slot,
            src_key,
            src_val,
            seq_val,
            amt_val,
            redir_flag,
            bool(get("_rebind_on_ability_hit")),
            str(get("damage_type", "")),
            get("_declared"),
            bool(get("_reactive")),
            get("_live_amp"),
            bool(deferred_raw),
            EVENT_SLOTS.slot(str(batch_id)) if batch_id else NO_SLOT,
            bool(get("is_ability")),
            bool(get("basic_attack")),
            get("ability_instance"),
            float(ct) if ct is not None else None,
            is_immobilizing_event(event) or bool(get("crowd_control")),
            str(get("cc_kind", "")),
            bool(get("skillshot")),
            bool(get("area_damage")),
            bool(get("damage_over_time")),
            float(ba) if ba is not None else None,
            float(bm) if bm is not None else None,
            hcat,
            amplifies_recovery(kind_str, hcat),
            get("amount_formula"),
            bool(get("requires_existing_shield")),
            bool(get("cast_while_disabled")),
            bool(get("cast_blocked_by_attacker_control")),
            str(get("cleanse_group") or ""),
            bool(get("requires_maw_lifeline_omnivamp")),
            index_of.get(str(sg_tgt), -1) if sg_tgt is not None else -1,
            float(sgt) if sgt is not None else None,
            max(0.0, float(get("requires_holder_health_ratio", 0.0) or 0.0)),
            max(0.0, float(get("requires_damage_free_seconds", 0.0) or 0.0)),
            bool(get("overheal_to_temporary_health")),
            max(0.0, float(get("temporary_health_duration", 0.0) or 0.0)),
            bool(get("overheal_to_shield")),
            max(0.0, float(get("overheal_shield_cap", 0.0) or 0.0)),
            max(0.0, float(get("overheal_shield_duration", 0.0) or 0.0)),
            int(dts) if dts is not None else NO_SLOT,
            bool(get("cleanse")),
            str(get("cleanse_item") or ""),
        )
    return family._make(
        (
            sk,
            time_value,
            phase,
            kind,
            subject_index,
            att_idx,
            aidx,
            -1,
            trig_slot,
            event,
            ev_slot,
            src_key,
            src_val,
            seq_val,
            amt_val,
            redir_flag,
            *[read(event, index_of) for read in _EVENT_READERS[family]],
        )
    )


def pair_resistance_baselines(result: Mapping[str, Any]) -> tuple[float | None, float | None]:
    baselines: list[float | None] = []
    for field in ("effective_armor", "effective_mr"):
        try:
            value = float(result[field])
        except (KeyError, TypeError, ValueError):
            baselines.append(None)
            continue
        baselines.append(value if math.isfinite(value) else None)
    return baselines[0], baselines[1]


def modifier_delivery_receipt(compilers: Iterable[WalkCompiler]) -> str | None:
    if not any(compiler.staged_modifier for compiler in compilers):
        return None
    if not any(compiler.unclassified_delivery for compiler in compilers):
        return None
    return "modifier_over_light_ledger"


def revive_candidate_actions(
    actions: Iterable[SurvivalAction], combatants: Iterable[CombatantFacts], next_aidx: int
) -> tuple[list[SurvivalAction], int]:
    combatant_list = list(combatants)
    candidates: list[SurvivalAction] = []
    aidx = next_aidx
    for actor_index, actor in enumerate(combatant_list):
        revive = armed_revive(actor.defenses)
        if revive is None:
            continue
        revive_amount, revive_delay, revive_source, revive_key = revive
        for action in actions:
            if action.subject != actor_index or action.kind not in DamageAction.kinds:
                continue
            if action.amount <= 0.0:
                continue
            candidate_time = float(action.time) + revive_delay
            candidate = {
                "time": candidate_time,
                "kind": "revive",
                "amount": revive_amount,
                "source": revive_source,
                "source_key": revive_key,
                "sequence": int(action.sequence or 0),
                "_revive_candidate": True,
                "attacker": actor.participant_id,
                "target": actor.participant_id,
            }
            candidates.append(
                StateAction(
                    sort_key=action_key(candidate_time, TransitionRank.DAMAGE, actor.participant_id, candidate),
                    time=candidate_time,
                    phase=TransitionRank.DAMAGE,
                    kind=ActionKind.REVIVE,
                    subject=actor_index,
                    attacker=-1,
                    aidx=aidx,
                    amount=revive_amount,
                    delay=revive_delay,
                    source=revive_source,
                    source_key=revive_key,
                    sequence=int(action.sequence or 0),
                )
            )
            aidx += 1
    return candidates, aidx


def _support_action(**fields: Any) -> SurvivalAction:
    record = FAMILY_OF[fields["kind"]]
    return record(**{name: value for name, value in fields.items() if name in record._fields})


class WalkCompiler:
    __slots__ = (
        "actions",
        "auto_strikes_into",
        "coverage",
        "damage_order",
        "next_aidx",
        "staged_modifier",
        "support_entries",
        "thorns_order",
        "unclassified_delivery",
    )

    def __init__(self, first_aidx: int = 0) -> None:
        self.actions: list[SurvivalAction] = []
        self.damage_order: dict[int, list[tuple[int, float]]] = defaultdict(list)
        self.thorns_order: dict[int, list[tuple[int, float]]] = defaultdict(list)
        self.support_entries: list[tuple[str, int, int, bool]] = []
        self.auto_strikes_into: dict[int, list[tuple[int, float, int, int]]] = defaultdict(list)
        self.coverage: list[dict[str, Any]] = []
        self.next_aidx = first_aidx
        self.unclassified_delivery = False
        self.staged_modifier = False

    def add_engine_result(self, fight: PairFight, slots: WalkSlots) -> None:
        self._compile_pair(fight, slots, view=None)

    def project_pair_view(self, fight: PairFight, view: PairView) -> None:
        self._compile_pair(fight, projection_only(), view=view)

    def _compile_pair(self, fight: PairFight, slots: WalkSlots, *, view: PairView | None) -> None:
        result = fight.result
        attacker_id = fight.attacker_id
        defender_id = fight.defender_id
        defender_index = fight.defender_index
        champion_wounds = fight.champion_wounds
        amps = fight.amps
        attacker_i = slots.attacker_i
        defender_i = slots.defender_i
        grievous_by_dtype = slots.grievous_by_dtype
        duration = slots.duration
        heal_dedup = slots.heal_dedup
        id_strings = slots.id_strings
        suppress_actor_wide_heals = slots.suppress_actor_wide_heals
        result_breakdown = _row_breakdown(result)
        previewed = pair_preview_sources(result_breakdown)
        dropped = dropped_pair_previews(result_breakdown)
        repriced = previewed - dropped
        if repriced and amps.holder is None:
            raise ValueError(
                f"{attacker_id} carries {len(repriced)} re-priced pair "
                "preview(s) and no resolved static holder amps; pricing them "
                "without the holder's own amplifiers would silently drop a "
                "term the pair engine applied"
            )
        staging = view is None
        if not staging:
            view.result = _without_pair_previews(result, result_breakdown, previewed)
            view.source_names = {
                source: {
                    "name": entry.get("name", source),
                    "total_damage": 0.0,
                    **({"targeting": dict(entry["targeting"])} if isinstance(entry.get("targeting"), Mapping) else {}),
                }
                for source, entry in result_breakdown.items()
                if isinstance(entry, Mapping) and source not in dropped
            }
        order_a, order_b = participant_order(attacker_id)
        slot_of = EVENT_SLOTS.slot
        actions_append = self.actions.append
        order_append = self.damage_order[attacker_i].append
        strikes_append = self.auto_strikes_into[defender_i].append
        damage_phase = ordering_slot(TransitionRank.DAMAGE)
        control_phase = ordering_slot(TransitionRank.DEBUFF_ARM)
        known_ids = len(id_strings)
        aidx = self.next_aidx
        baseline_armor, baseline_mr = pair_resistance_baselines(result)
        baseline_fields = {
            key: value
            for key, value in (("_baseline_effective_armor", baseline_armor), ("_baseline_effective_mr", baseline_mr))
            if value is not None
        }
        cast_timeline = _row_cast_timeline(result)
        if not isinstance(cast_timeline, list):
            cast_timeline = ()
        light = bool(result.get("damage_events_tuple"))
        heals = _row_self_heals(result)
        if light and heals:
            raise ValueError(
                f"{attacker_id} published a tuple damage ledger and "
                f"{len(heals)} self-heal(s); the light row shape carries no "
                "field the heal linkage reads, so those heals would compile "
                "to nothing"
            )
        if light and not staging:
            raise ValueError(
                f"{attacker_id} published a tuple damage ledger and was asked "
                "for the receipt projection; the light row shape carries none "
                "of the fields an enriched event publishes"
            )
        aidx_by_key: dict[tuple[str, float, int], int] | None = {} if heals else None
        aidx_by_source_time: dict[tuple[str, float], list[int]] = defaultdict(list)
        for index, row in enumerate(_row_damage_events(result)):
            if light:
                light_row = LightRow._make(row)
                key = light_row.sort_key
                time_value = key[0]
                sequence = key[3]
                source_key = light_row.source_key
            else:
                if "sequence" not in row:
                    raise ValueError(
                        f"{attacker_id} damage event {row.get('source_key')!r} "
                        "has no sequence; the walk's tie-break order would depend "
                        "on event-id numbering"
                    )
                time_value = row["time"]
                sequence = row["sequence"]
                source_key = row["source_key"]
            if source_key in dropped:
                continue
            if light:
                damage_type = light_row.damage_type
                wound_damage = damage = light_row.damage
                raw_formula = light_row.raw_formula
                raw_damage = light_row.raw_damage
                declaration = light_row.declared
                source = source_key
                is_ability = basic_attack = False
                immobilized = skillshot = area_damage = damage_over_time = False
                cc_kind = ""
                cc_duration = 0.0
                ability_instance = None
                cast_time = cast_time_for_event({"source_key": source_key, "time": time_value}, cast_timeline)
            else:
                damage_type = row["damage_type"]
                wound_damage = row["damage"]
                damage = max(0.0, wound_damage)
                raw_formula = row.get("raw_formula")
                raw_damage = optional_field(row, "raw_damage", float) or 0.0
                declaration = row.get("declared")
                source = str(row.get("source", source_key))
                is_ability = is_authored_ability_event(row)
                basic_attack = bool(row.get("basic_attack")) or source_key == "auto_attacks"
                immobilized = is_immobilizing_event(row) or bool(row.get("crowd_control"))
                cc_kind = optional_field(row, "cc_kind", str) or ""
                cc_duration = max(0.0, optional_field(row, "cc_duration", float) or 0.0)
                skillshot = bool(row.get("skillshot"))
                area_damage = bool(row.get("area_damage"))
                damage_over_time = bool(row.get("damage_over_time"))
                ability_instance = row.get("ability_instance")
                if ability_instance is None:
                    ability_instance = ability_instance_for_event(row, cast_timeline)
                cast_time = cast_time_for_event(row, cast_timeline)
                if cast_time is None:
                    cast_time = optional_field(row, "_stack_cast_time", float)
            if index < known_ids:
                event_id = id_strings[index]
            else:
                event_id = f"{attacker_id}:{defender_id}:{index}"
                id_strings.append(event_id)
                known_ids += 1
            live_formula = raw_formula if callable(raw_formula) and raw_damage > 0 else None
            grievous = grievous_by_dtype.get(damage_type)
            if staging and not light:
                damage_receipt = unrepresentable_damage_receipt(row)
                if damage_receipt is not None:
                    raise UncompilableActionError(receipt=damage_receipt, source=source)
            wound = champion_wound_tuple(champion_wounds, source_key, wound_damage) if champion_wounds else None
            live_amp = live_amp_for(amps.live, damage_type)
            declared = declared_packet_of(declaration, damage_type, source_key, amps.holder) if source_key in repriced else None
            sort_key = (time_value, damage_phase, sequence, order_a, order_b, defender_id, event_id, source)
            if staging:
                actions_append(
                    DamageAction(
                        sort_key=sort_key,
                        time=time_value,
                        kind=(
                            ActionKind.PLAIN_DAMAGE if live_formula is None and grievous is None and wound is None else ActionKind.DAMAGE
                        ),
                        subject=defender_i,
                        attacker=attacker_i,
                        aidx=aidx,
                        amount=damage,
                        damage_type=damage_type,
                        raw_formula=live_formula,
                        raw_damage=raw_damage,
                        grievous=grievous,
                        wound=wound,
                        source_key=source_key,
                        source=source,
                        event_slot=slot_of(event_id),
                        sequence=sequence,
                        live_amp=live_amp,
                        declared=declared,
                        is_ability=is_ability,
                        basic_attack=basic_attack,
                        baseline_effective_armor=baseline_armor,
                        baseline_effective_mr=baseline_mr,
                        immobilized=immobilized,
                        cc_kind=cc_kind,
                        cc_duration=cc_duration,
                        skillshot=skillshot,
                        damage_over_time=damage_over_time,
                        area_damage=area_damage,
                        ability_instance=ability_instance,
                        cast_time=cast_time,
                    )
                )
                if time_value <= duration:
                    order_append((aidx, time_value))
                if source_key == "auto_attacks" or basic_attack:
                    strikes_append((aidx, time_value, sequence, attacker_i))
            else:
                view.events.append(
                    _enriched_damage_event(
                        row,
                        attacker_id,
                        defender_id,
                        event_id,
                        is_ability=is_ability,
                        ability_instance=ability_instance,
                        cast_time=cast_time,
                        basic_attack=basic_attack,
                        wound=wound,
                        time_value=time_value,
                        source_row=result_breakdown.get(source_key),
                        baseline_fields=baseline_fields,
                        live_amp=live_amp,
                        declared=declared,
                        sort_key=sort_key,
                    )
                )
                view.event_id_by_aidx[aidx] = event_id
            if aidx_by_key is not None:
                time_key = trigger_time_key(time_value)
                aidx_by_key[(source_key, time_key, sequence)] = aidx
                aidx_by_source_time[(source_key, time_key)].append(aidx)
            aidx += 1
        for control_index, raw_event in enumerate(_row_control_events(result)):
            if "sequence" not in raw_event:
                raise ValueError(
                    f"{attacker_id} control event "
                    f"{raw_event.get('source_key')!r} has no sequence; the "
                    "walk's tie-break order would depend on event-id numbering"
                )
            instance = raw_event.get("application_id") or raw_event.get("cast_id") or ability_instance_for_event(raw_event, cast_timeline)
            event = {
                **raw_event,
                "attacker": attacker_id,
                "target": defender_id,
                "_event_id": f"{attacker_id}:{defender_id}:control:{control_index}",
                "is_ability": True,
                "ability_instance": instance,
                **baseline_fields,
            }
            control_cast_time = cast_time_for_event(event, cast_timeline)
            if control_cast_time is not None:
                event["_cast_time"] = control_cast_time
            time_value = optional_field(event, "time", float) or 0.0
            event["_sk"] = (
                time_value,
                control_phase,
                event_sequence(event),
                order_a,
                order_b,
                defender_id,
                event["_event_id"],
                str(event.get("source", optional_field(event, "source_key", str) or "")),
            )
            if staging:
                actions_append(
                    action_from_event(
                        event, TransitionRank.DEBUFF_ARM, defender_i, {attacker_id: attacker_i}, subject_id=defender_id, aidx=aidx
                    )
                )
                if time_value <= duration:
                    order_append((aidx, time_value))
            else:
                view.events.append(event)
            aidx += 1
        self.unclassified_delivery = self.unclassified_delivery or light
        self.next_aidx = aidx
        for heal_index, event in enumerate(heals):
            if staging:
                heal_receipt = unrepresentable_heal_receipt(event)
                if heal_receipt is not None:
                    raise UncompilableActionError(receipt=heal_receipt, source=healed_source(event))
            trigger = aidx_by_key.get(heal_trigger_key(event), -1)
            if trigger < 0:
                candidates = aidx_by_source_time.get(
                    (
                        optional_field(event, "_trigger_source", str) or "",
                        trigger_time_key(optional_field(event, "_trigger_time", float) or 0.0),
                    ),
                    [],
                )
                if len(candidates) == 1:
                    trigger = candidates[0]
            if staging and event.get("actor_wide"):
                if "_trigger_source" in event:
                    raise UncompilableActionError(receipt="actor_wide_heal_trigger_link", source=healed_source(event))
                if suppress_actor_wide_heals:
                    continue
                dedup_key = (healed_source(event), healed_time(event))
                amount = max(0.0, healed_amount(event))
                kept = heal_dedup.get(dedup_key)
                if kept is not None:
                    if kept != amount:
                        raise UncompilableActionError(receipt="actor_wide_heal_copies_disagree", source=healed_source(event))
                    continue
                heal_dedup[dedup_key] = amount
            aidx = self.next_aidx
            self.next_aidx += 1
            time_value = healed_time(event)
            amount = max(0.0, healed_amount(event))
            later_amount = event.get("_later_target_amount")
            if defender_index > 0 and later_amount is not None:
                amount = max(0.0, float(later_amount))
            raw_heal_id = event.get("_event_id") or (f"{attacker_id}:heal:{heal_index}")
            heal_event_id = f"{raw_heal_id}:{defender_id}"
            heal_sort_key = (
                time_value,
                ordering_slot(TransitionRank.RECOVERY),
                event_sequence(event),
                order_a,
                order_b,
                attacker_id,
                heal_event_id,
                healed_source(event),
            )
            if not staging:
                enriched_heal = {**event, "attacker": attacker_id, "_event_id": heal_event_id}
                if defender_index > 0 and later_amount is not None:
                    enriched_heal["amount"] = amount
                trigger_id = view.event_id_by_aidx.get(trigger)
                if trigger_id is not None:
                    enriched_heal["_trigger_event_id"] = trigger_id
                if "_trigger_source" in event:
                    enriched_heal["trigger_target"] = defender_id
                enriched_heal["_sk"] = heal_sort_key
                view.heals.append(enriched_heal)
                continue
            actions_append(
                HealAction(
                    sort_key=heal_sort_key,
                    time=time_value,
                    phase=TransitionRank.RECOVERY,
                    kind=ActionKind.HEAL,
                    subject=attacker_i,
                    attacker=attacker_i,
                    trigger=trigger,
                    aidx=aidx,
                    amount=amount,
                    amount_formula=event.get("amount_formula"),
                    healing_category=healed_category(event) or "",
                    amplified_recovery=amplifies_recovery(optional_field(event, "kind", str) or "", healed_category(event) or ""),
                    temporary_health_duration=(
                        max(0.0, optional_field(event, "temporary_health_duration", float) or 0.0)
                        if event.get("overheal_to_temporary_health")
                        else 0.0
                    ),
                    overheal_to_temporary_health=bool(event.get("overheal_to_temporary_health")),
                    source_key=optional_field(event, "source_key", str) or "",
                    source=healed_source(event),
                    event_slot=slot_of(heal_event_id),
                    sequence=event.get("sequence"),
                    cast_while_disabled=bool(event.get("cast_while_disabled")),
                    cleanse=bool(event.get("cleanse")),
                    cleanse_item=optional_field(event, "cleanse_item", str) or "",
                )
            )
        self.coverage.append(_row_timeline_coverage(result))

    def add_support_templates(self, templates: Iterable[Mapping[str, Any]], attacker_i: int, index_of: Mapping[str, int]) -> None:
        for template in templates:
            target_id = str(template["target"])
            subject_i = index_of[target_id]
            kind = optional_field(template, "kind", str) or ""
            source = optional_field(template, "source", str) or ""
            template_receipt = unrepresentable_template_receipt(template)
            if template_receipt is not None:
                raise UncompilableActionError(receipt=template_receipt, source=source)
            if template.get("_trigger_event_id") is not None:
                raise UncompilableActionError(receipt="support_trigger_link", source=source)
            if kind == ActionKind.DAMAGE_MODIFIER.value:
                self._add_damage_modifier(template, attacker_i, subject_i, index_of)
                continue
            priority = support_transition_rank(template)
            aidx = self.next_aidx
            self.next_aidx += 1
            time_value = optional_field(template, "time", float) or 0.0
            category = optional_field(template, "healing_category", str) or ""
            self.actions.append(
                _support_action(
                    sort_key=action_key(time_value, priority, target_id, template),
                    time=time_value,
                    phase=priority,
                    kind=classify_event_kind(template, priority),
                    subject=subject_i,
                    attacker=attacker_i,
                    aidx=aidx,
                    amount=max(0.0, optional_field(template, "amount", float) or 0.0),
                    healing_category=category,
                    amplified_recovery=amplifies_recovery(kind, category),
                    source_key=optional_field(template, "source_key", str) or "",
                    source=source,
                    event_slot=EVENT_SLOTS.slot(optional_field(template, "_event_id", str) or ""),
                    sequence=template.get("sequence"),
                    duration=max(0.0, optional_field(template, "duration", float) or 0.0),
                    duration_set="duration" in template,
                    shield_pool=optional_field(template, "shield_pool", str) or "",
                    crowd_control_immunity_while_shield=bool(template.get("crowd_control_immunity_while_shield")),
                    crowd_control_immunity_source=(optional_field(template, "crowd_control_immunity_source", str) or ""),
                    requires_holder_health_ratio=max(0.0, optional_field(template, "requires_holder_health_ratio", float) or 0.0),
                    requires_existing_shield=bool(template.get("requires_existing_shield")),
                    requires_maw_lifeline_omnivamp=bool(template.get("requires_maw_lifeline_omnivamp")),
                    overheal_to_temporary_health=bool(template.get("overheal_to_temporary_health")),
                    temporary_health_duration=max(0.0, optional_field(template, "temporary_health_duration", float) or 0.0),
                    cleanse=bool(template.get("cleanse")),
                    cleanse_item=optional_field(template, "cleanse_item", str) or "",
                    cleanse_group=optional_field(template, "cleanse_group", str) or "",
                    utility_kind=kind if kind in UTILITY_KINDS else "",
                    cast_blocked_by_attacker_control=bool(template.get("cast_blocked_by_attacker_control")),
                )
            )
            self.support_entries.append((target_id, attacker_i, aidx, kind == "heal"))

    def _add_damage_modifier(self, template: Mapping[str, Any], attacker_i: int, subject_i: int, index_of: Mapping[str, int]) -> None:
        source = optional_field(template, "source", str) or ""
        declared = arming_stacking().get(source)
        if declared is not None and declared[1] is HolderStacking.IDEMPOTENT_AURA:
            raise UncompilableActionError(receipt=f"modifier_aura_arming={source}", source=source)
        priority = support_transition_rank(template)
        aidx = self.next_aidx
        self.next_aidx += 1
        target_id = str(template["target"])
        time_value = optional_field(template, "time", float) or 0.0
        self.actions.append(
            ModifierAction(
                sort_key=action_key(time_value, priority, target_id, template),
                time=time_value,
                phase=priority,
                kind=ActionKind.DAMAGE_MODIFIER,
                subject=subject_i,
                attacker=attacker_i,
                aidx=aidx,
                amount=max(0.0, optional_field(template, "amount", float) or 0.0),
                duration=max(0.0, optional_field(template, "duration", float) or 0.0),
                persistent=bool(template.get("persistent")),
                multiplier=optional_field(template, "multiplier", float) or 1.0,
                damage_reduction=bool(template.get("damage_reduction")),
                next_event_only=bool(template.get("next_event_only")),
                all_sources=bool(template.get("all_sources")),
                source_participant=(optional_field(template, "source_participant", str) or ""),
                armor_reduction_percent=(optional_field(template, "armor_reduction_percent", float) or 0.0),
                mr_reduction_percent=(optional_field(template, "mr_reduction_percent", float) or 0.0),
                armor_reduction_flat=(optional_field(template, "armor_reduction_flat", float) or 0.0),
                mr_reduction_flat=(optional_field(template, "mr_reduction_flat", float) or 0.0),
                resistance_type=optional_field(template, "resistance_type", str) or "",
                holder=index_of.get(optional_field(template, "owner", str) or "", -1),
                damage_classes=declared_class_set(template.get("damage_classes"), DamageClass),
                attack_classes=declared_class_set(template.get("attack_classes"), AttackClass),
                source_key=optional_field(template, "source_key", str) or "",
                source=source,
                event_slot=EVENT_SLOTS.slot(optional_field(template, "_event_id", str) or ""),
                sequence=template.get("sequence"),
            )
        )
        self.support_entries.append((target_id, attacker_i, aidx, False))
        self.staged_modifier = True

    def add_thorns(
        self,
        holder: CombatantFacts,
        holder_i: int,
        strikes: Iterable[tuple[int, float, int, CombatantFacts, int]],
        profiles: tuple[ThornsEffect, ...],
        *,
        grievous_by_dtype: Mapping[str, Any],
        duration: float,
        id_namespace: str,
    ) -> None:
        actions = self.actions
        order = self.thorns_order[holder_i]
        holder_order = participant_order(holder.participant_id)
        return_damage: dict[tuple[str, int], float] = {}
        for index, (strike_aidx, strike_time, strike_sequence, striker, striker_i) in enumerate(strikes):
            for profile in profiles:
                damage_key = (profile.item_name, striker_i)
                damage = return_damage.get(damage_key)
                if damage is None:
                    damage = thorns_return_damage(profile, holder, striker)
                    return_damage[damage_key] = damage
                aidx = self.next_aidx
                self.next_aidx += 1
                sort_key = (
                    strike_time,
                    ordering_slot(TransitionRank.REACTIVE),
                    strike_sequence,
                    *holder_order,
                    striker.participant_id,
                    (f"{holder.participant_id}:{striker.participant_id}" f":thorns:{profile.item_name}:{id_namespace}{index}"),
                    f"{profile.item_name} (Thorns)",
                )
                actions.append(
                    DamageAction(
                        sort_key=sort_key,
                        time=strike_time,
                        phase=TransitionRank.REACTIVE,
                        kind=ActionKind.DAMAGE,
                        subject=striker_i,
                        attacker=holder_i,
                        trigger=strike_aidx,
                        aidx=aidx,
                        amount=max(0.0, damage),
                        damage_type=profile.damage_type,
                        grievous=grievous_by_dtype.get(profile.damage_type),
                        wound=((profile.grievous_duration, f"{profile.item_name} · Thorns") if profile.grievous_duration > 0 else None),
                        reactive=True,
                        source_key=f"thorns_{profile.item_name}",
                        source=f"{profile.item_name} (Thorns)",
                        event_slot=EVENT_SLOTS.slot(sort_key[6]),
                        sequence=strike_sequence,
                    )
                )
                if strike_time <= duration:
                    order.append((aidx, strike_time))


class TargetMitigation(NamedTuple):
    factor: float
    effective_resistance: float | None


KNIGHTS_VOW_ROUTER = "knights_vow.sacrifice"


def knights_vow_target_factor(
    *, damage_type: str, basic_attack: bool, damage_over_time: bool, source: Any, target: Any, raw_amount: float
) -> TargetMitigation | None:
    damage_class = DamageClass.named(damage_type)
    if damage_class is None:
        return None
    if not damage_class.is_mitigable:
        return TargetMitigation(1.0, None)
    if damage_class is DamageClass.PHYSICAL:
        effective = apply_armor_penetration(
            _stat(target.stats, "armor"),
            _stat(source.stats, "flat_armor_penetration"),
            _stat(source.stats, "armor_penetration_percent") / 100.0,
            _stat(source.stats, "armor_penetration_bonus_percent") / 100.0,
            bonus_armor=_stat(target.stats, "bonus_armor"),
        )
    else:
        effective = apply_magic_penetration(
            _stat(target.stats, "magic_resistance"),
            _stat(source.stats, "magic_penetration_flat"),
            _stat(source.stats, "magic_penetration_percent") / 100.0,
        )
    factor = apply_resistance(1.0, effective)
    if not math.isfinite(factor) or factor < 0.0:
        return None
    defenses = target.defenses
    if basic_attack:
        factor *= max(0.0, float(defenses.basic_damage_multiplier))
        flat = max(0.0, float(defenses.basic_damage_flat_reduction))
        cap = max(0.0, float(defenses.basic_damage_flat_reduction_cap))
        if flat > 0.0 and cap > 0.0:
            mitigated = raw_amount * factor
            factor = max(0.0, (mitigated - min(flat, mitigated * cap)) / raw_amount)
    flat = max(
        0.0, float((defenses.champion_dot_damage_flat_reduction if damage_over_time else defenses.champion_damage_flat_reduction) or 0.0)
    )
    if flat > 0.0:
        mitigated = raw_amount * factor
        factor = max(0.0, (mitigated - min(flat, mitigated)) / raw_amount)
    return TargetMitigation(factor, effective)


def routed_declaration(declared: Any, share: float) -> Any:
    if declared is None:
        return None
    return route_declared_packet(declared, RoutingProvenance(KNIGHTS_VOW_ROUTER, share))


def _tether_indexes(tether: Mapping[str, Any], combatants: Sequence[Any]) -> tuple[str, int, str, int] | None:
    if tether["within_range"] <= 0.0 or tether["holder_health_ready"] <= 0.0:
        return None
    holder_id = str(tether["holder"].participant_id)
    target_id = str(tether["target"].participant_id)
    holder_i = next((i for i, c in enumerate(combatants) if c.participant_id == holder_id), -1)
    target_i = next((i for i, c in enumerate(combatants) if c.participant_id == target_id), -1)
    if holder_i < 0 or target_i < 0:
        return None
    return holder_id, holder_i, target_id, target_i


def stage_knights_vow_redirect_actions(
    compiler: WalkCompiler,
    combatants: Sequence[Any],
    tether: Mapping[str, Any],
    redirect_children: MutableMapping[int, SurvivalAction],
    *,
    next_aidx: int,
) -> int:
    indexes = _tether_indexes(tether, combatants)
    if indexes is None:
        return next_aidx
    holder_id, holder_i, target_id, target_i = indexes
    target = tether["target"]
    holder = tether["holder"]
    fraction = max(0.0, min(1.0, float(tether["redirect_fraction"])))
    threshold = float(tether["threshold"])
    aidx = next_aidx
    rebuilt: list[SurvivalAction] = []
    for action in compiler.actions:
        if (
            action.subject != target_i
            or action.kind not in DamageAction.kinds
            or action.amount <= 0.0
            or action.deferred
            or action.redirected
        ):
            rebuilt.append(action)
            continue
        damage_class = DamageClass.named(str(action.damage_type))
        if damage_class is None or not damage_class.is_mitigable:
            rebuilt.append(action)
            continue
        source = combatants[action.attacker] if 0 <= action.attacker < len(combatants) else None
        if source is None or str(source.participant_id) == target_id:
            rebuilt.append(action)
            continue
        if action.declared is not None and action.declared.routing is not None:
            rebuilt.append(action)
            continue
        original_amount = max(0.0, float(action.amount))
        raw_amount: float | None = None
        try:
            candidate = float(action.raw_damage or 0.0)
        except (TypeError, ValueError):
            candidate = 0.0
        if candidate > 0.0 and math.isfinite(candidate):
            raw_amount = candidate
        else:
            baseline = damage_class.resistance_term(armor=action.baseline_effective_armor, magic_resistance=action.baseline_effective_mr)
            if baseline is not None:
                try:
                    raw_amount = original_amount / rust_kernel.resist_multiplier(float(baseline))
                except (TypeError, ValueError, ZeroDivisionError):
                    raw_amount = None
        if raw_amount is None or not math.isfinite(raw_amount):
            rebuilt.append(action)
            continue
        split = {
            "damage_type": str(action.damage_type),
            "basic_attack": bool(action.basic_attack),
            "damage_over_time": bool(action.damage_over_time),
            "source": source,
            "raw_amount": raw_amount,
        }
        protected_share = knights_vow_target_factor(target=target, **split)
        holder_share = knights_vow_target_factor(target=holder, **split)
        if protected_share is None or holder_share is None:
            rebuilt.append(action)
            continue
        direct_amount = max(0.0, raw_amount * (1.0 - fraction) * protected_share.factor)
        redirected_amount = max(0.0, raw_amount * fraction * holder_share.factor)
        parent = action._replace(
            amount=direct_amount,
            declared=routed_declaration(action.declared, 1.0 - fraction),
            redirect_original_damage=original_amount,
            redirect_holder_health_ratio=threshold,
        )
        holder_resistance = holder_share.effective_resistance
        child_text = f"{EVENT_SLOTS.text(action.event_slot)}:redirect"
        child = DamageAction(
            sort_key=action_key(
                float(action.time), TransitionRank.REACTIVE, holder_id, {"attacker": str(source.participant_id), "_event_id": child_text}
            ),
            time=float(action.time),
            phase=TransitionRank.REACTIVE,
            kind=ActionKind.REDIRECT,
            subject=holder_i,
            attacker=action.attacker,
            aidx=aidx,
            amount=redirected_amount,
            damage_type=action.damage_type,
            raw_damage=raw_amount * fraction,
            source_key=action.source_key,
            source=action.source,
            event_slot=EVENT_SLOTS.slot(child_text),
            sequence=action.sequence,
            trigger=action.aidx,
            trigger_slot=action.event_slot,
            redirected=True,
            redirect_holder_health_ratio=threshold,
            redirect_original_damage=original_amount,
            cc_kind=action.cc_kind,
            cc_duration=action.cc_duration,
            immobilized=action.immobilized,
            skillshot=action.skillshot,
            damage_over_time=action.damage_over_time,
            basic_attack=action.basic_attack,
            baseline_effective_armor=(holder_resistance if damage_class is DamageClass.PHYSICAL else action.baseline_effective_armor),
            baseline_effective_mr=(holder_resistance if damage_class is DamageClass.MAGIC else action.baseline_effective_mr),
            declared=routed_declaration(action.declared, fraction),
            is_ability=action.is_ability,
            ability_instance=action.ability_instance,
            cast_time=action.cast_time,
            area_damage=action.area_damage,
        )
        aidx += 1
        if action.event_slot != NO_SLOT:
            redirect_children[action.event_slot] = child
        rebuilt.append(parent)
        rebuilt.append(child)
        compiler.damage_order[action.attacker].append((child.aidx, float(action.time)))
    compiler.actions = rebuilt
    return aidx


def stage_knights_vow_heals(compiler: WalkCompiler, combatants: Sequence[Any], tether: Mapping[str, Any], next_aidx: int) -> int:
    indexes = _tether_indexes(tether, combatants)
    if indexes is None:
        return next_aidx
    holder_id, holder_i, _, target_i = indexes
    heal_fraction = max(0.0, float(tether["heal_fraction"]))
    threshold = float(tether["threshold"])
    aidx = next_aidx
    appended: list[SurvivalAction] = []
    for action in compiler.actions:
        if (
            action.attacker != target_i
            or action.kind not in DamageAction.kinds
            or action.amount <= 0.0
            or str(action.damage_type) not in {"physical", "magic", "true"}
        ):
            continue
        heal_amount = max(0.0, float(action.amount)) * heal_fraction
        if heal_amount <= 0.0:
            continue
        heal_text = f"{EVENT_SLOTS.text(action.event_slot)}:kv_heal"
        appended.append(
            HealAction(
                sort_key=action_key(
                    float(action.time), TransitionRank.RECOVERY, holder_id, {"attacker": holder_id, "_event_id": heal_text}
                ),
                time=float(action.time),
                phase=TransitionRank.RECOVERY,
                kind=ActionKind.HEAL,
                subject=holder_i,
                attacker=holder_i,
                aidx=aidx,
                amount=heal_amount,
                healing_category="knights_vow",
                source_key="Knight's Vow — Sacrifice",
                source="Knight's Vow — Sacrifice",
                event_slot=EVENT_SLOTS.slot(heal_text),
                sequence=action.sequence,
                requires_holder_health_ratio=threshold,
            )
        )
        aidx += 1
    if appended:
        compiler.actions.extend(appended)
        compiler.actions.sort(key=itemgetter(0))
        for heal in appended:
            compiler.support_entries.append((holder_id, holder_i, heal.aidx, True))
    return aidx


def grey_health_heal_action(heal_time: float, source: str, amount: float, index: int, *, aidx: int) -> SurvivalAction:
    event_id = f"main:grey:{source}:{index}"
    return HealAction(
        sort_key=action_key(
            float(heal_time), TransitionRank.RECOVERY, "main", {"attacker": "main", "_event_id": event_id, "source": source}
        ),
        time=float(heal_time),
        phase=TransitionRank.RECOVERY,
        kind=ActionKind.HEAL,
        subject=0,
        attacker=0,
        aidx=aidx,
        amount=float(amount),
        source_key=str(source),
        source=str(source),
        event_slot=EVENT_SLOTS.slot(event_id),
    )


def grey_health_shield_action(grant_time: float, source: str, amount: float, duration: float, *, index: int, aidx: int) -> SurvivalAction:
    event_id = f"main:grey:{source}:shield:{index}"
    return BarrierAction(
        sort_key=action_key(
            float(grant_time), TransitionRank.LATE_BARRIER, "main", {"attacker": "main", "_event_id": event_id, "source": source}
        ),
        time=float(grant_time),
        phase=TransitionRank.LATE_BARRIER,
        kind=ActionKind.SHIELD,
        subject=0,
        attacker=0,
        aidx=aidx,
        amount=float(amount),
        source_key=str(source),
        source=str(source),
        event_slot=EVENT_SLOTS.slot(event_id),
        duration=float(duration),
    )


__all__ = [
    "PairView",
    "WalkCompiler",
    "ability_instance_for_event",
    "action_from_event",
    "grey_health_heal_action",
    "grey_health_shield_action",
    "is_authored_ability_event",
    "modifier_delivery_receipt",
    "pair_resistance_baselines",
    "pair_view",
    "revive_candidate_actions",
]
