from typing import Any

from .. import healing_helpers as _healing
from ..ability_atoms import ability_field, ability_payload
from ..damage_event_row import event_time as _row_time
from .contract_vocabulary import coverage
from .engine import SlotCtx
from .healing_contract import SelfHealCtx, self_healing_rule
from .packet_module import build_packet_module, repeat_damage_parser
from .slot_control import with_control_event
from .slot_extract import extract_value
from .slotlib import stat_buff

PACKET_SHA256 = "0346556b3577caf70cd1fadf59cbec2eb38d07d723625a473330e5c2618b0d4b"

_P_LEVEL_ROW = "Max Health Damage"

def _kings_tribute(compiled):
    def parse(ctx: SlotCtx) -> dict[str, Any] | None:
        entry = compiled(ctx)
        if entry is None:
            return None
        deaths = max(0, int(ctx.option("p_nearby_deaths")))
        if deaths <= 0 or int(ctx.target_stat("roster_target_index")) != 0:
            return entry
        percent = extract_value(ctx.ability("P") or {}, _P_LEVEL_ROW, ctx.level, level=ctx.level)
        amount = percent / 100.0 * float(ctx.target_stat("target_max_health"))
        if amount <= 0.0:
            return entry
        entry["self_heal_state"] = {"deaths": deaths, "amount": amount}
        entry["detail"] = (
            f"{deaths} nearby enemy death(s): {percent:g}% of the dying "
            f"unit's maximum health each ({amount:.1f} against this target)"
        )
        return entry

    return parse

MODULE_CC = {"Q": "slow", "E": "slow", "R": "none", "P": "none", "W": "none"}

parse_abilities, SLOTS, ASSUMPTIONS, SOURCES, OPTIONS = build_packet_module(
    "Trundle",
    PACKET_SHA256,
    single_hit_slots=frozenset({"Q"}),
    cc_kinds=MODULE_CC,
    assumption_overrides=("Subjugate prices the full 4-second drain: per-second x 8 == Total Magic " "Damage and Total Healing.",),
    slot_parsers={
        "R": repeat_damage_parser(
            attr="Magic Damage Per Second",
            dmg_type="magic",
            count=8,
            time_offset=0.5,
            hit_interval=0.5,
            dot_duration=4.0,
            name="Subjugate",
        ),
        "W": stat_buff(
            attr="Bonus Attack Speed",
            stat="bonus_attack_speed",
            apply_to=("bonus_attack_speed",),
            uptime_option="w_zone_uptime",
        ),
    },
    slot_wrappers={"P": _kings_tribute, "E": lambda parser: with_control_event(parser, duration_source="active", magnitude_attr="Slow",)},
)

MODULE_COVERAGE = coverage(no_damage="E")

def derive_self_healing(ctx: SelfHealCtx) -> list[dict[str, Any]]:
    healing = []
    for event in _healing.attributed_events(ctx.damage_events, lambda source, _event: source == "R"):
        dealt = _healing.ledger_pre_mitigation_damage(event)
        _healing.heal_from_damage(healing, event, dealt, "Subjugate", link_to_damage=False)
    tribute = ability_payload(ctx.ability_damages, "passive").get("self_heal_state")
    if isinstance(tribute, dict):
        amount = float(ability_field(tribute, "amount", form="self_heal_state"))
        healing.extend(
            {
                "time": _row_time(payment.event),
                "amount": amount,
                "source": "King's Tribute",
                "kind": "champion_passive",
                "actor_wide": True,
                **_healing.trigger_fields(payment.event),
            }
            for payment in _healing.takedown_payments(int(ability_field(tribute, "deaths", form="self_heal_state")), ctx.damage_events,)
        )
    return healing

SELF_HEALING_RULE = self_healing_rule("Trundle")(derive_self_healing)
