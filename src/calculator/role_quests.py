from typing import Final

ROLES: Final[frozenset[str]] = frozenset({"top", "jungle", "mid", "bottom", "support"})

SUPPORT_QUEST_ITEM_STAGES: Final[dict[str, str]] = {
    "World Atlas": "starter",
    "Runic Compass": "intermediate",
    "Celestial Opposition": "upgraded",
    "Dream Maker": "upgraded",
    "Zaz'Zak's Realmspike": "upgraded",
    "Solstice Sleigh": "upgraded",
    "Bloodsong": "upgraded",
}
SUPPORT_QUEST_STARTER_STAGES: Final[frozenset[str]] = frozenset({"starter", "intermediate"})
SUPPORT_QUEST_UPGRADED_STAGE: Final[str] = "upgraded"

BOOT_UPGRADES: Final[dict[str, str]] = {
    "Berserker's Greaves": "Gunmetal Greaves",
    "Boots of Swiftness": "Swiftmarch",
    "Gluttonous Greaves": "Immortal Path",
    "Ionian Boots of Lucidity": "Crimson Lucidity",
    "Mercury's Treads": "Chainlaced Crushers",
    "Plated Steelcaps": "Armored Advance",
    "Sorcerer's Shoes": "Spellslinger's Shoes",
}
MID_QUEST_BONUS_AD_PERCENT: Final[float] = 8.0
MID_QUEST_AP_PERCENT: Final[float] = 8.0

TOP_QUEST_BONUS_XP: Final[int] = 600
TOP_QUEST_FUTURE_XP_PERCENT: Final[float] = 12.5
BASE_LEVEL_CAP: Final[int] = 18
TOP_QUEST_LEVEL_CAP: Final[int] = 20

def level_cap(role: str, quest_complete: bool) -> int:
    if role == "top" and quest_complete:
        return TOP_QUEST_LEVEL_CAP
    return BASE_LEVEL_CAP

def require_level_within_cap(level: int, role: str, quest_complete: bool, *, field: str = "level") -> None:
    cap = level_cap(role, quest_complete)
    if level > cap:
        raise ValueError(f"{field} above {cap} requires a completed top-lane role quest")

def validate_role(role: object) -> str:
    if role in (None, ""):
        return ""
    if not isinstance(role, str):
        raise ValueError("role must be a string")
    normalized = role.strip().lower()
    if normalized not in ROLES:
        raise ValueError("role must be top, jungle, mid, bottom, or support")
    return normalized

def role_quest_meta(role: str, complete: bool) -> dict[str, object]:
    if not complete:
        return {"role": role, "complete": False, "effect": "Not active"}
    effects = {
        "top": (f"+{TOP_QUEST_BONUS_XP} XP, +{TOP_QUEST_FUTURE_XP_PERCENT:g}% future XP, " f"and level cap {TOP_QUEST_LEVEL_CAP}"),
        "jungle": "Movement reward is positional and not used for damage scoring",
        "mid": "8% bonus AD, 8% AP, and tier-3 boots",
        "bottom": "Boots move to the quest slot, allowing six ordinary items",
        "support": (
            "Support quest complete: one upgraded support item is legal; "
            "the item remains part of the six combat inventory slots"
        ),
    }
    return {"role": role, "complete": True, "effect": effects[role]}

def max_champion_level(role: str, complete: bool) -> int:
    if not role:
        return TOP_QUEST_LEVEL_CAP
    return level_cap(role, complete)

def support_quest_item_stage(item_name: object) -> str | None:
    if not isinstance(item_name, str):
        return None
    return SUPPORT_QUEST_ITEM_STAGES.get(item_name)

def support_quest_item_contract() -> dict[str, object]:
    return {
        "role": "support",
        "complete_field": "role_quest_complete",
        "stages": {
            "starter": sorted(name for name, stage in SUPPORT_QUEST_ITEM_STAGES.items() if stage == "starter"),
            "intermediate": sorted(name for name, stage in SUPPORT_QUEST_ITEM_STAGES.items() if stage == "intermediate"),
            "upgraded": sorted(name for name, stage in SUPPORT_QUEST_ITEM_STAGES.items() if stage == SUPPORT_QUEST_UPGRADED_STAGE),
        },
        "incomplete_allowed_stages": sorted(SUPPORT_QUEST_STARTER_STAGES),
        "complete_allowed_stages": [SUPPORT_QUEST_UPGRADED_STAGE],
        "note": ("A completed support role quest is required before an upgraded " "support item can be equipped."),
    }

def boot_upgrade_contract() -> dict[str, dict[str, str]]:
    return {base: {"base": base, "upgraded": upgraded} for base, upgraded in BOOT_UPGRADES.items()}

def _quest_role(role: str, role_quest_complete: bool) -> str:
    parsed_role = validate_role(role)
    if role_quest_complete and not parsed_role:
        raise ValueError("role is required when role_quest_complete is true")
    return parsed_role

def _completed_quest_grant(role: str, role_quest_complete: bool, *, quest_role: str, granted: int, ordinary: int,) -> int:
    owning = _quest_role(role, role_quest_complete) == quest_role
    return granted if owning and role_quest_complete else ordinary

def inventory_capacity(role: str, role_quest_complete: bool) -> int:
    return _completed_quest_grant(role, role_quest_complete, quest_role="bottom", granted=7, ordinary=6)

def required_boots_tier(role: str, role_quest_complete: bool) -> int:
    return _completed_quest_grant(role, role_quest_complete, quest_role="mid", granted=3, ordinary=2)

def role_quest_domain_contract() -> dict[str, object]:
    states = (("incomplete", False), ("complete", True))
    return {
        "roles": sorted(ROLES),
        "level_cap": {
            "default": level_cap("", False),
            "by_role": {role: {state_name: level_cap(role, complete) for state_name, complete in states} for role in sorted(ROLES)},
        },
        "inventory_capacity": {
            "default": inventory_capacity("", False),
            "by_role": {
                role: {state_name: inventory_capacity(role, complete) for state_name, complete in states}
                for role in sorted(ROLES)
            },
        },
        "boots_tier": {
            "default": required_boots_tier("", False),
            "by_role": {
                role: {state_name: required_boots_tier(role, complete) for state_name, complete in states}
                for role in sorted(ROLES)
            },
        },
    }
