from collections.abc import Callable, Mapping
from typing import Any

from ..ability_spec import Disposition
from ..rune_effects import (
    RuneEffect,
    RuneStat,
    RuneStatContext,
    RuneStatGrantEffect,
    RuneValues,
    at_level,
    no_damage_compiler,
    required_leveling,
    shard_row_name,
)

ShardCompiler = Callable[[Mapping[str, Any]], RuneEffect]

_FLAT_GRANTS: Mapping[tuple[int, str], tuple[RuneStat, str]] = {
    (1, "Adaptive Force"): (RuneStat.ADAPTIVE_FORCE, "adaptive_force"),
    (1, "Attack Speed"): (RuneStat.ATTACK_SPEED_PERCENT, "attack_speed_percent"),
    (1, "Cooldown Reduction"): (RuneStat.ABILITY_HASTE, "ability_haste"),
    (2, "Adaptive Force"): (RuneStat.ADAPTIVE_FORCE, "adaptive_force"),
    (2, "Movement Speed"): (RuneStat.MOVE_SPEED_PERCENT, "move_speed_percent"),
    (3, "Health"): (RuneStat.BONUS_HEALTH, "bonus_health"),
}

_LEVELED_GRANTS: Mapping[tuple[int, str], RuneStat] = {
    (2, "Health Scaling"): RuneStat.BONUS_HEALTH,
    (3, "Health Scaling"): RuneStat.BONUS_HEALTH,
}

_GRANT_DISCLOSURES: Mapping[tuple[int, str], tuple[str, ...]] = {
    (2, "Movement Speed"): (
        "The movement speed shard raises the build's movement speed and no "
        "damage number: the fight engine prices a rotation, not the "
        "positioning that reaches it.",
    )
}

_NO_DAMAGE: Mapping[tuple[int, str], tuple[Disposition, str, tuple[str, ...]]] = {
    (3, "Tenacity and Slow Resist"): (
        Disposition.WITHHELD,
        "tenacity and slow resist both shorten crowd control, and the fight "
        "engine carries no crowd-control duration to shorten — it prices a "
        "rotation against a target's health and resistances",
        (
            "The cache parses no number out of this shard's description "
            "either, so no figure the engine could have spent is being "
            "held back.",
        ),
    )
}


def _shard_name(row: int, name: str) -> str:
    return f"{shard_row_name(row)} shard: {name}"


def _flat_grant_compiler(row: int, name: str, stat: RuneStat, key: str) -> ShardCompiler:

    def compile_shard(entry: Mapping[str, Any]) -> RuneStatGrantEffect:
        shard = _shard_name(row, name)
        granted = RuneValues(shard, entry.get("effects", {})).number(key)

        def amount(context: RuneStatContext) -> float:
            del context
            return granted

        return RuneStatGrantEffect(rune_name=shard, stat=stat, amount=amount, disclosures=_GRANT_DISCLOSURES.get((row, name), ()))

    return compile_shard


def _leveled_grant_compiler(row: int, name: str, stat: RuneStat) -> ShardCompiler:
    def compile_shard(entry: Mapping[str, Any]) -> RuneStatGrantEffect:
        shard = _shard_name(row, name)
        by_level = required_leveling(shard, RuneValues(shard, entry.get("effects", {})))

        def amount(context: RuneStatContext) -> float:
            return at_level(by_level, context.level)

        return RuneStatGrantEffect(rune_name=shard, stat=stat, amount=amount, disclosures=_GRANT_DISCLOSURES.get((row, name), ()))

    return compile_shard


def _no_damage_shard_compiler(row: int, name: str, declaration: tuple[Disposition, str, tuple[str, ...]]) -> ShardCompiler:

    def compile_shard(entry: Mapping[str, Any]) -> RuneEffect:
        return no_damage_compiler(_shard_name(row, name), *declaration)(entry)

    return compile_shard


COMPILERS: dict[tuple[int, str], ShardCompiler] = {
    **{(row, name): _flat_grant_compiler(row, name, stat, key) for (row, name), (stat, key) in _FLAT_GRANTS.items()},
    **{(row, name): _leveled_grant_compiler(row, name, stat) for (row, name), stat in _LEVELED_GRANTS.items()},
    **{(row, name): _no_damage_shard_compiler(row, name, declaration) for (row, name), declaration in _NO_DAMAGE.items()},
}
