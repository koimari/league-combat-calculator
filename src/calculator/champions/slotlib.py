from collections.abc import Callable, Iterable, Mapping
from typing import Any

from ..ability_spec import DamagePart, ZeroPolicy
from .attribute_classifier import classify_damage_type
from .shared_option_keys import PASSIVE_PROCS_OPTION
from .slot_context import BUFF, DAMAGE, SlotCtx, SlotParser
from .slot_control import extract_recharge, resolve_casts, resolve_source
from .slot_entries import MODULE_FORMULA_ZERO, STEROID_ZERO, damage_entry, on_hit_entry
from .slot_extract import (ability_name, extract_auto, extract_cooldown, extract_named, extract_value,)

def simple_damage(
    *,
    attr: str | None = None,
    dmg_type: str = "auto",
    casts: int | str = 1,
    source: tuple[str, int] | None = None,
    cooldown_from: tuple[str, int] | None = None,
    cooldown: str = "standard",
    ranks: str = "rank",
    dot_duration: float | None = None,
    cc_kind: str | None = None,
    zero_policy: ZeroPolicy = MODULE_FORMULA_ZERO,
    event_order_certified: str | None = None,
    crit_effectiveness: float = 0.0,
) -> SlotParser:
    if cooldown not in ("standard", "recharge"):
        raise ValueError(f"simple_damage: unknown cooldown mode {cooldown!r} " "(must be 'standard' or 'recharge')")
    if cc_kind is not None and dmg_type == "mixed":
        raise ValueError("simple_damage: cc_kind requires a single-part slot " "(dmg_type must not be 'mixed')")
    extract_cd = extract_recharge if cooldown == "recharge" else extract_cooldown

    def parse(ctx: SlotCtx) -> dict[str, Any] | None:
        ability, src_slot = resolve_source(ctx, source)
        if ability is None:
            return None

        if attr is None and (ability.get("targeting") or "").lower() == "passive":
            return _slot_passive_on_hit(ctx, ability)

        rank = ctx.level if ranks == "level" else ctx.rank_for(src_slot)
        if rank < 1:
            return None

        cd_ability = ctx.ability(*cooldown_from) if cooldown_from else ability
        cd_value = extract_cd(cd_ability, rank, level=ctx.level) if cd_ability else 0.0

        if attr is None:
            total, resolved_type = extract_auto(ability, rank, ctx.stats, ctx.target, level=ctx.level,)
            if total <= 0 and not ability.get("damageType"):
                return None
        else:
            total = extract_named(ability, attr, rank, ctx.stats, ctx.target, level=ctx.level)
            resolved_type = classify_damage_type(ability)

        if dmg_type != "auto":
            resolved_type = dmg_type

        total *= resolve_casts(casts, ability, rank, ctx.level)
        name = ability_name(ability)
        entry = damage_entry(
            name,
            rank,
            cd_value,
            total,
            resolved_type,
            cc_kind=cc_kind,
            zero_policy=zero_policy,
            event_order_certified=event_order_certified,
            crit_effectiveness=crit_effectiveness,
        )
        if dot_duration is not None:
            entry["dot_duration"] = dot_duration
        return entry

    parse.phase = DAMAGE
    return parse

