from collections.abc import Callable
from dataclasses import dataclass, replace
from typing import Any

from ..ability_spec import DamagePart, Disposition, ZeroPolicy
from .slot_context import DAMAGE, SlotCtx, SlotParser
from .slot_extract import extract_cooldown

MODULE_FORMULA_ZERO = ZeroPolicy(
    Disposition.MEASURED,
    "a champion module's formula ran against its parsed ability data and "
    "produced this total; a zero here is a computed zero, not a rule that "
    "never ran",
)
"""The one declared ``zero_policy`` default in the champion tree.

Every numeric leaf a champion authors is born in one of the two builders
below, so this is the single place the disposition has to be stated: the
399 call sites across 152 champion modules are deliberately **not** edited,
and a required-no-default field there would be a tree-wide champion
sweep smuggled in by an idiom.  Those two figures are measured, not
recalled: ``tests/test_zero_policy.py`` counts the calls and states the
counting rule, so restating them anywhere turns it red.  ``MEASURED`` is the
honest default at this layer and only at this layer: a module formula that
evaluates to zero *computed* that zero.  Any slot whose zero means something
else passes its own policy.

The default's safety rests on the inputs being wired, which is why it ships
with a guard rather than on its own.  A ``.get(key, <literal>)`` on one of
the three champion input blocks is **forbidden** (``champions/inputs.py``
holds their vocabularies and declared defaults, and reading an undeclared
name raises), so a zero produced by an option that never resolved fails loud
instead of being stamped ``MEASURED`` here.
``scripts/behavior_frontier.py``'s zero-policy frontier enforces that
refusal and additionally pins the two ratcheted populations non-growing:
the same shape on a block the tree *produced*, and hand-built entries that
bypass these builders.
"""

STEROID_ZERO = ZeroPolicy(
    Disposition.STRUCTURAL_ZERO,
    "a steroid slot with no damage attribute grants a stat and deals no "
    "damage by declaration; the zero is the answer, not a missing formula",
)
"""The one place a champion-tree zero is a declaration rather than a result.

:func:`slotlib.stat_buff` without a ``damage_attr`` emits a zero-damage entry
so the buff has a row to ride on.  That zero is ``STRUCTURAL_ZERO``, and saying
so here is what makes ``damage_entry``'s default overridable in fact rather
than only in signature.
"""

def damage_entry(
    name: str,
    rank: int,
    cooldown: float,
    total: float,
    dmg_type: str,
    *,
    cc_kind: str | None = None,
    zero_policy: ZeroPolicy = MODULE_FORMULA_ZERO,
    event_order_certified: str | None = None,
    crit_effectiveness: float = 0.0,
    parts: tuple[DamagePart, ...] | None = None,
    detail: str | None = None,
) -> dict[str, Any]:
    if cc_kind is not None and (dmg_type == "mixed" or parts is not None):
        raise ValueError(
            f"damage_entry({name!r}): cc_kind rides the part this builder makes, "
            "so it needs a single-part entry (dmg_type must not be 'mixed') and "
            "no caller-supplied parts"
        )
    entry: dict[str, Any] = {"name": name, "rank": rank, "cooldown": cooldown, "damage_type": dmg_type, "total_raw": total}
    if parts is not None:
        entry["parts"] = parts
    elif dmg_type == "mixed":
        entry["parts"] = (
            DamagePart("magic", total / 2.0, crit_effectiveness=crit_effectiveness, zero_policy=zero_policy,),
            DamagePart("true", total / 2.0, crit_effectiveness=crit_effectiveness, zero_policy=zero_policy,),
        )
    else:
        entry["parts"] = (DamagePart(dmg_type, total, crit_effectiveness=crit_effectiveness, cc_kind=cc_kind, zero_policy=zero_policy,),)
    if event_order_certified is not None:
        entry["event_order_certified"] = event_order_certified
    if detail is not None:
        entry["detail"] = detail
    return entry

def post_hit_proc_row(*, name: str, breakdown_key: str, parts: tuple[DamagePart, ...], detail: str,) -> dict[str, Any]:
    return {
        "name": name,
        "breakdown_key": breakdown_key,
        "parts": tuple((part if part.zero_policy is not None else replace(part, zero_policy=MODULE_FORMULA_ZERO)) for part in parts),
        "detail": detail,
    }

