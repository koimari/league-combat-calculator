from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any

from .cast_order_overrides import (_DEFAULT_RATIONALE, CAST_ORDER_OVERRIDES, ComboRule, _validate_override_reasons,)
from .champion_rotation_rule import derive_champion_rule
from .champions import get_champion_cast_order
from .fight.cast_slots import DEFAULT_CAST_ORDER

_validate_override_reasons()

def resolve_cast_order(
    champion_name: str,
    ability_damages: Mapping[str, Any],
    *,
    champion_data: Mapping[str, Any] | None = None,
    certified_order: list[str] | None = None,
    champion_options: Mapping[str, Any] | None = None,
) -> tuple[list[str], ComboRule | None]:
    rule = CAST_ORDER_OVERRIDES.get(champion_name)
    if rule is not None:
        return list(rule.order), rule
    if champion_data is None and not ability_damages:
        return list(DEFAULT_CAST_ORDER), None
    if certified_order is None:
        certified_order = get_champion_cast_order(champion_name)
    derived = derive_champion_rule(champion_name, ability_damages, champion_data or {}, certified_order, champion_options=champion_options,)
    return list(derived.order), derived

def build_rotation_receipt(
    *,
    cast_order: list[str],
    cast_timeline: Iterable[Mapping[str, Any]],
    rule: ComboRule | None,
    certified_order: list[str] | None = None,
    user_order: list[str] | None = None,
) -> dict[str, Any]:
    order: list[str] = []
    for event in cast_timeline:
        if not isinstance(event, Mapping):
            continue
        slot = str(event.get("slot", ""))
        if not slot:
            continue
        order.append(slot)
    if not order:
        order = [str(slot) for slot in cast_order]

    setup: list[Any] = []
    consume: list[Any] = []
    aoe: dict[str, Any] = {}
    if user_order is not None:
        sequence = ", ".join(user_order)
        rationale = (
            f"Custom order supplied by the request — '{sequence}' is cast "
            "exactly as given; the combo layer defers to explicit input."
        )
        sources = ["request-supplied cast_order"]
    elif rule is not None:
        rationale = rule.rationale
        sources = list(rule.sources)
        setup = list(rule.setup)
        consume = list(rule.consume)
        aoe = dict(rule.aoe)
    elif certified_order is not None:
        sequence = ", ".join(certified_order)
        rationale = (
            f"Certified module rotation — '{sequence}' is the champion "
            "module's reviewed order (setup before damage, e.g. Jayce "
            "transforms before casting)."
        )
        sources = ["champion module CAST_ORDER (certified)"]
    else:
        rationale = _DEFAULT_RATIONALE
        sources = []

    return {
        "order": order,
        "rationale": rationale,
        "cast_order": list(cast_order),
        "sources": sources,
        "setup": setup,
        "consume": consume,
        "aoe": aoe,
    }
