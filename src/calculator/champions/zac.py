from dataclasses import replace
from typing import Any

from .. import healing_helpers as _healing
from ..ability_spec import DamagePart
from ..binary_roots import data_value, spell_object
from ..damage_event_row import event_time as _row_time
from .engine import SlotCtx, SlotParser
from .healing_contract import SelfHealCtx, self_healing_rule
from .inputs import champion_stat
from .module_helpers import no_damage_slot, ranked_slot
from .packet_module import build_packet_module, first_plus_repeats_parser
from .slot_cc import CC_PER_PART
from .slot_entries import damage_entry
from .slot_extract import ability_name, extract_cooldown, extract_named
from .slotlib import simple_damage

PACKET_SHA256 = "29e792e87270f7bf57970661c6adc97beedb7fa72b05efebcbc3ac4e893107f3"

_ZAC_P_SPELL = spell_object("Zac", "ZacPassiveChunkDrop")
REVIVE_COOLDOWN_SECONDS = data_value(_ZAC_P_SPELL, "ReviveCooldown")
_REVIVE_MAX_HEALTH_RATIO = 0.50
_REVIVE_DELAY_BRACKETS = ((17, 4.0), (13, 5.0), (10, 6.0), (6, 7.0), (1, 8.0))

def starting_revive_defense(level: int, stats: dict[str, float]) -> dict[str, float]:
    delay = next(d for threshold, d in _REVIVE_DELAY_BRACKETS if level >= threshold)
    return {
        "revive_health_amount": float(champion_stat(stats, "health"))
        * _REVIVE_MAX_HEALTH_RATIO,
        "revive_delay": delay,
        "revive_cooldown": REVIVE_COOLDOWN_SECONDS,
    }

@ranked_slot
def _stretching_strikes(ctx: SlotCtx, ability: dict[str, Any], rank: int) -> dict[str, Any] | None:
    per_hit = extract_named(ability, "Magic Damage", rank, ctx.stats, ctx.target)
    entry = damage_entry(ability_name(ability), rank, extract_cooldown(ability, rank), per_hit * 2, "magic",)
    entry["parts"] = (DamagePart("magic", amount=per_hit, time_offset=0.0), DamagePart("magic", amount=per_hit, time_offset=0.25),)
    entry["detail"] = (
        f"both arm strikes: 2 x {per_hit:g} (per-hit 'Magic Damage' x 2 "
        "== the wiki's 'Total Magic Damage' row); the second strike is "
        "the empowered basic-attack replacement"
    )
    return entry

def _lets_bounce(packet_r: SlotParser) -> SlotParser:
    def parse(ctx: SlotCtx) -> dict[str, Any] | None:
        entry = packet_r(ctx)
        if entry is None:
            return None
        entry["parts"] = tuple(
            replace(part, cc_kind="knockback" if index == 0 else "slow")
            for index, part in enumerate(entry.get("parts") or ())
        )
        return entry

    return parse

MODULE_CC = {"Q": "slow", "W": "none", "E": "knockup", "R": CC_PER_PART, "P": "none"}

_cell_division = no_damage_slot(
    "Cell Division deals no enemy damage: the cached 'Max Health "
    "Damage' ratio is Zac's own Goo chunk heal (4% : 8.47% of HIS "
    "maximum health), priced through the self_healing_rule "
    "channel, and the resurrection through "
    "starting_revive_defense.",
    name="Cell Division",
)

parse_abilities, SLOTS, ASSUMPTIONS, SOURCES, OPTIONS = build_packet_module(
    "Zac",
    PACKET_SHA256,
    assumption_overrides=(
        "Let's Bounce! prices the initial bounce plus 3 reduced bounces.",
        "That is per-hit + 3 x reduced per-hit == Total Magic Damage.",
    ),
    single_hit_slots=frozenset({"E"}),
    slot_parsers={
        "W": simple_damage(attr="Magic Damage", source=("W", 0), event_order_certified="single_hit",),
        "R": first_plus_repeats_parser(
            first_attr="Magic Damage Per Hit",
            repeat_attr="Reduced Damage Per Hit",
            repeats=3,
            time_offset=1.0,
            hit_interval=1.0,
            dot_duration=3.0,
        ),
        "Q": _stretching_strikes,
        "P": _cell_division,
    },
    slot_wrappers={"R": _lets_bounce},
    cc_kinds=MODULE_CC,
)

COVERAGE_CHANNELS = {"P": ("starting_revive_defense", "self_healing_rule")}

def derive_self_healing(ctx: SelfHealCtx) -> list[dict[str, Any]]:
    healing = []
    p = _healing.ability_json(ctx.champion_data, "P")
    level = int(champion_stat(ctx.champion_stats, "level"))
    chunk_pct = extract_named(p, "Max Health Damage", level, ctx.champion_stats, {})
    amount = max(0.0, champion_stat(ctx.champion_stats, "health") * chunk_pct / 100.0)

    healing.extend(
        {
            "time": _row_time(event),
            "amount": amount,
            "source": "Cell Division",
            "kind": "champion_passive",
            **_healing.trigger_fields(event),
        }
        for event in _healing.attributed_events(ctx.damage_events, lambda source, _event: source in {"Q", "W", "E", "R"})
    )
    return healing

SELF_HEALING_RULE = self_healing_rule("Zac")(derive_self_healing)
