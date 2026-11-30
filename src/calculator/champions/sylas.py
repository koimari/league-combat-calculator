import re
from dataclasses import replace
from typing import Any

from .. import healing_helpers as _healing
from ..ability_prose import CachedSentence
from ..binary_roots import calculation_coefficients, spell_object
from ..damage_event_row import event_damage as _row_damage
from ..damage_event_row import event_time as _row_time
from .contract_vocabulary import coverage
from .engine import SlotCtx
from .healing_contract import SelfHealCtx, self_healing_rule
from .packet_module import build_packet_module
from .shared_option_keys import PASSIVE_PROCS_OPTION
from .slot_extract import ability_name

PACKET_SHA256 = "2c402273f8fc3938c635dbebea26dc7e22901e8a0a07e00ef933ab0d12d77b98"

_SYLAS_PASSIVE_SPELL = spell_object("Sylas", "SylasPassive")
_PRIMARY_COEFFICIENTS = calculation_coefficients(_SYLAS_PASSIVE_SPELL, "PassiveDamage")
_SECONDARY_COEFFICIENTS = calculation_coefficients(_SYLAS_PASSIVE_SPELL, "PassiveAoEDamage")
_PRIMARY_TOTAL_AD_RATIO = _PRIMARY_COEFFICIENTS[0]
_PRIMARY_AP_RATIO = _PRIMARY_COEFFICIENTS[1]
_SECONDARY_TOTAL_AD_RATIO = _SECONDARY_COEFFICIENTS[0]
_SECONDARY_AP_RATIO = _SECONDARY_COEFFICIENTS[1]
_MAX_UNSHACKLED_STACKS = 3
_UNSHACKLED_STACK = CachedSentence(
    re.compile(r"generates a stack of Unshackled for (?P<value>\d+(?:\.\d+)?) seconds"),
    missing=(
        "Sylas P: the cached innate no longer states the Unshackled stack "
        "duration ('generates a stack of Unshackled for N seconds')"
    ),
)

def _chain_lash(packet_q):
    def parse(ctx: SlotCtx) -> dict[str, Any] | None:
        entry = packet_q(ctx)
        if entry is None:
            return None
        entry["parts"] = tuple(replace(part, time_offset=0.0) for part in entry.get("parts") or ())
        return entry

    return parse

def _petricite_burst(packet_passive):
    def parse(ctx: SlotCtx) -> dict[str, Any] | None:
        entry = packet_passive(ctx)
        if entry is None:
            return None
        ability = ctx.ability("P")
        if ability is None:
            return None
        name = ability_name(ability)
        attacks = min(max(int(ctx.option(PASSIVE_PROCS_OPTION)), 0), _MAX_UNSHACKLED_STACKS,)
        total_ad = ctx.stat("attack_damage")
        ability_power = ctx.stat("ability_power")
        modified_total = (_PRIMARY_TOTAL_AD_RATIO * total_ad + _PRIMARY_AP_RATIO * ability_power)
        entry = dict(entry)
        entry["name"] = name
        entry["armed_procs"] = {
            "arming_slots": ("Q", "W", "E", "R"),
            "max_stacks": _MAX_UNSHACKLED_STACKS,
            "per_cast": 1,
            "stack_seconds": _UNSHACKLED_STACK.value(ability),
            "armed_at_start": False,
            "requested": ctx.options.get(PASSIVE_PROCS_OPTION) is not None,
        }
        entry["auto_attack_conversion"] = {
            "name": name,
            "count": attacks,
            "bonus_raw": max(0.0, modified_total - total_ad),
            "damage_type": "magic",
        }
        entry["detail"] = (
            f"{attacks} empowered basic attack(s) REPLACE their ordinary "
            f"swing with {modified_total:.2f} magic damage (130% total AD "
            "+ 30% AP), not bonus damage on top of it; the secondary-target "
            "whirl (40% AD + 20% AP), the nonstandard (175% + 30%) critical "
            "strike, the monster multiplier and the 125% bonus attack speed "
            "are all unmodeled"
        )
        return entry

    return parse

MODULE_CC = {"W": "none", "E": "immobilize", "Q": "slow", "P": "none", "R": "none"}

parse_abilities, SLOTS, ASSUMPTIONS, SOURCES, OPTIONS = build_packet_module(
    "Sylas",
    PACKET_SHA256,
    single_hit_slots=frozenset({"W", "E"}),
    slot_wrappers={"P": _petricite_burst, "Q": _chain_lash},
    cc_kinds=MODULE_CC,
)

MODULE_COVERAGE = coverage(out_of_scope="R")

def derive_self_healing(ctx: SelfHealCtx) -> list[dict[str, Any]]:
    healing = []
    min_heal, max_heal = ctx.ranked_rows("W", "Minimum Heal", "Maximum Heal")
    for payment in ctx.payments(_healing.HealAnchor.CAST, "W"):
        event = payment.event
        if _row_damage(event) <= 0.0:
            continue
        healing.append(
            {
                "time": _row_time(event),
                "amount": 0.0,
                "amount_formula": _healing.missing_health_scaled_heal(min_heal, max_heal),
                "source": "Kingslayer",
                "kind": "champion_ability",
                **_healing.trigger_fields(event),
            }
        )
    return healing

SELF_HEALING_RULE = self_healing_rule("Sylas")(derive_self_healing)
