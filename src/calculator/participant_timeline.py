from __future__ import annotations

import math
from collections import defaultdict
from collections.abc import Iterable, Mapping, MutableMapping, Sequence
from dataclasses import dataclass, replace
from operator import itemgetter
from typing import Any, NamedTuple

from . import rune_effects
from .ability_spec import AttackClass, DamageClass
from .ally_packet_recipient import RETARGETABLE_SCOPES, repriced_for_recipient
from .attack_windows import AttackSpeedWindow
from .binary_roots import data_value_at_rank, spell_object
from .breakdown_row import (
    breakdown_champion,
    breakdown_participant_id,
    breakdown_sources,
    breakdown_team,
    breakdown_total_damage,
    survival_effective_health,
    survival_healing_received,
    survival_healing_reduced,
    survival_health_damage,
    survival_shield_absorbed,
    survival_support_shield_received,
)
from .capabilities import SUPPORT_TARGET_RESOLUTION_SCOPES
from .cast_event_row import cast_ordinal as _row_cast_ordinal
from .cast_event_row import cast_slot as _row_cast_slot
from .cast_event_row import cast_time as _row_cast_time
from .champion_loadout import ResolvedLoadout
from .champions.lulu_events import derive_lulu_support_events
from .combat_events import certified_recipients
from .composed_event_row import row_attacker, row_damage, row_damage_type, row_sequence, row_source_key, row_target, row_time
from .defensive_effects import armed_revive
from .fight_params import FightParams
from .fight_result_row import (
    result_breakdown,
    result_cast_timeline,
    result_damage_events,
    result_keystone,
    result_keystone_state_events,
    result_self_healing_events,
    result_self_state_events,
    result_timeline_coverage,
    result_total_damage,
)
from .heal_event_row import healed_time
from .healing import GREY_HEALTH_RULE_CHAMPIONS
from .healing_reduction import champion_grievous_wound_sources, healing_reduction_profiles
from .interaction_atoms import rank_for
from .interpreters import uncompilable_item_receipt
from .interpreters.ally_packet import resolve_slots as _resolve_ally_packet_slots
from .interpreters.damage_routing import walk_deferral, walk_execution, walk_venom
from .interpreters.part_amp import StaticHolderAmps, resolve_static_holder_amps
from .interpreters.reactive import thorns_effects
from .interpreters.stat_derivation import declared_stat_derivations
from .interpreters.sustain import SustainSlot
from .interpreters.sustain import walk_slot as _sustain_walk_slot
from .item_behavior import (
    AllyProducer,
    BelowHalfHealingRule,
    FightFacts,
    PacketKind,
    RegenerationRule,
    ThresholdRegenRule,
    is_denial_receipt,
)
from .item_effects import ThornsEffect, actualizer_active_seconds
from .item_support_effects import derive_item_support_effects, schedule_knights_vow
from .pipeline import run_fight
from .program import route as program_route

from .program.amp import AmpRiders, ArmingLedger, LiveAmpRider, live_amp_riders
from .program.build import ParamPatch, roster_program
from .program.capability import arming_stacking, dropped_pair_previews
from .program.compile import (
    PairFight,
    PairView,
    WalkCompiler,
    WalkSlots,
    ability_instance_for_event,
    action_from_event,
    grey_health_heal_action,
    grey_health_shield_action,
    is_authored_ability_event,
    knights_vow_target_factor,
    modifier_delivery_receipt,
    pair_view,
    revive_candidate_actions,
    routed_declaration,
    stage_knights_vow_heals,
    stage_knights_vow_redirect_actions,
)
from .program.dependency import CrossPassDependency, PassRequest, incomplete_dependency, run_passes
from .program.identity import MechanicId, PIdx
from .program.rung import CompiledFast, CompiledFull, FallbackScope, ReceiptWalk, SearchPoisoned, counter_entry, gate_rung
from .program.views import breakdown as _breakdown_view
from .program.views import score as _score_view
from .program.views import survival as _survival_view
from .program.views.leaf import DISCARD, LeafWriter
from .program.walk import AttackerOutcome, WalkResult, walk
from . import rust_kernel
from .roster_composition import (
    ActorRequest,
    Combatant,
    actor_params_with_resource_restores,
    defensive_signature,
    from_loadout,
    main_combatant,
    mana_spent_heal_slot,
    target_overrides,
    target_params,
)
from .roster_composition import actor_params as _actor_params
from .roster_composition import coalesce_darius_q_heals as _coalesce_darius_q_heals
from .roster_composition import resource_restores as _declared_resource_restores
from .starting_defenses import StartingDefenses
from .state_lifecycle import TriggerGate
from .support_effects import derive_ally_effects
from .support_event_view import resolve_knights_vow_tether
from .survival import (
    EVENT_SLOTS,
    SUPPORT_RANK_KEY,
    PlatingWindow,
    ReceiptLedger,
    RegenerationWindow,
    ScoreLedger,
    SurvivalAction,
    TransitionContext,
    TransitionRank,
    UncompilableActionError,
    accumulate_damage_totals,
    accumulate_support_values,
    action_key,
    build_states,
    coalesce_darius_q_heals,
    support_transition_rank,
    thorns_return_damage,
)
from .survival import resolve_grievous as _grievous_pack
from .timeline.grey_health import _apply_grey_health, _grey_action_records, _grey_health_receipts
from .timeline.receipt import _compose_receipt
from .timeline.records import GreySubject, Ledgers, PairCacheKey, Roster, TimelineScene, Walked
from .timeline.utility import _utility_outcome_receipt
from .timeline_coverage import combine_timeline_coverages
from .trigger_stream import TriggerKind, enriched_view_items, event_triggers, holders_in, is_immobilizing_event
from .work_counters import WorkCounterSink, record_rung

_WalkCompiler = WalkCompiler

_CONTEXT_POISONED_RECEIPT = "context_marked_uncompilable"
_GATE_REFUSAL_RECEIPT = (
    "the request shape excludes the compiled panel walk: no roster, receipt " "mode, Enemy Hits disabled, or a cross-pass patch"
)


def _pair_run_fight(
    work_counters: WorkCounterSink | None,
    champion_data: Mapping[str, Any],
    level: int,
    items: list[dict[str, Any]],
    *,
    params: FightParams,
    **kwargs: Any,
) -> dict[str, Any]:
    if work_counters is not None:
        work_counters.pair_run_fight_calls += 1
    return run_fight(champion_data, level, items, replace(params, roster_composed=True), **kwargs)


_UNPATCHED_RESTORES: tuple[tuple[float, float], ...] = ()

_RESOURCE_RESTORES = "resource_restores"
_ALLY_STAT_BUFFS = "ally_stat_buffs"
_COUPLED_STAT_BUFF_PRODUCERS = frozenset({AllyProducer.SANCTIFY, AllyProducer.RAPIDS, AllyProducer.FANFARE})
_ALLY_STAT_BUFF_DEPENDENCY = CrossPassDependency(mechanic=MechanicId("ally_stat_buffs"), max_passes=2, reads=_ALLY_STAT_BUFFS)


def _has_coupled_stat_buff_producer(
    items: Sequence[Mapping[str, Any]], enemies: Sequence[ResolvedLoadout], allies: Sequence[ResolvedLoadout]
) -> bool:
    for build in (items, *(loadout.item_data for loadout in (*enemies, *allies))):
        by_name = {str(item.get("name", "")): item for item in build if item.get("name")}
        if not by_name:
            continue
        slots = _resolve_ally_packet_slots(by_name)
        if any(producer in slots for producer in _COUPLED_STAT_BUFF_PRODUCERS):
            return True
    return False


def _cross_pass_dependency(slot: SustainSlot) -> CrossPassDependency:
    return CrossPassDependency(mechanic=MechanicId(slot.rule.mechanic_id), max_passes=2, reads=_RESOURCE_RESTORES)


def _cross_pass_dependencies(
    items: Sequence[Mapping[str, Any]], enemies: Sequence[ResolvedLoadout], allies: Sequence[ResolvedLoadout]
) -> tuple[CrossPassDependency, ...]:
    builds = [items, *(loadout.item_data for loadout in (*enemies, *allies))]
    slots = [slot for build in builds if (slot := mana_spent_heal_slot(build)) is not None]
    deps = list(dict.fromkeys(_cross_pass_dependency(slot) for slot in slots))
    if (enemies or allies) and _has_coupled_stat_buff_producer(items, enemies, allies):
        deps.append(_ALLY_STAT_BUFF_DEPENDENCY)
    return tuple(deps)


def _compiled_lane_is_open(request: Composition, patch: ParamPatch | None) -> bool:
    return bool(
        patch is None
        and request.search_context is not None
        and request.search_context.compiled_walk_enabled
        and not request.include_receipt
        and request.pair_result_cache is not None
        and request.enemies
        and request.params.enemies_attack
    )


def _pair_cache_key(
    attacker_id: str,
    defender_id: str,
    defensive: tuple[float | str, ...],
    restores: tuple[tuple[float, float], ...],
    ally_stat_bonuses: tuple[tuple[str, float], ...] = (),
) -> PairCacheKey:
    return (attacker_id, defender_id, defensive, restores, ally_stat_bonuses)


def _stamp_ability_instances(result: MutableMapping[str, Any]) -> None:
    cast_timeline = result_cast_timeline(result)
    for event in result_damage_events(result):
        if not isinstance(event, MutableMapping):
            continue
        if "ability_instance" not in event:
            instance = ability_instance_for_event(event, cast_timeline)
            if instance is not None:
                event["ability_instance"] = instance
        event.setdefault("is_ability", is_authored_ability_event(event))
        if row_source_key(event) == "auto_attacks":
            event["basic_attack"] = True


def _holder_amps_of(attacker: Combatant, defender: Combatant, params: FightParams) -> StaticHolderAmps:
    return resolve_static_holder_amps(
        list(attacker.items),
        holder_stats=attacker.stats,
        ability_amp_armed=(
            params.include_actives
            and actualizer_active_seconds(attacker.items, params.item_options, fight_duration_seconds=params.fight_duration_seconds) > 0.0
        ),
        facts=FightFacts(
            level=attacker.level,
            fight_duration_seconds=params.fight_duration_seconds,
            target_bonus_health=max(0.0, float(defender.stats.get("bonus_health", 0.0))),
            holder_is_melee=bool(attacker.stats.get("is_melee")),
        ),
    )


def _live_amps_of(attacker: Combatant, defender: Combatant, params: FightParams) -> tuple[LiveAmpRider, ...]:
    return live_amp_riders(
        [str(item.get("name", "")) for item in attacker.items],
        facts=FightFacts(
            level=attacker.level,
            fight_duration_seconds=params.fight_duration_seconds,
            target_bonus_health=max(0.0, float(defender.stats.get("bonus_health", 0.0))),
            holder_is_melee=bool(attacker.stats.get("is_melee")),
        ),
    )


def _regeneration_windows(combatants: Sequence[Combatant]) -> tuple[RegenerationWindow | None, ...]:
    windows: list[RegenerationWindow | None] = []
    for combatant in combatants:
        slot = _sustain_walk_slot(sorted({str(item.get("name", "")) for item in combatant.items}), RegenerationRule)
        rune = _one_rune_walk_effect(combatant, rune_effects.RuneRegenerationEffect)
        if slot is None and rune is None:
            windows.append(None)
            continue
        windows.append(
            RegenerationWindow(
                owner="" if slot is None else slot.owner,
                total_melee=0.0 if slot is None else slot.value("total_melee"),
                total_reduced=0.0 if slot is None else slot.value("total_reduced"),
                duration=0.0 if slot is None else slot.value("duration"),
                missing_health_cap=(0.0 if slot is None else slot.value("missing_health_cap")),
                tick_interval=0.0 if slot is None else slot.value("tick_interval"),
                rune_owner="" if rune is None else rune.source,
                rune_missing_health_ratio=(0.0 if rune is None else rune.missing_health_ratio),
                rune_duration=0.0 if rune is None else rune.duration_seconds,
            )
        )
    return tuple(windows)


def _plating_windows(combatants: Sequence[Combatant]) -> tuple[PlatingWindow | None, ...]:
    windows: list[PlatingWindow | None] = []
    for combatant in combatants:
        plating = _one_rune_walk_effect(combatant, rune_effects.RunePlatingEffect)
        windows.append(
            None
            if plating is None
            else PlatingWindow(
                owner=plating.source,
                flat=rune_effects.at_level(plating.flat_by_level, combatant.level),
                hits=plating.hits,
                window=plating.window_seconds,
                cooldown=plating.cooldown_seconds,
            )
        )
    return tuple(windows)


def _one_rune_walk_effect(combatant: Combatant, kind: type) -> Any | None:
    page = combatant.request.rune_page
    if page is None:
        return None
    declared = [effect for effect in rune_effects.resolve_rune_page(page) if isinstance(effect, kind)]
    if len(declared) > 1:
        raise ValueError(
            f"{combatant.participant_id} declares {len(declared)} "
            f"{kind.__name__} windows "
            f"({', '.join(effect.rune_name for effect in declared)}); the "
            "walk lane holds one per participant"
        )
    return declared[0] if declared else None


def _below_half_healing_bonuses(combatants: Sequence[Combatant]) -> tuple[float, ...]:
    return tuple(
        0.0 if slot is None else slot.value("bonus")
        for slot in (
            _sustain_walk_slot(sorted({str(item.get("name", "")) for item in combatant.items}), BelowHalfHealingRule)
            for combatant in combatants
        )
    )


def _warmog_heart_tick_events(combatant: Combatant, duration: float) -> list[dict[str, Any]]:
    slots = declared_stat_derivations(sorted({str(item.get("name", "")) for item in combatant.items}), ThresholdRegenRule)
    if not slots:
        return []
    if len(slots) > 1:
        raise ValueError(
            f"{[slot.owner for slot in slots]} all declare a threshold " "regeneration and nothing declares how two of them tick together"
        )
    slot = slots[0]
    if float(combatant.stats.get("bonus_health", 0.0)) < slot.value("bonus_health_threshold"):
        return []
    ratio = slot.value("share_of_max_health")
    tick = slot.value("tick_interval")
    gate = slot.value("champion_damage_cooldown")
    if ratio <= 0.0 or tick <= 0.0:
        return []
    events: list[dict[str, Any]] = []
    time_value = tick
    sequence = 0
    while time_value <= duration + 1e-9:
        events.append(
            {
                "time": round(time_value, 6),
                "amount": 0.0,
                "amount_formula": (lambda _current_health, maximum_health, ratio=ratio: (maximum_health * ratio)),
                "source": f"{slot.owner} (Warmog's Heart)",
                "kind": "regen",
                "actor_wide": True,
                "requires_damage_free_seconds": gate,
                "_event_id": f"{combatant.participant_id}:warmog:{sequence}",
                "sequence": sequence,
            }
        )
        sequence += 1
        time_value += tick
    return events


def _routed_pair_defender_id(pair_defender_id: str | None, all_actors: Sequence[Combatant]) -> str | None:
    if pair_defender_id is None:
        return None
    slots = {actor.participant_id: PIdx(index) for index, actor in enumerate(all_actors)}
    subject = slots.get(pair_defender_id)
    if subject is None:
        raise program_route.unroutable_event(
            program_route.RouteScope.PAIR_DEFENDER, f"{pair_defender_id!r} is not a participant of this roster"
        )
    resolved = program_route.resolve_route(
        program_route.RouteScope.PAIR_DEFENDER,
        program_route.RouteContext(author=subject, holder=subject, pair_defender=subject),
        roster_size=len(all_actors),
    )
    return all_actors[int(resolved[0])].participant_id


