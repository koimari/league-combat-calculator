from collections.abc import Mapping
from types import MappingProxyType
from typing import Any

from ..ability_spec import DamagePart
from ..binary_roots import calculation_coefficient, data_value, spell_object
from .engine import ONHIT, SlotCtx
from .module_helpers import ability_slot, ranked_slot
from .packet_module import build_packet_module, repeat_damage_parser
from .slot_entries import damage_entry, on_hit_entry
from .slot_extract import ability_name, extract_cooldown, extract_named

_ZERI_Q_SPELL = spell_object("Zeri", "ZeriQ")
_ZAP_AP_RATIO = calculation_coefficient(_ZERI_Q_SPELL, "MinDamage")
_ZAP_EXECUTE_AP_RATIO = calculation_coefficient(_ZERI_Q_SPELL, "PassiveExecuteThreshold")

ZERI_P_EXECUTE_RECEIPT: Mapping[str, Any] = MappingProxyType(
    {
        "name": "Living Battery execute range",
        "threshold_level_1": 70.0,
        "threshold_level_20": 170.59,
        "ap_ratio": _ZAP_EXECUTE_AP_RATIO,
        "zap_ap_ratio": _ZAP_AP_RATIO,
        "atom_ids": {
            "execute_threshold": {"atom_id": "ability.bonus _damage.modifier_0", "hash": "9fa7c9206eb1e3c8"},
            "execute_ap_ratio": {"atom_id": "ability.bonus _damage.modifier_1", "hash": "404ba4027bf78118"},
        },
        "source": {
            "wiki": {
                "url": "https://wiki.leagueoflegends.com/en-us/Zeri",
                "revision_id": 4019486,
                "row": "data/champions.json P effects[1] 'Bonus Damage' "
                "(degraded: values survive, units empty)",
            },
            "binary": ("data/bin/characters/zeri.bin.json ZeriQ " "PassiveExecuteThreshold 70.0->160.0 + coefficient 0.2"),
        },
    }
)

PACKET_SHA256 = "f03ac495eb30baef9672e60deb2f448b0da551e22e39c3113cbc0cfee9e1c055"

_BURST_ROUNDS = int(data_value(_ZERI_Q_SPELL, "NumberOfMissiles"))
_BURST_ROUND_TIME_OFFSET = 0.0
_BURST_ROUND_INTERVAL = 0.0

_E_LIGHTNING_ROUNDS_ROUNDS = _BURST_ROUNDS
_E_BONUS_CRIT_MULTIPLIER_AT_MAX = 2.3

@ability_slot("P")
def _living_battery(ctx: SlotCtx, ability: dict[str, Any]) -> dict[str, Any] | None:
    rank = ctx.level
    zap_flat = extract_named(ability, "Per-Level Scaling", rank, ctx.stats, ctx.target)
    ap = ctx.stat("ability_power")
    zap = zap_flat + _ZAP_AP_RATIO * ap
    threshold = extract_named(ability, "Bonus Damage", rank, ctx.stats, ctx.target)
    target_max = ctx.target_stat("target_max_health")
    entry = on_hit_entry(ability_name(ability), zap, "magic")
    if target_max > 0.0:
        entry["execute_threshold_ratio"] = threshold / target_max
        entry["execute_source"] = "Living Battery"
    entry["certified_constants"] = {
        "zap_ap_ratio": _ZAP_AP_RATIO,
        "execute_ap_ratio": _ZAP_EXECUTE_AP_RATIO,
        "threshold_level_1": 70.0,
        "threshold_level_20": 170.59,
    }
    entry["atom_ids"] = {
        "execute_threshold": {"atom_id": "ability.bonus _damage.modifier_0", "hash": "9fa7c9206eb1e3c8"},
        "execute_ap_ratio": {"atom_id": "ability.bonus _damage.modifier_1", "hash": "404ba4027bf78118"},
    }
    entry["detail"] = (
        f"Uncharged zap {zap:.2f} magic per auto; Executes below "
        f"{threshold:.0f} HP (+20% AP) — the full-charge attack, charge "
        f"generation, and the shielded/invulnerable exclusion are named "
        f"out-of-scope boundaries (sources: the cached P degraded rows + "
        f"the binary PassiveExecuteThreshold)"
    )
    return entry

_living_battery.phase = ONHIT

@ranked_slot
def _spark_surge(ctx: SlotCtx, ability: dict[str, Any], rank: int) -> dict[str, Any] | None:
    per_round = extract_named(ability, "Burst Fire Bonus Magic Damage", rank, ctx.stats, ctx.target)
    crit_chance = min(max(float(ctx.stat("critical_strike_chance")) / 100.0, 0.0), 1.0)
    multiplier = 1.0 + (_E_BONUS_CRIT_MULTIPLIER_AT_MAX - 1.0) * crit_chance
    per_round *= multiplier
    total = per_round * _E_LIGHTNING_ROUNDS_ROUNDS
    entry = damage_entry(ability_name(ability), rank, extract_cooldown(ability, rank), total, "magic",)
    entry["parts"] = (
        DamagePart(
            "magic",
            amount=per_round,
            count=_E_LIGHTNING_ROUNDS_ROUNDS,
            time_offset=_BURST_ROUND_TIME_OFFSET,
            hit_interval=_BURST_ROUND_INTERVAL,
        ),
    )
    entry["detail"] = (
        f"{_E_LIGHTNING_ROUNDS_ROUNDS} Burst Fire rounds x {per_round:g} "
        f"bonus magic damage (crit multiplier {multiplier:.3f})"
    )
    return entry

MODULE_CC = {"Q": "none", "W": "slow", "E": "none", "R": "none", "P": "none"}

parse_abilities, SLOTS, ASSUMPTIONS, SOURCES, OPTIONS = build_packet_module(
    "Zeri",
    PACKET_SHA256,
    assumption_overrides=("Burst Fire prices all 7 rounds (Physical Damage per Hit x 7 == " "Total Physical Damage).",),
    single_hit_slots=frozenset({"W", "R"}),
    slot_parsers={
        "P": _living_battery,
        "Q": repeat_damage_parser(
            attr="Physical Damage per Hit",
            dmg_type="physical",
            count=_BURST_ROUNDS,
            time_offset=_BURST_ROUND_TIME_OFFSET,
            hit_interval=_BURST_ROUND_INTERVAL,
        ),
        "E": _spark_surge,
    },
    cc_kinds=MODULE_CC,
)
