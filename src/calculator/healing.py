from __future__ import annotations

from typing import Any

from .champions import _CHAMPION_MODULES
from .champions.healing_contract import ChampionHealingRule, SelfHealCtx
from .trigger_stream import ChampionSlotOwner

GREY_HEALTH_RULE_CHAMPIONS = frozenset({"Pyke", "Rengar", "Tahm Kench", "Mordekaiser", "Locke"})

SELF_HEAL_RULE_SLOT = "SELF_HEALING_RULE"

HEALING_RULE_CHAMPIONS = frozenset(
    {
        "Aatrox",
        "Ahri",
        "Alistar",
        "Ambessa",
        "Aphelios",
        "Briar",
        "Camille",
        "Cho'Gath",
        "Darius",
        "Dr. Mundo",
        "Ekko",
        "Fiddlesticks",
        "Fiora",
        "Gangplank",
        "Garen",
        "Gragas",
        "Gwen",
        "Hecarim",
        "Illaoi",
        "Irelia",
        "Janna",
        "Karma",
        "Kayle",
        "Kha'Zix",
        "Kindred",
        "Lissandra",
        "Maokai",
        "Master Yi",
        "Milio",
        "Mordekaiser",
        "Morgana",
        "Naafiri",
        "Nami",
        "Nasus",
        "Nidalee",
        "Nilah",
        "Nunu & Willump",
        "Rakan",
        "Rek'Sai",
        "Renekton",
        "Senna",
        "Sett",
        "Shyvana",
        "Smolder",
        "Sona",
        "Soraka",
        "Swain",
        "Sylas",
        "Tahm Kench",
        "Talon",
        "Taric",
        "Trundle",
        "Tryndamere",
        "Udyr",
        "Vladimir",
        "Volibear",
        "Warwick",
        "Xin Zhao",
        "Yorick",
        "Yuumi",
        "Zaahen",
        "Zac",
    }
)

_HEALING_RULES: dict[str, ChampionHealingRule | None] = {}


def _get_healing_rule(champion_name: str) -> ChampionHealingRule | None:
    if champion_name in _HEALING_RULES:
        return _HEALING_RULES[champion_name]
    if champion_name not in HEALING_RULE_CHAMPIONS:
        _HEALING_RULES[champion_name] = None
        return None
    module = _CHAMPION_MODULES.get(champion_name)
    declaration = getattr(module, "SELF_HEALING_RULE", None) if module is not None else None
    if declaration is not None and (
        not isinstance(declaration, ChampionHealingRule) or declaration.champion_name != champion_name or declaration.resolver is None
    ):
        raise RuntimeError(f"invalid SELF_HEALING_RULE on {champion_name!r}")
    _HEALING_RULES[champion_name] = declaration
    return declaration


def self_heal_rule_owner(champion_name: str) -> ChampionSlotOwner | None:
    if champion_name not in HEALING_RULE_CHAMPIONS:
        return None
    return ChampionSlotOwner(champion=champion_name, slot=SELF_HEAL_RULE_SLOT)


def derive_self_healing(
    champion_data: dict[str, Any],
    champion_stats: dict[str, float],
    ability_damages: dict[str, dict[str, Any]],
    damage_events: list[dict[str, Any]],
    *,
    cast_timeline: list[dict[str, Any]] | None = None,
    fight_duration_seconds: float | None = None,
) -> list[dict[str, Any]]:
    champion_name = str(champion_data.get("name", ""))
    declaration = _get_healing_rule(champion_name)
    if declaration is None:
        return []
    return declaration.derive(
        SelfHealCtx(champion_data, champion_stats, ability_damages, damage_events, cast_timeline, fight_duration_seconds)
    )