def _support_target_ids(attacker: Combatant, effect: Mapping[str, Any], all_actors: Iterable[Combatant]) -> tuple[list[str], str]:
    target_scope = effect.get("target_scope")
    if target_scope not in SUPPORT_TARGET_RESOLUTION_SCOPES:
        raise ValueError(
            "Unsupported support target_scope "
            f"{target_scope!r} for {attacker.participant_id} "
            f"({attacker.champion_data.get('name', '')}) from source "
            f"{effect.get('source', '')!r}; supported scopes: "
            f"{sorted(SUPPORT_TARGET_RESOLUTION_SCOPES)}"
        )
    if target_scope == "self":
        return [attacker.participant_id], "self"
    attacker_side = "main" if attacker.team in {"main", "ally"} else attacker.team
    allies = [
        actor
        for actor in all_actors
        if ("main" if actor.team in {"main", "ally"} else actor.team) == attacker_side and actor.participant_id != attacker.participant_id
    ]
    if not allies:
        if target_scope in {"self_and_all_teammates", "self_and_one_teammate"}:
            return [attacker.participant_id], "self_only_no_selected_teammate"
        if effect.get("target_self"):
            return [attacker.participant_id], "self"
        return [], "no_selected_teammate"
    if target_scope == "self_and_all_teammates":
        return [attacker.participant_id, *(actor.participant_id for actor in allies)], "self_and_all_selected_teammates"
    if target_scope == "self_and_one_teammate":
        selected_index, selected_explicit = _support_selection(attacker, effect)
        if not selected_explicit:
            return [attacker.participant_id, allies[0].participant_id], "self_and_first_selected_teammate"
        if selected_index >= len(allies):
            raise ValueError(
                f"Support target index {selected_index} is outside the teammate "
                f"roster for {attacker.participant_id} from "
                f"{effect.get('source', '')!r}"
            )
        policy = "self_and_selected_teammate" if selected_explicit else "self_and_first_selected_teammate"
        return [attacker.participant_id, allies[selected_index].participant_id], policy
    if target_scope == "all_teammates":
        return [actor.participant_id for actor in allies], "all_selected_teammates"
    if target_scope == "one_teammate":
        selected_index, selected_explicit = _support_selection(attacker, effect)
        if not selected_explicit:
            return [allies[0].participant_id], "first_selected_teammate"
        if selected_index >= len(allies):
            raise ValueError(
                f"Support target index {selected_index} is outside the teammate "
                f"roster for {attacker.participant_id} from "
                f"{effect.get('source', '')!r}"
            )
        return [allies[selected_index].participant_id], "selected_teammate"
    raise AssertionError(
        f"unhandled support target_scope {target_scope!r} — the closed " "resolution vocabulary and this branch list have drifted"
    )


def _support_selection(attacker: Combatant, effect: Mapping[str, Any]) -> tuple[int, bool]:
    selections = getattr(attacker.request, "support_target_selections", None)
    if not isinstance(selections, Mapping):
        return 0, False
    key = str(effect.get("target_selection_key", ""))
    value = selections.get(key)
    if value is None:
        value = selections.get(str(effect.get("source", "")))
    if isinstance(value, bool) or not isinstance(value, int):
        return 0, False
    return max(0, value), True


def _apply_item_support_selection(attacker: Combatant, template: Mapping[str, Any], all_actors: Iterable[Combatant]) -> dict[str, Any]:
    kind = str(template.get("kind", ""))
    scope = str(template.get("target_scope", ""))
    if kind not in {"shield", "heal"} or scope not in RETARGETABLE_SCOPES:
        return dict(template)
    selected_index, selected_explicit = _support_selection(attacker, template)
    if not selected_explicit:
        return dict(template)
    attacker_side = "main" if attacker.team in {"main", "ally"} else attacker.team
    allies = [
        actor
        for actor in all_actors
        if ("main" if actor.team in {"main", "ally"} else actor.team) == attacker_side and actor.participant_id != attacker.participant_id
    ]
    if selected_index >= len(allies):
        raise ValueError(
            f"Support target index {selected_index} is outside the teammate "
            f"roster for {attacker.participant_id} from "
            f"{template.get('source', '')!r}"
        )
    return repriced_for_recipient(
        {**template, "target": allies[selected_index].participant_id, "target_policy": "selected_teammate"}, allies[selected_index]
    )


def _guardian_target(holder: Combatant, all_actors: Iterable[Combatant]) -> tuple[Combatant, str] | None:
    if holder.team == "ally" and not getattr(holder.request, "ally_effects_enabled", False):
        return None
    holder_side = "main" if holder.team in {"main", "ally"} else holder.team
    allies = [
        actor
        for actor in all_actors
        if ("main" if actor.team in {"main", "ally"} else actor.team) == holder_side and actor.participant_id != holder.participant_id
    ]
    if not allies:
        return None
    selection = _guardian_selection_template()
    selected_index, selected_explicit = _support_selection(holder, selection)
    if selected_index >= len(allies):
        raise ValueError(
            f"Support target index {selected_index} is outside the teammate " f"roster for {holder.participant_id} from 'Guardian'"
        )
    policy = "selected_teammate" if selected_explicit else "first_selected_teammate"
    return allies[selected_index], policy


def _guardian_selection_template() -> dict[str, Any]:
    return {"source": "Guardian · Guard target", "target_selection_key": "guardian:target"}


def _keystone_holder[KeystoneEffect](
    all_actors: Iterable[Combatant], keystone_name: str, name: str, effect_type: type[KeystoneEffect]
) -> tuple[Combatant, KeystoneEffect] | None:
    if keystone_name != name:
        return None
    effect = rune_effects.resolve_keystone(name)
    if not isinstance(effect, effect_type):
        return None
    return next(((actor, effect) for actor in all_actors if actor.participant_id == "main"), None)


def _reactive_candidate(
    *,
    holder: Combatant,
    recipient: str,
    keystone: str,
    label: str,
    kind: str,
    time: float,
    rank: TransitionRank,
    event_id: str,
    trigger_id: str,
    sequence: int,
    amount: float = 0.0,
    target_scope: str = "self",
    target_policy: str = "self",
    reactive: bool = True,
    sort_key: bool = True,
    **fields: Any,
) -> dict[str, Any]:
    candidate: dict[str, Any] = {
        "time": time,
        "kind": kind,
        "amount": amount,
        "source": f"{keystone} · {label}",
        "source_key": f"rune_{keystone}",
        "attacker": holder.participant_id,
        "target": recipient,
        "target_scope": target_scope,
        "target_policy": target_policy,
        "sequence": sequence,
        "event_precision": "exact",
        "_event_id": event_id,
        "_trigger_event_id": trigger_id,
        SUPPORT_RANK_KEY: rank,
        **fields,
    }
    if reactive:
        candidate["_reactive"] = True
    if sort_key:
        candidate["_sk"] = action_key(time, rank, recipient, candidate)
    return candidate


def _schedule_guardian_events(scene: TimelineScene, *, keystone_name: str) -> None:
    resolved = _keystone_holder(scene.all_actors, keystone_name, "Guardian", rune_effects.KeystoneGuardianEffect)
    if resolved is None:
        return
    holder, effect = resolved
    combatant_by_id = {actor.participant_id: actor for actor in scene.all_actors}
    selected = _guardian_target(holder, scene.all_actors)
    if selected is None:
        return
    guarded, target_policy = selected
    protected = (holder, guarded)
    protected_ids = tuple(actor.participant_id for actor in protected)
    shield_amount = effect.shield_amount(holder.level, holder.stats)
    threshold = effect.threshold_at(holder.level)
    cooldown = effect.cooldown_at(holder.level)
    for trigger_target_id in protected_ids:
        events = scene.incoming.get(trigger_target_id, [])
        for event_index, trigger in enumerate(events):
            attacker = combatant_by_id.get(row_attacker(trigger))
            if attacker is None or attacker.team == holder.team:
                continue
            trigger_amount = row_damage(trigger)
            if trigger_amount <= 0.0:
                continue
            trigger_id = str(trigger.get("_event_id", f"{attacker.participant_id}:{trigger_target_id}:guardian:{event_index}"))
            owners = trigger.setdefault("_guardian_owner_ids", [])
            if holder.participant_id not in owners:
                owners.append(holder.participant_id)
            activation_id = f"{holder.participant_id}:{trigger_id}"
            for recipient in protected:
                is_holder = recipient.participant_id == holder.participant_id
                scene.support_effects[recipient.participant_id].append(
                    _reactive_candidate(
                        holder=holder,
                        recipient=recipient.participant_id,
                        keystone="Guardian",
                        label="Shield",
                        kind="shield",
                        time=row_time(trigger),
                        rank=TransitionRank.AURA_ARM,
                        event_id=(f"{holder.participant_id}:guardian:{trigger_id}:" f"{recipient.participant_id}"),
                        trigger_id=trigger_id,
                        sequence=trigger.get("sequence", event_index),
                        amount=shield_amount,
                        target_scope="self" if is_holder else "explicit_selected_ally",
                        target_policy="self" if is_holder else target_policy,
                        duration=effect.shield_duration_seconds,
                        target_selection_key="guardian:target",
                        _guardian_reactive=True,
                        _guardian_owner_id=holder.participant_id,
                        _guardian_activation_id=activation_id,
                        _guardian_trigger_event_id=trigger_id,
                        _guardian_trigger_target=trigger_target_id,
                        _guardian_trigger_amount=trigger_amount,
                        _guardian_threshold=threshold,
                        _guardian_window_seconds=effect.trigger_window_seconds,
                        _guardian_cooldown_seconds=cooldown,
                    )
                )


_CONTROL_TRIGGER_ONLY = frozenset({TriggerKind.CC})


def _immobilizing_controls(events: Iterable[Mapping[str, Any]]) -> list[tuple[Mapping[str, Any], str, float]]:
    rows: list[tuple[Mapping[str, Any], str, float]] = []
    for event in events:
        if not is_immobilizing_event(event):
            continue
        duration = max(0.0, float(event.get("cc_duration", 0.0) or 0.0))
        if duration <= 0.0:
            continue
        controls = event_triggers(event, kinds=_CONTROL_TRIGGER_ONLY)
        kind = controls[0].cc_kind if controls else ""
        if not kind:
            continue
        rows.append((event, kind, duration))
    rows.sort(key=lambda row: _sequence_reading_order(row[0]))
    return rows


def _sequence_reading_order(event: Mapping[str, Any]) -> tuple[float, int, str]:
    return (row_time(event), row_sequence(event), str(event.get("_event_id", "")))


def _trigger_reading_order(event: Mapping[str, Any], holder_id: str) -> tuple[float, int, str]:
    return (row_time(event), 0 if row_target(event) != holder_id else 1, str(event.get("_event_id", "")))


def _schedule_aftershock_events(scene: TimelineScene, *, keystone_name: str) -> None:
    resolved = _keystone_holder(scene.all_actors, keystone_name, "Aftershock", rune_effects.KeystoneAftershockEffect)
    if resolved is None:
        return
    holder, effect = resolved
    armor_bonus = effect.resistance_bonus(holder.level, holder.stats, "armor")
    magic_resistance_bonus = effect.resistance_bonus(holder.level, holder.stats, "magic_resistance")
    gate = TriggerGate(effect.cooldown_seconds, inclusive=True)
    for event, cc_kind, _duration in _immobilizing_controls(scene.outgoing.get(holder.participant_id, [])):
        trigger_time = row_time(event)
        key = (row_source_key(event), round(trigger_time, 9), cc_kind)
        if not gate.accepts(trigger_time, key):
            continue
        trigger_id = str(event.get("_event_id", ""))
        scene.support_effects[holder.participant_id].append(
            _reactive_candidate(
                holder=holder,
                recipient=holder.participant_id,
                keystone="Aftershock",
                label="Resistance",
                kind="stat_buff",
                time=trigger_time + 1e-9,
                rank=TransitionRank.DAMAGE,
                event_id=f"{holder.participant_id}:aftershock:{trigger_id}",
                trigger_id=trigger_id,
                sequence=row_sequence(event),
                duration=effect.duration_seconds,
                bonus_armor=armor_bonus,
                bonus_magic_resistance=magic_resistance_bonus,
                _aftershock=True,
                aftershock_trigger_kind=cc_kind,
                aftershock_duration=effect.duration_seconds,
                aftershock_cooldown=effect.cooldown_seconds,
            )
        )
        gate.arm(trigger_time)


def _schedule_grasp_events(scene: TimelineScene, *, keystone_name: str) -> None:
    resolved = _keystone_holder(scene.all_actors, keystone_name, "Grasp of the Undying", rune_effects.KeystoneGraspEffect)
    if resolved is None:
        return
    holder, effect = resolved
    proc_events = sorted(
        (event for event in scene.outgoing.get(holder.participant_id, []) if row_source_key(event) == effect.breakdown_key),
        key=_sequence_reading_order,
    )
    gate = TriggerGate(inclusive=False)
    bonus_health = effect.bonus_health(bool(holder.stats.get("is_melee", True)))
    for event in proc_events:
        trigger_time = row_time(event)
        if not gate.accepts(trigger_time, trigger_time):
            continue
        trigger_id = str(event.get("_event_id", ""))
        scene.support_effects[holder.participant_id].append(
            _reactive_candidate(
                holder=holder,
                recipient=holder.participant_id,
                keystone="Grasp of the Undying",
                label="Permanent health",
                kind="stat_buff",
                time=trigger_time + 1e-9,
                rank=TransitionRank.DEBUFF_ARM,
                event_id=f"{holder.participant_id}:grasp:{trigger_id}",
                trigger_id=trigger_id,
                sequence=row_sequence(event),
                bonus_health=bonus_health,
                _grasp_permanent_health=True,
                grasp_bonus_health=bonus_health,
            )
        )


def _schedule_glacial_events(scene: TimelineScene, *, keystone_name: str) -> None:
    resolved = _keystone_holder(scene.all_actors, keystone_name, "Glacial Augment", rune_effects.KeystoneGlacialEffect)
    if resolved is None:
        return
    holder, effect = resolved
    actor_by_id = {actor.participant_id: actor for actor in scene.all_actors}
    allied_targets = [
        actor
        for actor in scene.all_actors
        if actor.participant_id != holder.participant_id and ("main" if actor.team in {"main", "ally"} else actor.team) == "main"
    ]
    slow_percent = effect.slow_ratio(holder.stats) * 100.0
    gate = TriggerGate(effect.cooldown_seconds, inclusive=True)
    for event, cc_kind, cc_duration in _immobilizing_controls(scene.outgoing.get(holder.participant_id, [])):
        target_id = row_target(event)
        target_actor = actor_by_id.get(target_id)
        if target_actor is None or target_actor.team != "enemy":
            continue
        trigger_time = row_time(event)
        key = (row_source_key(event), round(trigger_time, 9), cc_kind)
        if not gate.accepts(trigger_time, key):
            continue
        trigger_id = str(event.get("_event_id", ""))
        activation_time = trigger_time + 1e-9
        sequence = row_sequence(event)
        zone_duration = effect.zone_duration(cc_duration)
        zone_id = f"{holder.participant_id}:glacial:{trigger_id}"
        zone_fields = {
            "glacial_ray_count": effect.ray_count,
            "glacial_zone_radius_units": effect.zone_radius_units,
            "glacial_zone_width_units": effect.zone_width_units,
            "glacial_zone_duration": zone_duration,
            "glacial_slow_percent": slow_percent,
            "glacial_damage_reduction_ratio": effect.damage_reduction_ratio,
        }
        scene.support_effects[target_id].append(
            _reactive_candidate(
                holder=holder,
                recipient=target_id,
                keystone="Glacial Augment",
                label="Icy zone",
                kind=PacketKind.SLOW.value,
                time=activation_time,
                rank=TransitionRank.BARRIER_GRANT,
                event_id=f"{zone_id}:slow",
                trigger_id=trigger_id,
                sequence=sequence,
                amount=slow_percent,
                target_scope="enemy_champion",
                target_policy="immobilized_target",
                reactive=False,
                sort_key=False,
                slow_percent=slow_percent,
                duration=zone_duration,
                _glacial_zone=dict(zone_fields),
                **zone_fields,
            )
        )
        for ally in allied_targets:
            scene.support_effects[ally.participant_id].append(
                _reactive_candidate(
                    holder=holder,
                    recipient=ally.participant_id,
                    keystone="Glacial Augment",
                    label="Ally damage reduction",
                    kind=PacketKind.DAMAGE_MODIFIER.value,
                    time=activation_time,
                    rank=TransitionRank.AURA_ARM,
                    event_id=f"{zone_id}:reduction:{ally.participant_id}",
                    trigger_id=trigger_id,
                    sequence=sequence,
                    amount=effect.damage_reduction_ratio,
                    target_scope="ally_champion",
                    target_policy="glacial_zone",
                    reactive=False,
                    sort_key=False,
                    duration=zone_duration,
                    multiplier=1.0 - effect.damage_reduction_ratio,
                    all_sources=True,
                    damage_classes=frozenset(DamageClass),
                    attack_classes=frozenset(AttackClass),
                    source_participant=target_id,
                    _glacial_zone=dict(zone_fields),
                    **zone_fields,
                )
            )
        gate.arm(trigger_time)


