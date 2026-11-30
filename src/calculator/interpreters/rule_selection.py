from __future__ import annotations

from collections.abc import Sequence

from ..item_behavior import BehaviorRule, RuleFamily
from ..item_behavior_catalog import behavior_rules

def rules_of(owners: Sequence[str], family: RuleFamily, payload_type: type | None = None,) -> tuple[BehaviorRule, ...]:
    return tuple(
        rule
        for owner in owners
        for rule in behavior_rules(owner)
        if rule.family is family
        and (payload_type is None or isinstance(rule.payload, payload_type))
    )
