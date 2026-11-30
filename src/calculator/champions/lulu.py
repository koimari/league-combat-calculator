from typing import Any

from ..binary_roots import data_value, spell_object
from ..control_spec import ControlScope
from .engine import BUFF, ONHIT, SlotCtx
from .module_helpers import ability_slot, buff_window_share, ranked_slot, steroid_entry
from .packet_module import build_packet_module
from .shared_option_keys import LULU_WHIMSY_TARGET, LULU_WILD_GROWTH_TARGET
from .slot_cc import CC_PER_PART
from .slot_control import with_control_event
from .slot_entries import STEROID_ZERO, damage_entry, on_hit_entry
from .slot_extract import ability_name, extract_cooldown, extract_named, extract_value

_LULU_P_SPELL = spell_object("Lulu", "LuluPassive")
_PIX_BOLTS_DEFAULT = int(data_value(_LULU_P_SPELL, "NumberOfBolts"))
_PIX_BOLT_AP_RATIO = data_value(_LULU_P_SPELL, "APRatioPerHit")
_R_DURATION_SECONDS = data_value(spell_object("Lulu", "LuluR"), "BuffDuration")
_SELF_CAST = "self"
_ALLY_CAST = "ally"
_ENEMY_CAST = "enemy"

PACKET_SHA256 = "415ac434abcaefd90a9a1ccf061d7d9b31cde1a7179b7ad7de8e6e83b6b46eef"

@ability_slot("P")
def _pix_bolts(ctx: SlotCtx, ability: dict[str, Any]) -> dict[str, Any] | None:
    bolts = min(max(int(ctx.options.get("lulu_pix_bolts", _PIX_BOLTS_DEFAULT)), 0), 3)
    if bolts <= 0:
        return None
    per_bolt_flat = extract_named(ability, "Per-Level Scaling", ctx.level, ctx.stats, ctx.target)
    ap = float(ctx.stat("ability_power"))
    per_bolt = per_bolt_flat + _PIX_BOLT_AP_RATIO * ap
    return on_hit_entry(ability_name(ability), per_bolt * bolts, "magic",)

_pix_bolts.phase = ONHIT

@ranked_slot
def _whimsy(ctx: SlotCtx, ability: dict[str, Any], rank: int) -> dict[str, Any] | None:
    target = str(ctx.option(LULU_WHIMSY_TARGET))
    granted = extract_value(ability, "Bonus Attack Speed", rank)
    duration = extract_value(ability, "Effect Duration", rank)
    share = buff_window_share(ctx, duration) if target == _SELF_CAST else 0.0
    bonus_as = granted * share
    entry = steroid_entry(
        ability,
        rank,
        {"bonus_attack_speed": bonus_as},
        _cast_detail(
            target,
            self_text=(
                f"+{granted:g}% bonus attack speed for {duration:g}s "
                f"({bonus_as:g}% over the fight window); the cast's 25% "
                "(+5% per 100 AP) movement speed has no stat_buff key"
            ),
            ally_text=(
                f"cast on an ally: the same +{granted:g}% for {duration:g}s "
                "reaches the roster through the ally-support scanner, not "
                "this slot"
            ),
            enemy_text=(
                "cast on an enemy: the sourced Disable Duration polymorph "
                "(1.2-2s) and its disarm; the branch grants no attack speed"
            ),
        ),
    )
    if target == _ENEMY_CAST:
        entry = with_control_event(
            lambda _ctx, built=entry: built,
            kind="polymorph",
            duration_attr="Disable Duration",
            scope=ControlScope.ONE_TARGET,
        )(ctx)
    return entry

_whimsy.phase = BUFF

@ranked_slot
def _wild_growth(ctx: SlotCtx, ability: dict[str, Any], rank: int) -> dict[str, Any] | None:

    target = str(ctx.option(LULU_WILD_GROWTH_TARGET))
    granted = extract_named(ability, "Bonus Health", rank, ctx.stats, ctx.target)
    on_self = target == _SELF_CAST
    bonus_health = granted if on_self else 0.0
    if on_self:
        ctx.stats["bonus_health"] = ctx.stat("bonus_health") + bonus_health
        ctx.stats["health"] = ctx.stat("health") + bonus_health
    entry = damage_entry(ability_name(ability), rank, extract_cooldown(ability, rank), 0.0, "physical", zero_policy=STEROID_ZERO,)
    entry["stat_buff"] = {"bonus_health": bonus_health}
    entry["detail"] = _cast_detail(
        target,
        self_text=(
            f"+{granted:g} bonus health for {_R_DURATION_SECONDS:g}s; the "
            "knock-up and the lingering slow are control the engine "
            "records as kinds, not magnitudes"
        ),
        ally_text=(f"cast on an ally: the same +{granted:g} bonus health is the " "roster's, not this fighter's"),
        enemy_text="",
    )
    return entry

_wild_growth.phase = BUFF

def _cast_detail(target: str, *, self_text: str, ally_text: str, enemy_text: str) -> str:
    if target == _SELF_CAST:
        return self_text
    if target == _ENEMY_CAST and enemy_text:
        return enemy_text
    return ally_text

MODULE_CC = {"Q": "slow", "E": "none", "P": "none", "W": CC_PER_PART, "R": "knockup"}

parse_abilities, SLOTS, ASSUMPTIONS, SOURCES, OPTIONS = build_packet_module(
    "Lulu",
    PACKET_SHA256,
    single_hit_slots=frozenset({"Q", "E"}),
    slot_parsers={"P": _pix_bolts, "W": _whimsy, "R": _wild_growth},
    cc_kinds=MODULE_CC,
)

OPTIONS.extend(
    [
        {
            "key": "lulu_pix_bolts",
            "type": "int",
            "default": _PIX_BOLTS_DEFAULT,
            "min": 0,
            "max": 3,
            "label": "Pix bolts per basic attack",
            "rotation": {"role": "self_state", "slot": "P"},
        },
        {
            "key": LULU_WHIMSY_TARGET,
            "type": "select",
            "default": _SELF_CAST,
            "label": "Whimsy (W) cast on",
            "rotation": {
                "role": "self_state",
                "slot": "W",
                "note": ("Names who W lands on; only the self branch reaches " "this fighter's stats."),
            },
            "choices": [
                {"value": _SELF_CAST, "label": "Lulu herself"},
                {"value": _ALLY_CAST, "label": "An allied champion"},
                {"value": _ENEMY_CAST, "label": "An enemy (polymorph)"},
            ],
        },
        {
            "key": LULU_WILD_GROWTH_TARGET,
            "type": "select",
            "default": _SELF_CAST,
            "label": "Wild Growth (R) cast on",
            "rotation": {
                "role": "self_state",
                "slot": "R",
                "note": ("Names who R lands on; only the self branch reaches " "this fighter's stats."),
            },
            "choices": [{"value": _SELF_CAST, "label": "Lulu herself"}, {"value": _ALLY_CAST, "label": "An allied champion"}],
        },
    ]
)
