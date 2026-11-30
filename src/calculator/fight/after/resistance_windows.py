"""Every timed packet re-priced at the resistance the target has when it lands.

Two things change a target's resistance for a stretch of the fight: a row's
``target_debuff`` shred (Kog'Maw Q, Garen E's sixth spin, Vi's Denting Blows)
and an authored temporary lethality (Voltaic Cyclosword's Firmament).  The
steps that priced the packets met the one figure the fight served them; once
the whole ledger exists, each timestamped physical or magic packet is
re-priced at the resistance live at its own time, rebuilt through the engine's
own :class:`Resists` from the target's opening armour and MR.  A row with no
timed packets keeps the figure the rotation served it.
"""

import math
from collections.abc import Mapping
from dataclasses import replace
from typing import Any, NamedTuple

from ...ability_atoms import ability_field
from ...resistance import apply_armor_penetration, rescale_mitigated
from ...survival.pricing import AuthoredDeclaration, restate_declaration
from ..ledger.breakdown import source_event_phase, source_total_damage
from ..ledger.event_rows import _finite_numeric_receipt
from ..resists import Resists
from ..results import ShredDeclaration
from ..setup.target_debuffs import _apply_target_shred
from ..state import FightState

_TIME_EPSILON = 1e-9
# Two resistances this close are one figure: the served pipeline recomputed
# here and the one a packet stamped differ only by float order.
_MATCH_TOLERANCE = 1e-6


class _ShredWindow(NamedTuple):
    """One application of a shred: live from ``start`` to ``end`` at ``fraction``
    of the debuff's stated reduction."""

    start: float
    end: float
    fraction: float


class _Shred(NamedTuple):
    source_key: str
    debuff: Mapping[str, Any]
    windows: tuple[_ShredWindow, ...]
    # Where a packet at a window's opening instant stands: the shredding
    # slot's cast-order rank, or None when nothing at that instant meets it.
    tie_rank: float | None
    # The stream swings a rider's shred is delivered by (Jayce's Cannon
    # Transform), each an applying hit though the auto row holds it.
    carriers: tuple[float, ...]

    def fraction_at(self, source_key: str, time: float, rank: float) -> float:
        """The share of the reduction live for one packet of cast-order *rank*.

        The hit that applies a window meets the target before it.  Any other
        packet at that instant meets it only when it is priced after that hit:
        a slot cast later, or a row the rotation does not order (a swing, an
        item).
        """
        applies = source_key == self.source_key or (
            source_key == "auto_attacks"
            and any(abs(time - carrier) <= _TIME_EPSILON for carrier in self.carriers)
        )
        tied = self.tie_rank is not None and not applies and rank > self.tie_rank
        return max(
            (
                window.fraction
                for window in self.windows
                if time <= window.end + _TIME_EPSILON
                and (
                    window.start < time - _TIME_EPSILON
                    or (tied and abs(time - window.start) <= _TIME_EPSILON)
                )
            ),
            default=0.0,
        )


def _hit_times(row: Any) -> list[float]:
    events = row.get("damage_events") if isinstance(row, Mapping) else None
    if not isinstance(events, list):
        return []
    times = {
        _finite_numeric_receipt(event.get("time"))
        for event in events
        if isinstance(event, Mapping)
        and (_finite_numeric_receipt(event.get("damage")) or 0.0) > 0.0
    }
    return sorted(time for time in times if time is not None)


def _windows_of(
    declaration: ShredDeclaration, hits: list[float]
) -> tuple[_ShredWindow, ...]:
    """One shred's windows, opened by the hits of its own row.

    A cast's window opens at its first hit, a threshold shred's at the hit that
    reaches the threshold (Garen E), and a stacking shred lands one stack per
    hit up to its cap (Corki Q); a row with no timed hits opens at its casts.
    """
    debuff = declaration.debuff
    duration = float(ability_field(debuff, "duration", form="target_debuff"))
    span = duration if duration > 0.0 else math.inf
    threshold = int(ability_field(debuff, "threshold_hits", form="target_debuff"))
    stacks = int(ability_field(debuff, "stacks", form="target_debuff"))
    openings = sorted(declaration.opening_times)
    windows: list[_ShredWindow] = []
    for opening, following in zip(openings, [*openings[1:], math.inf]):
        cast_hits = [
            hit
            for hit in hits
            if opening - _TIME_EPSILON <= hit < following - _TIME_EPSILON
        ] or [opening]
        if threshold > 0:
            windows.extend(
                _ShredWindow(hit, hit + span, 1.0)
                for hit in cast_hits[threshold - 1 : threshold]
            )
        elif stacks > 0:
            windows.extend(
                _ShredWindow(hit, hit + span, count / stacks)
                for count, hit in enumerate(cast_hits[:stacks], 1)
            )
        else:
            windows.append(_ShredWindow(cast_hits[0], cast_hits[0] + span, 1.0))
    return tuple(windows)


