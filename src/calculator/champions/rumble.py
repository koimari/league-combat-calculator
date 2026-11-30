import math
import re
from typing import Any

from ..ability_prose import CachedSentence, extract_description_duration
from ..ability_spec import DamagePart
from ..binary_roots import data_value, spell_object
from .charge_cadence import ChargeRule
from .engine import DAMAGE, ONHIT, SlotCtx, SlotParser
from .module_helpers import ability_slot
from .packet_module import build_packet_module
from .slot_entries import on_hit_entry
from .slot_extract import (ability_name, extract_named, extract_value, find_named_leveling,)
from .slotlib import simple_damage

PACKET_SHA256 = "c18c1e6e7005c17066acf180ec68a2013bb656c20a88655a536f0a2bc9a078f5"

_HEAT_PER_CAST_RE = re.compile(r"generates\s+(?P<value>\d+(?:\.\d+)?)\s+Heat")
_MAX_HEAT = CachedSentence(
    re.compile(r"becomes\s+Overheated\s+while\s+at\s+(?P<value>\d+(?:\.\d+)?)\s+Heat"),
    missing=("Rumble P: the cached innate no longer states the Overheat ceiling " "('becomes Overheated while at N Heat')"),
)

_HEAT_GENERATOR_SLOTS = ("Q", "W", "E")
_HEAT_PER_CAST = {
    slot: CachedSentence(
        _HEAT_PER_CAST_RE,
        missing=(f"Rumble {slot}: the cached entry no longer states its Heat " "generation ('Rumble generates N Heat')"),
    )
    for slot in _HEAT_GENERATOR_SLOTS
}
_OVERHEAT_EFFECT_INDEX = 2

_HEAT_DECAY = CachedSentence(
    re.compile(
        r"decays\s+by\s+(?P<rate>\d+(?:\.\d+)?)\s+Heat\s+per\s+second"
        r"[^.]*?within\s+(?P<basic>\d+(?:\.\d+)?)\s+seconds"
        r"[^.]*?within\s+(?P<ultimate>\d+(?:\.\d+)?)\s+seconds"
    ),
    missing=(
        "Rumble P: the cached innate no longer states its Heat decay "
        "('decays by N Heat per second after not using any basic ability "
        "within N seconds or The Equalizer within N seconds')"
    ),
)

def _heat_decay(ctx: SlotCtx) -> tuple[float, float, float]:
    passive = ctx.ability("P")
    if passive is None:
        raise ValueError("Rumble P: the cached Junkyard Titan entry is missing")
    match = _HEAT_DECAY.match(passive)
    return (float(match.group("rate")), float(match.group("basic")), float(match.group("ultimate")),)

def _heat_mechanics(ctx: SlotCtx) -> tuple[float, float, float]:
    passive = ctx.ability("P")
    if passive is None:
        raise ValueError("Rumble P: the cached Junkyard Titan entry is missing")
    ceiling = _MAX_HEAT.value(passive)
    gains = {sentence.value(ctx.ability(slot) or {}) for slot, sentence in _HEAT_PER_CAST.items()}
    if len(gains) != 1:
        raise ValueError(
            "Rumble: the cached Q/W/E entries disagree on Heat per cast "
            f"({sorted(gains)}) - the shared per-cast gain priced here has "
            "changed upstream"
        )

    window = extract_description_duration(passive, _OVERHEAT_EFFECT_INDEX)
    if not window:
        raise ValueError("Rumble P: the cached Overheated effect no longer states its " "duration ('decays back down to 0 over N seconds')")
    return ceiling, gains.pop(), float(window)

_Q_TICKS = 15
_Q_TICK_INTERVAL = data_value(spell_object("Rumble", "RumbleFlameThrower"), "TickRate")

_flamespitter = simple_damage(attr="Maximum Magic Damage", dmg_type="magic")

def _flamespitter_dot(ctx: SlotCtx) -> dict[str, Any] | None:
    entry = _flamespitter(ctx)
    if entry is None:
        return None
    entry["target_max_health_sensitive"] = True
    ability = ctx.ability()
    rank = ctx.rank_for()
    per_tick = extract_named(ability, "Magic Damage per Tick", rank, ctx.stats, ctx.target)
    total = float(entry["total_raw"])
    if not math.isclose(per_tick * _Q_TICKS, total, rel_tol=1e-3):
        raise ValueError(
            "Rumble Q: the cached 'Magic Damage per Tick' x 15 no longer "
            "equals 'Maximum Magic Damage' - the 15-tick DoT pinned "
            "here has changed upstream"
        )
    entry["parts"] = (DamagePart("magic", total / _Q_TICKS, count=_Q_TICKS, time_offset=0.0, hit_interval=_Q_TICK_INTERVAL,),)
    entry["detail"] = (
        f"{_Q_TICKS} ticks at {_Q_TICK_INTERVAL:g}-second intervals "
        "(3-second flamethrower plus the last flame's 0.6-second scorch)"
    )
    return entry

