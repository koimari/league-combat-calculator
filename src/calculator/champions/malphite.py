from typing import Any

from ..ability_spec import DamagePart
from ..binary_roots import calculation_coefficient, spell_object
from .engine import BUFF, SlotCtx
from .module_helpers import ranked_slot
from .packet_module import build_packet_module
from .slot_control import with_control
from .slot_entries import attach_self_shield, damage_entry
from .slot_extract import ability_name, extract_cooldown, extract_named

PACKET_SHA256 = "486c8deb9501df4c594a7d0e7c89daa625c864c627339407758da466dfc7c1e1"

_MALPHITE_SHIELD_SPELL = spell_object("Malphite", "MalphiteShield")
GRANITE_SHIELD_MAX_HP_RATIO = calculation_coefficient(_MALPHITE_SHIELD_SPELL, "TotalShield")
_DEFAULT_FIGHT_WINDOW_SECONDS = 5.0


def _seismic_shard(packet_q):
    def parse(ctx: SlotCtx) -> dict[str, Any] | None:
        entry = packet_q(ctx)
        rank = int(entry.get("rank", 0) or 0) if entry is not None else 0
        if entry is None or rank < 1:
            return entry
        shield = GRANITE_SHIELD_MAX_HP_RATIO * ctx.stat("health")
        try:
            window = float(ctx.options.get("fight_duration_seconds"))
        except (TypeError, ValueError):
            window = _DEFAULT_FIGHT_WINDOW_SECONDS
        if not window or window <= 0.0:
            window = _DEFAULT_FIGHT_WINDOW_SECONDS
        return attach_self_shield(
            entry,
            amount=shield,
            duration=float(window),
            source="Granite Shield",
            detail=(
                f"Q carries Granite Shield's pre-fight barrier: {shield:g} "
                f"({GRANITE_SHIELD_MAX_HP_RATIO * 100:g}% of max HP), until "
                f"broken (modeled as the {window:g}s fight window)"
            ),
        )

    return parse


@ranked_slot
def _thunderclap(ctx: SlotCtx, ability: dict[str, Any], rank: int) -> dict[str, Any] | None:
    armor_grant = extract_named(ability, "Increased Bonus Armor", rank, ctx.stats, ctx.target)
    if armor_grant > 0.0:
        ctx.stats["armor"] = ctx.stat("armor") + armor_grant
        ctx.stats["bonus_armor"] = ctx.stat("bonus_armor") + armor_grant
    on_hit_bonus = extract_named(ability, "Additional Physical Damage", rank, ctx.stats, ctx.target)
    cone = extract_named(ability, "Physical Damage", rank, ctx.stats, ctx.target)
    total = on_hit_bonus + cone
    entry = damage_entry(ability_name(ability), rank, extract_cooldown(ability, rank), total, "physical")
    entry["parts"] = (DamagePart("physical", on_hit_bonus), DamagePart("physical", cone))
    entry["event_order_certified"] = "single_hit"
    entry["detail"] = (
        f"empowered-attack on-hit {on_hit_bonus:g} (Additional Physical "
        f"Damage) + single-target cone {cone:g} (Physical Damage); W "
        f"passive grants {armor_grant:g} bonus armor (tripled while "
        "Granite Shield is active) feeding E's and W's armor ratios"
    )
    return entry


_thunderclap.phase = BUFF


def _unstoppable_force(packet_r):
    return with_control(packet_r, duration_attr="Knock Up Duration")


MODULE_CC = {"Q": "slow", "W": "none", "E": "cripple", "R": "knockup", "P": "none"}

parse_abilities, SLOTS, ASSUMPTIONS, SOURCES, OPTIONS = build_packet_module(
    "Malphite",
    PACKET_SHA256,
    single_hit_slots=frozenset({"E", "Q", "R"}),
    slot_parsers={"W": _thunderclap},
    slot_wrappers={"Q": _seismic_shard, "R": _unstoppable_force},
    cc_kinds=MODULE_CC,
)