def _cast_rank(state: FightState) -> dict[str, float]:
    """Each cast slot's place in the rotation's order."""
    return {slot: float(index) for index, slot in enumerate(state.cast_order)}


def _shred_windows(state: FightState) -> list[_Shred]:
    """Every declared shred with the windows its row's hits opened."""
    rank = _cast_rank(state)
    shreds = {
        declaration.source_key: _Shred(
            declaration.source_key,
            declaration.debuff,
            _windows_of(
                declaration, _hit_times(state.breakdown.get(declaration.source_key))
            ),
            (
                None
                if declaration.after_its_trigger
                else rank.get(declaration.source_key, math.inf)
            ),
            state.empowered_ride_times.get(declaration.source_key, ()),
        )
        for declaration in state.shred_declarations
    }
    return [shred for shred in shreds.values() if shred.windows]


def _lethality_windows(state: FightState) -> list[dict[str, Any]]:
    """Firmament's authored temporary lethality, one window per holder row."""
    windows: list[dict[str, Any]] = []
    for source_key, row in state.breakdown.items():
        if not isinstance(row, dict):
            continue
        temporary = row.get("temporary_lethality")
        events = row.get("damage_events")
        if not isinstance(temporary, Mapping) or not isinstance(events, list):
            continue
        amount = _finite_numeric_receipt(temporary.get("amount"))
        duration = _finite_numeric_receipt(temporary.get("duration"))
        if amount is None or amount <= 0.0 or duration is None or duration <= 0.0:
            continue
        trigger_times = [
            _finite_numeric_receipt(event.get("time"))
            for event in events
            if isinstance(event, Mapping)
        ]
        trigger_times = [time for time in trigger_times if time is not None]
        if not trigger_times:
            continue
        windows.append(
            {
                "source_key": str(source_key),
                "trigger_time": min(trigger_times),
                "end_time": min(trigger_times) + duration,
                "amount": amount,
                "applies_to_triggering_event": bool(
                    ability_field(
                        temporary, "applied_to_triggering_event", form="temporary_buff"
                    )
                    or ability_field(
                        temporary, "applies_before_event", form="temporary_buff"
                    )
                ),
                "applied_count": 0,
            }
        )
    return windows


def _lethality_at(
    windows: list[dict[str, Any]], source_key: str, row: Mapping[str, Any], time: float
) -> tuple[float, list[dict[str, Any]]]:
    """The extra lethality one physical packet meets, and the windows granting it.

    Firmament is an ordered pre-packet effect: its extra lethality applies to its
    own damage and to the triggering attack or ability, and later events use the
    strict after-trigger boundary.  Ability events at the same timestamp are
    excluded unless they are the named Galvanize row; the sourced trigger is
    still the packet before them.
    """
    extra = 0.0
    active: list[dict[str, Any]] = []
    for window in windows:
        same_time_trigger = (
            window["applies_to_triggering_event"]
            and abs(time - window["trigger_time"]) <= _TIME_EPSILON
            and (
                source_key == window["source_key"]
                or source_event_phase(row) != "ability"
            )
        )
        later_event = (
            window["trigger_time"] < time <= window["end_time"] + _TIME_EPSILON
        )
        if same_time_trigger or later_event:
            extra += float(window["amount"])
            active.append(window)
    return extra, active


