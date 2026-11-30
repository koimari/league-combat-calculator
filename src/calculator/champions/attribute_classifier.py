from collections.abc import Mapping

_DAMAGE_KEYWORDS: set[str] = {"damage"}

_EXCLUDE_KEYWORDS: set[str] = {"reduction", "minion", "monster", "cap", "minimum", "total", "subsequent", "bounce"}

_DAMAGE_TYPE_HINTS: list[tuple[str, str]] = [
    ("magic damage", "magic"),
    ("physical damage", "physical"),
    ("true damage", "true"),
    ("mixed damage", "mixed"),
]


def is_damage_attribute(attribute: str) -> bool:
    lower = attribute.lower()

    if not any(kw in lower for kw in _DAMAGE_KEYWORDS):
        return False

    return not any(kw in lower for kw in _EXCLUDE_KEYWORDS)


def is_primary_damage_attribute(attribute: str) -> bool:
    lower = attribute.lower()

    primary_names = {
        "damage",
        "magic damage",
        "physical damage",
        "true damage",
        "bonus damage",
        "bonus magic damage",
        "bonus physical damage",
        "bonus true damage",
    }
    return lower in primary_names


def infer_damage_type_from_attribute(attribute: str) -> str | None:
    lower = attribute.lower()
    for hint, dtype in _DAMAGE_TYPE_HINTS:
        if hint in lower:
            return dtype

    if "damage" in lower:
        return None

    return None


def classify_damage_type(ability_data: Mapping) -> str:
    dtype_field = ability_data.get("damageType", "")

    type_map = {"MAGIC_DAMAGE": "magic", "PHYSICAL_DAMAGE": "physical", "TRUE_DAMAGE": "true", "MIXED_DAMAGE": "mixed"}

    if dtype_field in type_map:
        return type_map[dtype_field]

    if dtype_field == "OTHER_DAMAGE":
        for effect in ability_data.get("effects", []):
            for lev in effect.get("leveling", []):
                attr_type = infer_damage_type_from_attribute(lev["attribute"])
                if attr_type:
                    return attr_type

    return "magic"