def _schedule_stormraider_events(scene: TimelineScene, *, keystone_name: str) -> None:
    resolved = _keystone_holder(scene.all_actors, keystone_name, "Stormraider's Surge", rune_effects.KeystoneStormraiderEffect)
    if resolved is None:
        return
    holder, effect = resolved
    actors_by_id = {actor.participant_id: actor for actor in scene.all_actors}
    events_by_target: dict[str, list[tuple[float, int, dict[str, Any], float]]] = defaultdict(list)
    for event_index, event in enumerate(scene.outgoing.get(holder.participant_id, [])):
        target_id = row_target(event)
        target = actors_by_id.get(target_id)
        if target is None or target.team != "enemy":
            continue
        try:
            event_time = row_time(event)
            damage = row_damage(event)
        except (TypeError, ValueError):
            continue
        if not math.isfinite(event_time) or not math.isfinite(damage) or damage <= 0.0:
            continue
        events_by_target[target_id].append((event_time, event_index, event, damage))

    trigger_candidates: list[tuple[float, int, str, dict[str, Any], float]] = []
    for target_id, target_events in events_by_target.items():
        target_events.sort(key=lambda row: (row[0], row[1]))
        target = actors_by_id[target_id]
        threshold = effect.damage_threshold_ratio * max(0.0, float(target.stats.get("health", 0.0) or 0.0))
        if threshold <= 0.0:
            continue
        window_damage = 0.0
        left = 0
        for index, (event_time, event_index, event, damage) in enumerate(target_events):
            window_damage += damage
            while left < index and target_events[left][0] < event_time - effect.damage_window_seconds - 1e-9:
                window_damage -= target_events[left][3]
                left += 1
            if window_damage + 1e-9 >= threshold:
                trigger_candidates.append((event_time, event_index, target_id, event, window_damage))

    trigger_candidates.sort(key=lambda row: (row[0], row[1], row[2]))
    gate = TriggerGate(effect.cooldown_at(holder.level), inclusive=True)
    move_speed = effect.bonus_move_speed_percent(bool(holder.stats.get("is_melee", True)))
    slow_resist_percent = effect.slow_resist_ratio * 100.0
    for trigger_time, event_index, target_id, trigger, window_damage in trigger_candidates:
        trigger_id = str(trigger.get("_event_id", f"{holder.participant_id}:{target_id}:stormraider:{event_index}"))
        if not gate.accepts(trigger_time, trigger_id):
            continue
        scene.support_effects[holder.participant_id].append(
            _reactive_candidate(
                holder=holder,
                recipient=holder.participant_id,
                keystone="Stormraider's Surge",
                label="Movement burst",
                kind=PacketKind.MOVEMENT.value,
                time=trigger_time + 1e-9,
                rank=TransitionRank.BARRIER_GRANT,
                event_id=f"{holder.participant_id}:stormraider:{trigger_id}",
                trigger_id=trigger_id,
                sequence=int(trigger.get("sequence", event_index) or event_index),
                amount=move_speed,
                bonus_move_speed_percent=move_speed,
                slow_resist_percent=slow_resist_percent,
                duration=effect.duration_seconds,
                stormraider_damage_threshold_ratio=effect.damage_threshold_ratio,
                stormraider_damage_window_seconds=effect.damage_window_seconds,
                stormraider_trigger_damage=window_damage,
                stormraider_target_max_health=actors_by_id[target_id].stats.get("health", 0.0),
                stormraider_cooldown_seconds=effect.cooldown_at(holder.level),
                _stormraider=True,
            )
        )
        gate.arm(trigger_time)


def _aery_support_templates(
    attacker: Combatant, result: Mapping[str, Any], trigger_effects: Iterable[Mapping[str, Any]]
) -> list[dict[str, Any]]:
    if result_keystone(result) != "Summon Aery":
        return []
    effect = rune_effects.resolve_keystone("Summon Aery")
    if not isinstance(effect, rune_effects.KeystoneAeryEffect):
        return []
    stats = result.get("champion_stats", attacker.stats)
    if not isinstance(stats, Mapping):
        raise ValueError(f"Summon Aery support receipt for {attacker.participant_id} " "is missing participant stats")
    templates: list[dict[str, Any]] = []
    gate = TriggerGate(inclusive=False)
    ordered = sorted(
        (event for event in trigger_effects if isinstance(event, Mapping)),
        key=lambda event: _trigger_reading_order(event, attacker.participant_id),
    )
    for trigger_index, trigger in enumerate(ordered):
        if str(trigger.get("kind", "")) not in {"heal", "shield"}:
            continue
        try:
            trigger_time = float(trigger.get("time", 0.0) or 0.0)
            trigger_amount = float(trigger.get("amount", 0.0) or 0.0)
        except (TypeError, ValueError) as exc:
            raise ValueError(f"Summon Aery trigger for {attacker.participant_id} " "has invalid time or amount") from exc
        if not math.isfinite(trigger_time) or not math.isfinite(trigger_amount):
            raise ValueError(f"Summon Aery trigger for {attacker.participant_id} " "has non-finite time or amount")
        if (trigger_amount <= 0.0 and not callable(trigger.get("amount_formula"))) or not gate.accepts(trigger_time):
            continue
        target = str(trigger.get("target", ""))
        if not target:
            raise ValueError(f"Summon Aery trigger for {attacker.participant_id} " "is missing its resolved target")
        source_event_id = str(trigger.get("_event_id", f"{attacker.participant_id}:support:{trigger_index}"))
        templates.append(
            {
                "time": trigger_time + effect.shield_flight_seconds,
                "kind": "shield",
                "amount": effect.shield_amount(attacker.level, stats),
                "duration": effect.shield_duration_seconds,
                "source": "Summon Aery · Shield",
                "source_key": "rune_Summon Aery",
                "attacker": attacker.participant_id,
                "target": target,
                "target_scope": ("self" if target == attacker.participant_id else "explicit_selected_ally"),
                "target_policy": trigger.get("target_policy", "affected_ally"),
                "_event_id": f"{attacker.participant_id}:aery:{trigger_index}",
                "_trigger_event_id": source_event_id,
                "aery_trigger_source": str(trigger.get("source", "")),
            }
        )
        gate.arm(trigger_time + effect.shield_flight_seconds, cooldown=effect.linger_seconds)
    return templates


def _owned_state_event_id(participant_id: str, effect: Mapping[str, Any], state_index: int) -> str:
    authored = effect.get("_event_id")
    if authored is None:
        return f"{participant_id}:state:{state_index}"
    text = str(authored)
    prefix = f"{participant_id}:"
    return text if text.startswith(prefix) else f"{prefix}{text}"


RECIPIENT_SCALED_KEY = "_recipient_scaled"


