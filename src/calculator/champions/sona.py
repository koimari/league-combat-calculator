import re
from typing import Any

from ..ability_prose import CachedSentence
from ..cast_event_row import cast_time as _row_cast_time
from ..healing_helpers import ability_json, parsed_rank
from .contract_vocabulary import coverage
from .engine import ONHIT, SlotCtx
from .healing_contract import SelfHealCtx, self_healing_rule
from .module_helpers import buff_window_share
from .packet_module import build_packet_module
from .shared_mechanics import per_level_on_hit
from .slot_cc import CC_PER_PART
from .slot_extract import extract_named

PACKET_SHA256 = "c78392f6b8f667c85594d31be2e6a9c1b7c6504d5cd02e3c5b385271dafc6c06"

_POWER_CHORDS_PER_ROTATION = 1

_POWER_CHORD_AP_RATIO = 0.20


def _power_chord_detail(per_chord: float, chords: int) -> str:
    return (
        f"{chords} Power Chord(s) of {per_chord:.2f} bonus magic damage "
        "(20 : 270 based on level + 20% AP), one per three basic abilities; "
        "the Staccato / Diminuendo / Tempo tag riders are not applied"
    )


def _power_chord(ctx: SlotCtx) -> dict[str, Any] | None:
    return per_level_on_hit(ctx, ap_ratio=_POWER_CHORD_AP_RATIO, count_option="p_power_chords", detail=_power_chord_detail)


_power_chord.phase = ONHIT

_E_GRANT = CachedSentence(
    re.compile(
        r"Sona gains\s+(?P<base>\d+(?:\.\d+)?)%\s*\(\+\s*"
        r"(?P<per_100_ap>\d+(?:\.\d+)?)%\s*per 100 AP\)\s*bonus movement speed"
        r"\s*for\s+(?P<undisturbed>\d+(?:\.\d+)?)\s*seconds",
        re.IGNORECASE,
    ),
    missing=(
        "Sona E (Song of Celerity): the cached active no longer states "
        "'Sona gains <n>% (+ <n>% per 100 AP) bonus movement speed for <n> "
        "seconds' — the self grant cannot be sourced"
    ),
)
_E_DAMAGED_WINDOW = CachedSentence(
    re.compile(r"If she takes damage during this time.*?" r"(?P<value>\d+(?:\.\d+)?)\s*seconds have elapsed", re.IGNORECASE | re.DOTALL),
    missing=(
        "Sona E (Song of Celerity): the cached active no longer states the "
        "damaged window ('<n> seconds have elapsed') — the self grant cannot "
        "be sourced"
    ),
)


def _celerity_grant(ability: dict[str, Any] | None) -> tuple[float, float, float]:
    grant = _E_GRANT.match(ability or {})
    return (float(grant.group("base")), float(grant.group("per_100_ap")), _E_DAMAGED_WINDOW.value(ability or {}))


def _song_of_celerity(packet_e):
    def parse(ctx: SlotCtx) -> dict[str, Any] | None:
        entry = packet_e(ctx)
        if entry is None:
            return None
        base, per_100_ap, window = _celerity_grant(ctx.ability())
        granted = base + per_100_ap * (float(ctx.stat("ability_power") or 0.0) / 100.0)
        published = granted * buff_window_share(ctx, window)
        entry["stat_buff"] = {"move_speed_percent": published}
        entry["detail"] = (
            f"Movement only: the cast's own {base:g}% "
            f"(+ {per_100_ap:g}% per 100 AP) grant ({granted:g}% at this "
            f"build, {published:g}% over the fight window at the sourced "
            f"{window:g}s damaged duration) is published as a "
            "move_speed_percent stat buff, a term in the shared "
            "movement-speed fold. The ranked Melody Bonus to tagged allies "
            "is not published: it needs allied champions."
        )
        return entry

    return parse


MODULE_CC = {"Q": "none", "R": "stun", "P": CC_PER_PART, "W": "none", "E": "none"}

parse_abilities, SLOTS, ASSUMPTIONS, SOURCES, OPTIONS = build_packet_module(
    "Sona",
    PACKET_SHA256,
    single_hit_slots=frozenset({"Q", "R"}),
    slot_parsers={"P": _power_chord},
    slot_wrappers={"E": _song_of_celerity},
    cc_kinds=MODULE_CC,
)

MODULE_COVERAGE = coverage(no_damage="E")


def derive_self_healing(ctx: SelfHealCtx) -> list[dict[str, Any]]:
    heal = extract_named(ability_json(ctx.champion_data, "W"), "Heal", parsed_rank(ctx.ability_damages, "W"), ctx.champion_stats)
    if heal <= 0.0:
        return []
    return [
        {
            "time": _row_cast_time(cast),
            "amount": heal,
            "source": "Aria of Perseverance",
            "kind": "champion_ability",
            "actor_wide": True,
            "target_scope": "self_and_one_teammate",
            "_event_id": f"sona:w:{cast_index}",
        }
        for cast_index, cast in enumerate(ctx.cast_timeline or [])
        if cast.get("slot") == "W"
    ]


SELF_HEALING_RULE = self_healing_rule("Sona")(derive_self_healing)
