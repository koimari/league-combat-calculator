from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any

from .item_source import effect_text

GRIEVOUS_WOUNDS_FACTOR = 0.60
GRIEVOUS_WOUNDS_DURATION = 3.0

UNAMPLIFIED_RECOVERY_KINDS = frozenset({"regen"})
UNAMPLIFIED_HEALING_CATEGORIES = frozenset({"vamp"})


def amplifies_recovery(kind: str, healing_category: str) -> bool:
    return kind not in UNAMPLIFIED_RECOVERY_KINDS and healing_category not in UNAMPLIFIED_HEALING_CATEGORIES


def heal_and_shield_power_factor(stats: Mapping[str, Any] | None) -> float:
    if not stats:
        return 1.0
    percent = float(stats.get("heal_and_shield_power_percent", 0.0) or 0.0)
    return 1.0 + percent / 100.0 if percent else 1.0


def _trigger_damage_types(text: str) -> frozenset[str]:
    lowered = text.lower()
    if "grievous wounds" not in lowered or "inflict" not in lowered:
        return frozenset()
    if "when struck" in lowered:
        return frozenset()
    damage_types: set[str] = set()
    if "physical damage" in lowered:
        damage_types.add("physical")
    if "magic damage" in lowered:
        damage_types.add("magic")
    return frozenset(damage_types)


def healing_reduction_profiles(items: Iterable[dict[str, Any]]) -> tuple[dict[str, Any], ...]:
    profiles: list[dict[str, Any]] = []
    for item in items:
        item_name = str(item.get("name", ""))
        for passive in item.get("passives") or ():
            damage_types = _trigger_damage_types(effect_text(passive))
            if not damage_types:
                continue
            profiles.append(
                {
                    "item": item_name,
                    "source": str(passive.get("name") or "Grievous Wounds"),
                    "damage_types": damage_types,
                    "factor": GRIEVOUS_WOUNDS_FACTOR,
                    "duration": GRIEVOUS_WOUNDS_DURATION,
                }
            )
    return tuple(profiles)


def matching_healing_reduction(profiles: Iterable[dict[str, Any]], damage_type: str) -> tuple[dict[str, Any], ...]:
    return tuple(profile for profile in profiles if damage_type in profile.get("damage_types", ()))


def champion_grievous_wound_sources(champion_data: Mapping[str, Any]) -> tuple[dict[str, Any], ...]:
    champion_name = str(champion_data.get("name", ""))
    from .champions import _CHAMPION_MODULES

    module = _CHAMPION_MODULES.get(champion_name)
    if module is None:
        return ()
    sources = getattr(module, "GRIEVOUS_WOUNDS_SOURCES", None)
    if not sources:
        return ()
    abilities = champion_data.get("abilities") or {}
    packets: list[dict[str, Any]] = []
    for source_key in sources:
        entries = abilities.get(source_key) or []
        ability_name = ""
        if entries:
            ability_name = str(entries[0].get("name", "") or "")
        if ability_name:
            label = f"{champion_name} · {ability_name}"
        else:
            label = f"{champion_name} · {source_key}"
        packets.append(
            {"source_key": str(source_key), "source": label, "factor": GRIEVOUS_WOUNDS_FACTOR, "duration": GRIEVOUS_WOUNDS_DURATION}
        )
    return tuple(packets)
