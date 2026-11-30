from __future__ import annotations

from collections.abc import Sequence

from .. import data_registry
from ..item_behavior import BehaviorRule, RuleFamily
from ..item_behavior_catalog import behavior_rules

_RULES_OF_MEMO: dict[tuple[int, tuple[str, ...], RuleFamily, type | None], tuple[BehaviorRule, ...]] = {}


def rules_of(owners: Sequence[str], family: RuleFamily, payload_type: type | None = None) -> tuple[BehaviorRule, ...]:
    owner_key = owners if type(owners) is tuple else tuple(owners)
    key = (data_registry.data_version(), owner_key, family, payload_type)
    cached = _RULES_OF_MEMO.get(key)
    if cached is not None:
        return cached
    if payload_type is None:
        result = tuple(rule for owner in owner_key for rule in behavior_rules(owner) if rule.family is family)
    else:
        result = tuple(
            rule
            for owner in owner_key
            for rule in behavior_rules(owner)
            if rule.family is family and isinstance(rule.payload, payload_type)
        )
    data_registry.store_for_generation(_RULES_OF_MEMO, key, result)
    return result
