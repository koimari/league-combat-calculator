import re
from typing import Any

from ..ability_prose import CachedSentence
from ..ability_spec import DamagePart
from .engine import SlotCtx
from .module_helpers import ability_slot
from .packet_module import build_packet_module
from .slot_entries import damage_entry
from .slot_extract import ability_name, find_named_leveling, sum_modifiers

PACKET_SHA256 = "2f20b99c3cd6919e7b81d1fb0cf912d9e02ea8ac475c4c4fa6381bc332407130"

_P_ILLUMINATION_DEFAULT_PROCS = 3

_ILLUMINATION_MARK = CachedSentence(
    re.compile(r"apply a mark to enemies hit for (?P<value>\d+(?:\.\d+)?) seconds"),
    missing=("Lux P: the cached innate no longer states the Illumination mark's " "life ('apply a mark to enemies hit for N seconds')"),
)

@ability_slot()
def _illumination(ctx: SlotCtx, ability: dict[str, Any]) -> dict[str, Any] | None:
    level = ctx.level
    leveling = find_named_leveling(ability, "Per-Level Scaling")
    if leveling is None:
        raise ValueError(
            "Lux P: 'Per-Level Scaling' leveling entry missing from the "
            "ability JSON — cannot compute the Illumination proc"
        )
    per_proc = sum_modifiers(leveling, level, ctx.stats, ctx.target)
    count = max(0, int(ctx.options.get("p_illumination_procs", _P_ILLUMINATION_DEFAULT_PROCS)))
    if count <= 0:
        return None
    entry = damage_entry(ability_name(ability), level, 0.0, per_proc * count, "magic",)
    entry["parts"] = (DamagePart("magic", per_proc),)
    entry["proc_count"] = count
    entry["armed_procs"] = {
        "arming_slots": ("Q", "E", "R"),
        "max_stacks": 1,
        "per_cast": 1,
        "stack_seconds": _ILLUMINATION_MARK.value(ability),
        "armed_at_start": False,
        "requested": ctx.options.get("p_illumination_procs") is not None,
    }
    entry["damage_events"] = [{"time": 0.0, "damage_type": "magic", "damage": per_proc, "event_precision": "exact"} for _ in range(count)]
    entry["event_phase"] = "effect"
    entry["detail"] = (
        f"{count} Illumination proc(s): 30 : 200 (based on level) "
        f"({per_proc:g} at level {level}) + 35% AP bonus magic damage "
        "per post-ability auto / Final Spark"
    )
    return entry

MODULE_CC = {"Q": "root", "E": "slow", "R": "none", "P": "none", "W": "none"}

parse_abilities, SLOTS, ASSUMPTIONS, SOURCES, OPTIONS = build_packet_module(
    "Lux",
    PACKET_SHA256,
    single_hit_slots=frozenset({"Q", "E", "R"}),
    slot_parsers={"P": _illumination},
    cc_kinds=MODULE_CC,
)