def _support_effect_templates(
    attacker: Combatant,
    result: Mapping[str, Any],
    all_actors: list[Combatant],
    *,
    pair_defender_id: str | None,
    damage_events: Iterable[Mapping[str, Any]] | None = None,
    target_id: str | None = None,
    denial_receipts: list[dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    if attacker.team == "ally" and not attacker.request.ally_effects_enabled:
        return []
    request = attacker.request
    effects = derive_ally_effects(
        attacker.champion_data,
        attacker.level,
        result.get("champion_stats", attacker.stats),
        list(result_cast_timeline(result)),
        ability_ranks=request.ability_ranks,
        champion_options=request.champion_options,
    )
    if "combat_events" in result and attacker.champion_data["name"] == "Lulu":
        effects.extend(
            derive_lulu_support_events(
                attacker.champion_data,
                attacker.level,
                result.get("champion_stats", attacker.stats),
                list(result_cast_timeline(result)),
                ability_ranks=request.ability_ranks,
            )
        )
    templates = []
    state_events = [*result_self_state_events(result), *result_keystone_state_events(result)]
    for state_index, effect in enumerate(state_events):
        if not isinstance(effect, Mapping):
            continue
        templates.append(
            {
                **effect,
                "attacker": attacker.participant_id,
                "target": attacker.participant_id,
                "target_scope": "self",
                "target_policy": "self",
                "_event_id": _owned_state_event_id(attacker.participant_id, effect, state_index),
            }
        )
    if attacker.team == "ally" and not getattr(attacker.request, "ally_effects_enabled", False):
        return templates
    for effect_index, effect in enumerate(effects):
        if "combat_events" in result:
            authored = next(
                (
                    event
                    for event in result["combat_events"]
                    if event["slot"] == effect.get("slot") and abs(event["time"] - float(effect.get("time", 0))) < 0.00051
                ),
                None,
            )
            if authored is None:
                continue
            recipient = next(actor for actor in all_actors if actor.participant_id == authored["recipient_id"])
            if (recipient.team == "enemy") != (attacker.team == "enemy"):
                continue
            scope = str(effect.get("target_scope", ""))
            if scope in {"all_teammates", "self_and_all_teammates"}:
                target_ids, target_policy = _support_target_ids(attacker, effect, all_actors)
                target_policy = f"authored_cast_{target_policy}"
            elif scope == "self_and_one_teammate":
                target_ids = [attacker.participant_id]
                if recipient.participant_id != attacker.participant_id:
                    target_ids.append(recipient.participant_id)
                target_policy = "authored_cast_recipient_and_self"
            else:
                target_ids, target_policy = [recipient.participant_id], "authored_cast_recipient"
        else:
            target_ids, target_policy = _support_target_ids(attacker, effect, all_actors)
        for target_index, ally_target_id in enumerate(target_ids):
            resolved_effect = dict(effect)
            if resolved_effect.get("shield_gate_target") == "attacker":
                resolved_effect["shield_gate_target"] = attacker.participant_id
            resolved_template = {
                **resolved_effect,
                "attacker": attacker.participant_id,
                "target": ally_target_id,
                "target_policy": target_policy,
                "_event_id": str(effect.get("_event_id", f"{attacker.participant_id}:support:{effect_index}:{target_index}")),
            }
            if "combat_events" in result:
                resolved_template["_event_id"] = f"authored:{authored['id']}:support" + (f":{target_index}" if len(target_ids) > 1 else "")
                resolved_template["cast_blocked_by_attacker_control"] = True
            if is_denial_receipt(resolved_template):
                if denial_receipts is not None:
                    denial_receipts.append(resolved_template)
                continue
            ratio = resolved_template.pop("recipient_max_health_ratio", None)
            if ratio is not None and ally_target_id != attacker.participant_id:
                recipient = next(actor for actor in all_actors if actor.participant_id == ally_target_id)
                resolved_template["amount"] = max(0.0, float(ratio) * float(recipient.stats.get("health", 0.0) or 0.0))
                resolved_template[RECIPIENT_SCALED_KEY] = True
                if resolved_template["amount"] <= 0.0:
                    continue
            templates.append(resolved_template)
    applied_pair_defender = _routed_pair_defender_id(pair_defender_id, all_actors)
    for heal_index, heal_event in enumerate(result_self_healing_events(result)):
        if not isinstance(heal_event, Mapping):
            continue
        if str(heal_event.get("target_scope", "")) not in {"self_and_all_teammates", "self_and_one_teammate"}:
            continue
        resolved_heal_event = dict(heal_event)
        if not resolved_heal_event.get("target_selection_key"):
            resolved_heal_event["target_selection_key"] = f"heal:{resolved_heal_event.get('source', 'ability')}:{heal_index}"
        target_ids, target_policy = _support_target_ids(attacker, resolved_heal_event, all_actors)
        if "combat_events" in result and str(heal_event.get("target_scope", "")) == "self_and_one_teammate":
            slot_names = {
                slot: entries[0].get("name")
                for slot, entries in attacker.champion_data.get("abilities", {}).items()
                if entries and isinstance(entries[0], Mapping)
            }
            authored_heal = next(
                (
                    authored
                    for authored in result["combat_events"]
                    if slot_names.get(authored["slot"]) == heal_event.get("source")
                    and abs(authored["time"] - float(heal_event.get("time", 0))) < 0.00051
                ),
                None,
            )
            if authored_heal is not None:
                target_ids = [attacker.participant_id]
                if authored_heal["recipient_id"] != attacker.participant_id:
                    target_ids.append(authored_heal["recipient_id"])
                target_policy = "authored_cast_recipient_and_self"
        raw_id = heal_event.get("_event_id") or (f"{attacker.participant_id}:heal:{heal_index}")
        applied_self_id = f"{raw_id}:{applied_pair_defender}" if applied_pair_defender else str(raw_id)
        for ally_index, heal_target_id in enumerate(target_ids):
            if heal_target_id == attacker.participant_id:
                continue
            templates.append(
                {
                    **{key: value for key, value in resolved_heal_event.items() if key != "_sk"},
                    "kind": "heal",
                    "attacker": attacker.participant_id,
                    "target": heal_target_id,
                    "target_policy": target_policy,
                    "_event_id": f"{applied_self_id}:ally:{ally_index}",
                    "_source_event_id": applied_self_id,
                }
            )
    if damage_events is None:
        item_result: Mapping[str, Any] = result
    else:
        item_result = dict(result)
        item_result["damage_events"] = list(damage_events)
        if target_id and float(result.get("target_ending_health", 1.0) or 0.0) <= 0.0 and item_result["damage_events"]:
            kill_time = max(row_time(event) for event in item_result["damage_events"] if isinstance(event, Mapping))
            item_result["takedown_events"] = [{"time": kill_time, "target": target_id, "attacker": attacker.participant_id}]
    item_templates = derive_item_support_effects(attacker, item_result, all_actors, trigger_effects=templates)
    for template in item_templates:
        if is_denial_receipt(template):
            if denial_receipts is not None:
                denial_receipts.append(dict(template))
            continue
        templates.append(_apply_item_support_selection(attacker, template, all_actors))
    shred_windows = result.get("champion_shred_windows")
    shred_target_id = target_id or applied_pair_defender
    if isinstance(shred_windows, list) and shred_windows and shred_target_id:
        champion_name = str(attacker.champion_data["name"])
        for shred_idx, win in enumerate(shred_windows):
            if not isinstance(win, Mapping):
                continue
            s_key = str(win["source_key"])
            w_time = float(win["time"])
            w_dur = float(win["duration"])
            w_pers = bool(win["persistent"])
            if not w_pers and w_dur <= 0.0:
                continue
            a_pct = float(win["armor_reduction_percent"])
            a_flat = float(win["armor_reduction_flat"])
            m_pct = float(win["mr_reduction_percent"])
            m_flat = float(win["mr_reduction_flat"])
            if a_pct > 0.0 or a_flat > 0.0:
                templates.append(
                    {
                        "kind": PacketKind.DAMAGE_MODIFIER.value,
                        "time": w_time,
                        "duration": w_dur,
                        "persistent": w_pers,
                        "amount": a_pct if a_pct > 0.0 else a_flat,
                        "armor_reduction_percent": a_pct,
                        "armor_reduction_flat": a_flat,
                        "resistance_type": "armor",
                        "all_sources": True,
                        "damage_classes": frozenset({DamageClass.PHYSICAL}),
                        "attack_classes": frozenset(AttackClass),
                        "owner": attacker.participant_id,
                        "attacker": attacker.participant_id,
                        "target": shred_target_id,
                        "target_scope": "enemy_champion",
                        "target_policy": "pair_target",
                        "source": f"{champion_name} {s_key} — Armor Shred",
                        "_event_id": (f"{attacker.participant_id}:champ_shred:armor:{s_key}:{shred_idx}"),
                    }
                )
            if m_pct > 0.0 or m_flat > 0.0:
                templates.append(
                    {
                        "kind": PacketKind.DAMAGE_MODIFIER.value,
                        "time": w_time,
                        "duration": w_dur,
                        "persistent": w_pers,
                        "amount": m_pct if m_pct > 0.0 else m_flat,
                        "mr_reduction_percent": m_pct,
                        "mr_reduction_flat": m_flat,
                        "resistance_type": "magic_resistance",
                        "all_sources": True,
                        "damage_classes": frozenset({DamageClass.MAGIC}),
                        "attack_classes": frozenset(AttackClass),
                        "owner": attacker.participant_id,
                        "attacker": attacker.participant_id,
                        "target": shred_target_id,
                        "target_scope": "enemy_champion",
                        "target_policy": "pair_target",
                        "source": f"{champion_name} {s_key} — MR Shred",
                        "_event_id": (f"{attacker.participant_id}:champ_shred:mr:{s_key}:{shred_idx}"),
                    }
                )
    champion_name = str(attacker.champion_data.get("name", ""))
    if champion_name == "Gangplank":
        for cast_index, cast in enumerate(result_cast_timeline(result)):
            if str(_row_cast_slot(cast)) != "W":
                continue
            cast_time = float(_row_cast_time(cast))
            templates.append(
                {
                    "kind": PacketKind.CLEANSE.value,
                    "time": cast_time,
                    "amount": 1.0,
                    "target_scope": "self",
                    "target_policy": "self",
                    "cleanse_item": "Gangplank W",
                    "source_key": "Gangplank W",
                    "utility_kind": "cleanse",
                    "source": "Gangplank W — Remove Scurvy",
                    "attacker": attacker.participant_id,
                    "target": attacker.participant_id,
                    "_event_id": (f"{attacker.participant_id}:cleanse:W:{cast_index}"),
                }
            )
    elif champion_name == "Rengar":
        w_casts = [cast for cast in result_cast_timeline(result) if str(_row_cast_slot(cast)) == "W"]
        if w_casts:
            ferocity_row = result_breakdown(result).get("ferocity") or {}
            stack_events = ferocity_row.get("stack_events")
            if not isinstance(stack_events, list):
                raise KeyError(
                    "Rengar breakdown has no ferocity stack_events row — "
                    "the empowered-W cleanse cannot author without the "
                    "live per-cast flags"
                )
            empowered_by_ordinal = {
                int(event.get("ordinal", 0) or 0): bool(event.get("empowered"))
                for event in stack_events
                if str(event.get("slot", "")) == "W"
            }
            for cast_index, cast in enumerate(w_casts):
                if not empowered_by_ordinal.get(int(_row_cast_ordinal(cast) or 0), False):
                    continue
                cast_time = float(_row_cast_time(cast))
                templates.append(
                    {
                        "kind": PacketKind.CLEANSE.value,
                        "time": cast_time,
                        "amount": 1.0,
                        "target_scope": "self",
                        "target_policy": "self",
                        "cleanse_item": "Rengar W",
                        "source_key": "Rengar W",
                        "utility_kind": "cleanse",
                        "source": "Rengar W — Battle Roar",
                        "attacker": attacker.participant_id,
                        "target": attacker.participant_id,
                        "_event_id": (f"{attacker.participant_id}:cleanse:W:{cast_index}"),
                    }
                )
    elif champion_name == "Milio":
        for cast_index, cast in enumerate(result_cast_timeline(result)):
            if str(_row_cast_slot(cast)) != "R":
                continue
            cast_time = float(_row_cast_time(cast))
            group = f"{attacker.participant_id}:milio:r:{cast_index}"
            recipients, _target_policy = _support_target_ids(attacker, {"target_scope": "self_and_all_teammates"}, all_actors)
            templates.extend(
                {
                    "kind": PacketKind.CLEANSE.value,
                    "time": cast_time,
                    "amount": 1.0,
                    "target_scope": "self_and_all_teammates",
                    "target_policy": "self_and_all_selected_teammates",
                    "cleanse_item": "Milio R",
                    "cleanse_group": group,
                    "cast_blocked_by_attacker_control": True,
                    "source_key": "Milio R",
                    "utility_kind": "cleanse",
                    "source": "Milio R — Breath of Life",
                    "attacker": attacker.participant_id,
                    "target": recipient_id,
                    "_event_id": (f"{attacker.participant_id}:cleanse:R:" f"{cast_index}:{recipient_index}"),
                }
                for recipient_index, recipient_id in enumerate(recipients)
            )
    elif champion_name in ("DrMundo", "Dr. Mundo"):
        templates.append(
            {
                "kind": "crowd_control_resist",
                "time": 0.0,
                "amount": 0.0,
                "target_scope": "self",
                "target_policy": "self",
                "source_key": "Dr. Mundo P",
                "source": "Dr. Mundo P — Goes Where He Pleases",
                "attacker": attacker.participant_id,
                "target": attacker.participant_id,
                "_event_id": f"{attacker.participant_id}:mundo_p:arm",
            }
        )
    elif champion_name == "Olaf":
        r_rank = max(1, min(3, rank_for("Olaf", int(attacker.level), attacker.request, "R")))
        olaf_r_spell = spell_object("Olaf", "OlafRagnarok")
        olaf_r_bonus_resists = data_value_at_rank(olaf_r_spell, "Resists", r_rank)
        olaf_r_first_second_ms = 100.0 * data_value_at_rank(olaf_r_spell, "Haste", r_rank)
        for cast in result_cast_timeline(result):
            if str(_row_cast_slot(cast)) != "R":
                continue
            cast_time = float(_row_cast_time(cast))
            cast_index = int(_row_cast_ordinal(cast) or 0)
            templates.append(
                {
                    "kind": PacketKind.CLEANSE.value,
                    "time": cast_time,
                    "amount": 1.0,
                    "target_scope": "self",
                    "target_policy": "self",
                    "cleanse_item": "Olaf R",
                    "source_key": "Olaf R",
                    "utility_kind": "cleanse",
                    "source": "Olaf R — Ragnarok",
                    "attacker": attacker.participant_id,
                    "target": attacker.participant_id,
                    "_event_id": f"{attacker.participant_id}:olaf:r:cleanse:{cast_index}",
                }
            )
            templates.append(
                {
                    "kind": "crowd_control_resist",
                    "time": cast_time,
                    "amount": 0.0,
                    "duration": 3.0,
                    "target_scope": "self",
                    "target_policy": "self",
                    "source_key": "Olaf R",
                    "source": "Olaf R — Ragnarok",
                    "attacker": attacker.participant_id,
                    "target": attacker.participant_id,
                    "_event_id": f"{attacker.participant_id}:olaf:r:immunity:{cast_index}",
                }
            )
            templates.append(
                {
                    "kind": "stat_buff",
                    "time": cast_time,
                    "amount": 0.0,
                    "duration": 3.0,
                    "bonus_armor": olaf_r_bonus_resists,
                    "bonus_magic_resistance": olaf_r_bonus_resists,
                    "target_scope": "self",
                    "target_policy": "self",
                    "source": "Olaf R — Ragnarok",
                    "source_key": "Olaf R",
                    "attacker": attacker.participant_id,
                    "target": attacker.participant_id,
                    "_event_id": f"{attacker.participant_id}:olaf:r:stats:{cast_index}",
                }
            )
            templates.append(
                {
                    "kind": PacketKind.MOVEMENT.value,
                    "time": cast_time,
                    "amount": olaf_r_first_second_ms,
                    "duration": 1.0,
                    "target_scope": "self",
                    "target_policy": "self",
                    "source": "Olaf R — Ragnarok",
                    "source_key": "Olaf R",
                    "attacker": attacker.participant_id,
                    "target": attacker.participant_id,
                    "_event_id": f"{attacker.participant_id}:olaf:r:ms:{cast_index}",
                }
            )
    templates.extend(_aery_support_templates(attacker, result, templates))
    return templates


def _attached_support_templates(
    view: PairView,
    attacker: Combatant,
    all_actors: list[Combatant],
    *,
    pair_defender_id: str | None,
    damage_events: Iterable[Mapping[str, Any]] | None = None,
    target_id: str | None = None,
    denial_receipts: list[dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    if view.support is not None:
        if denial_receipts is not None:
            denial_receipts.extend(dict(row) for row in view.support_denials or ())
        return view.support
    denials: list[dict[str, Any]] = []
    templates = _support_effect_templates(
        attacker,
        view.result,
        all_actors,
        pair_defender_id=pair_defender_id,
        damage_events=damage_events,
        target_id=target_id,
        denial_receipts=denials,
    )
    if denial_receipts is not None:
        denial_receipts.extend(dict(row) for row in denials)
    if not any(template.get(RECIPIENT_SCALED_KEY) for template in templates):
        view.support = templates
        view.support_denials = denials
    return templates


def _attach_support_effects(
    attacker: Combatant,
    result: Mapping[str, Any],
    all_actors: list[Combatant],
    support_effects: Mapping[str, list[dict[str, Any]]],
    *,
    outgoing: dict[str, list[dict[str, Any]]] | None = None,
    incoming: dict[str, list[dict[str, Any]]] | None = None,
    denial_receipts: list[dict[str, Any]] | None = None,
) -> None:
    for template in _support_effect_templates(attacker, result, all_actors, pair_defender_id=None, denial_receipts=denial_receipts):
        packet = dict(template)
        support_effects[template["target"]].append(packet)
        if template.get("kind") == "damage" and outgoing is not None and incoming is not None:
            outgoing[template["attacker"]].append(packet)
            incoming[template["target"]].append(packet)


def _roster_actors(loadouts: Sequence[ResolvedLoadout], team: str) -> list[Combatant]:
    seen: dict[str, int] = {}
    actors: list[Combatant] = []
    for loadout in loadouts:
        base = f"{team}:{loadout.champion_data['name']}"
        seen[base] = seen.get(base, 0) + 1
        occurrence = seen[base]
        actors.append(from_loadout(base if occurrence == 1 else f"{base}:{occurrence}", team, loadout))
    return actors


def _schedule_thorns_events(scene: TimelineScene) -> None:
    combatant_by_id = {actor.participant_id: actor for actor in scene.all_actors}
    for holder in scene.all_actors:
        profiles = thorns_effects(list(holder.items))
        if not profiles:
            continue
        strikes = [
            event
            for event in scene.incoming.get(holder.participant_id, [])
            if event.get("source_key") == "auto_attacks" or bool(event.get("basic_attack"))
            if not any(bool(event.get(marker)) for marker in ("dodged", "blocked", "missed", "blinded", "blind", "evaded", "attack_missed"))
            and str(event.get("skipped_reason", "")) not in {"dodged", "blocked", "missed", "blinded", "evaded"}
        ]
        for index, strike in enumerate(strikes):
            striker = combatant_by_id.get(str(strike.get("attacker")))
            if striker is None:
                continue
            for profile in profiles:
                event = {
                    "time": row_time(strike),
                    "damage": thorns_return_damage(profile, holder, striker),
                    "damage_type": profile.damage_type,
                    "source_key": f"thorns_{profile.item_name}",
                    "source": f"{profile.item_name} (Thorns)",
                    "attacker": holder.participant_id,
                    "target": striker.participant_id,
                    "sequence": row_sequence(strike),
                    "event_precision": "exact",
                    "_event_id": (f"{holder.participant_id}:{striker.participant_id}" f":thorns:{profile.item_name}:{index}"),
                    "_trigger_event_id": strike.get("_event_id"),
                    "_reactive": True,
                    "grievous_duration": profile.grievous_duration,
                    "_wound_source": f"{profile.item_name} · Thorns",
                    "_wound_until": row_time(strike) + float(profile.grievous_duration),
                }
                scene.incoming.setdefault(striker.participant_id, []).append(event)
                scene.outgoing.setdefault(holder.participant_id, []).append(event)


def _schedule_authored_reactive_events(incoming: dict[str, list[dict[str, Any]]], outgoing: dict[str, list[dict[str, Any]]]) -> None:
    known_ids = {str(participant_id) for participant_id in incoming}
    for entries in incoming.values():
        known_ids.update(attacker for event in entries if (attacker := row_attacker(event)))
        known_ids.update(target for event in entries if (target := row_target(event)))
    for target_id, events in list(incoming.items()):
        for trigger in list(events):
            packets = trigger.get("reactive_packets")
            if not isinstance(packets, list):
                continue
            trigger_kind = str(trigger.get("trigger_kind", ""))
            trigger_id = trigger.get("_event_id")
            for index, packet in enumerate(packets):
                if not isinstance(packet, Mapping):
                    continue
                eligible = packet.get("reactive_trigger")
                if not isinstance(eligible, str) or eligible != trigger_kind:
                    continue
                target = str(packet.get("target", row_attacker(trigger)))
                if not target or target not in known_ids:
                    continue
                try:
                    amount = max(0.0, float(packet["damage"]))
                except (KeyError, TypeError, ValueError):
                    continue
                event = {
                    "time": float(packet.get("time", row_time(trigger))),
                    "damage": amount,
                    "damage_type": str(packet.get("damage_type", "")),
                    "source_key": str(packet.get("source_key", "")),
                    "source": str(packet.get("source", packet.get("source_key", ""))),
                    "attacker": str(packet.get("attacker", target_id)),
                    "target": target,
                    "sequence": row_sequence(trigger),
                    "event_precision": packet.get("event_precision", "exact"),
                    "_event_id": f"{trigger_id}:reactive:{index}",
                    "_trigger_event_id": trigger_id,
                    "_reactive": True,
                }
                if packet.get("grievous_duration") is not None:
                    event["grievous_duration"] = float(packet["grievous_duration"])
                    event["_wound_source"] = str(packet.get("wound_source", event["source"]))
                    event["_wound_until"] = event["time"] + event["grievous_duration"]
                incoming.setdefault(target, []).append(event)
                outgoing.setdefault(event["attacker"], []).append(event)


def _routing_build(combatant: Combatant, duration: float) -> tuple[list[str], FightFacts]:
    return [str(item.get("name", "")) for item in combatant.items], FightFacts(
        level=int(combatant.level),
        fight_duration_seconds=duration,
        target_bonus_health=0.0,
        holder_is_melee=bool(combatant.stats.get("is_melee", True)),
    )


def _venom_profile(combatant: Combatant, duration: float) -> tuple[float, float] | None:
    owners, facts = _routing_build(combatant, duration)
    venom = walk_venom(owners, facts=facts)
    return None if venom is None else (venom.keep, venom.duration)


def _execution_rider(combatant: Combatant, duration: float) -> Any:
    owners, facts = _routing_build(combatant, duration)
    return walk_execution(owners, facts=facts)


def _simulate_survival(
    combatants: Iterable[Combatant],
    incoming: Mapping[str, list[dict[str, Any]]],
    healing: Mapping[str, list[dict[str, Any]]],
    support_effects: Mapping[str, list[dict[str, Any]]],
    duration: float,
    *,
    annotate: bool = True,
    receipt_events: MutableMapping[str, list[dict[str, Any]]] | None = None,
    work_counters: WorkCounterSink | None = None,
) -> WalkResult:
    combatant_list = list(combatants)
    combatant_by_id = {combatant.participant_id: combatant for combatant in combatant_list}
    reduction_profiles = {
        participant_id: healing_reduction_profiles(combatant.items) for participant_id, combatant in combatant_by_id.items()
    }
    venom_profiles = {participant_id: _venom_profile(combatant, duration) for participant_id, combatant in combatant_by_id.items()}
    states_list = build_states(combatant_list, _below_half_healing_bonuses(combatant_list))
    states: dict[str, dict[str, Any]] = {combatant.participant_id: states_list[index] for index, combatant in enumerate(combatant_list)}
    index_of: dict[str, int] = {combatant.participant_id: index for index, combatant in enumerate(combatant_list)}

    expanded_incoming: dict[str, list[dict[str, Any]]] = defaultdict(list)
    expanded_healing: dict[str, list[dict[str, Any]]] = defaultdict(list)
    redirect_children: dict[str, dict[str, Any]] = {}
    for participant_id, events in healing.items():
        expanded_healing[participant_id].extend(dict(event) for event in events)

    def _insert_receipt_clone(source_event: dict[str, Any], clone: dict[str, Any]) -> None:
        if receipt_events is None:
            return
        attacker = source_event.get("attacker")
        if attacker is None:
            return
        bucket = receipt_events.setdefault(str(attacker), [])
        try:
            index = bucket.index(source_event)
        except ValueError:
            bucket.append(clone)
            return
        while index + 1 < len(bucket):
            following = bucket[index + 1]
            source_id = str(source_event.get("_event_id", ""))
            following_id = str(following.get("_event_id", ""))
            if not source_id or not following_id.startswith(f"{source_id}:"):
                break
            index += 1
        bucket.insert(index + 1, clone)

    deferral_riders: dict[str, Any] = {}
    for participant_id, combatant in combatant_by_id.items():
        if float(combatant.defenses.damage_deferral_fraction) <= 0.0:
            continue
        owners, facts = _routing_build(combatant, duration)
        rider = walk_deferral(owners, facts=facts)
        if rider is None:
            raise ValueError(
                f"{participant_id} resolves a damage deferral and declares no "
                "damage_routing rule that produces one; the walk would defer "
                "damage no declaration priced"
            )
        deferral_riders[participant_id] = rider
    execution_riders = {participant_id: _execution_rider(combatant, duration) for participant_id, combatant in combatant_by_id.items()}
    for participant_id, events in incoming.items():
        for original in events:
            event = original
            attacker_id = row_attacker(event)
            if attacker_id in execution_riders:
                execution = execution_riders[attacker_id]
                by_cast = bool(original.get("execute_declared_by_cast"))
                stamped = float(original.get("execute_threshold_ratio", 0.0) or 0.0)
                if execution is None:
                    if not by_cast:
                        original.pop("execute_threshold_ratio", None)
                        original.pop("execute_source", None)
                elif execution.threshold >= stamped:
                    original["execute_threshold_ratio"] = execution.threshold
                    original["execute_source"] = execution.owner
                    original.pop("execute_declared_by_cast", None)
            target_id = str(event.get("target", participant_id))
            if "redirect_fraction" not in event:
                redirect_fraction = 0.0
                redirect_target = ""
            else:
                try:
                    redirect_fraction = float(event.get("redirect_fraction", 0.0) or 0.0)
                except (TypeError, ValueError):
                    redirect_fraction = 0.0
                redirect_fraction = max(0.0, min(1.0, redirect_fraction))
                redirect_target = str(event.get("redirect_target", ""))
            if redirect_fraction > 0.0 and redirect_target in states:
                original_amount = max(0.0, row_damage(event))
                raw_amount: float | None = None
                if event.get("redirect_pre_mitigation_required"):
                    try:
                        candidate = float(event.get("raw_damage", 0.0) or 0.0)
                    except (TypeError, ValueError):
                        candidate = 0.0
                    if candidate > 0.0 and math.isfinite(candidate):
                        raw_amount = candidate
                    else:
                        damage_type = row_damage_type(event)
                        baseline_key = (
                            "_baseline_effective_armor"
                            if damage_type == "physical"
                            else ("_baseline_effective_mr" if damage_type == "magic" else "")
                        )
                        try:
                            raw_amount = original_amount / rust_kernel.resist_multiplier(float(event[baseline_key]))
                        except (KeyError, TypeError, ValueError, ZeroDivisionError):
                            raw_amount = None
                    if raw_amount is None or not math.isfinite(raw_amount):
                        event["redirect_skipped_reason"] = "pre_mitigation_receipt_unavailable"
                        event["redirect_fraction"] = 0.0
                        expanded_incoming[target_id].append(event)
                        continue

                    source = combatant_by_id.get(row_attacker(event))
                    protected = combatant_by_id.get(target_id)
                    holder = combatant_by_id.get(redirect_target)
                    damage_type = row_damage_type(event)
                    if source is None or protected is None or holder is None:
                        event["redirect_skipped_reason"] = "participant_receipt_unavailable"
                        event["redirect_fraction"] = 0.0
                        expanded_incoming[target_id].append(event)
                        continue

                    declared = event.get("_declared")
                    if declared is not None and declared.routing is not None:
                        event["redirect_skipped_reason"] = "packet_already_routed"
                        event["redirect_fraction"] = 0.0
                        expanded_incoming[target_id].append(event)
                        continue

                    split = {
                        "damage_type": damage_type,
                        "basic_attack": bool(event.get("basic_attack")),
                        "damage_over_time": bool(event.get("damage_over_time")),
                        "source": source,
                        "raw_amount": raw_amount,
                    }
                    protected_share = knights_vow_target_factor(target=protected, **split)
                    holder_share = knights_vow_target_factor(target=holder, **split)
                    if protected_share is None or holder_share is None:
                        event["redirect_skipped_reason"] = "target_mitigation_receipt_unavailable"
                        event["redirect_fraction"] = 0.0
                        expanded_incoming[target_id].append(event)
                        continue
                    direct_amount = raw_amount * (1.0 - redirect_fraction) * protected_share.factor
                    redirected_amount = raw_amount * redirect_fraction * holder_share.factor
                else:
                    direct_amount = original_amount * (1.0 - redirect_fraction)
                    redirected_amount = original_amount * redirect_fraction
                redirected = {
                    **event,
                    "target": redirect_target,
                    "damage": redirected_amount,
                    "_redirected": True,
                    "_redirected_from": target_id,
                    "_redirect_fraction": redirect_fraction,
                    "_trigger_event_id": event.get("_event_id"),
                    "_event_id": f"{event.get('_event_id', '')}:redirect",
                }
                if event.get("redirect_pre_mitigation_required"):
                    redirected["raw_damage"] = raw_amount * redirect_fraction
                    redirected["redirect_pre_mitigation"] = True
                    redirected["redirect_attributed_to"] = row_attacker(event)
                    redirected["_redirect_original_damage"] = original_amount
                    if holder_share.effective_resistance is not None:
                        redirected.pop("_baseline_effective_armor", None)
                        redirected.pop("_baseline_effective_mr", None)
                        redirected[("_baseline_effective_armor" if damage_type == "physical" else "_baseline_effective_mr")] = (
                            holder_share.effective_resistance
                        )
                    if declared is not None:
                        redirected["_declared"] = routed_declaration(declared, redirect_fraction)
                        original["_declared"] = routed_declaration(declared, 1.0 - redirect_fraction)
                redirected["_sk"] = action_key(row_time(redirected), TransitionRank.REACTIVE, redirect_target, redirected)
                redirect_children[str(event.get("_event_id", ""))] = redirected
                expanded_incoming[redirect_target].append(redirected)
                _insert_receipt_clone(event, redirected)
                event.update(
                    target=target_id,
                    damage=direct_amount,
                    _redirect_original_damage=original_amount,
                    _redirected_amount=redirected_amount,
                    _redirect_fraction=redirect_fraction,
                )

            deferral = deferral_riders.get(target_id) if deferral_riders else None
            if (
                deferral is not None
                and not event.get("_deferred")
                and row_damage_type(event) in {"physical", "magic"}
                and row_damage(event) > 0.0
                and "deferred_fraction" not in event
            ):
                event["deferred_fraction"] = deferral.fraction
                event["deferred_duration"] = deferral.duration
                event["deferred_ticks"] = deferral.ticks

            if "deferred_fraction" not in event:
                deferred_fraction, deferred_duration, deferred_ticks = 0.0, 0.0, 0
            else:
                try:
                    deferred_fraction = float(event.get("deferred_fraction", 0.0) or 0.0)
                    deferred_duration = float(event.get("deferred_duration", 0.0) or 0.0)
                    deferred_ticks = int(event.get("deferred_ticks", 0) or 0)
                except (TypeError, ValueError):
                    deferred_fraction, deferred_duration, deferred_ticks = 0.0, 0.0, 0
            if deferred_fraction > 0.0 and deferred_duration > 0.0 and deferred_ticks > 0 and row_damage(event) > 0.0:
                deferred_fraction = min(1.0, deferred_fraction)
                full_amount = float(event["damage"])
                immediate_amount = full_amount * (1.0 - deferred_fraction)
                if receipt_events is not None:
                    original["damage"] = immediate_amount
                    original["_deferred_total"] = full_amount * deferred_fraction
                event = {**event, "damage": immediate_amount, "_deferred_total": full_amount * deferred_fraction}
                tick_amount = full_amount * deferred_fraction / deferred_ticks
                batch_id = str(event.get("_event_id", ""))
                target_state = states[target_id]
                target_state["deferred_batches"][EVENT_SLOTS.slot(batch_id)] = full_amount * deferred_fraction
                target_state["damage_deferral_pending"] += full_amount * deferred_fraction
                for tick in range(1, deferred_ticks + 1):
                    deferred = {
                        **event,
                        "time": row_time(event) + deferred_duration * tick / deferred_ticks,
                        "damage": tick_amount,
                        "damage_type": "true",
                        "source_key": f"deferred_{row_source_key(event)}",
                        "source": f"{event.get('source', row_source_key(event))} (deferred)",
                        "_event_id": f"{event.get('_event_id', '')}:deferred:{tick}",
                        "_trigger_event_id": event.get("_event_id"),
                        "_deferred": True,
                        "_deferred_from": event.get("_event_id"),
                        "_deferred_batch_id": batch_id,
                    }
                    deferred["_sk"] = action_key(row_time(deferred), TransitionRank.DAMAGE, target_id, deferred)
                    expanded_incoming[target_id].append(deferred)
                    _insert_receipt_clone(original, deferred)
            expanded_incoming[target_id].append(event)

    if isinstance(healing, MutableMapping):
        healing.clear()
        healing.update(expanded_healing)
    else:
        healing = expanded_healing

    for participant_id, events in list(expanded_incoming.items()):
        revive = armed_revive(combatant_by_id[participant_id].defenses)
        if revive is None:
            continue
        revive_amount, revive_delay, revive_source, revive_key = revive
        candidates: list[dict[str, Any]] = []
        for index, event in enumerate(events):
            if str(event.get("kind", "")) in {"heal", "regen", "shield", "temporary_health", "revive"}:
                continue
            damage = max(0.0, float(event.get("damage", 0.0) or 0.0))
            if damage <= 0.0:
                continue
            event_time = float(event.get("time", 0.0))
            candidates.append(
                {
                    "time": event_time + revive_delay,
                    "kind": "revive",
                    "amount": revive_amount,
                    "source": revive_source,
                    "source_key": revive_key,
                    "sequence": int(event.get("sequence", index) or index),
                    "delay": revive_delay,
                    "_revive_candidate": True,
                }
            )
        expanded_incoming[participant_id].extend(candidates)
    incoming = expanded_incoming

    def _append_ordered_heal(participant_id: str, event: dict[str, Any]) -> None:
        expanded_healing[participant_id].append(event)
        if isinstance(healing, MutableMapping):
            healing[participant_id] = expanded_healing[participant_id]

    for combatant in combatant_list:
        for event in _warmog_heart_tick_events(combatant, duration):
            _append_ordered_heal(combatant.participant_id, event)

    actions: list[SurvivalAction] = []
    arming = ArmingLedger(arming_stacking())
    for participant_id, events in support_effects.items():
        for support_index, event in enumerate(events):
            event.setdefault("_event_id", f"{participant_id}:support:{support_index}")
            if event.get("kind") == "damage":
                continue
            dropped = arming.admit(str(event.get("source", "")), index_of[participant_id], index_of.get(str(event.get("attacker", "")), -1))
            if dropped is not None:
                event["dedupe"] = dropped.receipt()
                event["applied_amount"] = 0.0
                continue
            arm_rank = support_transition_rank(event)
            actions.append(action_from_event(event, arm_rank, index_of[participant_id], index_of, subject_id=participant_id))
    for participant_id, events in incoming.items():
        subject = index_of[participant_id]
        for event in events:
            phase = TransitionRank.REACTIVE if event.get("_reactive") else TransitionRank.DAMAGE
            actions.append(action_from_event(event, phase, subject, index_of, subject_id=participant_id))
    for participant_id, events in healing.items():
        subject = index_of[participant_id]
        actions.extend(action_from_event(event, TransitionRank.RECOVERY, subject, index_of, subject_id=participant_id) for event in events)
    actions.sort(key=itemgetter(0))
    for slot, action in enumerate(actions):
        actions[slot] = action._replace(aidx=slot)

    redirect_children_actions = {
        EVENT_SLOTS.slot(str(child.event["_trigger_event_id"])): child
        for child in actions
        if child.redirected and child.event is not None and child.event.get("_trigger_event_id") is not None
    }
    ledger = ReceiptLedger(
        actions=actions,
        index_of=index_of,
        compile_event=action_from_event,
        annotating=annotate,
        expanded_healing=expanded_healing,
        healing=healing if isinstance(healing, MutableMapping) else None,
    )
    ctx = TransitionContext(
        duration=duration,
        states=states_list,
        combatants=combatant_list,
        index_of=index_of,
        ledger=ledger,
        regeneration_windows=_regeneration_windows(combatant_list),
        plating_windows=_plating_windows(combatant_list),
        venom_profiles=[venom_profiles.get(combatant.participant_id) for combatant in combatant_list],
        reduction_profiles=[reduction_profiles.get(combatant.participant_id) for combatant in combatant_list],
        redirect_children=redirect_children_actions,
    )
    return walk(actions, ctx, counters=work_counters)


class CoupledSearchContext:
    __slots__ = (
        "actor_params",
        "base_compiler",
        "base_heal_dedup",
        "base_sorted",
        "compiled_walk_enabled",
        "grievous_packs",
        "index_of",
        "kv_redirect_children",
        "main_champion_wounds",
        "main_pair_params",
        "main_request",
        "pair_id_strings",
        "panel_id_strings",
        "panels",
        "roster_actors",
        "roster_champion_wounds",
        "roster_pair_params",
        "thorns_profiles",
        "uncompilable",
        "work_counters",
    )

    def __init__(self, *, work_counters: WorkCounterSink | None = None, compiled_walk_enabled: bool = True) -> None:
        self.panels: dict[tuple[Any, ...], _SignaturePanel] = {}
        self.uncompilable = False
        self.work_counters = work_counters
        self.compiled_walk_enabled = compiled_walk_enabled
        self.roster_actors: list[Combatant] | None = None
        self.actor_params: dict[str, FightParams] = {}
        self.main_request: ActorRequest = ActorRequest()
        self.index_of: dict[str, int] = {}
        self.grievous_packs: dict[int, dict[str, Any]] = {}
        self.thorns_profiles: dict[int, tuple[ThornsEffect, ...]] = {}
        self.main_pair_params: list[tuple[Combatant, FightParams]] = []
        self.roster_pair_params: dict[tuple[str, str], FightParams] = {}
        self.pair_id_strings: dict[str, list[str]] = defaultdict(list)
        self.panel_id_strings: dict[tuple[str, str], list[str]] = defaultdict(list)
        self.roster_champion_wounds: dict[str, dict[str, Any]] = {}
        self.base_compiler: _WalkCompiler | None = None
        self.base_sorted: list[tuple[Any, ...]] = []
        self.base_heal_dedup: dict[int, dict[tuple[str, float], float]] = {}
        self.kv_redirect_children: dict[int, SurvivalAction] = {}
        self.main_champion_wounds: dict[str, Any] | None = None


class _SignaturePanel:
    __slots__ = ("kv_redirect_children", "n_actions", "sig", "sorted_actions")

    def __init__(
        self, base_sorted: list[tuple[Any, ...]], sig: _WalkCompiler, *, kv_redirect_children: dict[int, SurvivalAction] | None = None
    ) -> None:
        self.sig = sig
        self.kv_redirect_children = kv_redirect_children or {}
        self.n_actions = sig.next_aidx
        merged = base_sorted + sorted(sig.actions, key=itemgetter(0))
        merged.sort(key=itemgetter(0))
        self.sorted_actions = merged


def _champion_wounds_of(champion_data: Mapping[str, Any]) -> dict[str, Any]:
    return {str(packet.get("source_key", "")): packet for packet in champion_grievous_wound_sources(champion_data)}


def _roster_champion_wounds(context: CoupledSearchContext, actor: Combatant) -> dict[str, Any]:
    wounds = context.roster_champion_wounds.get(actor.participant_id)
    if wounds is None:
        wounds = _champion_wounds_of(actor.champion_data)
        context.roster_champion_wounds[actor.participant_id] = wounds
    return wounds


def _grievous_packs_for(context: CoupledSearchContext, actor_i: int, profiles: tuple[Any, ...]) -> dict[str, Any]:
    packs = context.grievous_packs.get(actor_i)
    if packs is None:
        packs = {damage_type: _grievous_pack(profiles, damage_type) for damage_type in ("physical", "magic", "true")}
        context.grievous_packs[actor_i] = packs
    return packs


def _context_setup(
    context: CoupledSearchContext,
    params: FightParams,
    enemies: list[ResolvedLoadout],
    allies: list[ResolvedLoadout],
    *,
    champion_name: str,
    level: int,
    pair_result_cache: dict[PairCacheKey, PairView],
    all_actors_by_index: list[Combatant],
) -> None:
    if context.roster_actors is not None:
        return
    for loadout in (*enemies, *allies):
        if loadout.is_practice_dummy:
            continue
        item_receipt = uncompilable_item_receipt(loadout.item_data, loadout_stats=loadout.stats, threshold_ticks_compiled=True)
        if item_receipt is not None:
            raise UncompilableActionError(
                receipt=f"roster:{loadout.champion_data.get('name', '')}:{item_receipt}",
                source=str(loadout.champion_data.get("name", "")),
                invariant=True,
            )
    ally_actors = _roster_actors(allies, "ally")
    enemy_actors = _roster_actors(enemies, "enemy")
    context.roster_actors = [*ally_actors, *enemy_actors]
    context.index_of = {"main": 0}
    for offset, actor in enumerate(context.roster_actors, start=1):
        context.index_of[actor.participant_id] = offset
        context.thorns_profiles[offset] = thorns_effects(list(actor.items))
        _grievous_packs_for(context, offset, healing_reduction_profiles(actor.items))
        if actor.is_practice_dummy:
            continue
        context.actor_params[actor.participant_id] = _actor_params(params, actor)
    context.main_request = ActorRequest.of_params(params)
    main_params = _actor_params(
        params,
        Combatant(
            participant_id="main",
            team="main",
            champion_data={},
            level=0,
            items=(),
            stats={},
            defenses=StartingDefenses(),
            request=context.main_request,
        ),
    )
    context.actor_params["main"] = main_params
    for defender_index, defender in enumerate(enemy_actors):
        pair_params = replace(
            main_params,
            enforce_resource_limits=True,
            roster_target_index=defender_index,
            roster_target_count=len(enemy_actors),
            **target_overrides(defender),
        )
        pair_params.validate_for_champion(champion_name, level)
        context.main_pair_params.append((defender, pair_params))
    for attacker in context.roster_actors:
        if attacker.is_practice_dummy:
            continue
        attacker_params = context.actor_params[attacker.participant_id]
        attacker_params.validate_for_champion(str(attacker.champion_data.get("name", "")), attacker.level)
        if attacker.team == "ally":
            ordered_defenders = list(enumerate(enemy_actors))
            defender_count = len(enemy_actors)
        else:
            ordered_defenders = [(1 + position, defender) for position, defender in enumerate(ally_actors)]
            defender_count = 1 + len(ally_actors)
        for defender_index, defender in ordered_defenders:
            context.roster_pair_params[(attacker.participant_id, defender.participant_id)] = replace(
                attacker_params,
                enforce_resource_limits=True,
                roster_target_index=defender_index,
                roster_target_count=defender_count,
                **target_overrides(defender),
            )

    base = _WalkCompiler(0)
    context.base_heal_dedup = {context.index_of[actor.participant_id]: {} for actor in context.roster_actors}
    support_attached: set[str] = set()
    enemy_attackers = [actor for actor in enemy_actors if not actor.is_practice_dummy]
    base_pairs = [(attacker, defender) for attacker in ally_actors for defender in enemy_actors] + [
        (attacker, defender) for attacker in enemy_attackers for defender in ally_actors
    ]
    enemy_index = {defender.participant_id: index for index, defender in enumerate(enemy_actors)}
    ally_index = {defender.participant_id: index for index, defender in enumerate(ally_actors)}
    for attacker, defender in base_pairs:
        pair_id = (attacker.participant_id, defender.participant_id)
        cache_key = _pair_cache_key(*pair_id, (), _UNPATCHED_RESTORES)
        defender_index = (
            enemy_index.get(defender.participant_id, 0) if attacker.team == "ally" else 1 + ally_index.get(defender.participant_id, -1)
        )
        wounds = _roster_champion_wounds(context, attacker)
        view = pair_result_cache.get(cache_key)
        if view is None:
            view = pair_view(
                _pair_run_fight(
                    context.work_counters,
                    attacker.champion_data,
                    attacker.level,
                    list(attacker.items),
                    params=context.roster_pair_params[pair_id],
                    validated=True,
                ),
                attacker.participant_id,
                defender.participant_id,
                defender_index,
                champion_wounds=wounds,
                amps=AmpRiders(_live_amps_of(attacker, defender, params), _holder_amps_of(attacker, defender, params)),
            )
            pair_result_cache[cache_key] = view
        attacker_i = context.index_of[attacker.participant_id]
        base.add_engine_result(
            PairFight(
                view.engine, attacker.participant_id, defender.participant_id, defender_index, champion_wounds=wounds, amps=view.amps
            ),
            WalkSlots(
                attacker_i,
                context.index_of[defender.participant_id],
                context.grievous_packs[attacker_i],
                params.fight_duration_seconds,
                context.base_heal_dedup[attacker_i],
                context.panel_id_strings[pair_id],
                attacker.team == "enemy",
            ),
        )
        if attacker.team == "ally" and attacker.participant_id not in support_attached:
            base.add_support_templates(
                _attached_support_templates(
                    view, attacker, all_actors_by_index, pair_defender_id=defender.participant_id, damage_events=view.events
                ),
                attacker_i,
                context.index_of,
            )
            support_attached.add(attacker.participant_id)
    for actor in context.roster_actors:
        holder_i = context.index_of[actor.participant_id]
        profiles = context.thorns_profiles[holder_i]
        if not profiles:
            continue
        strikes = [
            (aidx, time_value, sequence, all_actors_by_index[striker_i], striker_i)
            for aidx, time_value, sequence, striker_i in (base.auto_strikes_into.get(holder_i, ()))
        ]
        if strikes:
            base.add_thorns(
                actor,
                holder_i,
                strikes,
                profiles,
                grievous_by_dtype=context.grievous_packs[holder_i],
                duration=params.fight_duration_seconds,
                id_namespace="base",
            )
    for actor in context.roster_actors:
        actor_i = context.index_of[actor.participant_id]
        base.actions.extend(
            action_from_event(event, TransitionRank.RECOVERY, actor_i, context.index_of, subject_id=actor.participant_id)
            for event in _warmog_heart_tick_events(actor, params.fight_duration_seconds)
        )
    kv_children: dict[int, SurvivalAction] = {}
    base_aidx = base.next_aidx
    for kv_holder in all_actors_by_index:
        kv_tether = resolve_knights_vow_tether(kv_holder, all_actors_by_index)
        if kv_tether is None:
            continue
        base_aidx = stage_knights_vow_redirect_actions(base, all_actors_by_index, kv_tether, kv_children, next_aidx=base_aidx)
        base_aidx = stage_knights_vow_heals(base, all_actors_by_index, kv_tether, base_aidx)
    base.next_aidx = base_aidx
    context.kv_redirect_children = kv_children
    context.base_compiler = base
    context.base_sorted = sorted(base.actions, key=itemgetter(0))


def _build_signature_panel(
    context: CoupledSearchContext,
    main: Combatant,
    params: FightParams,
    pair_result_cache: dict[PairCacheKey, PairView],
    *,
    signature: tuple[float | str, ...],
    all_actors: list[Combatant],
) -> _SignaturePanel:
    duration = params.fight_duration_seconds
    base = context.base_compiler
    assert base is not None, "context setup must precede panel builds"
    sig = _WalkCompiler(base.next_aidx)
    roster = context.roster_actors or []
    enemy_actors = [actor for actor in roster if actor.team == "enemy" and not actor.is_practice_dummy]
    ally_count = sum(1 for actor in roster if actor.team == "ally")
    for attacker in enemy_actors:
        cache_key = _pair_cache_key(attacker.participant_id, "main", signature, _UNPATCHED_RESTORES)
        wounds = _roster_champion_wounds(context, attacker)
        view = pair_result_cache.get(cache_key)
        if view is None:
            view = pair_view(
                _pair_run_fight(
                    context.work_counters,
                    attacker.champion_data,
                    attacker.level,
                    list(attacker.items),
                    params=replace(
                        context.actor_params[attacker.participant_id],
                        enforce_resource_limits=True,
                        roster_target_index=0,
                        roster_target_count=1 + ally_count,
                        **target_overrides(main),
                    ),
                    validated=True,
                ),
                attacker.participant_id,
                "main",
                champion_wounds=wounds,
                amps=AmpRiders(_live_amps_of(attacker, main, params), _holder_amps_of(attacker, main, params)),
            )
            pair_result_cache[cache_key] = view
        attacker_i = context.index_of[attacker.participant_id]
        sig.add_engine_result(
            PairFight(view.engine, attacker.participant_id, "main", champion_wounds=wounds, amps=view.amps),
            WalkSlots(
                attacker_i,
                0,
                context.grievous_packs[attacker_i],
                duration,
                dict(context.base_heal_dedup.get(attacker_i) or {}),
                context.panel_id_strings[(attacker.participant_id, "main")],
            ),
        )
        sig.add_support_templates(
            _attached_support_templates(view, attacker, all_actors, pair_defender_id=main.participant_id, damage_events=view.events),
            attacker_i,
            context.index_of,
        )
    sig_children: dict[int, SurvivalAction] = {}
    sig_aidx = sig.next_aidx
    for kv_holder in context.roster_actors:
        kv_tether = resolve_knights_vow_tether(kv_holder, all_actors)
        if kv_tether is None or kv_tether["target"].participant_id != "main":
            continue
        sig_aidx = stage_knights_vow_redirect_actions(sig, all_actors, kv_tether, sig_children, next_aidx=sig_aidx)
    sig.next_aidx = sig_aidx
    return _SignaturePanel(context.base_sorted, sig, kv_redirect_children=sig_children)


def _score_with_search_context(
    champion_data: dict[str, Any],
    level: int,
    items: list[dict[str, Any]],
    params: FightParams,
    *,
    main_stats: dict[str, float],
    main_defenses: StartingDefenses,
    enemies: list[ResolvedLoadout],
    allies: list[ResolvedLoadout],
    pair_result_cache: dict[PairCacheKey, PairView],
    context: CoupledSearchContext,
    reuse_main_stats: bool,
    published: bool,
) -> dict[str, Any]:
    if context.uncompilable:
        raise UncompilableActionError(receipt=_CONTEXT_POISONED_RECEIPT, source=str(champion_data.get("name", "")))
    main_item_receipt = uncompilable_item_receipt(items)
    if main_item_receipt is not None:
        raise UncompilableActionError(receipt=f"main:{main_item_receipt}", source=str(champion_data.get("name", "")))
    if context.roster_actors is None:
        setup_allies = _roster_actors(allies, "ally")
        setup_enemies = _roster_actors(enemies, "enemy")
        placeholder = Combatant(
            participant_id="main",
            team="main",
            champion_data=champion_data,
            level=level,
            items=tuple(items),
            stats=main_stats,
            defenses=main_defenses,
        )
        try:
            _context_setup(
                context,
                params,
                enemies,
                allies,
                champion_name=str(champion_data.get("name", "")),
                level=level,
                pair_result_cache=pair_result_cache,
                all_actors_by_index=[placeholder, *setup_allies, *setup_enemies],
            )
        except UncompilableActionError as exc:
            raise UncompilableActionError(receipt=exc.receipt, source=exc.source, invariant=True) from exc
    if _has_coupled_stat_buff_producer(items, enemies, allies):
        raise UncompilableActionError(
            receipt="coupled_ally_stat_buff_cross_pass",
            source=str(champion_data.get("name", "")),
            invariant=_has_coupled_stat_buff_producer((), enemies, allies),
        )
    duration = params.fight_duration_seconds
    main = Combatant(
        participant_id="main",
        team="main",
        champion_data=champion_data,
        level=level,
        items=tuple(items),
        stats=main_stats,
        defenses=main_defenses,
        request=context.main_request,
    )
    roster = context.roster_actors or []
    all_actors = [main, *roster]
    signature = defensive_signature(main)
    panel = context.panels.get(signature)
    compiled_rung = CompiledFast() if panel is not None else CompiledFull()
    if panel is None:
        try:
            panel = _build_signature_panel(context, main, params, pair_result_cache, signature=signature, all_actors=all_actors)
        except UncompilableActionError as exc:
            raise UncompilableActionError(receipt=exc.receipt, source=exc.source, invariant=True) from exc
        context.panels[signature] = panel

    fresh = _WalkCompiler(panel.n_actions)
    main_profiles = healing_reduction_profiles(main.items)
    main_packs = {damage_type: _grievous_pack(main_profiles, damage_type) for damage_type in ("physical", "magic", "true")}
    main_champion_wounds = context.main_champion_wounds
    if main_champion_wounds is None:
        main_champion_wounds = _champion_wounds_of(main.champion_data)
        context.main_champion_wounds = main_champion_wounds
    reusable_stats = main.stats if reuse_main_stats else None
    heal_dedup: dict[tuple[str, float], float] = {}
    first_result = None
    first_defender: Combatant | None = None
    enemy_actors = [actor for actor in roster if actor.team == "enemy"]
    for defender_index, (defender, pair_params) in enumerate(context.main_pair_params):
        result = _pair_run_fight(
            context.work_counters,
            main.champion_data,
            main.level,
            list(main.items),
            params=pair_params,
            precomputed_stats=reusable_stats,
            validated=True,
            score_only=True,
        )
        if first_result is None:
            first_result = result
            first_defender = defender
        _stamp_ability_instances(result)
        fresh.add_engine_result(
            PairFight(
                result,
                "main",
                defender.participant_id,
                defender_index,
                champion_wounds=main_champion_wounds,
                amps=AmpRiders(_live_amps_of(main, defender, params), _holder_amps_of(main, defender, params)),
            ),
            WalkSlots(
                0,
                context.index_of[defender.participant_id],
                main_packs,
                duration,
                heal_dedup,
                context.pair_id_strings[defender.participant_id],
            ),
        )
    if first_result is not None and first_defender is not None:
        if first_result.get("damage_events_tuple") or not holders_in(main.items, enriched_view_items()):
            support_templates = _support_effect_templates(main, first_result, all_actors, pair_defender_id=first_defender.participant_id)
        else:
            first_defender_id = first_defender.participant_id
            scan_previewed = dropped_pair_previews(result_breakdown(first_result))
            support_scan_events = []
            for index, event in enumerate(result_damage_events(first_result)):
                if row_source_key(event) in scan_previewed:
                    continue
                support_scan_events.append({**event, "target": first_defender_id, "_event_id": f"main:{first_defender_id}:{index}"})
            support_templates = _support_effect_templates(
                main,
                first_result,
                all_actors,
                pair_defender_id=first_defender_id,
                damage_events=support_scan_events,
                target_id=first_defender_id,
            )
        fresh.add_support_templates(support_templates, 0, context.index_of)
    for defender in enemy_actors:
        holder_i = context.index_of[defender.participant_id]
        profiles = context.thorns_profiles[holder_i]
        if not profiles:
            continue
        strikes = [
            (aidx, time_value, sequence, main, 0) for aidx, time_value, sequence, _striker_i in (fresh.auto_strikes_into.get(holder_i, ()))
        ]
        if strikes:
            fresh.add_thorns(
                defender,
                holder_i,
                strikes,
                profiles,
                grievous_by_dtype=context.grievous_packs[holder_i],
                duration=duration,
                id_namespace="fresh",
            )
    main_thorns = thorns_effects(list(main.items))
    if main_thorns:
        strikes = [
            (aidx, time_value, sequence, all_actors[striker_i], striker_i)
            for aidx, time_value, sequence, striker_i in (panel.sig.auto_strikes_into.get(0, ()))
        ]
        if strikes:
            fresh.add_thorns(main, 0, strikes, main_thorns, grievous_by_dtype=main_packs, duration=duration, id_namespace="fresh")

    grey_summary: dict[str, float | str] = {}
    if str(champion_data.get("name", "")) in GREY_HEALTH_RULE_CHAMPIONS and enemy_actors:
        in_records = _grey_action_records(panel.sig.actions, duration, taken=True)
        in_records.extend(_grey_action_records(fresh.actions, duration, taken=True))
        out_records = _grey_action_records(fresh.actions, duration, taken=False)
        main_cast_timeline = list(result_cast_timeline(first_result)) if first_result is not None else []
        receipts = _grey_health_receipts(
            str(champion_data.get("name", "")),
            champion_data,
            level,
            main.stats,
            incoming=in_records,
            outgoing=out_records,
            cast_timeline=main_cast_timeline,
            duration=duration,
            enemy_count=len(enemy_actors),
            ability_ranks=params.ability_ranks,
            champion_options=params.champion_options,
        )
        for index, heal in enumerate(receipts.heals):
            aidx = fresh.next_aidx
            fresh.next_aidx += 1
            fresh.actions.append(grey_health_heal_action(heal.time, heal.source, heal.amount, index, aidx=aidx))
        grey_summary = receipts.summary
        for index, shield in enumerate(receipts.shields):
            aidx = fresh.next_aidx
            fresh.next_aidx += 1
            fresh.actions.append(
                grey_health_shield_action(shield.time, shield.source, shield.amount, shield.window, index=index, aidx=aidx)
            )

    delivery_receipt = modifier_delivery_receipt((fresh, context.base_compiler, panel.sig))
    if delivery_receipt is not None:
        raise UncompilableActionError(receipt=delivery_receipt, source="damage_modifier")
    kv_fresh_aidx = fresh.next_aidx
    for kv_holder in all_actors:
        kv_tether = resolve_knights_vow_tether(kv_holder, all_actors)
        if kv_tether is None or kv_tether["target"].participant_id != "main":
            continue
        kv_fresh_aidx = stage_knights_vow_heals(fresh, all_actors, kv_tether, kv_fresh_aidx)
    fresh.next_aidx = kv_fresh_aidx

    actions = panel.sorted_actions + sorted(fresh.actions, key=itemgetter(0))
    actions = coalesce_darius_q_heals(actions)
    revive_actions, n_actions = revive_candidate_actions(actions, all_actors, fresh.next_aidx)
    if revive_actions:
        actions = actions + revive_actions
    actions.sort(key=itemgetter(0))
    states = build_states(all_actors, _below_half_healing_bonuses(all_actors))
    ledger = ScoreLedger(n_actions, actions=actions, index_of=context.index_of, compile_event=action_from_event)
    venom_packs = [_venom_profile(actor, duration) for actor in all_actors]
    ctx = TransitionContext(
        duration=duration,
        states=states,
        combatants=all_actors,
        index_of=context.index_of,
        ledger=ledger,
        regeneration_windows=_regeneration_windows(all_actors),
        plating_windows=_plating_windows(all_actors),
        venom_profiles=venom_packs,
        redirect_children={**context.kv_redirect_children, **panel.kv_redirect_children},
    )
    base = context.base_compiler
    coverage_reports = fresh.coverage + base.coverage + panel.sig.coverage
    program = roster_program(all_actors)
    walk_result = walk(actions, ctx, counters=context.work_counters, rung=compiled_rung).projected(
        grey_health=grey_summary or None, timeline_coverage=combine_timeline_coverages(coverage_reports, target_count=len(coverage_reports))
    )
    record_rung(context.work_counters, *counter_entry(walk_result.rung))
    rows_by_id = _survival_view.survival_leaves(program, walk_result, DISCARD, _survival_view.participant_paths(program))
    survival_rows = [rows_by_id[actor.participant_id] for actor in all_actors]
    applied = ledger.applied

    count = len(all_actors)
    support_value, healing_output = accumulate_support_values(
        applied, fresh.support_entries, base.support_entries, panel.sig.support_entries, count=count
    )
    totals = accumulate_damage_totals(
        survival_rows,
        applied,
        sig_damage_order=panel.sig.damage_order,
        base_damage_order=base.damage_order,
        fresh_damage_order=fresh.damage_order,
        fresh_thorns_order=fresh.thorns_order,
        base_thorns_order=base.thorns_order,
        count=count,
    )
    return _score_view.score_leaves(
        program,
        walk_result.projected(
            outcomes=[
                _attacker_outcome(
                    {"participant_id": actor.participant_id, "team": actor.team, "champion": actor.champion_data.get("name", "")},
                    totals[index],
                    survival_rows[index],
                    support_value[index],
                    healing_output[index],
                )
                for index, actor in enumerate(all_actors)
            ]
        ),
        LeafWriter() if published else DISCARD,
    )


def _attacker_outcome(
    identity: Mapping[str, Any],
    total_damage: float,
    survival_row: Mapping[str, Any],
    support_value: float,
    healing_output: float,
    *,
    sources: Sequence[Mapping[str, Any]] = (),
    utility_outcomes: Mapping[str, Any] | None = None,
) -> AttackerOutcome:
    return AttackerOutcome(
        participant_id=breakdown_participant_id(identity),
        team=breakdown_team(identity),
        champion=breakdown_champion(identity),
        total_damage=float(total_damage),
        incoming_damage=float(survival_health_damage(survival_row)) + float(survival_shield_absorbed(survival_row)),
        health_damage=survival_health_damage(survival_row),
        shield_absorbed=survival_shield_absorbed(survival_row),
        effective_health=survival_effective_health(survival_row),
        healing_received=survival_healing_received(survival_row),
        healing_reduced=survival_healing_reduced(survival_row),
        support_shield_received=survival_support_shield_received(survival_row),
        support_value=float(support_value),
        healing_output=float(healing_output),
        survived_window=bool(survival_row.get("survived_window")),
        death_time=survival_row.get("death_time"),
        sources=tuple(sources),
        utility_outcomes=utility_outcomes,
    )


@dataclass(frozen=True)
class Composition:
    champion_data: dict[str, Any]
    level: int
    items: list[dict[str, Any]]
    params: FightParams
    main_stats: dict[str, float]
    main_defenses: StartingDefenses
    enemies: list[ResolvedLoadout]
    allies: list[ResolvedLoadout]
    focus_participant_id: str
    pair_result_cache: dict[PairCacheKey, PairView] | None
    include_receipt: bool
    reuse_main_stats: bool
    search_context: CoupledSearchContext | None
    published: bool
    precomputed_main_fights: Mapping[str, tuple[FightParams, dict[str, Any]]] | None = None

    @property
    def work_counters(self) -> WorkCounterSink | None:
        return self.search_context.work_counters if self.search_context else None


def build_participant_timeline(
    champion_data: dict[str, Any],
    level: int,
    items: list[dict[str, Any]],
    params: FightParams,
    *,
    main_stats: dict[str, float],
    main_defenses: StartingDefenses,
    enemies: list[ResolvedLoadout],
    allies: list[ResolvedLoadout],
    focus_participant_id: str = "main",
    pair_result_cache: dict[PairCacheKey, PairView] | None = None,
    include_receipt: bool = True,
    reuse_main_stats: bool = False,
    search_context: CoupledSearchContext | None = None,
    published: bool = True,
    precomputed_main_fights: Mapping[str, tuple[FightParams, dict[str, Any]]] | None = None,
) -> dict[str, Any]:
    request = Composition(
        champion_data=champion_data,
        level=level,
        items=items,
        params=params,
        main_stats=main_stats,
        main_defenses=main_defenses,
        enemies=enemies,
        allies=allies,
        focus_participant_id=focus_participant_id,
        pair_result_cache=pair_result_cache,
        include_receipt=include_receipt,
        reuse_main_stats=reuse_main_stats,
        search_context=search_context,
        published=published,
        precomputed_main_fights=precomputed_main_fights,
    )

    def compose(pass_index: int, patch: ParamPatch | None) -> Any:
        return _compose_pass(request, patch=patch, pass_index=pass_index)

    if params.combat_events is None:
        return run_passes(compose, _cross_pass_dependencies(items, enemies, allies))
    request = replace(
        request, params=replace(params, event_attack_speed_windows=()), pair_result_cache=None, include_receipt=True, search_context=None
    )
    for _ in range(len(params.combat_events) + 2):
        receipt = run_passes(compose, _cross_pass_dependencies(items, enemies, allies))
        windows = tuple(
            AttackSpeedWindow(
                event_id=str(event["event_id"]),
                recipient_id=str(event["target"]),
                start=float(event["time"]),
                end=float(event["time"]) + float(event["duration"]),
                bonus_percent=float(event["bonus_attack_speed_percent"]),
            )
            for event in receipt.get("support_events", ())
            if str(event.get("event_id", "")).startswith("authored:")
            and float(event.get("bonus_attack_speed_percent", 0)) > 0
            and not event.get("skipped_reason")
        )
        if windows == request.params.event_attack_speed_windows:
            return receipt
        request = replace(request, params=replace(request.params, event_attack_speed_windows=windows))
    raise ValueError("Authored support casts did not reach a stable causal timeline")


def _compose_pass(request: Composition, *, patch: ParamPatch | None, pass_index: int) -> Any:
    restores = patch.overrides.get(_RESOURCE_RESTORES) if patch is not None else None
    ally_stat_buffs = patch.overrides.get(_ALLY_STAT_BUFFS) if patch is not None else None
    if restores is not None:
        request = replace(request, params=replace(request.params, resource_restore_events=tuple(restores.get("main", ()))))
    scored = _compiled_lane_pass(request, patch)
    if scored is not None:
        return scored
    roster = _compose_roster(request)
    _refuse_uncertified_casts(request.params, roster)
    ledgers = Ledgers.empty()
    _compose_pair_fights(request, roster, ledgers, restores, ally_stat_buffs)
    if patch is None:
        pending = _resource_restore_request(request, roster, ledgers, pass_index)
        if pending is not None:
            return pending
        buff_pending = _ally_stat_buff_request(request, ledgers)
        if buff_pending is not None:
            return buff_pending
    _schedule_composed_events(request, roster, ledgers)
    grey_summary = _apply_grey_health(_grey_subject(request, roster), ledgers)
    walked = _walk_composition(request, roster, ledgers, grey_summary)
    if not request.include_receipt:
        return _score_view.score_leaves(walked.program, walked.result, LeafWriter() if request.published else DISCARD)
    return _compose_receipt(request.focus_participant_id, roster, ledgers, walked)


def _grey_subject(request: Composition, roster: Roster) -> GreySubject:
    return GreySubject(
        str(request.champion_data.get("name", "")),
        request.champion_data,
        request.level,
        request.main_stats,
        request.params,
        len(roster.enemy_actors),
    )


def _compiled_lane_pass(request: Composition, patch: ParamPatch | None) -> Any | None:
    work_counters = request.work_counters
    if _compiled_lane_is_open(request, patch):
        try:
            scored = _score_with_search_context(
                request.champion_data,
                request.level,
                request.items,
                request.params,
                main_stats=request.main_stats,
                main_defenses=request.main_defenses,
                enemies=request.enemies,
                allies=request.allies,
                pair_result_cache=request.pair_result_cache,
                context=request.search_context,
                reuse_main_stats=request.reuse_main_stats,
                published=request.published,
            )
        except UncompilableActionError as exc:
            if exc.invariant:
                request.search_context.uncompilable = True
            decision = (
                SearchPoisoned(exc.receipt)
                if exc.invariant or exc.receipt == _CONTEXT_POISONED_RECEIPT
                else ReceiptWalk(exc.receipt, FallbackScope.CANDIDATE)
            )
            record_rung(work_counters, *counter_entry(decision))
        else:
            return scored
    elif patch is None:
        record_rung(work_counters, *counter_entry(gate_rung(_GATE_REFUSAL_RECEIPT)))
    return None


def _compose_roster(request: Composition) -> Roster:
    main = main_combatant(
        request.champion_data, request.level, request.items, stats=request.main_stats, defenses=request.main_defenses, params=request.params
    )
    enemy_actors = _roster_actors(request.enemies, "enemy")
    enemy_attackers = [actor for actor in enemy_actors if not actor.is_practice_dummy]
    ally_actors = _roster_actors(request.allies, "ally")
    return Roster(main, ally_actors, enemy_actors, enemy_attackers, [main, *ally_actors, *enemy_actors])


def _refuse_uncertified_casts(params: FightParams, roster: Roster) -> None:
    if params.combat_events is None:
        return
    actors_by_id = {actor.participant_id: actor for actor in roster.all_actors}
    for event in params.combat_events:
        if event.caster_id not in actors_by_id or event.recipient_id not in actors_by_id:
            raise ValueError(f"Cast {event.id}: caster and recipient must exist in the roster")
        caster, recipient = (actors_by_id[event.caster_id], actors_by_id[event.recipient_id])
        if caster.is_practice_dummy or (caster.team == "enemy" and not params.enemies_attack):
            raise ValueError(f"Cast {event.id}: this caster cannot act")
        friendly = (caster.team == "enemy") == (recipient.team == "enemy")
        recipient_kind = "self" if recipient.participant_id == caster.participant_id else "ally" if friendly else "enemy"
        allowed = certified_recipients(caster.champion_data["name"], event.slot)
        if allowed is None or recipient_kind not in allowed:
            raise ValueError(
                f"Cast {event.id}: {caster.champion_data['name']} {event.slot} "
                f"cannot name {recipient_kind!r} as its recipient; certified "
                f"recipients: {list(allowed or ())}"
            )
        if caster.team == "ally" and friendly and not caster.request.ally_effects_enabled:
            raise ValueError(f"Cast {event.id}: enable ally effects for this caster")


class _Pair(NamedTuple):
    attacker: Combatant
    defender: Combatant
    defender_index: int
    defender_count: int
    actor_params: FightParams

    @property
    def cacheable(self) -> bool:
        return self.attacker.participant_id != "main"


class _PairCtx(NamedTuple):
    request: Composition
    roster: Roster
    ledgers: Ledgers
    ordered_item_support_ids: set[str]
    actor_wide_shield_keys: set[tuple[str, str, float]]
    support_attached: set[str]

    @classmethod
    def over(cls, request: Composition, roster: Roster, ledgers: Ledgers) -> _PairCtx:
        return cls(request, roster, ledgers, set(), set(), set())


def _compose_pair_fights(
    request: Composition,
    roster: Roster,
    ledgers: Ledgers,
    restores: Mapping[str, tuple[tuple[float, float], ...]] | None,
    ally_stat_buffs: Mapping[str, Mapping[str, float]] | None = None,
) -> None:
    params = request.params
    ctx = _PairCtx.over(request, roster, ledgers)
    teams = {"main": [roster.main], "ally": roster.ally_actors, "enemy": roster.enemy_attackers}
    attack_groups = (
        ("main", [*roster.enemy_actors]),
        ("ally", [*roster.enemy_actors]),
        ("enemy", [roster.main, *roster.ally_actors] if params.enemies_attack else []),
    )
    for attacker_team, defenders in attack_groups:
        for attacker in teams[attacker_team]:
            if not defenders:
                continue
            actor_params = actor_params_with_resource_restores(params, attacker, restores, ally_stat_buffs)
            for defender_index, defender in enumerate(defenders):
                pair = _Pair(attacker, defender, defender_index, len(defenders), actor_params)
                _fold_pair_view(ctx, pair, _pair_fight_view(ctx, pair))
    for attacker in roster.all_actors:
        if attacker.is_practice_dummy:
            ctx.support_attached.add(attacker.participant_id)
            continue
        if attacker.participant_id in ctx.support_attached:
            continue
        fb_params = actor_params_with_resource_restores(params, attacker, restores, ally_stat_buffs)
        fb_pre = (
            request.precomputed_main_fights.get("__fallback__")
            if attacker.participant_id == "main" and request.precomputed_main_fights
            else None
        )
        fallback = (
            fb_pre[1]
            if fb_pre is not None and fb_pre[0] == fb_params
            else _pair_run_fight(request.work_counters, attacker.champion_data, attacker.level, list(attacker.items), params=fb_params)
        )
        _attach_support_effects(
            attacker,
            fallback,
            roster.all_actors,
            ledgers.support_effects,
            outgoing=ledgers.outgoing,
            incoming=ledgers.incoming,
            denial_receipts=ledgers.item_denial_receipts,
        )
        ctx.support_attached.add(attacker.participant_id)


def _pair_fight_view(ctx: _PairCtx, pair: _Pair) -> PairView:
    request = ctx.request
    pair_params = replace(pair.actor_params, roster_target_index=pair.defender_index, roster_target_count=pair.defender_count)
    cache = request.pair_result_cache if pair.cacheable else None
    ally_stat_sig = tuple(
        sorted(
            [
                *((key, round(float(val), 6)) for key, val in (pair.actor_params.ally_stat_bonuses or {}).items() if val),
                *(
                    (f"as_win:{w.stack_group}:{round(w.start, 6)}:{round(w.end, 6)}", round(float(w.bonus_percent), 6))
                    for w in pair.actor_params.event_attack_speed_windows
                    if w.recipient_id == pair.attacker.participant_id
                ),
            ]
        )
    )
    cache_key = _pair_cache_key(
        pair.attacker.participant_id,
        pair.defender.participant_id,
        (defensive_signature(pair.defender) if pair.defender.participant_id == "main" else ()),
        pair.actor_params.resource_restore_events,
        ally_stat_sig,
    )
    cached = cache.get(cache_key) if cache is not None else None
    if cached is not None:
        return cached
    wanted_params = target_params(pair_params, pair.defender)
    pre_fight: dict[str, Any] | None = None
    if pair.attacker.participant_id == "main" and request.precomputed_main_fights:
        pre_entry = request.precomputed_main_fights.get(pair.defender.participant_id)
        if pre_entry is not None and pre_entry[0] == wanted_params:
            pre_fight = pre_entry[1]
    view = pair_view(
        (
            pre_fight
            if pre_fight is not None
            else _pair_run_fight(
                request.work_counters,
                pair.attacker.champion_data,
                pair.attacker.level,
                list(pair.attacker.items),
                params=wanted_params,
                precomputed_stats=(
                    pair.attacker.stats
                    if request.reuse_main_stats and pair.attacker.participant_id == "main" and not pair.actor_params.ally_stat_bonuses
                    else None
                ),
            )
        ),
        pair.attacker.participant_id,
        pair.defender.participant_id,
        pair.defender_index,
        champion_wounds=_champion_wounds_of(pair.attacker.champion_data),
        amps=AmpRiders(
            _live_amps_of(pair.attacker, pair.defender, request.params), _holder_amps_of(pair.attacker, pair.defender, request.params)
        ),
    )
    if cache is not None:
        cache[cache_key] = view
    if pair.attacker.participant_id == "main" and not ctx.ledgers.main_cast_timeline:
        ctx.ledgers.main_cast_timeline.extend(result_cast_timeline(view.result))
    return view


def _fold_pair_view(ctx: _PairCtx, pair: _Pair, view: PairView) -> None:
    ledgers, result = ctx.ledgers, view.result
    ledgers.coverage_reports.append(result_timeline_coverage(result))
    copy_templates = pair.cacheable and ctx.request.pair_result_cache is not None
    attacker_outgoing = ledgers.outgoing[pair.attacker.participant_id]
    defender_incoming = ledgers.incoming[pair.defender.participant_id]
    for template in view.events:
        enriched = dict(template) if copy_templates else template
        attacker_outgoing.append(enriched)
        defender_incoming.append(enriched)
        _fold_self_shield(ctx, pair.attacker, enriched)
    attacker_healing = ledgers.healing[pair.attacker.participant_id]
    for template in view.heals:
        if template.get("actor_wide"):
            duplicate = any(
                existing.get("actor_wide")
                and existing.get("source") == template.get("source")
                and healed_time(existing) == healed_time(template)
                for existing in attacker_healing
            )
            if duplicate:
                continue
        attacker_healing.append(dict(template) if copy_templates else template)
    if pair.attacker.participant_id not in ctx.support_attached:
        support_templates = _attached_support_templates(
            view,
            pair.attacker,
            ctx.roster.all_actors,
            pair_defender_id=pair.defender.participant_id,
            damage_events=view.events,
            target_id=pair.defender.participant_id,
            denial_receipts=ledgers.item_denial_receipts,
        )
        for template in support_templates:
            packet_template = dict(template) if copy_templates else template
            ledgers.support_effects[template["target"]].append(packet_template)
            if template.get("kind") == "damage":
                ledgers.outgoing[template["attacker"]].append(packet_template)
                ledgers.incoming[template["target"]].append(packet_template)
        ctx.support_attached.add(pair.attacker.participant_id)
    row = ledgers.breakdown[pair.attacker.participant_id]
    row.update(
        {
            "participant_id": pair.attacker.participant_id,
            "team": pair.attacker.team,
            "champion": pair.attacker.champion_data.get("name", ""),
        }
    )
    row["total_damage"] += result_total_damage(result)
    if ctx.request.include_receipt:
        row_sources = row["sources"]
        for source, template in view.source_names.items():
            row_sources.setdefault(source, template)


def _fold_self_shield(ctx: _PairCtx, attacker: Combatant, enriched: MutableMapping[str, Any]) -> None:
    shield_payload = enriched.get("self_shield")
    shield_event_id = str(enriched.get("_event_id", ""))
    if not isinstance(shield_payload, Mapping) or not shield_event_id:
        return
    shield_key = (
        (attacker.participant_id, str(shield_payload.get("source", "")), row_time(enriched)) if shield_payload.get("actor_wide") else None
    )
    if shield_event_id in ctx.ordered_item_support_ids or shield_key in ctx.actor_wide_shield_keys:
        return
    try:
        shield_amount = max(0.0, float(shield_payload["amount"]))
        shield_duration = max(0.0, float(shield_payload["duration"]))
    except (KeyError, TypeError, ValueError):
        ctx.ledgers.item_denial_receipts.append(
            {
                "time": round(row_time(enriched), 3),
                "kind": PacketKind.ITEM_DENIAL.value,
                "source": str(shield_payload.get("source", "Eclipse (Ever Rising Moon)")),
                "reason": "self_shield_payload_unreadable",
                "attacker": attacker.participant_id,
                "target": attacker.participant_id,
                "event_id": shield_event_id,
            }
        )
        return
    if shield_amount <= 0.0 or shield_duration <= 0.0:
        return
    ctx.ledgers.support_effects[attacker.participant_id].append(
        {
            "time": row_time(enriched),
            "kind": "shield",
            "amount": shield_amount,
            "duration": shield_duration,
            "source": str(shield_payload.get("source", "Eclipse (Ever Rising Moon)")),
            "source_key": "shield_Eclipse",
            "attacker": attacker.participant_id,
            "target": attacker.participant_id,
            "target_scope": "self",
            "target_policy": "self",
            "_event_id": f"{shield_event_id}:shield",
            "_trigger_event_id": shield_event_id,
            "_self_shield_rider": True,
            "_rebind_on_ability_hit": bool(shield_payload.get("rebind_on_ability_hit")),
            SUPPORT_RANK_KEY: TransitionRank.LATE_BARRIER,
        }
    )
    ctx.ordered_item_support_ids.add(shield_event_id)
    if shield_key is not None:
        ctx.actor_wide_shield_keys.add(shield_key)


def _resource_restore_request(request: Composition, roster: Roster, ledgers: Ledgers, pass_index: int) -> PassRequest | None:
    resource_restores: dict[str, tuple[tuple[float, float], ...]] = {}
    for actor in roster.all_actors:
        restores, complete = _declared_resource_restores(actor, ledgers.incoming, request.params.fight_duration_seconds)
        if not complete:
            raise incomplete_dependency(
                _cross_pass_dependency(mana_spent_heal_slot(actor.items)),
                pass_index,
                detail=(
                    f"the restore ledger is unavailable for "
                    f"{actor.participant_id}: an incoming champion packet "
                    "does not expose finite pre-mitigation damage"
                ),
            )
        if restores:
            resource_restores[actor.participant_id] = restores
    if not resource_restores:
        return None
    requester = next(actor for actor in roster.all_actors if actor.participant_id in resource_restores)
    return PassRequest(_cross_pass_dependency(mana_spent_heal_slot(requester.items)), resource_restores)


_COUPLED_STAT_BUFF_SOURCES = frozenset({"Ardent Censer — Sanctify", "Staff of Flowing Water — Rapids", "Bandlepipes — Fanfare"})


def _ally_stat_buff_request(request: Composition, ledgers: Ledgers) -> PassRequest | None:
    if request.params.combat_events is not None or not (request.enemies or request.allies):
        return None
    main_pre_ap = float((request.params.ally_stat_bonuses or {}).get("ability_power", 0.0) or 0.0)
    by_recipient_source: dict[str, dict[str, dict[str, float]]] = {}
    as_windows: list[AttackSpeedWindow] = []
    for recipient_id, packets in ledgers.support_effects.items():
        for idx, packet in enumerate(packets):
            if packet.get("kind") != "stat_buff":
                continue
            source = str(packet.get("source", ""))
            if source not in _COUPLED_STAT_BUFF_SOURCES:
                continue
            ap = float(packet.get("ability_power", 0.0) or 0.0)
            ah = float(packet.get("ability_haste", 0.0) or 0.0)
            as_pct = float(packet.get("bonus_attack_speed_percent", 0.0) or 0.0)
            if source == "Staff of Flowing Water — Rapids":
                if recipient_id == packet.get("attacker"):
                    continue
                if recipient_id == "main" and main_pre_ap >= ap > 0.0:
                    continue
            if as_pct > 0.0:
                start = float(packet.get("time", 0.0) or 0.0)
                dur = float(packet.get("duration", 0.0) or 0.0)
                if dur > 0.0:
                    as_windows.append(
                        AttackSpeedWindow(
                            event_id=str(packet.get("_event_id") or f"ally_buff:{recipient_id}:{source}:{idx}"),
                            recipient_id=recipient_id,
                            start=start,
                            end=start + dur,
                            bonus_percent=as_pct,
                            stack_group=source,
                        )
                    )
            if ap <= 0.0 and ah <= 0.0:
                continue
            slot = by_recipient_source.setdefault(recipient_id, {}).setdefault(source, {})
            if ap > 0.0:
                slot["ability_power"] = max(slot.get("ability_power", 0.0), ap)
            if ah > 0.0:
                slot["ability_haste"] = max(slot.get("ability_haste", 0.0), ah)
    if not by_recipient_source and not as_windows:
        return None
    totals: dict[str, Any] = {}
    for recipient_id, sources in by_recipient_source.items():
        merged: dict[str, float] = {}
        for stats in sources.values():
            for key, val in stats.items():
                merged[key] = merged.get(key, 0.0) + val
        if merged:
            totals[recipient_id] = merged
    if as_windows:
        totals["__as_windows__"] = tuple(as_windows)
    if not totals:
        return None
    return PassRequest(_ALLY_STAT_BUFF_DEPENDENCY, totals)


def _schedule_composed_events(request: Composition, roster: Roster, ledgers: Ledgers) -> None:
    schedule_knights_vow(roster.all_actors, ledgers.incoming, ledgers.outgoing, ledgers.support_effects)
    scene = ledgers.scene(roster.all_actors)
    _coalesce_darius_q_heals(ledgers.healing)
    _schedule_thorns_events(scene)
    _schedule_authored_reactive_events(ledgers.incoming, ledgers.outgoing)
    keystone_name = str(getattr(request.params, "keystone", "") or "")
    _schedule_guardian_events(scene, keystone_name=keystone_name)
    _schedule_aftershock_events(scene, keystone_name=keystone_name)
    _schedule_glacial_events(scene, keystone_name=keystone_name)
    _schedule_stormraider_events(scene, keystone_name=keystone_name)
    _schedule_grasp_events(scene, keystone_name=keystone_name)
    if request.params.enemies_attack:
        return
    enemy_ids = {actor.participant_id for actor in roster.enemy_actors}
    for ledger in (ledgers.incoming, ledgers.outgoing):
        for participant_id, events in list(ledger.items()):
            ledger[participant_id] = [event for event in events if row_attacker(event) not in enemy_ids]


def _walk_composition(request: Composition, roster: Roster, ledgers: Ledgers, grey_summary: Mapping[str, float | str]) -> Walked:
    program = roster_program(roster.all_actors, focus=request.focus_participant_id)
    include_receipt = request.include_receipt
    walk_result = _simulate_survival(
        roster.all_actors,
        ledgers.incoming,
        ledgers.healing,
        ledgers.support_effects,
        request.params.fight_duration_seconds,
        annotate=include_receipt,
        receipt_events=ledgers.outgoing if include_receipt else None,
        work_counters=request.work_counters,
    ).projected(
        grey_health=grey_summary or None,
        timeline_coverage=combine_timeline_coverages(ledgers.coverage_reports, target_count=len(ledgers.coverage_reports)),
    )
    survival = _survival_view.survival_leaves(program, walk_result, DISCARD, _survival_view.participant_paths(program))
    for actor in roster.all_actors:
        death_time = survival[actor.participant_id]["death_time"]
        cutoff = request.params.fight_duration_seconds if death_time is None else death_time
        events = [event for event in ledgers.outgoing[actor.participant_id] if row_time(event) <= cutoff]
        row = ledgers.breakdown[actor.participant_id]
        row["total_damage"] = round(sum(row_damage(event) for event in events), 1)
        if not include_receipt:
            row["sources"] = {}
            continue
        source_totals: dict[str, float] = defaultdict(float)
        for event in events:
            source_totals[row_source_key(event)] += row_damage(event)
        row["sources"] = {
            source: {"name": row["sources"].get(source, {}).get("name", source), "total_damage": round(total, 1)}
            for source, total in source_totals.items()
            if total > 0
        }

    utility_by_actor = {
        actor.participant_id: _utility_outcome_receipt(
            actor, ledgers.support_effects.get(actor.participant_id, []), ledgers.outgoing.get(actor.participant_id, [])
        )
        for actor in roster.all_actors
    }
    support_by_attacker: dict[str, float] = defaultdict(float)
    healing_by_attacker: dict[str, float] = defaultdict(float)
    for events in ledgers.support_effects.values():
        for event in events:
            attacker_id = str(event.get("attacker", ""))
            applied = float(event.get("applied_amount", 0.0))
            if event.get("kind") == "damage":
                continue
            support_by_attacker[attacker_id] += applied
            if event.get("kind") == "heal":
                healing_by_attacker[attacker_id] += applied
    outcomes = []
    for actor in roster.all_actors:
        row = ledgers.breakdown[actor.participant_id]
        outcomes.append(
            _attacker_outcome(
                row,
                float(breakdown_total_damage(row)),
                survival[actor.participant_id],
                support_by_attacker[actor.participant_id],
                healing_by_attacker[actor.participant_id],
                sources=list(breakdown_sources(row).values()),
                utility_outcomes=(utility_by_actor[actor.participant_id] if include_receipt else None),
            )
        )
    walk_result = walk_result.projected(outcomes=outcomes)
    return Walked(program, walk_result, survival, _breakdown_view.breakdown(program, walk_result), support_by_attacker)
