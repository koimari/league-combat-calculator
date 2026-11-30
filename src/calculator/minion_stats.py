from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass

from .application_errors import ApplicationError

MINION_TYPES = ("melee", "ranged", "siege", "super")

SOURCE_PATCH = "16.15.8024387"

class MinionStatUnavailable(ApplicationError):
    error_code = "minion_stat_unsourced"

@dataclass(frozen=True)
class SourcedMinionBaseStats:
    minion_type: str
    record: str
    health: float
    attack_damage: float
    armor: float
    attack_speed: float
    attack_range: float
    move_speed: float
    health_regen: float
    gold_on_death: float
    experience_on_death: float
    critical_strike_damage_multiplier: float
    attack_speed_ratio: float | None

SOURCE_FIELDS: Mapping[str, str] = {
    "health": "baseHPModifiable",
    "attack_damage": "baseDamageModifiable",
    "armor": "baseArmorModifiable",
    "attack_speed": "attackSpeedModifiable",
    "attack_speed_ratio": "attackSpeedRatioModifiable",
    "attack_range": "attackRangeModifiable",
    "move_speed": "baseMoveSpeedModifiable",
    "health_regen": "baseStaticHPRegenModifiable",
    "gold_on_death": "goldGivenOnDeath",
    "experience_on_death": "expGivenOnDeath",
    "critical_strike_damage_multiplier": "critDamageMultiplier",
}

ABSENT_FROM_EVERY_RECORD: Mapping[str, str] = {"magic_resistance": "baseSpellBlockModifiable"}

_MELEE = SourcedMinionBaseStats(
    minion_type="melee",
    record="Characters/SRU_ChaosMinionMelee/CharacterRecords/Root",
    health=430.0,
    attack_damage=11.0,
    armor=0.0,
    attack_speed=1.25,
    attack_range=110.0,
    move_speed=350.0,
    health_regen=0.0,
    gold_on_death=20.0,
    experience_on_death=62.0,
    critical_strike_damage_multiplier=2.0,
    attack_speed_ratio=1.25,
)

_RANGED = SourcedMinionBaseStats(
    minion_type="ranged",
    record="Characters/SRU_ChaosMinionRanged/CharacterRecords/Root",
    health=275.0,
    attack_damage=19.5,
    armor=0.0,
    attack_speed=0.6669999957084656,
    attack_range=550.0,
    move_speed=350.0,
    health_regen=0.0,
    gold_on_death=14.0,
    experience_on_death=31.0,
    critical_strike_damage_multiplier=2.0,
    attack_speed_ratio=0.6669999957084656,
)

_SIEGE = SourcedMinionBaseStats(
    minion_type="siege",
    record="Characters/SRU_ChaosMinionSiege/CharacterRecords/Root",
    health=750.0,
    attack_damage=36.0,
    armor=0.0,
    attack_speed=1.0,
    attack_range=300.0,
    move_speed=350.0,
    health_regen=0.0,
    gold_on_death=49.0,
    experience_on_death=75.0,
    critical_strike_damage_multiplier=2.0,
    attack_speed_ratio=None,
)

_SUPER = SourcedMinionBaseStats(
    minion_type="super",
    record="Characters/SRU_ChaosMinionSuper/CharacterRecords/Root",
    health=1500.0,
    attack_damage=180.0,
    armor=100.0,
    attack_speed=0.8500000238418579,
    attack_range=170.0,
    move_speed=350.0,
    health_regen=10.0,
    gold_on_death=49.0,
    experience_on_death=75.0,
    critical_strike_damage_multiplier=2.0,
    attack_speed_ratio=0.8500000238418579,
)

MINION_BASE_STATS: Mapping[str, SourcedMinionBaseStats] = {"melee": _MELEE, "ranged": _RANGED, "siege": _SIEGE, "super": _SUPER}

