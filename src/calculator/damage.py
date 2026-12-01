from collections.abc import Iterable, Mapping
from typing import Any

from . import item_effects
from .fight_config import FightConfig
from .interpreters import on_hit_strike
from .ledger_inputs import ShieldOutcomeInputs
from .rust_fight_bridge import run_fight_full

_AUTO_STREAM_PREFIXES = ("auto_attacks", "on_hit_", "spellblade_", "cleave_", "bolt_", "cone_")


def _is_auto_stream_key(key: str) -> bool:
    return key.startswith(_AUTO_STREAM_PREFIXES)


def source_total_damage(entry: Mapping[str, Any]) -> float | None:
    if not isinstance(entry, Mapping):
        return None
    val = entry.get("total_damage")
    if val is None:
        return None
    return float(val)


def source_damage_type(entry: Mapping[str, Any]) -> str:
    return str(entry.get("damage_type", "physical"))


def shield_outcome_inputs(config: FightConfig, items: Iterable[dict[str, Any]]) -> ShieldOutcomeInputs:
    return ShieldOutcomeInputs(
        item_names=tuple(item_effects.resolved_item_name(item) for item in items),
        target_threshold_health_heal=config.target_threshold_health_heal,
    )


def _require_target_class_support(config: FightConfig, items: list[dict[str, Any]]) -> None:
    denials = item_effects.target_class_denials(
        items, config.target_class, adjudicated_mechanics=on_hit_strike.adjudicated_target_class_mechanics
    )
    if denials:
        raise ValueError(f"target_class={config.target_class!r} is not supported by this build: " + "; ".join(denials))


def calculate_fight_damage(
    champion_stats: dict[str, float],
    ability_damages: dict[str, dict[str, Any]],
    items: list[dict[str, Any]],
    config: FightConfig,
    *,
    score_only: bool = False,
    tuple_ledger: bool = False,
    item_options: Mapping[str, Mapping[str, int | float]] | None = None,
    champion_options: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    _require_target_class_support(config, items)
    return run_fight_full(
        champion_stats,
        ability_damages,
        items,
        config,
        score_only=score_only,
        tuple_ledger=tuple_ledger,
        item_options=item_options,
        champion_options=champion_options,
    )


def split_auto_vs_ability(breakdown: Mapping[str, dict[str, Any]]) -> tuple[float, float]:
    auto_attack_damage = 0.0
    ability_damage = 0.0
    redistributed_damage = 0.0

    for key, entry in breakdown.items():
        if entry.get("informational"):
            continue
        dmg = source_total_damage(entry)
        if dmg is None:
            continue
        if "auto_attack_fraction" in entry:
            fraction = float(entry["auto_attack_fraction"])
            auto_attack_damage += dmg * fraction
            ability_damage += dmg * (1.0 - fraction)
        elif _is_auto_stream_key(key):
            auto_attack_damage += dmg
        elif key.startswith("damage_amp_"):
            redistributed_damage += dmg
        else:
            ability_damage += dmg

    pre_amp_total = auto_attack_damage + ability_damage
    if pre_amp_total > 0:
        auto_ratio = auto_attack_damage / pre_amp_total
        auto_attack_damage += redistributed_damage * auto_ratio
        ability_damage += redistributed_damage * (1 - auto_ratio)

    return auto_attack_damage, ability_damage


def split_by_damage_type(breakdown: Mapping[str, dict[str, Any]]) -> dict[str, float]:
    totals = {"physical": 0.0, "magic": 0.0, "true": 0.0}
    redistributed_damage = 0.0

    for entry in breakdown.values():
        if entry.get("informational"):
            continue
        by_type = entry.get("damage_by_type")
        if by_type is not None:
            for dtype, amount in by_type.items():
                totals[dtype] += amount
            continue
        damage = source_total_damage(entry)
        if damage is None:
            continue
        damage_type = source_damage_type(entry)
        if damage_type in totals:
            totals[damage_type] += damage
        else:
            redistributed_damage += damage

    typed_total = sum(totals.values())
    if typed_total > 0:
        for dtype, typed in totals.items():
            totals[dtype] = typed + redistributed_damage * (typed / typed_total)

    return totals
