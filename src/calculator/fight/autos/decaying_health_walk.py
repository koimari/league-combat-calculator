from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, NamedTuple

from ... import item_effects
from ...ability_atoms import ability_field
from ..ledger.event_rows import _finite_numeric_receipt
from ..resists import Resists, _mitigate
from ..state import FightState

class StackingProc(NamedTuple):
    raw: float
    mitigated: float

class OnHitProc(NamedTuple):
    raw: float
    mitigated: float

class DecayedOnHit(NamedTuple):
    total_damage: float
    hits: int
    procs: list[OnHitProc]

@dataclass(slots=True)
class DecayingTarget:
    max_health: float
    current_health: float

    @classmethod
    def at_full(cls, max_health: float) -> "DecayingTarget":
        return cls(max_health, max_health)

    def inputs(self, base_inputs: item_effects.DamageInputs) -> item_effects.DamageInputs:
        return item_effects.DamageInputs(
            champion_stats=base_inputs.champion_stats,
            level=base_inputs.level,
            is_melee=base_inputs.is_melee,
            target_max_health=self.max_health,
            target_current_health=self.current_health,
        )

    def take_proc(self, mitigated: float) -> None:
        self.current_health = max(0.0, self.current_health - mitigated)

    def settle_auto(self, mitigated: float) -> None:
        self.current_health -= mitigated
        self.current_health = max(self.current_health, 0)

    @staticmethod
    def ledger_health(state: "FightState", timestamp: float) -> float:
        dealt = 0.0
        for row in state.breakdown.values():
            if not isinstance(row, (dict, Mapping)):
                continue
            events = row.get("damage_events")
            if not isinstance(events, list):
                continue
            for event in events:
                if not isinstance(event, (dict, Mapping)):
                    continue
                event_time = _finite_numeric_receipt(event.get("time"))
                damage = _finite_numeric_receipt(event.get("damage"))
                if (event_time is not None and damage is not None and event_time < timestamp - 1e-9):
                    dealt += max(0.0, damage)
        return max(0.0, float(state.target_health) - dealt)

class AutoSwings(NamedTuple):
    target_health: float
    num_auto_attacks: int
    auto_damage_per_hit: float
    other_on_hit_per_hit: float
    resists: Resists
    magic_amp: float

def _simulate_stacking_on_hit_damage(
    effect: item_effects.StackingOnHitEffect,
    base_inputs: item_effects.DamageInputs,
    swings: AutoSwings,
    *,
    proc_autos: list[int],
    effectiveness: float = 1.0,
    target_basic_damage_multiplier: float = 1.0,
) -> list[StackingProc]:
    if not proc_autos:
        return []

    proc_counts: dict[int, int] = Counter(proc_autos)

    target = DecayingTarget.at_full(swings.target_health)
    proc_damages: list[StackingProc] = []

    for i in range(swings.num_auto_attacks):
        procs_this_auto = proc_counts.get(i, 0)

        for _ in range(procs_this_auto):
            inputs = target.inputs(base_inputs)
            raw_damage = effect.source.raw_damage(inputs) * effectiveness
            mitigated = _mitigate(raw_damage, effect.source.damage_type, swings.resists, swings.magic_amp,)
            basic_share = 1.0
            if effect.source.basic_damage and effect.source.damage_type != "true":
                mitigated *= target_basic_damage_multiplier
                basic_share = target_basic_damage_multiplier
            proc_damages.append(StackingProc(raw_damage * basic_share, mitigated))
            target.take_proc(mitigated)

        target.settle_auto(swings.auto_damage_per_hit + swings.other_on_hit_per_hit)

    return proc_damages

def _hp_scaled_on_hit_raw(on_hit_data: Mapping[str, Any], target_health: float,) -> Callable[[float], float]:
    percent = on_hit_data.get("current_health_percent")
    if percent is not None:
        share = float(percent) / 100.0
        floor = float(ability_field(on_hit_data, "min_damage", form="on_hit"))
        return lambda current_hp: max(share * current_hp, floor)
    amount = float(ability_field(on_hit_data, "damage_per_hit", form="on_hit"))
    amp = float(ability_field(on_hit_data, "missing_health_amp", form="on_hit"))
    return lambda current_hp: amount * (1.0 + amp * (1.0 - current_hp / target_health if target_health > 0 else 1.0))

def _simulate_hp_scaled_on_hit_procs(
    on_hit_data: dict[str, Any],
    swings: AutoSwings,
    *,
    proc_autos: list[int],
    effectiveness: float = 1.0,
) -> list[float]:
    if not proc_autos:
        return []

    raw_for = _hp_scaled_on_hit_raw(on_hit_data, swings.target_health)
    dmg_type = ability_field(on_hit_data, "damage_type", form="on_hit")
    proc_set = set(proc_autos)

    target = DecayingTarget.at_full(swings.target_health)
    proc_damages: list[float] = []
    for i in range(swings.num_auto_attacks):
        if i in proc_set:
            raw_damage = raw_for(target.current_health) * effectiveness
            mitigated = _mitigate(raw_damage, dmg_type, swings.resists, swings.magic_amp)
            proc_damages.append(mitigated)
            target.take_proc(mitigated)

        target.settle_auto(swings.auto_damage_per_hit + swings.other_on_hit_per_hit)

    return proc_damages

def _simulate_current_health_on_hit(
    effect: item_effects.PerHitEffect,
    base_inputs: item_effects.DamageInputs,
    swings: AutoSwings,
    *,
    phantom_hit_autos: set[int] | None = None,
    double_hit_all: bool = False,
    effectiveness: float = 1.0,
    first_auto_damage_by_auto: Sequence[float] = (),
) -> DecayedOnHit:
    if phantom_hit_autos is None:
        phantom_hit_autos = set()

    target = DecayingTarget.at_full(swings.target_health)
    total_damage = 0.0
    total_hits = 0
    hit_damages: list[OnHitProc] = []

    for i in range(swings.num_auto_attacks):
        procs_this_auto = 1
        if i in phantom_hit_autos:
            procs_this_auto += 1
        if double_hit_all:
            procs_this_auto += 1

        for _ in range(procs_this_auto):
            inputs = target.inputs(base_inputs)
            raw_damage = effect.source.raw_damage(inputs) * effectiveness
            mitigated = _mitigate(raw_damage, effect.source.damage_type, swings.resists, swings.magic_amp,)
            total_damage += mitigated
            total_hits += 1
            hit_damages.append(OnHitProc(raw_damage, mitigated))

            target.take_proc(mitigated)

        on_hit_this_auto = swings.other_on_hit_per_hit
        if i in phantom_hit_autos:
            on_hit_this_auto += swings.other_on_hit_per_hit
        if i < len(first_auto_damage_by_auto):
            on_hit_this_auto += max(0.0, float(first_auto_damage_by_auto[i]))
        target.settle_auto(swings.auto_damage_per_hit + on_hit_this_auto)

    return DecayedOnHit(total_damage, total_hits, hit_damages)