def support_cast(*, default_name: str, detail: str, resource_cost: float | None = None,) -> SlotParser:

    def parse(ctx: SlotCtx) -> dict[str, Any] | None:
        ranked = ctx.ranked()
        if ranked is None:
            return None
        ability, rank = ranked
        entry = damage_entry(ability.get("name", default_name), rank, extract_cooldown(ability, rank), 0.0, "magic",)
        entry["parts"] = ()
        entry["detail"] = detail
        if resource_cost is not None:
            entry["resource_cost"] = resource_cost
        return entry

    return parse

def attach_self_shield(entry: dict[str, Any], *, amount: float, duration: float, source: str, detail: str | None = None,) -> dict[str, Any]:
    entry["self_shield_events"] = [
        {
            "amount": round(float(amount), 6),
            "duration": float(duration),
            "source": str(source),
            "actor_wide": True,
            "rebind_on_ability_hit": True,
        }
    ]
    if detail:
        entry["detail"] = detail
    return entry

def on_hit_entry(name: str, damage_per_hit: float, dmg_type: str, *, crit_effectiveness: float = 0.0,) -> dict[str, Any]:
    on_hit: dict[str, Any] = {"name": f"{name} (on-hit)", "damage_per_hit": damage_per_hit, "damage_type": dmg_type}
    if crit_effectiveness:
        on_hit["crit_effectiveness"] = crit_effectiveness
    return {"name": name, "damage_type": dmg_type, "total_raw": 0.0, "parts": (), "on_hit": on_hit}

@dataclass(frozen=True)
class HitRider:
    name: str
    damage_type: str
    amount: float
    missing_health_amp: float = 0.0

    def _raw_at(self, missing_ratio: float) -> float:
        return self.amount * (1.0 + self.missing_health_amp * missing_ratio)

    def part(self, ridden: DamagePart) -> DamagePart:
        return DamagePart(
            self.damage_type,
            amount=self.amount,
            hp_scaled_damage=self._raw_at if self.missing_health_amp else None,
            count=ridden.count,
            time_offset=ridden.time_offset,
            hit_interval=ridden.hit_interval,
        )

    def auto_entry(self) -> dict[str, Any]:
        entry = on_hit_entry(self.name, self.amount, self.damage_type)
        if self.missing_health_amp:
            entry["on_hit"]["missing_health_amp"] = self.missing_health_amp
        return entry

def with_hit_rider(parser: SlotParser, rider_for: Callable[[SlotCtx], HitRider | None]) -> SlotParser:

    def parse(ctx: SlotCtx) -> dict[str, Any] | None:
        entry = parser(ctx)
        if entry is None:
            return None
        rider = rider_for(ctx)
        ridden = tuple(entry.get("parts") or ())
        if rider is None or rider.amount <= 0 or not ridden:
            return entry
        if entry.get("event_order_certified") == "single_hit" and all(part.time_offset is None for part in ridden):
            del entry["event_order_certified"]
            ridden = tuple(replace(part, time_offset=0.0) for part in ridden)
        riders = tuple(rider.part(part) for part in ridden)
        entry["parts"] = riders + ridden
        entry["total_raw"] = float(entry.get("total_raw") or 0.0) + sum(part.amount * part.count for part in riders)
        if any(part.damage_type != rider.damage_type for part in ridden):
            entry["damage_type"] = "mixed"
        return entry

    parse.phase = getattr(parser, "phase", DAMAGE)
    return parse

def fixed_count_pet_row(name: str, damage_type: str, damage_per_hit: float, attack_times: list[float], *, detail: str,) -> dict[str, Any]:
    return {
        "name": name,
        "damage_type": damage_type,
        "total_raw": damage_per_hit * len(attack_times),
        "parts": (DamagePart(damage_type, damage_per_hit),),
        "proc_count": len(attack_times),
        "damage_events": [
            {"time": round(time, 3), "damage_type": damage_type, "damage": damage_per_hit, "event_precision": "exact"}
            for time in attack_times
        ],
        "event_phase": "effect",
        "detail": detail,
    }

def ability_on_hit_entry(
    name: str,
    rank: int,
    damage_type: str,
    on_hit: dict[str, Any],
    *,
    cooldown: float | None = None,
) -> dict[str, Any]:
    entry: dict[str, Any] = {"name": name, "rank": rank, "damage_type": damage_type, "total_raw": 0.0, "parts": (), "on_hit": on_hit}
    if cooldown is not None:
        entry["cooldown"] = cooldown
    return entry