class _LiveResistance:
    """What a packet met and what it would meet, both through the engine's own
    :class:`Resists` with the fight's final penetration, memoised.

    A packet is re-priced only when the resistance it states is the served
    pipeline at one of the target states the fight passed through (its opening
    armour and MR, then each shred's).  A packet that met a resistance of its
    own (a per-hit MR state, penetration changed mid-fight) keeps it.
    """

    def __init__(self, resists: Resists) -> None:
        self.final = resists
        self.targets = (
            (resists.opening_armor, resists.opening_mr),
            *resists.shredded_targets,
        )
        self.memo: dict[tuple[Any, ...], float] = {}

    def _served(
        self,
        damage_class: str,
        target: tuple[float, float],
        shreds: tuple[tuple[int, Mapping[str, Any], float], ...] = (),
        extra_lethality: float = 0.0,
    ) -> float:
        key = (
            damage_class,
            target,
            tuple((index, fraction) for index, _, fraction in shreds),
            extra_lethality,
        )
        known = self.memo.get(key)
        if known is not None:
            return known
        resists = replace(self.final, target_armor=target[0], base_mr=target[1])
        resists.resolve()
        for _, debuff, fraction in shreds:
            _apply_target_shred(resists, debuff, fraction)
        if damage_class != "physical":
            served = resists.effective_mr
        elif extra_lethality > 0.0:
            served = apply_armor_penetration(
                resists.reduced_armor,
                resists.flat_armor_pen + extra_lethality,
                resists.effective_armor_pen_percent,
                resists.armor_pen_bonus_percent,
                bonus_armor=resists.target_bonus_armor,
            )
        else:
            served = resists.effective_armor
        self.memo[key] = served
        return served

    def met_served_pipeline(self, damage_class: str, met: float) -> bool:
        """Whether *met* is what the fight served at one of its target states."""
        return any(
            abs(self._served(damage_class, target) - met) <= _MATCH_TOLERANCE
            for target in self.targets
        )

    def at(
        self,
        damage_class: str,
        shreds: tuple[tuple[int, Mapping[str, Any], float], ...],
        extra_lethality: float,
    ) -> float:
        """The resistance a packet meets under *shreds* and *extra_lethality*."""
        return self._served(damage_class, self.targets[0], shreds, extra_lethality)


def _met_resistance(event: Mapping[str, Any], published: float) -> float:
    """The resistance an event states it met, off the event or its declaration;
    one that states none met the fight's *published* figure (the declaration
    contract in ``survival/pricing.py``)."""
    met = _finite_numeric_receipt(event.get("resistance_met"))
    if met is None and event.get("declared") is not None:
        met = AuthoredDeclaration(*event["declared"]).effective_resistance
    return published if met is None else float(met)


class _Pricing:
    """The fight's windows, and what one timed packet meets under them."""

    def __init__(
        self,
        state: FightState,
        shreds: list[_Shred],
        lethality: list[dict[str, Any]],
    ) -> None:
        resists = state.resists
        self.rank = _cast_rank(state)
        self.shreds = shreds
        self.lethality = lethality
        self.live = _LiveResistance(resists)
        self.shredding = {
            damage_class: tuple(
                index
                for index, shred in enumerate(shreds)
                if _reduces(shred.debuff, resistance)
            )
            for damage_class, resistance in (("physical", "armor"), ("magic", "mr"))
        }
        self.kept = 0

    def reprice(self, source_key: str, row: Mapping[str, Any], event: dict) -> float:
        """Re-price one packet at its live resistance; what its damage moved by."""
        damage_class = event.get("damage_type")
        shredding = self.shredding.get(damage_class)
        time = _finite_numeric_receipt(event.get("time"))
        damage = _finite_numeric_receipt(event.get("damage"))
        if shredding is None or time is None or damage is None or damage <= 0.0:
            return 0.0
        extra, granting = (
            _lethality_at(self.lethality, source_key, row, time)
            if damage_class == "physical"
            else (0.0, [])
        )
        if not shredding and extra <= 0.0:
            return 0.0
        met = _met_resistance(
            event,
            (
                self.live.final.effective_armor
                if damage_class == "physical"
                else self.live.final.effective_mr
            ),
        )
        if not self.live.met_served_pipeline(damage_class, met):
            self.kept += 1
            return 0.0
        active = tuple(
            (index, self.shreds[index].debuff, fraction)
            for index in shredding
            if (
                fraction := self.shreds[index].fraction_at(
                    source_key, time, self.rank.get(source_key, math.inf)
                )
            )
            > 0.0
        )
        meets = self.live.at(damage_class, active, extra)
        repriced = rescale_mitigated(damage, met, meets)
        if abs(meets - met) <= _MATCH_TOLERANCE or not math.isfinite(repriced):
            return 0.0
        event["damage"] = repriced
        event["resistance_met"] = meets
        restate_declaration(event, resistance=meets)
        for window in granting:
            window["applied_count"] += 1
        return repriced - damage


def _reprice_row(pricing: _Pricing, source_key: str, row: dict[str, Any]) -> float:
    """Re-price one row's timed packets; what its total moved by."""
    moved: dict[str, float] = {}
    for event in row["damage_events"]:
        if isinstance(event, dict):
            delta = pricing.reprice(source_key, row, event)
            if delta:
                damage_class = event["damage_type"]
                moved[damage_class] = moved.get(damage_class, 0.0) + delta
    row_delta = sum(moved.values())
    if row_delta:
        priced = source_total_damage(row)
        row["total_damage"] = row_delta if priced is None else priced + row_delta
        if "damage_per_hit" in row and row.get("count"):
            row["damage_per_hit"] = float(row["total_damage"]) / float(row["count"])
        for field_name in ("damage_by_type", "on_hit_shares"):
            _move_by_class(row.get(field_name), moved)
    return row_delta


