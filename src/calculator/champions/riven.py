from typing import Any

from ..binary_roots import data_value, spell_object
from .engine import BUFF, ONHIT, SlotCtx
from .module_helpers import ability_slot
from .packet_module import build_packet_module
from .ranked_slots import ranked_at
from .slot_entries import damage_entry, on_hit_entry
from .slot_extract import ability_name, extract_cooldown, extract_named

PACKET_SHA256 = "efecdb1959bc6c813777c1d4cf4f8b8befcb4d93093c291c8cf973464d2226b8"

_RIVEN_R_SPELL = spell_object("Riven", "RivenFengShuiEngine")
_R_BONUS_AD_RATIO = data_value(_RIVEN_R_SPELL, "PercentBonusAD")
_R_BUFF_DURATION = data_value(_RIVEN_R_SPELL, "Duration")

_RUNIC_BLADE_CRIT_EFFECTIVENESS = 1.0


@ranked_at("R", 0)
def _blade_of_the_exile(ctx: SlotCtx, ability: dict[str, Any], rank: int) -> dict[str, Any] | None:
    value = _R_BONUS_AD_RATIO * float(ctx.stat("bonus_attack_damage") or 0.0)
    ctx.stats["attack_damage"] = float(ctx.stat("attack_damage") or 0.0) + value
    ctx.stats["bonus_attack_damage"] = float(ctx.stat("bonus_attack_damage") or 0.0) + value
    entry = damage_entry(ability_name(ability), rank, extract_cooldown(ability, rank), 0.0, "physical")
    entry["stat_buff"] = {"bonus_attack_damage": value}
    entry["detail"] = (
        f"+{value:g} bonus attack damage ({_R_BONUS_AD_RATIO * 100:g}% of "
        f"bonus AD) for {_R_BUFF_DURATION:g}s; the Wind Slash is priced "
        "by the R slot"
    )
    return entry


_blade_of_the_exile.phase = BUFF


@ability_slot("P")
def _runic_blade(ctx: SlotCtx, ability: dict[str, Any]) -> dict[str, Any] | None:
    percent = extract_named(ability, "Per-Level Scaling", ctx.level, ctx.stats, ctx.target)
    per_hit = float(ctx.stat("attack_damage") or 0.0) * percent / 100.0
    return on_hit_entry(ability_name(ability), per_hit, "physical", crit_effectiveness=_RUNIC_BLADE_CRIT_EFFECTIVENESS)


_runic_blade.phase = ONHIT

MODULE_CC = {"Q": "none", "W": "stun", "R": "none", "P": "none", "E": "none"}

parse_abilities, SLOTS, ASSUMPTIONS, SOURCES, OPTIONS = build_packet_module(
    "Riven",
    PACKET_SHA256,
    single_hit_slots=frozenset({"Q", "W", "R"}),
    slot_parsers={"R_buff": _blade_of_the_exile, "P": _runic_blade},
    cc_kinds=MODULE_CC,
)