_flamespitter_dot.phase = "damage"

def _overheat_attack_speed(ability: dict[str, Any], level: int) -> float:
    leveling = find_named_leveling(ability, "Per-Level Scaling")
    modifiers = leveling.get("modifiers") if isinstance(leveling, dict) else None
    values = modifiers[0].get("values") if modifiers else None
    if not isinstance(values, list) or len(values) < level:
        raise ValueError(
            "Rumble P: the cached 'Per-Level Scaling' row does not carry the "
            f"Overheated bonus attack speed at level {level} "
            f"({0 if not isinstance(values, list) else len(values)} value(s) "
            "on a per-level axis)"
        )
    granted = extract_value(ability, "Per-Level Scaling", level)
    if granted <= 0:
        raise ValueError(
            "Rumble P: the cached 'Per-Level Scaling' row prices the "
            f"Overheated bonus attack speed at {granted} for level {level}"
        )
    return granted

@ability_slot("P")
def _junkyard_titan(ctx: SlotCtx, ability: dict[str, Any]) -> dict[str, Any] | None:
    per_auto = extract_named(ability, "Bonus Magic Damage", ctx.level, ctx.stats, ctx.target)
    entry = on_hit_entry(ability_name(ability), per_auto, "magic")
    entry["target_max_health_sensitive"] = True

    ceiling, per_cast, window = _heat_mechanics(ctx)
    decay_rate, basic_delay, ultimate_delay = _heat_decay(ctx)
    entry["cast_resource_lockout"] = {
        "slots": _HEAT_GENERATOR_SLOTS,
        "per_cast": per_cast,
        "ceiling": ceiling,
        "seconds": window,
        "decay_per_second": decay_rate,
        "decay_delay_seconds": basic_delay,
        "ultimate_slot": "R",
        "ultimate_delay_seconds": ultimate_delay,
    }
    entry["stat_buff"] = {"bonus_attack_speed": _overheat_attack_speed(ability, ctx.level)}
    casts_per_window = math.ceil(ceiling / per_cast)
    entry["detail"] = (
        f"Overheated: {per_auto:.2f} bonus magic damage on-hit "
        f"(level-{ctx.level} flat + 25% AP + 4% target maximum health) on "
        "every swing inside an Overheat window; the windows are derived "
        f"from the fight's own cast plan ({int(ceiling)} Heat at "
        f"{int(per_cast)} per basic ability cast = {casts_per_window} casts "
        f"each, decaying {decay_rate:g} Heat per second once the mech has "
        f"gone {basic_delay:g}s without a basic ability and "
        f"{ultimate_delay:g}s without The Equalizer). Each window is "
        f"{window:g}s of ability lockout, taken where it happens, and "
        "the same seconds of bonus attack speed; the 'Bonus Damage' row is "
        "the monster-only cap on the %max-health term, not a damage source"
    )
    return entry

_junkyard_titan.phase = ONHIT

_E_SHRED_DURATION = data_value(spell_object("Rumble", "RumbleGrenade"), "ShredDuration")
_E_SHRED_ROW = "Magic Resistance Reduction"

def _with_harpoon_shred(compiled: SlotParser) -> SlotParser:
    def parse(ctx: SlotCtx) -> dict[str, Any] | None:
        entry = compiled(ctx)
        ranked = ctx.ranked()
        if entry is None or ranked is None:
            return entry
        ability, rank = ranked
        shred = extract_value(ability, _E_SHRED_ROW, rank)
        if shred <= 0:
            raise ValueError(f"Rumble E: the cached {_E_SHRED_ROW!r} row prices {shred} at " f"rank {rank}")
        entry["target_debuff"] = {"mr_reduction_percent": shred, "duration": _E_SHRED_DURATION}
        return entry

    parse.phase = getattr(compiled, "phase", DAMAGE)
    return parse

MODULE_CC = {"E": "slow", "Q": "none", "R": "slow", "P": "none", "W": "none"}

CHARGE_RULES = {
    "E": ChargeRule(
        why=(
            "E (Electro Harpoon) banks harpoons on its cached 6s "
            "rechargeRate and its cached stock is 2; the 0.5s cooldown is "
            "only the gap between two banked harpoons, so the Heat walk "
            "counts the harpoons the recharge allows."
        ),
    )
}

parse_abilities, SLOTS, ASSUMPTIONS, SOURCES, OPTIONS = build_packet_module(
    "Rumble",
    PACKET_SHA256,
    packet_tick_fixes={"The Equalizer": {"count": 20, "first_tick": 0.25, "tick_interval": 0.25, "dot_duration": 5.0}},
    single_hit_slots=frozenset({"E"}),
    slot_parsers={"Q": _flamespitter_dot, "P": _junkyard_titan},
    slot_wrappers={"E": _with_harpoon_shred},
    cc_kinds=MODULE_CC,
    charge_rules=CHARGE_RULES,
)
