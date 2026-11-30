from dataclasses import replace

from ..champions.skill_orders import get_ability_rank
from ..control_spec import ControlScope
from ..data_fetcher import get_champion
from .contract_vocabulary import coverage
from .inputs import champion_stat
from .packet_module import build_packet_module
from .slot_cc import CC_PER_PART
from .slot_control import with_control, with_control_event
from .slot_extract import (build_stats_context, extract_cooldown, extract_named, find_named_leveling,)

PACKET_SHA256 = "9b4c1e8f16ad0424b82b068c7d55f47892f0345ff70020773135903cc8233776"

_Q_FUSE_SECONDS = 3.0

def _time_bomb(compiled):
    def parse(ctx):
        entry = compiled(ctx)
        if entry is None:
            return None
        second_bomb = bool(ctx.option("q_second_bomb"))
        entry["parts"] = tuple(replace(part, time_offset=0.0 if second_bomb else _Q_FUSE_SECONDS) for part in entry.get("parts") or ())
        if second_bomb:
            entry = with_control(lambda _ctx, built=entry: built, kind="stun", duration_attr="Stun Duration", effect_index=2,)(ctx)
        else:
            entry["parts"] = tuple(replace(part, cc_kind="none") for part in entry["parts"])
        entry["cc_reviewed"] = True
        return entry

    return parse

MODULE_CC = {"Q": CC_PER_PART, "E": "slow", "P": "none", "W": "none", "R": "none"}

parse_abilities, SLOTS, ASSUMPTIONS, SOURCES, OPTIONS = build_packet_module(
    "Zilean",
    PACKET_SHA256,
    slot_wrappers={
        "Q": _time_bomb,
        "E": lambda parser: with_control_event(
            parser,
            duration_source="active",
            magnitude_attr="Movement Speed Modifier",
            scope=ControlScope.ONE_TARGET,
        ),
    },
    cc_kinds=MODULE_CC,
)

REVIVE_DELAY_SECONDS = 3.0
_REVIVE_HEAL_ATTRIBUTE = "Heal"
_REVIVE_MAX_RANK = 3

def starting_revive_defense(level: int, stats: dict[str, float]) -> dict[str, float]:
    rank = max(1, min(_REVIVE_MAX_RANK, get_ability_rank("R", level, "Zilean")))
    ability = get_champion("Zilean")["abilities"]["R"][0]
    if find_named_leveling(ability, _REVIVE_HEAL_ATTRIBUTE) is None:
        raise KeyError("Zilean R (Chronoshift): cached leveling row " f"{_REVIVE_HEAL_ATTRIBUTE!r} is missing from data/champions.json")
    cooldown = extract_cooldown(ability, rank)
    if cooldown <= 0.0:
        raise KeyError("Zilean R (Chronoshift): cached cooldown row is missing from " "data/champions.json")
    stats_context = build_stats_context(stats, champion_stat(stats, "ability_power"))
    return {
        "revive_health_amount": extract_named(ability, _REVIVE_HEAL_ATTRIBUTE, rank, stats_context),
        "revive_delay": REVIVE_DELAY_SECONDS,
        "revive_cooldown": cooldown,
    }

MODULE_COVERAGE = coverage(no_damage="PWE")
COVERAGE_CHANNELS = {"R": ("starting_revive_defense",)}
