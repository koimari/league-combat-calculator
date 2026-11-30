from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any

from .capabilities import SUPPORT_TARGET_RESOLUTION_SCOPES
from .champions.shared_option_keys import SERAPHINE_ALREADY_SHIELDED
from .champions.slot_extract import extract_named
from .support_bailout import _bailout_denial_rows, _bailout_ramp_metadata
from .support_champion_packets import (
    _morgana_black_shield_metadata, _nami_return_bounce_packet, _target_max_health_shield_metadata,
    _target_missing_health_heal_metadata, _yuumi_best_friend_packet, _yuumi_conversion_shield_packet,
)
from .support_row_metadata import (
    _caster_as_recipient, _invulnerability_timing_metadata, _shield_duration_metadata, _slot_rank, _slot_rows,
    recipient_max_health_ratio,
)
from .support_scan import (
    _SCOPE_OVERRIDES, _SUPPORT_BUFF_SLOTS, _SUPPORT_SLOTS, _SUPPORT_STATE_SLOTS, _ability, _has_support_attributes,
    _sourced_cast_time, _support_profile,
)

def derive_ally_effects(
    champion_data: dict[str, Any],
    level: int,
    stats: dict[str, float],
    cast_timeline: Iterable[dict[str, Any]],
    *,
    ability_ranks: dict[str, int] | None = None,
    champion_options: Mapping[str, Any] | None = None,
) -> list[dict[str, Any]]:
    champion_name = str(champion_data["name"])
    if not _has_support_attributes(champion_data) and not any(
        (champion_name, slot) in _SUPPORT_STATE_SLOTS | _SUPPORT_BUFF_SLOTS
        for slot in ("Q", "W", "E", "R")
    ):
        return []
    effects: list[dict[str, Any]] = []
    requested_ranks = ability_ranks or {}
    options = champion_options or {}
    for slot in _SUPPORT_SLOTS:
        ability = _ability(champion_data, slot)
        if not ability:
            continue
        rank = _slot_rank(champion_data, slot, level, requested_ranks)
        if rank < 1:
            continue
        champion_key = (champion_name, slot)
        rows = _slot_rows(champion_name, slot, ability)
        shield_row = next((row for row in rows if row.kind == "shield"), None)
        heal_row = next((row for row in rows if row.kind == "heal"), None)
        target_self, target_scope = False, ""
        if champion_key in _SUPPORT_STATE_SLOTS | _SUPPORT_BUFF_SLOTS:
            _, _, target_self, target_scope, _ = _support_profile(ability)
            target_scope = _SCOPE_OVERRIDES.get(champion_key, target_scope)
            if target_scope not in SUPPORT_TARGET_RESOLUTION_SCOPES:
                raise ValueError(
                    "Unsupported support target_scope "
                    f"{target_scope!r} for {champion_name} {slot} "
                    f"from source {ability.get('name', slot)!r}; supported "
                    f"scopes: {sorted(SUPPORT_TARGET_RESOLUTION_SCOPES)}"
                )
        if champion_key in _SUPPORT_STATE_SLOTS:
            timing_metadata = _invulnerability_timing_metadata(champion_data, slot)
            casts = [event for event in cast_timeline if event.get("slot") == slot]
            for cast_index, cast in enumerate(casts):
                cast_time = _sourced_cast_time(cast, slot=slot)
                effects.append(
                    {
                        "time": cast_time + timing_metadata["activation_delay"],
                        "kind": "invulnerability",
                        "duration": timing_metadata["duration"],
                        "activation_delay": timing_metadata["activation_delay"],
                        "source": (f"{ability.get('name', slot)} · Invulnerability"),
                        "slot": slot,
                        "target_self": True,
                        "target_scope": target_scope,
                        "rank": rank,
                        "target_selection_key": f"state:{slot}:{cast_index}",
                        **timing_metadata,
                    }
                )
            continue
        if champion_key in _SUPPORT_BUFF_SLOTS:
            ramp = _bailout_ramp_metadata(champion_data, ability, rank, stats)
            for cast_index, cast in enumerate([event for event in cast_timeline if event.get("slot") == slot]):
                cast_time = _sourced_cast_time(cast, slot=slot)
                selection_key = f"buff:{slot}:{cast_index}"
                effects.append(
                    {
                        "time": cast_time,
                        "kind": "stat_buff",
                        "amount": 0.0,
                        "source": f"{ability.get('name', slot)} · Chemtech Formula",
                        "slot": slot,
                        "target_self": target_self,
                        "target_scope": target_scope,
                        "rank": rank,
                        "target_selection_key": selection_key,
                        **ramp,
                    }
                )
                effects.extend(
                    _bailout_denial_rows(
                        ramp,
                        time=cast_time,
                        target_self=target_self,
                        target_scope=target_scope,
                        target_selection_key=selection_key,
                    )
                )
            continue
        if shield_row is None and heal_row is None:
            continue
        casts = [event for event in cast_timeline if event.get("slot") == slot]
        for cast_index, cast in enumerate(casts):
            _sourced_cast_time(cast, slot=slot)
            if shield_row is not None:
                shield_attr = shield_row.attribute
                amount_metadata = {
                    key: value
                    for key, value in _target_max_health_shield_metadata(champion_data, ability, slot, shield_attr, rank=rank).items()
                    if key != "amount"
                }
                amount = extract_named(
                    ability,
                    shield_attr,
                    rank,
                    stats,
                    _caster_as_recipient(stats) if shield_row.recipient_scaled else {},
                )
                shield_scope = shield_row.target_scope
                shield_self = shield_row.target_self
                if amount > 0:
                    event = {
                        "time": _sourced_cast_time(cast, slot=slot),
                        "kind": "shield",
                        "amount": float(amount),
                        "source": f"{ability.get('name', slot)} · {shield_attr}",
                        "slot": slot,
                        "target_self": shield_self,
                        "target_scope": shield_scope,
                        "rank": rank,
                        "target_selection_key": f"shield:{slot}:{cast_index}",
                        **amount_metadata,
                    }
                    if shield_row.recipient_max_health:
                        event["recipient_max_health_ratio"] = (recipient_max_health_ratio(ability, shield_attr, rank))
                    if shield_attr == "Magic Shield Strength":
                        event["shield_pool"] = "magic"
                    if champion_key == ("Morgana", "E"):
                        event.update(_morgana_black_shield_metadata(champion_data, ability, rank, stats))
                    else:
                        event.update(_shield_duration_metadata(champion_data, slot))
                    effects.append(event)
            if heal_row is not None:
                heal_attr = heal_row.attribute
                cast_time = _sourced_cast_time(cast, slot=slot)
                amount_metadata: dict[str, Any] = {}
                heal_time = cast_time
                requires_existing_shield = False
                shield_gate_time: float | None = None
                shield_gate_assumed = False
                if champion_key == ("Seraphine", "W"):
                    amount_metadata = _target_missing_health_heal_metadata(champion_data, slot, heal_attr, rank)
                    duration_metadata = _shield_duration_metadata(champion_data, slot)
                    duration = float(duration_metadata["duration"])
                    heal_time = cast_time + duration
                    shield_gate_assumed = (bool(options.get(SERAPHINE_ALREADY_SHIELDED, False)) and cast_index == 0)
                    requires_existing_shield = not shield_gate_assumed
                    shield_gate_time = cast_time
                amount_metadata.pop("amount", None)
                amount = extract_named(ability, heal_attr, rank, stats, _caster_as_recipient(stats) if heal_row.recipient_scaled else {},)
                source_label = f"{ability.get('name', slot)} · {heal_attr}"
                if amount > 0:
                    event = {
                        "time": heal_time,
                        "kind": "heal",
                        "amount": amount,
                        "source": source_label,
                        "slot": slot,
                        "target_self": heal_row.target_self,
                        "target_scope": heal_row.target_scope,
                        "rank": rank,
                        "target_selection_key": f"heal:{slot}:{cast_index}",
                        **amount_metadata,
                    }
                    if champion_key == ("Seraphine", "W"):
                        event.update(
                            {
                                "requires_existing_shield": requires_existing_shield,
                                "shield_gate_target": "attacker",
                                "shield_gate_time": shield_gate_time,
                                "shield_gate_assumed": shield_gate_assumed,
                            }
                        )
                    effects.append(event)
                    if champion_key == ("Nami", "W"):
                        effects.append(
                            _nami_return_bounce_packet(
                                champion_data,
                                ability,
                                slot,
                                rank,
                                stats=stats,
                                base_amount=amount,
                                cast_time=heal_time,
                                cast_index=cast_index,
                            )
                        )
                    elif champion_key == ("Yuumi", "R"):
                        best_friend = _yuumi_best_friend_packet(
                            champion_data,
                            slot,
                            level,
                            rank,
                            base_amount=amount,
                            cast_time=heal_time,
                            cast_index=cast_index,
                        )
                        effects.append(best_friend)
                        effects.append(_yuumi_conversion_shield_packet(champion_data, event, slot,))
                        effects.append(_yuumi_conversion_shield_packet(champion_data, best_friend, slot,))
    return sorted(effects, key=lambda event: (event["time"], event["kind"]))