def stat_buff(
    attr: str,
    stat: str,
    *,
    mode: str = "flat",
    percent_of: str = "attack_damage",
    apply_to: tuple[str, ...] = (),
    damage_attr: str | None = None,
    couples: tuple[str, str] | None = None,
    uptime_option: str | None = None,
) -> SlotParser:
    if mode not in ("flat", "percent_of"):
        raise ValueError(f"stat_buff: unknown mode {mode!r} (must be 'flat' or 'percent_of')")

    def parse(ctx: SlotCtx) -> dict[str, Any] | None:
        ranked = ctx.ranked()
        if ranked is None:
            return None
        ability, rank = ranked

        value = extract_value(ability, attr, rank, level=ctx.level)
        if mode == "percent_of":
            value = value / 100.0 * ctx.stat(percent_of)
        uptime = 1.0
        if uptime_option is not None:
            uptime = min(max(float(ctx.option(uptime_option)), 0.0), 1.0)
            value *= uptime

        damage = 0.0
        if damage_attr is not None:
            damage = extract_named(ability, damage_attr, rank, ctx.stats, ctx.target, level=ctx.level)

        for key in apply_to:
            ctx.stats[key] = ctx.stat(key) + value
        if couples is not None:
            stats_key, couple_attr = couples
            ctx.stats[stats_key] = extract_value(ability, couple_attr, rank, level=ctx.level)

        name = ability_name(ability)
        entry = damage_entry(
            name,
            rank,
            extract_cooldown(ability, rank, level=ctx.level),
            damage,
            "physical",
            zero_policy=(MODULE_FORMULA_ZERO if damage_attr is not None else STEROID_ZERO),
        )
        entry["stat_buff"] = {stat: value}
        if uptime_option is not None:
            entry["detail"] = (f"{attr} priced at {uptime:.0%} uptime ({value:g} applied " "across the fight window)")
        return entry

    parse.phase = BUFF
    return parse

def by_option(option: str, cases: Mapping[bool | int | str, SlotParser], default: bool | int | str,) -> SlotParser:
    phases = {getattr(parser, "phase", DAMAGE) for parser in cases.values()}
    if len(phases) != 1:
        raise ValueError(
            f"by_option({option!r}): case parsers span multiple engine "
            f"phases {sorted(phases)} — a slot has exactly one phase"
        )
    bool_cases = all(isinstance(key, bool) for key in cases)

    def parse(ctx: SlotCtx) -> dict[str, Any] | None:
        value = ctx.options.get(option, default)
        if bool_cases:
            value = bool(value)
        case = cases.get(value)
        return case(ctx) if case is not None else None

    parse.phase = phases.pop()
    return parse

ProcDamageResolver = Callable[[SlotCtx, dict[str, Any]], float]

def proc_damage(
    per_proc: ProcDamageResolver,
    dmg_type: str,
    *,
    count_option: str = PASSIVE_PROCS_OPTION,
    default_count: int = 4,
    emit_at_zero: bool = False,
    name: str | None = None,
    phase_order_events: bool = False,
) -> SlotParser:

    def parse(ctx: SlotCtx) -> dict[str, Any] | None:
        ability = ctx.ability()
        if ability is None:
            return None

        count = int(ctx.options.get(count_option, default_count))
        if count <= 0 and not emit_at_zero:
            return None

        per_proc_damage = per_proc(ctx, ability)
        if per_proc_damage <= 0:
            return None

        result = {
            "name": name or ability_name(ability),
            "damage_type": dmg_type,
            "total_raw": per_proc_damage * count,
            "parts": (DamagePart(dmg_type, per_proc_damage),),
            "proc_count": count,
        }
        if phase_order_events:
            result["event_phase"] = "effect"
            result["damage_events"] = [
                {"time": 0.0, "damage_type": dmg_type, "damage": per_proc_damage, "event_precision": "phase_order"}
                for _ in range(count)
            ]
        return result

    parse.phase = DAMAGE
    return parse

def _slot_passive_on_hit(ctx: SlotCtx, ability: dict[str, Any],) -> dict[str, Any] | None:
    rank = ctx.rank_for()
    if rank < 1:
        return None

    total, resolved_type = extract_auto(ability, rank, ctx.stats, ctx.target, level=ctx.level)
    if total <= 0:
        return None

    name = ability_name(ability)
    return on_hit_entry(name, total, resolved_type)

def with_item_on_hits(parser: SlotParser, *, effectiveness: float, hits: int = 1, triggers: Iterable[str] = ("on_hit",),) -> SlotParser:

    def parse(ctx: SlotCtx) -> dict[str, Any] | None:
        entry = parser(ctx)
        if entry is None:
            return None
        entry["applies_item_on_hits"] = {"effectiveness": effectiveness, "hits": hits, "triggers": tuple(triggers)}
        return entry

    return parse