def _move_by_class(split: Any, moved: Mapping[str, float]) -> None:
    """Carry each class's change onto a row's split of it: the
    ``damage_by_type`` total, or each producer's ``on_hit_shares`` part in
    proportion to what it held."""
    if isinstance(split, dict):
        for damage_class, delta in moved.items():
            if damage_class in split:
                split[damage_class] = float(split[damage_class]) + delta
        return
    if not isinstance(split, list):
        return
    for damage_class, delta in moved.items():
        held = [part for part in split if part.get("damage_type") == damage_class]
        total = sum(float(part["damage"]) for part in held)
        for part in held if total > 0.0 else ():
            part["damage"] = float(part["damage"]) * (total + delta) / total


def _apply_resistance_windows(state: FightState) -> None:
    """Re-price every timed physical and magic packet at its live resistance."""
    shreds = _shred_windows(state)
    lethality = _lethality_windows(state)
    if not shreds and not lethality:
        return
    pricing = _Pricing(state, shreds, lethality)
    for source_key, row in state.breakdown.items():
        if isinstance(row, dict) and isinstance(row.get("damage_events"), list):
            state.total_damage += _reprice_row(pricing, str(source_key), row)
    if pricing.kept:
        state.notes.append(
            f"{pricing.kept} timed packet(s) kept the resistance the fight served "
            "them: each met a resistance of its own (a per-hit MR state or a "
            "mid-fight penetration change) the resistance windows do not replay."
        )
    _publish_lethality_receipts(state, lethality)


def serialize_shred_windows(state: FightState) -> list[dict[str, Any]]:
    """Serialize timed champion ``target_debuff`` shred windows for roster walks.

    Each entry carries the exact scaled percent (0..1 fraction) and flat
    reduction active when that window opens, matching the pair engine's own
    :func:`_shred_windows` schedule (including threshold and ramping shreds).
    """
    out: list[dict[str, Any]] = []
    for shred in _shred_windows(state):
        debuff = shred.debuff
        armor_pct = float(
            ability_field(debuff, "armor_reduction_percent", form="target_debuff")
        )
        armor_flat = float(
            ability_field(debuff, "armor_reduction_flat", form="target_debuff")
        )
        mr_pct = float(
            ability_field(debuff, "mr_reduction_percent", form="target_debuff")
        )
        mr_flat = float(
            ability_field(debuff, "mr_reduction_flat", form="target_debuff")
        )
        if not (armor_pct or armor_flat or mr_pct or mr_flat):
            continue
        for window in shred.windows:
            frac = float(window.fraction)
            if frac <= 0.0:
                continue
            persistent = not math.isfinite(window.end)
            duration = 0.0 if persistent else max(0.0, float(window.end - window.start))
            out.append(
                {
                    "source_key": shred.source_key,
                    "time": float(window.start),
                    "duration": duration,
                    "persistent": persistent,
                    "armor_reduction_percent": (armor_pct * frac) / 100.0,
                    "armor_reduction_flat": armor_flat * frac,
                    "mr_reduction_percent": (mr_pct * frac) / 100.0,
                    "mr_reduction_flat": mr_flat * frac,
                }
            )
    return out


def _reduces(debuff: Mapping[str, Any], resistance: str) -> bool:
    """Whether a debuff states any reduction of *resistance* (``armor``/``mr``)."""
    return bool(
        ability_field(debuff, f"{resistance}_reduction_percent", form="target_debuff")
        or ability_field(debuff, f"{resistance}_reduction_flat", form="target_debuff")
    )


def _publish_lethality_receipts(
    state: FightState, windows: list[dict[str, Any]]
) -> None:
    """What each Firmament window applied to, on its holder's row."""
    for window in windows:
        row = state.breakdown.get(window["source_key"])
        if not isinstance(row, dict):
            continue
        temporary = row.get("temporary_lethality")
        if not isinstance(temporary, dict):
            continue
        applied = int(window["applied_count"])
        temporary["applied_to_triggering_event"] = bool(
            ability_field(
                temporary, "applied_to_triggering_event", form="temporary_buff"
            )
            and applied > 0
        )
        temporary["applied_to_later_events"] = applied > 0
        temporary["applied_event_count"] = applied
        temporary["note"] = (
            "Applied before the triggering Firmament packet and to later "
            "timestamped physical events within the sourced window."
            if applied > 0
            else "No timestamped physical events fell within the window."
        )
