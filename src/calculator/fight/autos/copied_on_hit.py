from collections.abc import Sequence
from functools import partial
from typing import Any

from ...ability_spec import AttackClass
from ...event_row_field import required_field
from ...interpreters import secondary_target
from ...survival.pricing import AuthoredDeclaration, BasicAttackSwing, RoutingProvenance
from ..resists import _mitigate
from ..results import OnHitResult, OnHitShare, RotationResult, SpellbladeResult
from ..state import FightState, _damage_inputs
from .decaying_health_walk import DecayingTarget

_copied_field = partial(required_field, kind="copied chain packet", stamper="fight.items.secondary_delivery",)

def _bolt_declaration(state: FightState, slot: "secondary_target.SecondaryTargetSlot", raw_bolt: float) -> tuple[Any, ...]:
    plating = float(state.target_basic_damage_multiplier)
    deterministic = bool(state.deterministic)
    crit_raw = (
        raw_bolt
        * state.crit_multiplier
        * state.target_critical_strike_damage_multiplier
        * plating
        if deterministic
        else raw_bolt * plating
    )
    swing = BasicAttackSwing(
        crit_chance=float(state.crit_chance) if deterministic else 0.0,
        crit_raw_amount=crit_raw,
        basic_damage_flat_reduction=float(state.target_basic_damage_flat_reduction),
        basic_damage_flat_reduction_cap=float(state.target_basic_damage_flat_reduction_cap),
    )
    return tuple(
        AuthoredDeclaration(
            slot.mechanic_id,
            raw_bolt * plating,
            AttackClass.BASIC_ATTACK.value,
            float(state.resists.effective_armor),
        ).delivered_as_a_swing(swing)
    )

def _copied_on_hit_declaration(share: OnHitShare, router_mechanic_id: str) -> tuple[Any, ...] | None:
    mechanic = share.declared_mechanic()
    if mechanic is None:
        return None
    return tuple(AuthoredDeclaration(mechanic, share.raw, AttackClass.OTHER.value,).routed_by(RoutingProvenance(router_mechanic_id, 1.0)))

def _copied_on_hit_shares(state: FightState, on_hits: OnHitResult, effectiveness: float, target_current_health: float,) -> list[OnHitShare]:
    shares: list[OnHitShare] = [share for share in on_hits.static_on_hit_shares if share.mitigated > 0.0]
    for effect in state.per_hit_strikes:
        if not effect.tracks_current_health:
            continue
        raw = (effect.source.raw_damage(_damage_inputs(state, target_current_health=target_current_health)) * effectiveness)
        if raw <= 0.0:
            continue
        shares.append(
            OnHitShare(
                effect.source.previewed_mechanic(),
                effect.source.damage_type,
                _mitigate(raw, effect.source.damage_type, state.resists, state.magic_amp,),
                float(raw),
            )
        )
    return shares

def _copied_packets_by_type(shares: Sequence[OnHitShare]) -> dict[str, float]:
    packets: dict[str, float] = {}
    for share in shares:
        if share.mitigated <= 0.0:
            continue
        packets[share.damage_type] = (packets.get(share.damage_type, 0.0) + share.mitigated)
    return packets

def _copied_on_hit_packet(state: FightState, on_hits: OnHitResult, effectiveness: float, target_current_health: float,) -> dict[str, float]:
    return _copied_packets_by_type(_copied_on_hit_shares(state, on_hits, effectiveness, target_current_health))

def _add_copied_stacking_on_hit_packets(
    state: FightState,
    rotation: RotationResult,
    on_hits: OnHitResult,
    spellblade: SpellbladeResult,
    *,
    copied_events: list[dict[str, Any]],
    proc_indices: Sequence[int],
    swing_times: Sequence[float],
    effectiveness: float,
) -> bool:
    if (not copied_events or not proc_indices or not state.declared.charged_strikes.stacking_on_hits):
        return True
    if len(swing_times) != state.num_auto_attacks:
        return False

    copied_by_auto: dict[int, list[dict[str, Any]]] = {}
    for event, index in zip(copied_events, proc_indices, strict=False):
        copied_by_auto.setdefault(int(index), []).append(event)
    apps = rotation.ability_item_applications

    for effect in state.declared.charged_strikes.stacking_on_hits:
        if effect.counter_trigger == "on_attack":
            continue

        stacks = 0
        on_hit_sequence_index = 0
        for app in apps:
            if not app.on_hit:
                continue
            stacks += 1
            if stacks >= effect.hits_required:
                stacks = 0
            if on_hit_sequence_index in on_hits.phantom_ability_stack_positions:
                stacks += 1
                if stacks >= effect.hits_required:
                    stacks = 0
            on_hit_sequence_index += 1

        for index, swing_time in enumerate(swing_times):
            applications = 1
            if index in on_hits.phantom_hit_autos:
                applications += 1
            if index < spellblade.double_on_hit_procs:
                applications += 1
            for _application in range(applications):
                stacks += 1
                if stacks >= effect.hits_required:
                    stacks = 0

            copied_at_swing = copied_by_auto.get(index, [])
            if not copied_at_swing:
                continue
            for event in copied_at_swing:
                stacks += 1
                if stacks < effect.hits_required:
                    continue
                stacks = 0
                prior_copied_damage = sum(
                    sum(float(amount) for amount in _copied_field(candidate, "packets").values() if isinstance(amount, (int, float)))
                    for candidate in copied_events
                    if candidate is not event
                    and float(_copied_field(candidate, "time")) <= swing_time + 1e-9
                )
                target_current_health = max(0.0, DecayingTarget.ledger_health(state, swing_time) - prior_copied_damage,)
                raw = (effect.source.raw_damage(_damage_inputs(state, target_current_health=target_current_health)) * effectiveness)
                mitigated = _mitigate(raw, effect.source.damage_type, state.resists, state.magic_amp,)
                if effect.source.basic_damage and effect.source.damage_type != "true":
                    mitigated *= state.target_basic_damage_multiplier
                packets = event.setdefault("packets", {})
                packets[effect.source.damage_type] = (packets.get(effect.source.damage_type, 0.0) + mitigated)
                event.setdefault("stacked_copied_sources", []).append(effect.source.item_name)
    return True