MINION_SCALING_AUTHORITY: Mapping[str, object] = {
    "runtime_available": False,
    "reason": "barracks_config_not_bound_to_classic",
    "source_patch": SOURCE_PATCH,
    "table_found_at": ("game/data/maps/shipping/map11/map11.bin.json" " :: 8 x BarracksConfig / units[].MinionUpgradeStats"),
    "candidates": (
        {
            "entries": ("{147211fb}", "{e61e55a3}"),
            "initial_spawn_seconds": 30.0,
            "upgrade_interval_seconds": 90.0,
            "upgrades_before_late_game_scaling": 5,
        },
        {
            "entries": ("{34854695}", "{e5d995ed}"),
            "initial_spawn_seconds": 50.0,
            "upgrade_interval_seconds": 60.0,
            "upgrades_before_late_game_scaling": 4,
        },
        {
            "entries": ("{40ee1f1a}", "{609d79ca}"),
            "initial_spawn_seconds": 50.0,
            "upgrade_interval_seconds": 60.0,
            "upgrades_before_late_game_scaling": 4,
        },
        {
            "entries": ("{4b1f14b9}", "{ac54b461}"),
            "initial_spawn_seconds": 30.0,
            "upgrade_interval_seconds": 40.0,
            "upgrades_before_late_game_scaling": 5,
        },
    ),
    "searched": (
        "hashes.binentries.txt + hashes.binhashes.txt"
        " -> all 8 entry-name hashes unresolved",
        "map11.bin.json referrer scan"
        " -> 0 referrers; each hash occurs exactly once, as its own key",
        "Maps/Shipping/Map11/Modes/CLASSIC .Configs"
        " -> 13 links, none of type BarracksConfig",
        "Maps/Shipping/Map11/Modes/CLASSIC .AdditionalPropertyDataPaths"
        " -> Maps/ModeSpecificData/{CLASSIC,WASD}, neither present in map11",
        "game/maps/modespecificdata/*.bin.json (15 modes incl. classic)"
        " -> 0 references, 0 BarracksConfig entries",
        "game/data/maps/shipping/common/common.bin.json -> 0 matches",
        "game/data/maps/mapgeometry/map11/ -> materials only",
        "fields BarracksLink / LinkedBarracks -> 0 occurrences in map11",
    ),
    "denied_reads": ("wave_upgrade_count", "upgrade_interval_seconds",),
}

def _require_type(minion_type: str) -> SourcedMinionBaseStats:
    stats = MINION_BASE_STATS.get(minion_type)
    if stats is None:
        raise KeyError(f"MINION_BASE_STATS[{minion_type!r}] does not exist; " f"the sourced types are {', '.join(MINION_TYPES)}")
    return stats

def base_stats(minion_type: str) -> SourcedMinionBaseStats:
    return _require_type(minion_type)

def sourced_stat(minion_type: str, stat: str) -> float:
    stats = _require_type(minion_type)
    searched = ABSENT_FROM_EVERY_RECORD.get(stat)
    if searched is not None:
        raise MinionStatUnavailable(
            f"{stat!r} is not stated for any Summoner's Rift lane minion: "
            f"no minion character record carries {searched!r}. "
            "It is unknown, not zero; supply it explicitly or do not "
            "price it.",
            error_stat=stat,
            minion_type=minion_type,
            searched_field=searched,
            source_patch=SOURCE_PATCH,
        )
    field_name = SOURCE_FIELDS.get(stat)
    if field_name is None:
        raise KeyError(
            f"{stat!r} is not a minion stat; the sourced names are "
            f"{', '.join(sorted(SOURCE_FIELDS))}, and the known-absent "
            f"ones are {', '.join(sorted(ABSENT_FROM_EVERY_RECORD))}"
        )
    value = getattr(stats, stat)
    if value is None:
        raise MinionStatUnavailable(
            f"{stat!r} is not stated for the {minion_type} minion: "
            f"{stats.record} has no {field_name!r} field. "
            "It is unknown, not zero.",
            error_stat=stat,
            minion_type=minion_type,
            searched_field=field_name,
            record=stats.record,
            source_patch=SOURCE_PATCH,
        )
    return float(value)
