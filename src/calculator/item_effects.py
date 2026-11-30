import logging
import math
import re
from collections.abc import Callable, Iterable, Mapping, Sequence
from copy import deepcopy
from dataclasses import dataclass
from functools import partial
from typing import Any, Literal

from . import data_fetcher, item_source
from .data_fetcher import fetch_item_data
def parse_all_item_effects(items_data: Mapping[str, Any]) -> dict[str, dict[str, Any]]:
    import json as _json
    from pathlib import Path as _Path

    cache = _Path(__file__).resolve().parents[2] / "data" / "parsed_item_effects.json"
    if cache.exists():
        return _json.loads(cache.read_text(encoding="utf-8"))
    from scripts.data_pull.passive_parser import parse_all_item_effects as _parse

    return _parse(items_data)
from .state_timeline import SourceReceipt
from .window_gates import WindowGateRule, WindowStackGate

logger = logging.getLogger(__name__)

ENERGIZED_SOURCE_RECEIPT: dict[str, str | int] = {
    "source_url": "https://wiki.leagueoflegends.com/en-us/Template:Tip_data/Energized",
    "source_revision_id": 4013385,
}

ABYSSAL_UNMAKE_MAGIC_AMP = 0.12

def _load_item_static_schema() -> dict[str, Any]:
    import json as _json
    from pathlib import Path as _Path
    return _json.loads((_Path(__file__).resolve().parents[2] / "data" / "item_static_schema.json").read_text(encoding="utf-8"))

_ITEM_STATIC_SCHEMA = _load_item_static_schema()
ITEM_INPUT_OPTIONS: dict[str, list[dict[str, Any]]] = _ITEM_STATIC_SCHEMA["item_input_options"]

ALLY_ITEM_EFFECTS: dict[str, dict[str, Any]] = _ITEM_STATIC_SCHEMA["ally_item_effects"]

def ally_item_effect_value(item_name: str, key: str) -> float:
    record = ALLY_ITEM_EFFECTS.get(item_name)
    if not isinstance(record, Mapping):
        raise KeyError(f"ALLY_ITEM_EFFECTS[{item_name!r}] is missing")
    if key not in record:
        raise KeyError(f"ALLY_ITEM_EFFECTS[{item_name!r}] is missing {key!r} — " "source/schema bug")
    value = record[key]
    if isinstance(value, bool):
        raise ValueError(f"ALLY_ITEM_EFFECTS[{item_name!r}][{key!r}] must be numeric")
    try:
        parsed = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"ALLY_ITEM_EFFECTS[{item_name!r}][{key!r}] must be numeric") from exc
    if not math.isfinite(parsed):
        raise ValueError(f"ALLY_ITEM_EFFECTS[{item_name!r}][{key!r}] must be finite")
    return parsed

def ally_item_level_value(item_name: str, low_key: str, high_key: str, level: int) -> float:
    low = ally_item_effect_value(item_name, low_key)
    high = ally_item_effect_value(item_name, high_key)
    record = ALLY_ITEM_EFFECTS.get(item_name)
    start = 1
    if isinstance(record, Mapping) and "level_scaling_start" in record:
        start = max(1, min(18, int(ally_item_effect_value(item_name, "level_scaling_start"))))
    clamped = max(start, min(18, int(level)))
    span = max(1, 18 - start)
    return low + (high - low) * (clamped - start) / span

def _item_option_schemas(config: Mapping[str, Any]) -> Mapping[str, Mapping[str, Any]]:
    return config.get("options", {})

def item_input_options_meta() -> dict[str, dict[str, Any]]:
    metadata: dict[str, dict[str, Any]] = {}
    for item_name, config in ITEM_INPUT_OPTIONS.items():
        schemas = _item_option_schemas(config)
        metadata[item_name] = {
            "options": {
                key: {key2: value2 for key2, value2 in schema.items() if not key2.endswith("_per_unit")}
                for key, schema in schemas.items()
            },
            "stat_effects": {
                key: {
                    key2: value2
                    for key2, value2 in schema.items()
                    if key2.endswith("_per_unit")
                    or key2 in {"move_speed_threshold", "move_speed_percent"}
                }
                for key, schema in schemas.items()
                if any(key2.endswith("_per_unit") or key2 in {"move_speed_threshold", "move_speed_percent"} for key2 in schema)
            },
            "source_url": config["source_url"],
            "source_revision_id": config["source_revision_id"],
        }
    if "Yun Tal Wildarrows" in metadata:
        metadata["Yun Tal Wildarrows"]["derived"] = {
            key: required_effect_value("Yun Tal Wildarrows", key)
            for key in (
                "crit_chance_per_stack_melee",
                "crit_chance_per_stack_ranged",
                "crit_stack_max_melee",
                "crit_stack_max_ranged",
                "crit_chance_cap",
            )
        }
    return metadata

def stat_conversion_metadata(item_name: str) -> dict[str, float]:
    effect = ITEM_EFFECTS.get(item_name, {})
    metadata = {}
    keys = (
        "bonus_mana_to_ap_ratio",
        "bonus_mana_to_health_ratio",
        "bonus_health_to_ap_ratio",
        "max_mana_to_ad_ratio",
        "bonus_health_to_ad_ratio",
        "base_ad_to_bonus_ad_ratio",
        "retribution_missing_health_max",
        "item_bonus_health_ratio",
        "ap_per_mana_regen_unit",
        "mana_regen_threshold_percent",
        "rapids_bonus_ap",
        "ultimate_haste",
        "adaptive_force_per_total_move_speed",
        "bonus_mana_to_heal_shield_power_ratio",
        *MANAFLOW_LEDGER_KEYS,
        "manaflow_transform_bonus_mana",
        "timeless_bonus_health_per_stack",
        "timeless_bonus_mana_per_stack",
        "timeless_bonus_ap_per_stack",
        "timeless_max_stacks",
        "feast_omnivamp_percent",
        "feast_duration",
        "feast_trigger_window",
        "rage_bonus_move_speed_melee",
        "rage_bonus_move_speed_ranged",
        "rage_duration",
        "shared_riches_interval",
        "shared_riches_gold_minion",
        "shared_riches_gold_melee",
        "shared_riches_gold_ranged",
        "support_quest_threshold",
        "ward_charges",
        "helping_hand_minion_damage",
        "summoner_spell_haste",
    )
    if item_name in {"Bandlepipes", "Experimental Hexplate"}:
        keys += ("bonus_attack_speed_melee", "bonus_attack_speed_ranged")
    if item_name == "Yun Tal Wildarrows":
        keys += ("bonus_attack_speed_percent",)
    if item_name == "Endless Hunger":
        keys += ("famine_base_ability_haste", "famine_bonus_ad_to_ability_haste_melee", "famine_bonus_ad_to_ability_haste_ranged",)
    for key in keys:
        value = effect.get(key)
        if value is not None:
            metadata[key] = float(value)
    return metadata

def validate_item_input_options(value: object) -> dict[str, dict[str, int | float]]:
    if value is None:
        return {}
    if not isinstance(value, Mapping):
        raise ValueError("item_options must be an object")
    unknown_items = set(value) - set(ITEM_INPUT_OPTIONS)
    if unknown_items:
        raise ValueError(f"Unknown item option target: {sorted(unknown_items)[0]}")

    parsed: dict[str, dict[str, int | float]] = {}
    for item_name, raw_options in value.items():
        if not isinstance(raw_options, Mapping):
            raise ValueError(f"item_options.{item_name} must be an object")
        config = ITEM_INPUT_OPTIONS[item_name]
        schemas = _item_option_schemas(config)
        declared = set(schemas)
        unknown_options = set(raw_options) - declared
        if unknown_options:
            raise ValueError(f"Unknown option for {item_name}: {sorted(unknown_options)[0]}")
        parsed[item_name] = {}
        for option_name, option in schemas.items():
            supplied = raw_options.get(option_name, option["default"])
            if option["type"] == "int" and (isinstance(supplied, bool) or not isinstance(supplied, int)):
                raise ValueError(f"item_options.{item_name}.{option_name} must be an integer")
            if option["type"] != "int":
                if isinstance(supplied, bool):
                    raise ValueError(f"item_options.{item_name}.{option_name} must be numeric")
                try:
                    supplied = float(supplied)
                except (TypeError, ValueError) as exc:
                    raise ValueError(f"item_options.{item_name}.{option_name} must be numeric") from exc
                if not math.isfinite(supplied):
                    raise ValueError(f"item_options.{item_name}.{option_name} must be finite")
            if not option["min"] <= supplied <= option["max"]:
                raise ValueError(f"item_options.{item_name}.{option_name} must be between " f"{option['min']} and {option['max']}")
            if option["type"] != "int":
                step = float(option.get("step", 0.0) or 0.0)
                if step > 0.0:
                    span = float(supplied) - float(option["min"])
                    quotient = span / step
                    if abs(quotient - round(quotient)) > 1e-9:
                        raise ValueError(f"item_options.{item_name}.{option_name} must be " f"a multiple of {step:g}")
            parsed[item_name][option_name] = supplied
    return parsed

@dataclass(frozen=True, slots=True)
class InputOptionStatBonuses:
    bonus_ap: float = 0.0
    move_speed_percent: float = 0.0
    bonus_health: float = 0.0
    bonus_mana: float = 0.0

def input_option_stat_bonuses(items: list[dict[str, Any]], item_options: Mapping[str, Mapping[str, int]] | None,) -> InputOptionStatBonuses:
    if not item_options:
        return InputOptionStatBonuses()
    equipped = _item_names(items)
    bonus_ap = 0.0
    move_speed_percent = 0.0
    bonus_health = 0.0
    bonus_mana = 0.0
    for item_name, options in item_options.items():
        if item_name not in equipped or item_name not in ITEM_INPUT_OPTIONS:
            continue
        config = ITEM_INPUT_OPTIONS[item_name]
        for option_name, schema in _item_option_schemas(config).items():
            units = options.get(option_name, schema["default"])
            bonus_ap += units * schema.get("bonus_ap_per_unit", 0.0)
            bonus_health += units * schema.get("bonus_health_per_unit", 0.0)
            bonus_mana += units * schema.get("bonus_mana_per_unit", 0.0)
            threshold = schema.get("move_speed_threshold")
            if threshold is not None and units >= threshold:
                move_speed_percent += schema["move_speed_percent"]
    return InputOptionStatBonuses(
        bonus_ap=bonus_ap,
        move_speed_percent=move_speed_percent,
        bonus_health=bonus_health,
        bonus_mana=bonus_mana,
    )

def input_option_crit_chance(
    items: list[dict[str, Any]],
    item_options: Mapping[str, Mapping[str, int]] | None,
    *,
    is_melee: bool,
) -> float:
    if not item_options or not has_item(items, "Yun Tal Wildarrows"):
        return 0.0
    options = item_options.get("Yun Tal Wildarrows")
    if not options:
        return 0.0
    stacks = options.get("crit_stacks", 0)
    return 100.0 * yun_tal_permanent_crit_chance(stacks=stacks, is_melee=is_melee, item_name="Yun Tal Wildarrows",)

def input_option_value(
    items: list[dict[str, Any]],
    item_options: Mapping[str, Mapping[str, int]] | None,
    item_name: str,
    option_name: str,
) -> int:
    if not item_options or not has_item(items, item_name):
        return 0
    options = item_options.get(item_name) or {}
    return int(options.get(option_name, 0) or 0)

def input_option_float_value(
    items: list[dict[str, Any]],
    item_options: Mapping[str, Mapping[str, int | float]] | None,
    item_name: str,
    option_name: str,
) -> float:
    if not item_options or item_name not in _item_names(items):
        return 0.0
    options = item_options.get(item_name) or {}
    value = options.get(option_name, 0.0)
    if isinstance(value, bool):
        raise ValueError(f"item_options.{item_name}.{option_name} must be numeric")
    try:
        parsed = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"item_options.{item_name}.{option_name} must be numeric") from exc
    if not math.isfinite(parsed):
        raise ValueError(f"item_options.{item_name}.{option_name} must be finite")
    schema = _item_option_schemas(ITEM_INPUT_OPTIONS[item_name]).get(option_name)
    if schema is None:
        raise ValueError(f"Unknown option for {item_name}: {option_name}")
    if not float(schema["min"]) <= parsed <= float(schema["max"]):
        raise ValueError(f"item_options.{item_name}.{option_name} must be between " f"{schema['min']} and {schema['max']}")
    step = 0.0 if schema.get("type") == "int" else float(schema.get("step", 0.0) or 0.0)
    if step > 0.0:
        span = parsed - float(schema["min"])
        quotient = span / step
        if abs(quotient - round(quotient)) > 1e-9:
            raise ValueError(f"item_options.{item_name}.{option_name} must be a " f"multiple of {step:g}")
    return parsed

_FIRST_AUTO_READY_OPTION = "nightstalker_ready"

def first_auto_state_ready(
    items: Sequence[Mapping[str, Any]],
    item_options: Mapping[str, Mapping[str, int | float]] | None,
    item_name: str,
) -> bool:
    config = ITEM_INPUT_OPTIONS.get(item_name)
    if config is None or _FIRST_AUTO_READY_OPTION not in _item_option_schemas(config):
        return True
    return (input_option_value(items, item_options, item_name, _FIRST_AUTO_READY_OPTION) > 0)

def hubris_input_bonus_ad(items: list[dict[str, Any]], item_options: Mapping[str, Mapping[str, int]] | None,) -> float:
    if "Hubris" not in _item_names(items):
        return 0.0
    stacks = input_option_value(items, item_options, "Hubris", "eminence_stacks")
    active_seconds = input_option_value(items, item_options, "Hubris", "eminence_active_seconds")
    return hubris_eminence_bonus_ad(stacks=stacks, active=active_seconds > 0, item_name="Hubris",)

def endless_hunger_input_omnivamp(items: list[dict[str, Any]], item_options: Mapping[str, Mapping[str, int]] | None,) -> float:
    if "Endless Hunger" not in _item_names(items):
        return 0.0
    remaining = input_option_value(items, item_options, "Endless Hunger", "feast_active_seconds")
    if remaining <= 0:
        return 0.0
    return required_effect_value("Endless Hunger", "feast_omnivamp_percent")

SLAY_OMNIVAMP_KEY = "slay_omnivamp_per_takedown"

def slay_takedown_omnivamp(items: list[dict[str, Any]], item_options: Mapping[str, Mapping[str, int]] | None, item_name: str,) -> float:
    if item_name not in _item_names(items):
        return 0.0
    stacks = input_option_value(items, item_options, item_name, "slay_stacks")
    capped = min(stacks, int(required_effect_value(item_name, "slay_max_stacks")))
    return capped * numeric_effect_value(item_name, SLAY_OMNIVAMP_KEY)

def swiftmarch_adaptive_force(items: list[dict[str, Any]], *, total_move_speed: float, item_name: str = "Swiftmarch",) -> float:
    if item_name not in _item_names(items):
        return 0.0
    ratio = required_effect_value(item_name, "adaptive_force_per_total_move_speed")
    return max(0.0, float(total_move_speed)) * float(ratio)

_ACTUALIZER = "Actualizer"

def actualizer_active_seconds(
    items: Sequence[Mapping[str, Any]],
    item_options: Mapping[str, Mapping[str, int | float]] | None,
    *,
    fight_duration_seconds: float,
) -> float:
    if _ACTUALIZER not in _item_names(list(items)):
        return 0.0
    duration = required_effect_value(_ACTUALIZER, "mana_made_real_duration")
    clipped_duration = max(0.0, min(float(fight_duration_seconds), float(duration)))
    if item_options is None:
        return clipped_duration
    options = item_options.get(_ACTUALIZER) or {}
    explicit_seconds = options.get("mana_made_real_active_seconds", 0.0)
    if isinstance(explicit_seconds, bool):
        raise ValueError(f"item_options.{_ACTUALIZER}.mana_made_real_active_seconds must be numeric")
    seconds = float(explicit_seconds or 0.0)
    if seconds <= 0.0 and int(options.get("mana_made_real_active", 0) or 0) > 0:
        seconds = float(duration)
    return max(0.0, min(float(fight_duration_seconds), seconds))

_MANAFLOW_CONVERSION_KEYS = ("bonus_mana_to_ap_ratio", "bonus_mana_to_health_ratio", "bonus_mana_to_heal_shield_power_ratio",)

def _manaflow_state(
    item_name: str,
    item_options: Mapping[str, Mapping[str, int | float]] | None,
    *,
    bonus_mana: float,
) -> tuple[str, dict[str, Any]]:
    declaration = manaflow_declaration(item_name)
    schema = entry_schema_keys(item_name)
    cap = declaration["bonus_mana_max"]
    option_value = float((item_options or {}).get(item_name, {}).get("manaflow_bonus_mana", 0))
    transforms = "manaflow_transform_bonus_mana" in schema
    complete = option_value >= cap
    fields: dict[str, Any] = {
        "manaflow_bonus_mana": min(option_value, cap),
        "manaflow_cap": cap,
        "manaflow_charge_interval": declaration["charge_interval"],
        "manaflow_max_charges": declaration["max_charges"],
        "manaflow_bonus_mana_per_trigger": declaration["bonus_mana_per_trigger"],
        "manaflow_bonus_mana_per_champion": declaration["bonus_mana_per_champion"],
        "manaflow_on_hit_charge": declaration["on_hit_charge"],
        "transformed": transforms and complete,
    }
    if transforms:
        fields["awe_conversion"] = sum(_declared_effect_value(item_name, key) * bonus_mana for key in _MANAFLOW_CONVERSION_KEYS)
    if "helping_hand_minion_damage" in schema:
        fields["helping_hand_minion_damage"] = required_effect_value(item_name, "helping_hand_minion_damage")
        fields["helping_hand_minion_only"] = True
        fields["helping_hand_boundary"] = (
            "Helping Hand's sourced bonus damage applies to minions only; a "
            "champion-class target never receives it.  A minion-class fight "
            "(FightConfig.target_class='minion') arms the sourced on-hit "
            "packet on every qualifying basic attack, and Manaflow pays that "
            "fight the trigger amount rather than the champion one."
        )
    state = "manaflow_progress"
    if complete:
        state = "transformed" if transforms else "manaflow_complete"
    return state, fields

def item_state_receipts(
    items: Sequence[Mapping[str, Any]],
    item_options: Mapping[str, Mapping[str, int | float]] | None,
    *,
    fight_duration_seconds: float,
    is_melee: bool,
    base_health: float = 0.0,
    bonus_health: float = 0.0,
    bonus_mana: float = 0.0,
    max_mana: float = 0.0,
    total_attack_damage: float = 0.0,
    total_move_speed: float = 0.0,
    lethality: float = 0.0,
) -> list[dict[str, Any]]:
    names = _item_names(list(items))
    receipts: list[dict[str, Any]] = []

    def add(item_name: str, state: str, **fields: Any) -> None:
        if item_name not in names:
            return
        config = ITEM_INPUT_OPTIONS.get(item_name, {})
        receipts.append(
            {
                "item": item_name,
                "state": state,
                "source_url": config.get("source_url", "https://wiki.leagueoflegends.com/en-us/" + item_name.replace(" ", "_"),),
                "source_revision_id": config.get("source_revision_id"),
                **fields,
            }
        )

    active_seconds = actualizer_active_seconds(items, item_options, fight_duration_seconds=fight_duration_seconds,)
    if "Actualizer" in names:
        add(
            "Actualizer",
            "active" if active_seconds > 0.0 else "inactive",
            active_from=0.0 if active_seconds > 0.0 else None,
            active_until=active_seconds if active_seconds > 0.0 else None,
            duration=required_effect_value("Actualizer", "mana_made_real_duration"),
            cooldown=required_effect_value("Actualizer", "mana_made_real_cooldown"),
            mana_cost_multiplier=(required_effect_value("Actualizer", "mana_cost_multiplier") if active_seconds > 0.0 else 1.0),
            basic_cooldown_progress_multiplier=(
                required_effect_value("Actualizer", "basic_cooldown_progress_multiplier")
                if active_seconds > 0.0
                else 1.0
            ),
        )

    if "Riftmaker" in names:
        per_second = required_effect_value("Riftmaker", "amp_per_second")
        max_amp = required_effect_value("Riftmaker", "amp_max")
        max_stack_time = max_amp / per_second if per_second > 0.0 else 0.0
        add(
            "Riftmaker",
            "max_stacks" if fight_duration_seconds >= max_stack_time else "ramping",
            bonus_health_to_ap=riftmaker_bonus_ap(bonus_health=bonus_health, item_name="Riftmaker"),
            stack_count=min(int(fight_duration_seconds * per_second), int(max_amp / per_second) if per_second > 0.0 else 0,),
            max_stack_at=max_stack_time,
            omnivamp_at=max_stack_time,
            omnivamp_percent=saturated_grant(
                required_effect_value("Riftmaker", "max_stack_omnivamp" if is_melee else "max_stack_omnivamp_ranged",),
                per_second=per_second,
                maximum=max_amp,
                elapsed_seconds=fight_duration_seconds,
            ),
        )

    if "Overlord's Bloodmail" in names:
        options = item_options or {}
        missing = float((options.get("Overlord's Bloodmail") or {}).get("missing_health_percent", 0))
        add(
            "Overlord's Bloodmail",
            "starting_health_state",
            missing_health_percent=missing,
            tyranny_bonus_ad=bloodmail_bonus_ad(list(items), max(0.0, float(bonus_health))),
            retribution_bonus_ad=input_option_retribution_bonus_ad(list(items), options, total_attack_damage=total_attack_damage),
        )

    if "Heartsteel" in names:
        option_value = float((item_options or {}).get("Heartsteel", {}).get("bonus_health", 0))
        add(
            "Heartsteel",
            "permanent_stack_state",
            bonus_health=option_value,
            proc_cooldown=required_effect_value("Heartsteel", "cooldown"),
            proc_count=max(0, 1 + int(max(0.0, float(fight_duration_seconds)) / required_effect_value("Heartsteel", "cooldown")),),
        )

    for item_name in manaflow_items():
        if item_name not in names:
            continue
        state, fields = _manaflow_state(item_name, item_options, bonus_mana=bonus_mana)
        add(item_name, state, **fields, total_mana=max_mana)

    if "Doran's Helm" in names:
        add(
            "Doran's Helm",
            "helping_hand_minion_only",
            helping_hand_minion_damage=dorans_helm_helping_hand_minion_damage(),
            helping_hand_minion_only=True,
            helping_hand_boundary=(
                "Helping Hand's sourced bonus damage applies to minions only; "
                "a champion-class target never receives it.  A minion-class "
                "fight (FightConfig.target_class='minion') arms the sourced "
                "on-hit packet on every qualifying basic attack."
            ),
        )

    if "Ionian Boots of Lucidity" in names:
        add(
            "Ionian Boots of Lucidity",
            "ionian_insight_summoner_spell_haste",
            summoner_spell_haste=ionian_insight_summoner_spell_haste(),
            summoner_spell_haste_only=True,
            summoner_spell_haste_boundary=(
                "Ionian Insight's 10 summoner spell haste is receipt-only: the "
                "champion fighter model has no summoner-spell action state, so "
                "the branch is a named boundary — never an ability-haste "
                "packet and never a champion cooldown reduction."
            ),
        )

    if "Gunmetal Greaves" in names:
        add(
            "Gunmetal Greaves",
            "noxian_gait_boundary",
            noxian_gait_decay_seconds=required_effect_value("Gunmetal Greaves", "noxian_gait_decay_seconds"),
            noxian_gait_champions_only=required_effect_value("Gunmetal Greaves", "noxian_gait_champions_only"),
            noxian_gait_magnitude_unsourced=required_effect_value("Gunmetal Greaves", "noxian_gait_magnitude_unsourced"),
            noxian_gait_boundary=(
                "Noxian Gait is Riot-only: its movement-speed magnitude is "
                "unsourced (the Wiki cache has no passive branch and the "
                "riotDescription carries no number; only the client binary "
                "encodes MeleeMS/RangedMSMultiplier) and the fight model has "
                "no decaying-movement model — the sourced 2.0s decay and "
                "champions-only target are a named boundary receipt, never a "
                "movement packet and never an invented magnitude."
            ),
        )

    if "Guardian Angel" in names:
        declaration = guardian_angel_rebirth_declaration()
        add(
            "Guardian Angel",
            "rebirth",
            revived=True,
            revive_health_restored=declaration["revive_health_ratio"] * base_health,
            revive_delay=declaration["revive_delay"],
            revive_cooldown=declaration["revive_cooldown"],
            one_use=bool(required_effect_value("Guardian Angel", "one_use")),
            revive_mana_ratio=declaration["revive_mana_ratio"],
            mana_restore_boundary=(
                "Rebirth's 100% maximum-mana restore is typed but not applied "
                "by the survival kernel: the ledger has no mana pool, so the "
                "restore is a named boundary, never an invented mana gain."
            ),
            cooldown_boundary=(
                "Rebirth's 300s cooldown starts after the resurrection ends "
                "and IS the survival kernel's re-arm gate: the applied revive "
                "parks re-arm at revive_time + 300s, and only a lethal packet "
                "at or after that timestamp arms a second resurrection. "
                "Requested fights are bounded to <=30s, so no modeled fight "
                "reaches the re-arm — inside a fight the observable rule stays "
                "one use, and the re-arm is pinned at the kernel directly."
            ),
            stasis_boundary=(
                "Rebirth's 4s resurrection stasis (invulnerable, untargetable, "
                "unable to act) is authored explicitly at the lethal packet: "
                "stasis_until/stasis_source carry the window and the survival "
                "row's revive_stasis rows receipt each armed window. Blocking "
                "stays owned by the coextensive dead state — incoming damage "
                "in the window is skipped as target_dead and the holder's own "
                "packets as attacker_dead — so the stasis authoring adds "
                "state and receipts without double-counting a second gate."
            ),
            atom=("heal.flat", "83706c231e0d8fee"),
        )

    if "Force of Nature" in names:
        add(
            "Force of Nature",
            "steadfast",
            max_stacks=int(required_effect_value("Force of Nature", "steadfast_max_stacks")),
            duration_seconds=float(required_effect_value("Force of Nature", "steadfast_stack_duration")),
            interval_seconds=float(required_effect_value("Force of Nature", "steadfast_stack_interval")),
            immobilize_stacks=int(required_effect_value("Force of Nature", "steadfast_immobilize_stacks")),
            bonus_magic_resistance=float(required_effect_value("Force of Nature", "steadfast_bonus_magic_resistance")),
            bonus_move_speed_percent=float(required_effect_value("Force of Nature", "steadfast_bonus_move_speed_percent")),
            movement_boundary=(
                "Steadfast's 6% bonus move speed at maximum stacks is declared "
                "metadata only: neither survival walk authors a movement event "
                "or applies a move-speed delta, so the movement grant is a "
                "named boundary, never an invented speed change."
            ),
            refresh_boundary=(
                "Steadfast's duration refresh on dealing damage to the stacker "
                "is not modeled: only incoming champion magic damage refreshes "
                "the window (conservative under-grant, named boundary)."
            ),
            source_url="https://wiki.leagueoflegends.com/en-us/Force_of_Nature",
            source_revision_id=4016272,
        )

    if "Jak'Sho, The Protean" in names:
        add(
            "Jak'Sho, The Protean",
            "voidborn",
            max_stacks=int(required_effect_value("Jak'Sho, The Protean", "voidborn_max_stacks")),
            stack_interval=float(required_effect_value("Jak'Sho, The Protean", "voidborn_stack_interval")),
            bonus_resistance_multiplier=float(required_effect_value("Jak'Sho, The Protean", "voidborn_bonus_resistance_multiplier")),
            combat_time_boundary=(
                "Voidborn stacks derive from qualifying incoming packet "
                "timestamps (one per second of combat, floor of the combat "
                "time); the reaching packet is itself repriced prospectively, "
                "and the fight window is the combat window (no expiry inside "
                "a fight — 'until the end of combat')."
            ),
            dealing_damage_boundary=(
                "The holder's own outgoing damage does not advance its "
                "Voidborn stacks: only incoming champion damage to the holder "
                "tracks combat time (conservative under-grant, named "
                "boundary)."
            ),
            source_url="https://wiki.leagueoflegends.com/en-us/Jak'Sho,_The_Protean",
            source_revision_id=3984950,
        )

    if "Knight's Vow" in names:
        options = item_options or {}
        kv_options = options.get("Knight's Vow", {})
        add(
            "Knight's Vow",
            "sacrifice",
            worthy_target_index=int(kv_options.get("worthy_target_index", -1)),
            worthy_within_range=float(kv_options.get("worthy_within_range", 1.0)),
            holder_above_30_percent=float(kv_options.get("holder_above_30_percent", 1.0)),
            redirect_fraction=ally_item_effect_value("Knight's Vow", "redirect_fraction"),
            holder_heal_fraction=ally_item_effect_value("Knight's Vow", "holder_heal_fraction"),
            worthy_range_units=ally_item_effect_value("Knight's Vow", "worthy_range_units"),
            holder_health_threshold_ratio=ally_item_effect_value("Knight's Vow", "holder_health_threshold_ratio"),
            target_boundary=(
                "Pledge is unit-targeted: the authored worthy_target_index "
                "is the whole designation (the -1 sentinel means no Worthy "
                "ally — no redirect and no heal, never an invented first "
                "teammate); the roster has no spatial coordinates, so the "
                "authored worthy_within_range gate is the tether assumption "
                "and the survival walk re-checks the holder-health gate on "
                "every packet."
            ),
            source_url="https://wiki.leagueoflegends.com/en-us/Knight%27s_Vow",
            source_revision_id=4023793,
        )

    if "Maw of Malmortius" in names:
        add(
            "Maw of Malmortius",
            "lifeline",
            health_threshold=float(required_effect_value("Maw of Malmortius", "health_threshold")),
            shield_melee_base=float(required_effect_value("Maw of Malmortius", "shield_melee_base")),
            shield_melee_bonus_ad_ratio=float(required_effect_value("Maw of Malmortius", "shield_melee_bonus_ad_ratio")),
            shield_ranged_base=float(required_effect_value("Maw of Malmortius", "shield_ranged_base")),
            shield_ranged_bonus_ad_ratio=float(required_effect_value("Maw of Malmortius", "shield_ranged_bonus_ad_ratio")),
            duration_seconds=float(required_effect_value("Maw of Malmortius", "duration")),
            damage_type=str(required_effect_value("Maw of Malmortius", "damage_type")),
            lifeline_omnivamp_percent=float(required_effect_value("Maw of Malmortius", "lifeline_omnivamp_percent")),
            cooldown_boundary=(
                "Lifeline's cached 90-second cooldown is a named boundary: the "
                "fight model triggers at most once per fight (one-trigger, no "
                "re-arm), so the cooldown is never enforced."
            ),
            combat_end_boundary=(
                "The 10% omnivamp lasts until the end of combat: the flag arms "
                "on the triggering packet and is never cleared mid-walk — the "
                "fight window IS the combat window."
            ),
            source_url="https://wiki.leagueoflegends.com/en-us/Maw_of_Malmortius",
            source_revision_id=3984424,
        )

    if "Verdant Barrier" in names:
        add(
            "Verdant Barrier",
            "annul",
            spell_shield_ready=bool(required_effect_value("Verdant Barrier", "spell_shield_ready")),
            spell_shield_cooldown=spell_shield_cooldown_seconds("Verdant Barrier"),
            cooldown_atom=annul_spell_shield_cooldown_atom("Verdant Barrier"),
            rearm_boundary=(
                "Annul's 60s cooldown and the 'timer restarts upon taking "
                "damage from champions' rule are ENFORCED: the shield is "
                "ready at the opening, consumes the first authored hostile "
                "ability (one use), and rearms once the cooldown has fully "
                "elapsed from the later of that consumption and the last "
                "champion damage the holder took.  A requested fight is "
                "bounded to 30s, so no request reaches the 60s rearm."
            ),
            source_url="https://wiki.leagueoflegends.com/en-us/Verdant_Barrier",
            source_revision_id=3957920,
        )

    if "Cull" in names:
        kills = input_option_value(list(items), item_options, "Cull", "reap_minion_kills")
        max_gold = required_effect_value("Cull", "reap_max_gold")
        add(
            "Cull",
            "reap_complete" if kills >= max_gold else "reap_progress",
            minion_kills=min(float(kills), max_gold),
            minion_gold=min(float(kills), max_gold)
            * required_effect_value("Cull", "reap_gold_per_minion"),
            completion_gold=(required_effect_value("Cull", "reap_completion_gold") if kills >= max_gold else 0.0),
            max_minion_kills=max_gold,
        )

    if "Umbral Glaive" in names:
        ready = input_option_value(list(items), item_options, "Umbral Glaive", "nightstalker_ready")
        add(
            "Umbral Glaive",
            "nightstalker_ready" if ready else "nightstalker_unavailable",
            ready=bool(ready),
            true_damage=required_effect_value("Umbral Glaive", "base")
            + required_effect_value("Umbral Glaive", "lethality_ratio") * lethality,
            unseen_window_seconds=required_effect_value("Umbral Glaive", "nightstalker_unseen_seconds"),
            trigger_window_seconds=required_effect_value("Umbral Glaive", "nightstalker_trigger_window"),
            blackout_duration=required_effect_value("Umbral Glaive", "blackout_duration"),
            blackout_boundary=(
                "Blackout disables and reveals enemy wards and traps within "
                "the sourced aura; the champion fighter model has no ward "
                "targets, so the denial is a vision-dimension receipt while "
                "Nightstalker's sourced true damage stays on the typed "
                "first-auto packet."
            ),
        )

    for quest_item in ("World Atlas", "Runic Compass"):
        if quest_item not in names:
            continue
        options = item_options or {}
        state = options.get(quest_item, {})
        gold = float(state.get("shared_riches_gold", 0) or 0)
        wards = int(state.get("ward_uses", 0) or 0)
        cap = required_effect_value(quest_item, "support_quest_threshold")
        add(
            quest_item,
            "quest_complete" if gold >= cap else "quest_progress",
            shared_riches_gold=min(gold, cap),
            quest_threshold=cap,
            ward_uses=min(max(0, wards), int(required_effect_value(quest_item, "ward_charges"))),
            shared_riches_interval=required_effect_value(quest_item, "shared_riches_interval"),
        )

    if "Phage" in names:
        add(
            "Phage",
            "rage_on_authored_basic_attack",
            bonus_move_speed=(
                required_effect_value("Phage", "rage_bonus_move_speed_melee")
                if is_melee
                else required_effect_value("Phage", "rage_bonus_move_speed_ranged")
            ),
            duration=required_effect_value("Phage", "rage_duration"),
        )

    if "Rod of Ages" in names:
        stacks = int((item_options or {}).get("Rod of Ages", {}).get("timeless_stacks", 0))
        max_stacks = int(required_effect_value("Rod of Ages", "timeless_max_stacks"))
        add(
            "Rod of Ages",
            "max_stacks" if stacks >= max_stacks else "minute_progress",
            timeless_stacks=max(0, min(max_stacks, stacks)),
            max_stacks=max_stacks,
            level_gain=stacks >= max_stacks,
            health_bonus=stacks
            * required_effect_value("Rod of Ages", "timeless_bonus_health_per_stack"),
            mana_bonus=stacks
            * required_effect_value("Rod of Ages", "timeless_bonus_mana_per_stack"),
            ap_bonus=stacks
            * required_effect_value("Rod of Ages", "timeless_bonus_ap_per_stack"),
        )

    if "Hubris" in names:
        options = item_options or {}
        hubris = options.get("Hubris", {})
        stacks = int(hubris.get("eminence_stacks", 0) or 0)
        active = int(hubris.get("eminence_active_seconds", 0) or 0)
        add(
            "Hubris",
            "eminence_active" if active > 0 else "eminence_expired",
            stacks=max(0, stacks),
            active_seconds=max(0, active),
            active_until=max(0, active),
            bonus_ad=hubris_input_bonus_ad(list(items), options),
            duration=required_effect_value("Hubris", "eminence_duration"),
        )

    if "Axiom Arc" in names:
        add(
            "Axiom Arc",
            "takedown_ready",
            ultimate_refund_fraction=axiom_arc_ultimate_refund_fraction(lethality=lethality),
            trigger_window=required_effect_value("Axiom Arc", "ultimate_refund_trigger_window"),
        )

    if "Endless Hunger" in names:
        options = item_options or {}
        seconds = int(options.get("Endless Hunger", {}).get("feast_active_seconds", 0) or 0)
        add(
            "Endless Hunger",
            "feast_active" if seconds > 0 else "famine_only",
            feast_active_seconds=max(0, seconds),
            feast_active_until=max(0, seconds),
            omnivamp=endless_hunger_input_omnivamp(list(items), options),
            ability_haste=endless_hunger_ability_haste(list(items), bonus_attack_damage=total_attack_damage, is_melee=is_melee),
        )

    if "Immortal Path" in names:
        options = item_options or {}
        stacks = input_option_value(items, options, "Immortal Path", "slay_stacks")
        add(
            "Immortal Path",
            "slay_stacks",
            slay_stacks=max(0, stacks),
            max_stacks=int(required_effect_value("Immortal Path", "slay_max_stacks")),
            omnivamp=slay_takedown_omnivamp(list(items), options, "Immortal Path"),
            assumed_health_state="above_half",
            damage_amp=required_effect_value("Immortal Path", "health_state_damage_amp_above_half"),
            below_half_healing_multiplier=required_effect_value("Immortal Path", "health_state_healing_multiplier_below_half"),
        )

    if "Gluttonous Greaves" in names:
        options = item_options or {}
        stacks = input_option_value(items, options, "Gluttonous Greaves", "slay_stacks")
        add(
            "Gluttonous Greaves",
            "slay_stacks",
            slay_stacks=max(0, stacks),
            max_stacks=int(required_effect_value("Gluttonous Greaves", "slay_max_stacks")),
            omnivamp=slay_takedown_omnivamp(list(items), options, "Gluttonous Greaves"),
            source_url=str(required_effect_value("Gluttonous Greaves", "source_url")),
            source_revision_id=int(required_effect_value("Gluttonous Greaves", "source_revision_id")),
        )

    if "Catalyst of Aeons" in names:
        add(
            "Catalyst of Aeons",
            "cast_heal_only",
            damage_taken_to_mana_ratio=required_effect_value("Catalyst of Aeons", "damage_taken_to_mana_ratio"),
            mana_spent_heal_ratio=required_effect_value("Catalyst of Aeons", "mana_spent_heal_ratio"),
            mana_spent_heal_cap_per_cast=required_effect_value("Catalyst of Aeons", "mana_spent_heal_cap_per_cast"),
            mana_spent_heal_cap_per_second=required_effect_value("Catalyst of Aeons", "mana_spent_heal_cap_per_second"),
            resource_restore_status="modeled_ordered_incoming_resource_ledger",
        )

    if "Fimbulwinter" in names:
        mana_gate = fimbulwinter_mana_gate_authority()
        range_authority = fimbulwinter_nearby_enemy_range_authority()
        add(
            "Fimbulwinter",
            "everlasting_event_driven",
            shield_base=required_effect_value("Fimbulwinter", "everlasting_base_shield"),
            current_mana_ratio=required_effect_value("Fimbulwinter", "everlasting_current_mana_ratio"),
            mana_gate_status=mana_gate["status"],
            mana_threshold_ratio=mana_gate["threshold_ratio"],
            mana_comparison=mana_gate["comparison"],
            mana_current_term=mana_gate["current_mana_term"],
            mana_maximum_term=mana_gate["maximum_mana_term"],
            manaless_behavior=mana_gate["manaless_behavior"],
            nearby_enemy_range_units=range_authority["range_units"],
            multi_target_minimum_enemy_count=range_authority["minimum_enemy_count"],
            range_center=range_authority["range_center"],
            range_target_kind=range_authority["target_kind"],
            range_boundary_status=range_authority["boundary_status"],
            range_input_status=range_authority["spatial_input_status"],
            multi_target_multiplier=range_authority["multiplier"],
            duration=required_effect_value("Fimbulwinter", "everlasting_duration"),
            cooldown=required_effect_value("Fimbulwinter", "everlasting_cooldown"),
            trigger_status="authored_immobilize_or_melee_slow_only",
        )

    for item_name in ("Experimental Hexplate", "Fiendhunter Bolts", "Zeke's Convergence", "Malignance",):
        if item_name not in names:
            continue
        add(
            item_name,
            "ultimate_ready",
            ultimate_haste=float(required_effect_value(item_name, "ultimate_haste")),
            active_trigger="R",
            duration=float(required_effect_value(item_name, "duration")),
            cooldown=_declared_effect_value(item_name, "cooldown"),
        )

    if "Swiftmarch" in names:
        add(
            "Swiftmarch",
            "conversion",
            total_move_speed=max(0.0, float(total_move_speed)),
            adaptive_force=swiftmarch_adaptive_force(list(items), total_move_speed=total_move_speed),
        )

    if "Yun Tal Wildarrows" in names:
        options = item_options or {}
        stacks = int(options.get("Yun Tal Wildarrows", {}).get("crit_stacks", 0) or 0)
        add(
            "Yun Tal Wildarrows",
            "permanent_crit_and_flurry",
            crit_stacks=max(0, stacks),
            crit_chance=100.0
            * yun_tal_permanent_crit_chance(stacks=stacks, is_melee=is_melee, item_name="Yun Tal Wildarrows"),
            flurry_duration=required_effect_value("Yun Tal Wildarrows", "duration"),
            flurry_cooldown=required_effect_value("Yun Tal Wildarrows", "cooldown"),
        )

    if "The Collector" in names:
        add(
            "The Collector",
            "terminal_execute",
            threshold=required_effect_value("The Collector", "threshold"),
            terminal=True,
            feeds_takedown_state=True,
        )
    return receipts

MANAFLOW_LEDGER_KEYS = (
    "manaflow_charge_interval",
    "manaflow_max_charges",
    "manaflow_bonus_mana_per_trigger",
    "manaflow_bonus_mana_per_champion",
    "manaflow_bonus_mana_max",
)

@dataclass(frozen=True, slots=True)
class CodeOwned:
    value: Any

_REFERENCE_ITEM_EFFECTS: dict[str, dict[str, Any]] = {
    name: {k: (CodeOwned(v["value"]) if isinstance(v, dict) and v.get("__code_owned__") else v) for k, v in vals.items()}
    for name, vals in _ITEM_STATIC_SCHEMA["reference_item_effects"].items()
}

_STRUCTURAL_EFFECT_KEYS = frozenset(
    {
        "type",
        "formula",
        "secondary_behavior",
        "breakdown_key",
        "display_name",
        "damage_type",
        "counter_trigger",
        "phantom_hit",
        "uses_empowered_auto_count",
        "repeat_on_cooldown",
        "trigger",
        "is_ability_damage",
        "double_on_hit",
        "basic_damage",
        "unmodeled_splash_note",
        "attack_refund",
        "applies_on_hit",
        "energized_max_stacks",
        "energized_ability_trigger",
        "cleave_on_hit",
        "armor_penetration_bonus_only",
        "manaflow_on_hit_charge",
        "secondary_delivery",
    }
)

_STATIC_VALUE_KEYS_BY_ITEM: dict[str, frozenset[str]] = {
    item_name: owned
    for item_name, values in _REFERENCE_ITEM_EFFECTS.items()
    if (owned := frozenset(k for k, v in values.items() if isinstance(v, CodeOwned)))
}

_STATIC_ITEM_EFFECTS: dict[str, dict[str, Any]] = {
    item_name: {
        key: value.value if isinstance(value, CodeOwned) else value
        for key, value in values.items()
        if isinstance(value, CodeOwned) or key in _STRUCTURAL_EFFECT_KEYS
    }
    for item_name, values in _REFERENCE_ITEM_EFFECTS.items()
}

_PARSEABLE_ITEM_KEYS: dict[str, frozenset[str]] = {
    item_name: frozenset(values) - frozenset(_STATIC_ITEM_EFFECTS[item_name])
    for item_name, values in _REFERENCE_ITEM_EFFECTS.items()
}

def _build_item_effects() -> dict[str, dict[str, Any]]:
    parsed = parse_all_item_effects(fetch_item_data())
    if not parsed:
        raise RuntimeError("Item passive parsing registered no effects — parser/cache bug; " "check passive_parser and data/items.json")

    result = deepcopy(_STATIC_ITEM_EFFECTS)
    for item_name, parsed_values in parsed.items():
        if item_name in result:
            parseable_keys = _PARSEABLE_ITEM_KEYS[item_name]
            result[item_name].update({key: value for key, value in parsed_values.items() if key in parseable_keys})
        else:
            result[item_name] = dict(parsed_values)

    return result

def refresh_item_effects() -> None:
    rebuilt = _build_item_effects()
    ITEM_EFFECTS.clear()
    ITEM_EFFECTS.update(rebuilt)
    _RESOLVED_DAMAGE_EFFECTS.clear()

ITEM_EFFECTS: dict[str, dict[str, Any]] = _build_item_effects()

def required_effect_value(item_name: str, key: str) -> Any:
    effect = ITEM_EFFECTS.get(item_name, {})
    if key not in effect:
        raise KeyError(
            f"ITEM_EFFECTS[{item_name!r}] is missing {key!r} — "
            "parser/schema bug; check _STATIC_ITEM_EFFECTS and "
            "passive_parser"
        )
    return effect[key]

def _declared_effect_value(item_name: str, key: str) -> float:
    if key in entry_schema_keys(item_name):
        return float(required_effect_value(item_name, key))
    return 0.0

AUTHORIZED_MANA_GATE_STATUSES = frozenset({"source_authorized", "script_authorized"})

def fimbulwinter_mana_gate_authority() -> dict[str, Any]:
    status = str(required_effect_value("Fimbulwinter", "everlasting_mana_gate_status"))
    if status not in AUTHORIZED_MANA_GATE_STATUSES:
        if status != "source_unavailable":
            raise ValueError("Fimbulwinter Everlasting mana-gate authority status is not one " f"this runtime has a branch for: {status!r}")
        return {
            "status": status,
            "threshold_ratio": None,
            "comparison": None,
            "current_mana_term": None,
            "maximum_mana_term": None,
            "manaless_behavior": None,
        }
    return {
        "status": status,
        "threshold_ratio": float(required_effect_value("Fimbulwinter", "everlasting_mana_threshold_ratio")),
        "comparison": "current_mana > maximum_mana * ratio",
        "current_mana_term": "post_cast_current_mana",
        "maximum_mana_term": "holder_maximum_mana",
        "manaless_behavior": "deny",
    }

def fimbulwinter_nearby_enemy_range_authority() -> dict[str, Any]:
    range_units = float(required_effect_value("Fimbulwinter", "everlasting_nearby_enemy_range"))
    minimum_count = int(required_effect_value("Fimbulwinter", "everlasting_multi_target_minimum_enemy_count"))
    multiplier = float(required_effect_value("Fimbulwinter", "everlasting_multi_target_multiplier"))
    if not math.isfinite(range_units) or range_units <= 0.0:
        raise ValueError("Fimbulwinter Everlasting range must be positive and finite")
    if minimum_count < 2:
        raise ValueError("Fimbulwinter Everlasting multi-enemy count must be at least 2")
    if not math.isfinite(multiplier) or multiplier < 1.0:
        raise ValueError("Fimbulwinter Everlasting multiplier must be finite and >= 1")
    boundary_status = str(required_effect_value("Fimbulwinter", "everlasting_range_boundary_status"))
    if boundary_status != "source_unavailable":
        raise ValueError("Fimbulwinter Everlasting range boundary status must be " f"'source_unavailable', got {boundary_status!r}")
    return {
        "range_units": range_units,
        "minimum_enemy_count": minimum_count,
        "multiplier": multiplier,
        "range_center": str(required_effect_value("Fimbulwinter", "everlasting_range_center")),
        "target_kind": str(required_effect_value("Fimbulwinter", "everlasting_range_target_kind")),
        "boundary_status": boundary_status,
        "spatial_input_status": "spatial_input_unavailable",
    }

def numeric_effect_value(item_name: str, key: str) -> float:
    value = required_effect_value(item_name, key)
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise TypeError(f"ITEM_EFFECTS[{item_name!r}][{key!r}] must be numeric")
    return float(value)

def catalyst_eternity_declaration() -> dict[str, Any]:
    return {
        "damage_taken_to_mana_ratio": numeric_effect_value("Catalyst of Aeons", "damage_taken_to_mana_ratio"),
        "mana_spent_heal_ratio": numeric_effect_value("Catalyst of Aeons", "mana_spent_heal_ratio"),
        "mana_spent_heal_cap_per_cast": numeric_effect_value("Catalyst of Aeons", "mana_spent_heal_cap_per_cast"),
        "mana_spent_heal_cap_per_second": numeric_effect_value("Catalyst of Aeons", "mana_spent_heal_cap_per_second"),
        "source_url": str(required_effect_value("Catalyst of Aeons", "source_url")),
        "source_revision_id": int(required_effect_value("Catalyst of Aeons", "source_revision_id")),
        "atoms": (("stat.mana", "cc42451dcf4dfd78"), ("stat.health", "a30899d6cbe13bf7"),),
    }

_MANAFLOW_MANA_ATOMS: dict[str, tuple[str, str]] = {
    "Archangel's Staff": ("stat.mana", "42ffc5a89c212e27"),
    "Manamune": ("stat.mana", "87e8dc58481617bc"),
    "Tear of the Goddess": ("stat.mana", "f8e104e5f65ff397"),
    "Whispering Circlet": ("stat.mana", "f6a1a7ddf559d662"),
    "Winter's Approach": ("stat.mana", "d70cb0809635ee6d"),
}

def manaflow_items() -> tuple[str, ...]:
    return tuple(sorted(name for name, effect in ITEM_EFFECTS.items() if MANAFLOW_LEDGER_KEYS[0] in effect))

def manaflow_holder(items: Iterable[dict[str, Any]]) -> str | None:
    held = [name for name in manaflow_items() if has_item(items, name)]
    if len(held) > 1:
        raise ValueError("a build may hold one Manaflow item, not " f"{', '.join(repr(name) for name in held)}")
    return held[0] if held else None

def manaflow_declaration(item_name: str) -> dict[str, Any]:
    if item_name not in _MANAFLOW_MANA_ATOMS:
        raise KeyError(f"{item_name!r} has no reviewed Manaflow mana atom; a holder is " "declared with its own atom receipt or not at all")
    source_meta = ITEM_INPUT_OPTIONS[item_name]
    interval, charges, per_trigger, per_champion, ceiling = MANAFLOW_LEDGER_KEYS
    return {
        "item": item_name,
        "charge_interval": float(required_effect_value(item_name, interval)),
        "max_charges": int(required_effect_value(item_name, charges)),
        "bonus_mana_per_trigger": float(required_effect_value(item_name, per_trigger)),
        "bonus_mana_per_champion": float(required_effect_value(item_name, per_champion)),
        "bonus_mana_max": float(required_effect_value(item_name, ceiling)),
        "on_hit_charge": bool(required_effect_value(item_name, "manaflow_on_hit_charge")),
        "source_url": str(source_meta["source_url"]),
        "source_revision_id": int(source_meta["source_revision_id"]),
        "atom": _MANAFLOW_MANA_ATOMS[item_name],
    }

def mercurial_quicksilver_movement() -> dict[str, Any]:
    percent = float(required_effect_value("Mercurial Scimitar", "quicksilver_move_speed_percent"))
    duration = float(required_effect_value("Mercurial Scimitar", "quicksilver_move_speed_seconds"))
    return {
        "move_speed_percent": percent,
        "duration_seconds": duration,
        "atom": {
            "atom_id": "control.movement_speed",
            "behavior": "control",
            "source": "Mercurial Scimitar.actives[0].branches[0]",
            "name": "Quicksilver",
            "values": [percent, duration],
            "units": ["percent", "s"],
            "evidence": ["active:Quicksilver@kw:movement speed"],
            "hash": "5e5f100f08a793f9",
        },
    }

_ANNUL_SPELL_SHIELD_COOLDOWN_ATOMS: dict[str, dict[str, Any]] = {
    "Banshee's Veil": {
        "atom_id": "timing.cooldown",
        "behavior": "timing",
        "source": "Banshee's Veil.passives[0].branches[0]",
        "name": "Annul",
        "values": [40.0],
        "units": ["s"],
        "evidence": ["passive:Annul@kw:cooldown"],
        "hash": "c020562aebacbe01",
    },
    "Edge of Night": {
        "atom_id": "timing.cooldown",
        "behavior": "timing",
        "source": "Edge of Night.passives[0].branches[0]",
        "name": "Annul",
        "values": [40.0],
        "units": ["s"],
        "evidence": ["passive:Annul@kw:cooldown"],
        "hash": "30d03573d07ed0a5",
    },
    "Verdant Barrier": {
        "atom_id": "timing.cooldown",
        "behavior": "timing",
        "source": "Verdant Barrier.passives[0].branches[0]",
        "name": "Annul",
        "values": [60.0],
        "units": ["s"],
        "evidence": ["passive:Annul@kw:cooldown"],
        "hash": "2a40799f92fb6749",
    },
}

def annul_spell_shield_cooldown_atom(item_name: str) -> dict[str, Any]:
    atom = _ANNUL_SPELL_SHIELD_COOLDOWN_ATOMS.get(item_name)
    if atom is None:
        raise KeyError(f"no Annul spell-shield cooldown atom for {item_name!r}")
    return dict(atom)

def spell_shield_ready(item_name: str) -> bool:
    effect = ITEM_EFFECTS.get(item_name, {})
    if "spell_shield_ready" not in effect:
        raise KeyError(f"ITEM_EFFECTS[{item_name!r}] is missing 'spell_shield_ready' — " "parser/schema bug")
    return bool(effect["spell_shield_ready"])

def spell_shield_cooldown_seconds(item_name: str) -> float:
    value = numeric_effect_value(item_name, "spell_shield_cooldown")
    atom = annul_spell_shield_cooldown_atom(item_name)
    atom_values = atom.get("values", ())
    if not atom_values or float(atom_values[0]) != value:
        raise ValueError(
            f"ITEM_EFFECTS[{item_name!r}] spell_shield_cooldown={value!r} "
            f"diverges from catalog atom {atom.get('hash')!r} "
            f"({atom_values!r})"
        )
    return value

_ANNUL_TIMER_RESTART_CLAUSE = "timer restarts upon taking damage from champions"

_ANNUL_NO_TIMER_RESTART: frozenset[str] = frozenset()

def annul_spell_shield_timer_restarts(item_name: str) -> bool:
    annul_spell_shield_cooldown_atom(item_name)
    cached = _ANNUL_TIMER_RESTART_CLAUSE in _cached_effect_text(item_name).casefold()
    declared = item_name not in _ANNUL_NO_TIMER_RESTART
    if cached != declared:
        raise ValueError(
            f"{item_name!r} cached spell-shield text "
            f"{'carries' if cached else 'no longer carries'} "
            f"{_ANNUL_TIMER_RESTART_CLAUSE!r} while the declaration says "
            f"{'it does not' if cached else 'it does'}; the rearm clock "
            "refuses an anchor the cache and the declaration disagree on"
        )
    return cached

_DORANS_HELM_HELPING_HAND_ATOMS: dict[str, dict[str, Any]] = {
    "damage.basic_attack": {
        "behavior": "damage",
        "source": "Doran's Helm.passives[0].branches[0]",
        "name": "Helping Hand",
        "values": [5.0],
        "units": ["flat"],
        "evidence": ["passive:Helping Hand@kw:basic attack"],
        "hash": "f991d9ce51cb971b",
    },
    "damage.on_hit": {
        "behavior": "damage",
        "source": "Doran's Helm.passives[0].branches[0]",
        "name": "Helping Hand",
        "values": [5.0],
        "units": ["flat"],
        "evidence": ["passive:Helping Hand@kw:on-hit"],
        "hash": "0d448c6a3c15051e",
    },
    "damage.physical": {
        "behavior": "damage",
        "source": "Doran's Helm.passives[0].branches[0]",
        "name": "Helping Hand",
        "values": [5.0],
        "units": ["flat"],
        "evidence": ["passive:Helping Hand@kw:physical damage"],
        "hash": "9780d84ddfec7afe",
    },
}

def _atom_pinned_value(item: str, key: str, atoms: Mapping[str, Mapping[str, Any]]) -> float:
    value = numeric_effect_value(item, key)
    for atom in atoms.values():
        atom_values = atom.get("values", ())
        if not atom_values or float(atom_values[0]) != value:
            raise ValueError(
                f"ITEM_EFFECTS['{item}'] {key}={value!r} diverges from catalog "
                f"atom {atom.get('hash')!r} ({atom_values!r})"
            )
    return value

dorans_helm_helping_hand_minion_damage = partial(
    _atom_pinned_value,
    "Doran's Helm",
    "helping_hand_minion_damage",
    _DORANS_HELM_HELPING_HAND_ATOMS,
)

DEFAULT_TARGET_CLASS = "champion"
MINION_TARGET_CLASS = "minion"
TARGET_CLASSES: tuple[str, ...] = (DEFAULT_TARGET_CLASS, MINION_TARGET_CLASS)

_TARGET_CLASS_CLAUSE_PATTERN = re.compile(r"\b(?:non-)?(?:champion|minion|monster|structure|turret)s?\b", re.IGNORECASE,)

def _cached_effect_clauses(item_name: str) -> tuple[tuple[object, str], ...]:
    record = data_fetcher.get_item_by_name(item_name)
    return tuple((entry.get("name"), item_source.effect_text(entry)) for _, entry in item_source.effect_entries(record))

def _cached_effect_text(item_name: str) -> str:
    return " ".join(text for _, text in _cached_effect_clauses(item_name))

def target_class_denials(
    items: Sequence[Mapping[str, Any]],
    target_class: str,
    *,
    adjudicated_mechanics: Callable[[str], frozenset[str]],
) -> tuple[str, ...]:
    if target_class == DEFAULT_TARGET_CLASS:
        return ()
    denials: list[str] = []
    for item in items:
        item_name = str(item.get("name", "") or "")
        if not item_name:
            denials.append("an unnamed item cannot be class-adjudicated; a " f"{target_class}-class fight requires cached source text")
            continue
        try:
            clauses = _cached_effect_clauses(item_name)
        except KeyError:
            denials.append(
                f"{item_name!r} is not in the cached shop data, so its "
                f"target-class clauses cannot be adjudicated for a "
                f"{target_class}-class target"
            )
            continue
        adjudicated = adjudicated_mechanics(item_name)
        for mechanic, text in clauses:
            if mechanic in adjudicated:
                continue
            named = sorted({match.lower() for match in _TARGET_CLASS_CLAUSE_PATTERN.findall(text)})
            if named:
                denials.append(
                    f"{item_name!r} names target class(es) {', '.join(named)} in "
                    f"its {mechanic!r} clause, which is not adjudicated for a "
                    f"{target_class}-class target"
                )
    return tuple(denials)

_IONIAN_BOOTS_INSIGHT_ATOMS: dict[str, dict[str, Any]] = {
    "stat.haste": {
        "behavior": "stat",
        "source": "Ionian Boots of Lucidity.passives[0].branches[0]",
        "name": "Ionian Insight",
        "values": [10.0],
        "units": ["flat"],
        "evidence": ["passive:Ionian Insight@kw:summoner spell haste"],
        "hash": "1e775793fa61a40e",
    },
}

ionian_insight_summoner_spell_haste = partial(
    _atom_pinned_value,
    "Ionian Boots of Lucidity",
    "summoner_spell_haste",
    _IONIAN_BOOTS_INSIGHT_ATOMS,
)

_GUARDIAN_ANGEL_REBIRTH_ATOM: dict[str, Any] = {
    "atom_id": "heal.flat",
    "behavior": "heal",
    "source": "Guardian Angel.passives[0].branches[0]",
    "name": "Rebirth",
    "values": [4.0, 50.0, 100.0, 300.0],
    "units": ["s", "percent", "percent", "s"],
    "evidence": ["passive:Rebirth@kw:heal"],
    "hash": "83706c231e0d8fee",
}

def guardian_angel_rebirth_declaration() -> dict[str, float]:
    atom_values = _GUARDIAN_ANGEL_REBIRTH_ATOM.get("values", ())
    declaration = {
        "revive_delay": numeric_effect_value("Guardian Angel", "revive_delay"),
        "revive_health_ratio": numeric_effect_value("Guardian Angel", "revive_health_ratio"),
        "revive_mana_ratio": numeric_effect_value("Guardian Angel", "revive_mana_ratio"),
        "revive_cooldown": numeric_effect_value("Guardian Angel", "revive_cooldown"),
    }
    mapped = [
        declaration["revive_delay"],
        declaration["revive_health_ratio"] * 100.0,
        declaration["revive_mana_ratio"] * 100.0,
        declaration["revive_cooldown"],
    ]
    if list(atom_values) != mapped:
        raise ValueError(
            f"ITEM_EFFECTS['Guardian Angel'] Rebirth values {mapped!r} diverge "
            f"from catalog atom {_GUARDIAN_ANGEL_REBIRTH_ATOM.get('hash')!r} "
            f"({list(atom_values)!r})"
        )
    return declaration

def override_item_stat(item_name: str, stat_key: str, value: float) -> float:
    key = f"stat_override_{stat_key}"
    effect = ITEM_EFFECTS.get(item_name, {})
    if key not in effect:
        return float(value)
    return numeric_effect_value(item_name, key)

_SUSTAIN_STAT_CACHE_KEYS: dict[str, tuple[str, tuple[str, ...]]] = {
    "lifesteal_percent": ("lifesteal", ("percent",)),
    "omnivamp_percent": ("omnivamp", ("percent",)),
    "heal_and_shield_power_percent": ("healAndShieldPower", ("flat", "percent")),
}

def _cached_sustain_component(item_name: str, stat_name: str, block: Mapping[str, Any], component: str) -> float:
    if component not in block:
        raise KeyError(f"cached item {item_name!r} stat {stat_name!r} declares no " f"{component!r} component — the item parse is broken")
    value = block[component]
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise TypeError(
            f"cached item {item_name!r} stat {stat_name!r} component "
            f"{component!r} is {value!r}, not a number — the item parse is broken"
        )
    return float(value)

def _cached_sustain_stat(item: Mapping[str, Any], stat_key: str) -> float:
    cache_key = _SUSTAIN_STAT_CACHE_KEYS.get(stat_key)
    if cache_key is None:
        return 0.0
    stats = item.get("stats")
    if not isinstance(stats, Mapping):
        return 0.0
    stat_name, components = cache_key
    if stat_name not in stats:
        return 0.0
    block = stats[stat_name]
    item_name = str(item.get("name") or "") or "<unnamed>"
    if not isinstance(block, Mapping):
        raise TypeError(
            f"cached item {item_name!r} stat {stat_name!r} is "
            f"{type(block).__name__}, not a component map — the item parse "
            "is broken"
        )
    return sum(_cached_sustain_component(item_name, stat_name, block, component) for component in components)

def grouped_sustain_stat_percent(items: Iterable[dict[str, Any]], stat_key: str) -> float:
    total = 0.0
    for item in items:
        name = str(item.get("name") or "")
        effect = ITEM_EFFECTS.get(name, {})
        override_key = f"stat_override_{stat_key}"
        if override_key in effect:
            total += numeric_effect_value(name, override_key)
            continue
        if stat_key in effect:
            total += numeric_effect_value(name, stat_key)
            continue
        if (stat_key == "lifesteal_percent" and _cached_sustain_stat(item, stat_key) > 0.0):
            raise KeyError(
                f"ITEM_EFFECTS[{name!r}] is missing {stat_key!r} — cached "
                "item data carries life steal but no typed sustain entry pins it"
            )
    return total

def resolved_item_name(item: Mapping[str, Any]) -> str:
    name = item.get("name")
    if type(name) is str and name:
        return name
    if isinstance(name, str) and name:
        return name
    raise KeyError(f"cached item row id={item.get('id')!r} carries no string 'name' (got {name!r})")

def _item_names(items: Iterable[dict[str, Any]]) -> set[str]:
    out: set[str] = set()
    for item in items:
        name = item.get("name")
        if type(name) is str and name:
            out.add(name)
        else:
            out.add(resolved_item_name(item))
    return out

def has_item(items: Iterable[dict[str, Any]], item_name: str) -> bool:
    return any(resolved_item_name(item) == item_name for item in items)

_ECLIPSE_TRIGGER_SOURCE = SourceReceipt(
    label="League Wiki — Eclipse (Ever Rising Moon)",
    url="https://wiki.leagueoflegends.com/en-us/Eclipse",
    revision_id=4015408,
    revision_timestamp="2026-05-04T14:02:12Z",
)

def eclipse_trigger_source_receipt() -> SourceReceipt:
    return _ECLIPSE_TRIGGER_SOURCE

def eclipse_trigger_gate(effect: "CooldownProcEffect") -> WindowStackGate:
    return WindowStackGate(
        WindowGateRule(
            name="Eclipse (Ever Rising Moon) — stack pair gate",
            stacks_required=int(effect.stack_required),
            window_seconds=float(effect.stack_window),
            cooldown_seconds=float(effect.cooldown),
            per_target=True,
            source=_ECLIPSE_TRIGGER_SOURCE,
        )
    )

DamageType = Literal["physical", "magic", "true"]
CounterTrigger = Literal["on_attack", "on_hit"]
RawDamageFormula = Callable[["DamageInputs"], float]

def counter_trigger(item_name: str) -> CounterTrigger:
    declared = ITEM_EFFECTS.get(item_name, {}).get("counter_trigger", "on_hit")
    if declared not in ("on_attack", "on_hit"):
        raise ValueError(
            f"ITEM_EFFECTS[{item_name!r}]['counter_trigger'] is {declared!r}; "
            "the taxonomy admits 'on_attack' and 'on_hit' only"
        )
    return declared

@dataclass(frozen=True, slots=True)
class DamageInputs:
    champion_stats: Mapping[str, float]
    level: int
    is_melee: bool
    target_max_health: float
    target_current_health: float

    def stat(self, item_name: str, key: str) -> float:
        try:
            return float(self.champion_stats[key])
        except KeyError:
            raise KeyError(
                f"{item_name!r} needs champion stat {key!r}; the stat block "
                f"carries {sorted(self.champion_stats)!r}"
            ) from None

@dataclass(frozen=True, slots=True)
class DamageSource:
    item_name: str
    breakdown_key: str
    display_name: str
    damage_type: DamageType
    raw_damage: RawDamageFormula
    mechanic_id: str | None
    is_ability_damage: bool = False
    multi_target_charges: int = 0
    repeated_target_multiplier: float = 1.0
    single_target_multiplier: float = 1.0
    basic_damage: bool = False
    lifesteal_effectiveness: float = 0.0
    event_interval: float | None = None
    same_target_cast_lockout_seconds: float = 0.0

    def previewed_mechanic(self) -> str:
        if self.mechanic_id is None:
            raise ValueError(
                f"{self.item_name!r} authors {self.breakdown_key!r} and declares "
                "no mechanic, so that row has nothing to be a preview of"
            )
        return self.mechanic_id

@dataclass(frozen=True, slots=True)
class PerHitEffect:
    source: DamageSource
    tracks_current_health: bool = False
    superseded_by_ability_proc: bool = False
    target_class: str = ""

@dataclass(frozen=True, slots=True)
class SpellbladeEffect:
    source: DamageSource
    cooldown: float
    weave_delay: float
    double_on_hit: bool = False
    bonus_attack_speed_percent: float = 0.0
    mana_restore_base_ad_ratio: float = 0.0
    mana_restore_crit_ratio: float = 0.0
    self_heal_ap_ratio: float = 0.0
    self_heal_bonus_health_ratio: float = 0.0

@dataclass(frozen=True, slots=True)
class BurnEffect:
    source: DamageSource
    duration: float
    tick_interval: float

@dataclass(frozen=True, slots=True)
class PeriodicEffect:
    source: DamageSource
    interval: float
    self_heal_post_mitigation_multiplier: float = 0.0

@dataclass(frozen=True, slots=True)
class CooldownProcEffect:
    source: DamageSource
    cooldown: float
    repeat_on_cooldown: bool = True
    late_phase: bool = False
    trigger: str = "coarse"
    damage_threshold_ratio: float = 0.0
    damage_threshold_window: float = 0.0
    on_attack_cooldown_refund: float = 0.0
    stack_required: int = 0
    stack_window: float = 0.0
    self_shield_melee_base: float = 0.0
    self_shield_ranged_base: float = 0.0
    self_shield_melee_bonus_ad_ratio: float = 0.0
    self_shield_ranged_bonus_ad_ratio: float = 0.0
    self_shield_duration: float = 0.0

@dataclass(frozen=True, slots=True)
class UltimateProcEffect:
    source: DamageSource
    duration: float
    mr_reduction: float = 0.0

@dataclass(frozen=True, slots=True)
class FirstAutoEffect:
    source: DamageSource
    max_procs: int = 1
    temporary_lethality_melee: float = 0.0
    temporary_lethality_ranged: float = 0.0
    temporary_lethality_duration: float = 0.0
    energized_max_stacks: int = 0
    energized_attack_stacks: int = 0
    energized_ability_trigger: bool = False
    chain_targets_min: int = 0
    chain_targets_max: int = 0

    def state_ready(self, items: Sequence[Mapping[str, Any]], item_options: Mapping[str, Mapping[str, int | float]] | None,) -> bool:
        return first_auto_state_ready(items, item_options, self.source.item_name)

    def chain_target_count(self, level: int) -> int:
        return chain_target_count(level, self.chain_targets_min, self.chain_targets_max)

    def proc_indices(self, num_attacks: int, *, initial_stacks: float) -> tuple[int, ...]:
        return energized_proc_indices(self.source.item_name, num_attacks, initial_stacks=initial_stacks)

    def schedule_receipt(self) -> dict[str, Any]:
        return energized_schedule_receipt(self.source.item_name)

@dataclass(frozen=True, slots=True)
class AutoCooldownEffect:
    source: DamageSource
    cooldown: float

@dataclass(frozen=True, slots=True)
class StackingOnHitEffect:
    source: DamageSource
    hits_required: int
    counter_trigger: CounterTrigger
    tracks_target_health: bool = False

@dataclass(frozen=True, slots=True)
class PhantomHitEffect:
    item_name: str
    stacking_autos: int
    interval: int
    counter_trigger: CounterTrigger

@dataclass(frozen=True, slots=True)
class UltimateAutoBuffEffect:
    item_name: str
    bonus_attack_speed_percent: float
    empowered_auto_count: int
    duration: float
    reduced_crit_ratio: float
    natural_crit_true_damage_ratio: float

@dataclass(frozen=True, slots=True)
class StackingPenEffect:
    pen_per_stack: float
    max_stacks: int

    @property
    def max_pen(self) -> float:
        return self.pen_per_stack * self.max_stacks

    def average_pen(self, num_auto_attacks: int) -> float:
        if num_auto_attacks <= 0:
            return 0.0
        total_pen = 0.0
        dark_stacks = 0
        for auto_number in range(1, num_auto_attacks + 1):
            if auto_number % 2 == 0:
                dark_stacks = min(dark_stacks + 1, self.max_stacks)
            total_pen += dark_stacks * self.pen_per_stack
        return total_pen / num_auto_attacks

@dataclass(frozen=True, slots=True)
class BuildDamageEffects:
    auto_cooldowns: tuple[AutoCooldownEffect, ...] = ()
    per_ability_hits: tuple[DamageSource, ...] = ()
    phantom_hit: PhantomHitEffect | None = None
    stacking_pen: StackingPenEffect | None = None
    conditional_notes: tuple[str, ...] = ()

class _RequiredValues:
    def __init__(self, item_name: str, values: Mapping[str, Any]) -> None:
        self.item_name = item_name
        self.values = values

    def value(self, key: str) -> Any:
        if key not in self.values:
            raise KeyError(f"ITEM_EFFECTS[{self.item_name!r}] is missing {key!r} — " "parser/defaults bug; check item effect schema")
        return self.values[key]

    def number(self, key: str) -> float:
        return float(self.value(key))

def damage_source(
    item_name: str,
    damage_type: DamageType,
    raw_damage: RawDamageFormula,
    *,
    mechanic_id: str | None,
    suffix: str = "on-hit",
    breakdown_key: str | None = None,
    lifesteal_effectiveness: float = 0.0,
    event_interval: float | None = None,
    same_target_cast_lockout_seconds: float = 0.0,
) -> DamageSource:
    return DamageSource(
        item_name=item_name,
        breakdown_key=breakdown_key or f"on_hit_{item_name}",
        display_name=f"{item_name} ({suffix})",
        damage_type=damage_type,
        raw_damage=raw_damage,
        mechanic_id=mechanic_id,
        lifesteal_effectiveness=lifesteal_effectiveness,
        event_interval=event_interval,
        same_target_cast_lockout_seconds=same_target_cast_lockout_seconds,
    )

def _split_ratio_of_stat(item_name: str, melee_ratio: float, ranged_ratio: float, stat: str) -> Callable[[DamageInputs], float]:

    def raw(inputs: DamageInputs) -> float:
        ratio = melee_ratio if inputs.is_melee else ranged_ratio
        return ratio * inputs.stat(item_name, stat)

    return raw

def _compile_auto_cooldown(item_name: str, values: Mapping[str, Any],) -> AutoCooldownEffect:
    required = _RequiredValues(item_name, values)
    raw = _split_ratio_of_stat(
        item_name,
        required.number("active_max_hp_ratio_melee"),
        required.number("active_max_hp_ratio_ranged"),
        "health",
    )
    source = damage_source(
        item_name,
        required.value("damage_type"),
        raw,
        mechanic_id=None,
        suffix="Titanic Crescent",
        breakdown_key=f"active_{item_name}",
    )
    return AutoCooldownEffect(source, required.number("active_cooldown"))

def _compile_per_ability_hit(item_name: str, values: Mapping[str, Any],) -> DamageSource:
    required = _RequiredValues(item_name, values)
    raw = _split_ratio_of_stat(
        item_name,
        required.number("max_mana_ratio_ability_melee"),
        required.number("max_mana_ratio_ability_ranged"),
        "max_mana",
    )
    lockout_seconds = required.number("same_target_cast_lockout_seconds")
    if not math.isfinite(lockout_seconds) or lockout_seconds <= 0.0:
        raise ValueError(f"{item_name!r} same-target cast lockout must be finite and positive")
    return damage_source(
        item_name,
        required.value("damage_type"),
        raw,
        mechanic_id=None,
        suffix="Shock - abilities",
        breakdown_key="muramana_ability",
        same_target_cast_lockout_seconds=lockout_seconds,
    )

_KNOWN_EFFECT_TYPES = frozenset(
    {
        "ability_damage_amp",
        "active",
        "armor_penetration_channel",
        "armor_reduction",
        "basic_damage_amp",
        "burn",
        "conditional_attack_speed",
        "crit_modifier",
        "damage_amp",
        "defensive_start",
        "execute",
        "first_auto_crit",
        "hypershot_amp",
        "immolate",
        "magic_damage_amp",
        "magic_true_crit",
        "max_hp_proc",
        "mr_reduction_stacking",
        "on_hit",
        "on_hit_heal",
        "on_hit_once",
        "on_hit_stacking",
        "periodic_aoe",
        "proc",
        "shaped_charge",
        "shield_reduction",
        "spellblade",
        "secondary_target",
        "stat_conversion",
        "sustain",
        "target_mitigation",
        "target_state",
        "target_attack_speed_aura",
        "target_threshold_health",
        "target_threshold_shield",
        "thorns",
        "ult_attack_speed_buff",
        "ult_empowered_autos",
        "ult_proc",
    }
)

def row_presentation(item_name: str) -> tuple[str, str] | None:
    entry = ITEM_EFFECTS.get(item_name)
    if not isinstance(entry, Mapping):
        return None
    key = entry.get("breakdown_key")
    name = entry.get("display_name")
    if key is None and name is None:
        return None
    if not isinstance(key, str) or not isinstance(name, str):
        raise KeyError(
            f"ITEM_EFFECTS[{item_name!r}] names half of its own breakdown row "
            "(breakdown_key + display_name are one statement) — parser/schema "
            "bug; a row with only one of them is unreadable"
        )
    return (key, name)

def entry_schema_keys(item_name: str) -> frozenset[str]:
    reference = _REFERENCE_ITEM_EFFECTS.get(item_name)
    if isinstance(reference, Mapping):
        return frozenset(reference)
    entry = ITEM_EFFECTS.get(item_name)
    return frozenset(entry) if isinstance(entry, Mapping) else frozenset()

def known_effect_types() -> frozenset[str]:
    return _KNOWN_EFFECT_TYPES

def resolve_damage_effects(items: Sequence[Mapping[str, Any]],) -> BuildDamageEffects:
    memo_key = tuple(str(item.get("name", "")) for item in items)
    cached = _RESOLVED_DAMAGE_EFFECTS.get(memo_key)
    if cached is not None:
        resolved, entry_refs = cached
        if all(ITEM_EFFECTS.get(name) is ref for name, ref in entry_refs):
            return resolved
    resolved = _resolve_damage_effects_uncached(items)
    if len(_RESOLVED_DAMAGE_EFFECTS) >= 4096:
        _RESOLVED_DAMAGE_EFFECTS.clear()
    _RESOLVED_DAMAGE_EFFECTS[memo_key] = (resolved, tuple((name, ITEM_EFFECTS.get(name)) for name in memo_key),)
    return resolved

_RESOLVED_DAMAGE_EFFECTS: dict[tuple[str, ...], tuple[BuildDamageEffects, tuple[tuple[str, Any], ...]]] = {}

def _resolve_damage_effects_uncached(items: Sequence[Mapping[str, Any]],) -> BuildDamageEffects:
    auto_cooldowns: list[AutoCooldownEffect] = []
    per_ability_hits: list[DamageSource] = []
    phantom_hit: PhantomHitEffect | None = None
    stacking_pen: StackingPenEffect | None = None
    conditional_notes: list[str] = []

    for item in items:
        item_name = str(item.get("name", ""))
        values = ITEM_EFFECTS.get(item_name)
        if not values:
            continue
        effect_type = values.get("type")
        if effect_type not in _KNOWN_EFFECT_TYPES:
            raise ValueError(f"ITEM_EFFECTS[{item_name!r}] has unknown effect type {effect_type!r}")
        if effect_type == "ult_empowered_autos":
            required = _RequiredValues(item_name, values)
            conditional_notes.append(
                "R is assumed to be cast at the start of the fight. "
                f"{item_name} empowered attacks "
                f"({required.number('bonus_attack_speed_percent'):.0f}% bonus AS, "
                "guaranteed crits) are applied from time 0."
            )
        elif effect_type == "ult_attack_speed_buff":
            required = _RequiredValues(item_name, values)
            conditional_notes.append(
                "R is assumed to be cast at the start of the fight. "
                f"{item_name} Overdrive "
                f"({required.number('bonus_attack_speed_melee'):.0f}% melee / "
                f"{required.number('bonus_attack_speed_ranged'):.0f}% ranged "
                "bonus AS) is applied from time 0."
            )
        splash_note = values.get("unmodeled_splash_note")
        if splash_note:
            conditional_notes.append(str(splash_note))
        secondary = values.get("secondary_behavior")
        if secondary == "auto_cooldown":
            auto_cooldowns.append(_compile_auto_cooldown(item_name, values))
        elif secondary == "per_ability_hit":
            per_ability_hits.append(_compile_per_ability_hit(item_name, values))
        if values.get("phantom_hit"):
            required = _RequiredValues(item_name, values)
            phantom_hit = PhantomHitEffect(
                item_name,
                int(required.number("stacking_autos")),
                int(required.number("phantom_interval")),
                counter_trigger(item_name),
            )
        if "dark_pen_per_stack" in values and "dark_max_stacks" in values:
            required = _RequiredValues(item_name, values)
            stacking_pen = StackingPenEffect(required.number("dark_pen_per_stack"), int(required.number("dark_max_stacks")),)

    return BuildDamageEffects(
        auto_cooldowns=tuple(auto_cooldowns),
        per_ability_hits=tuple(per_ability_hits),
        phantom_hit=phantom_hit,
        stacking_pen=stacking_pen,
        conditional_notes=tuple(conditional_notes),
    )

def ap_multiplier(items: list[dict[str, Any]]) -> float:
    names = _item_names(items)
    bonus = 0.0
    if "Rabadon's Deathcap" in names:
        bonus += required_effect_value("Rabadon's Deathcap", "ap_percent_increase")
    if "Blackfire Torch" in names:
        bonus += required_effect_value("Blackfire Torch", "ap_amp_per_target")
    return 1.0 + bonus

def _held_item_multiplier(items: list[dict[str, Any]], *, item: str, key: str) -> float:
    if item not in _item_names(items):
        return 1.0
    return 1.0 + required_effect_value(item, key)

def _held_item_conversion(items: list[dict[str, Any]], amount: float, *, item: str, key: str) -> float:
    if item not in _item_names(items):
        return 0.0
    return required_effect_value(item, key) * amount

def _awe_conversion(items: list[dict[str, Any]], bonus_mana: float, *, holders: tuple[str, ...], key: str,) -> float:
    names = _item_names(items)
    total = 0.0
    for name in holders:
        if name in names:
            total += required_effect_value(name, key) * bonus_mana
    return total

permanent_ap_multiplier = partial(_held_item_multiplier, item="Rabadon's Deathcap", key="ap_percent_increase")

mana_to_ap_bonus = partial(_awe_conversion, holders=("Archangel's Staff", "Seraph's Embrace"), key="bonus_mana_to_ap_ratio",)

mana_to_health_bonus = partial(_awe_conversion, holders=("Fimbulwinter", "Winter's Approach"), key="bonus_mana_to_health_ratio",)

def dawncore_bonus_ap(items: list[dict[str, Any]], bonus_mana_regen_percent: float,) -> float:
    if "Dawncore" not in _item_names(items):
        return 0.0
    ap_per_unit = required_effect_value("Dawncore", "ap_per_mana_regen_unit")
    threshold = required_effect_value("Dawncore", "mana_regen_threshold_percent")
    return (bonus_mana_regen_percent / threshold) * ap_per_unit

def flowing_water_bonus_ap(items: list[dict[str, Any]]) -> float:
    if "Staff of Flowing Water" not in _item_names(items):
        return 0.0
    return required_effect_value("Staff of Flowing Water", "rapids_bonus_ap")

def passive_attack_speed_bonus(items: list[dict[str, Any]], is_melee: bool,) -> float:
    names = _item_names(items)
    bonus = 0.0
    split_key = "bonus_attack_speed_melee" if is_melee else "bonus_attack_speed_ranged"
    for name in ("Bandlepipes", "Experimental Hexplate"):
        if name in names:
            bonus += required_effect_value(name, split_key)
    if "Yun Tal Wildarrows" in names:
        bonus += required_effect_value("Yun Tal Wildarrows", "bonus_attack_speed_percent")
    return bonus

def energized_proc_indices(
    item_name: str,
    num_attacks: int,
    *,
    initial_stacks: float = 100,
    movement_units_per_attack: Sequence[float] | None = None,
) -> tuple[int, ...]:
    if num_attacks <= 0:
        return ()
    maximum = int(required_effect_value(item_name, "energized_max_stacks"))
    stacks = max(0.0, min(float(initial_stacks), float(maximum)))
    gain = int(required_effect_value(item_name, "energized_attack_stacks"))
    distance_per_stack = float(required_effect_value(item_name, "energized_distance_units_per_stack"))
    if distance_per_stack <= 0.0:
        raise ValueError(f"{item_name} has invalid Energized distance cadence")
    movement = tuple(movement_units_per_attack or ())
    if len(movement) > num_attacks:
        raise ValueError(f"{item_name} movement schedule has more entries than attacks")
    if any(isinstance(units, bool) or not isinstance(units, (int, float)) or units < 0 for units in movement):
        raise ValueError(f"{item_name} movement schedule must contain non-negative numbers")
    procs: list[int] = []
    for index in range(num_attacks):
        if index < len(movement):
            stacks = min(float(maximum), stacks + float(movement[index]) / distance_per_stack)
        if stacks >= maximum:
            procs.append(index)
            stacks = 0
        stacks = min(float(maximum), stacks + gain)
    return tuple(procs)

def energized_schedule_receipt(item_name: str) -> dict[str, Any]:
    maximum = int(required_effect_value(item_name, "energized_max_stacks"))
    attack_stacks = int(required_effect_value(item_name, "energized_attack_stacks"))
    distance = float(required_effect_value(item_name, "energized_distance_units_per_stack"))
    if maximum <= 0 or attack_stacks <= 0 or distance <= 0.0:
        raise ValueError(f"{item_name} has invalid Energized schedule values")
    return {
        "source_url": ENERGIZED_SOURCE_RECEIPT["source_url"],
        "source_revision_id": ENERGIZED_SOURCE_RECEIPT["source_revision_id"],
        "max_stacks": maximum,
        "attack_stacks": attack_stacks,
        "distance_units_per_stack": distance,
        "movement_schedule": "explicit_per_attack; omitted_means_zero_distance",
    }

_CHAIN_TARGET_BREAKPOINTS = (6, 10, 14, 20)

def chain_target_count(level: int, minimum: int, maximum: int) -> int:
    increments = sum(int(level >= step) for step in _CHAIN_TARGET_BREAKPOINTS)
    return min(maximum, minimum + increments)

def hydra_secondary_target_damage(*, max_health: float, is_melee: bool, item_name: str, empowered: bool = False,) -> float:
    prefix = "active_secondary_" if empowered else "secondary_"
    suffix = "max_hp_ratio_melee" if is_melee else "max_hp_ratio_ranged"
    ratio = required_effect_value(item_name, prefix + suffix)
    return float(max_health) * ratio

def hydra_secondary_item_name(items: Sequence[Mapping[str, Any]]) -> str | None:
    required = {"secondary_max_hp_ratio_melee", "active_secondary_max_hp_ratio_melee"}
    for item in items:
        name = str(item.get("name", ""))
        if required.issubset(ITEM_EFFECTS.get(name, {})):
            return name
    return None

def hydra_cleave_secondary_ad_damage(*, total_attack_damage: float, is_melee: bool, item_name: str) -> float:
    suffix = "secondary_ad_ratio_melee" if is_melee else "secondary_ad_ratio_ranged"
    ratio = required_effect_value(item_name, suffix)
    return float(total_attack_damage) * ratio

def active_secondary_ad_item_name(items: Sequence[Mapping[str, Any]],) -> str | None:
    required = {"secondary_ad_ratio_melee", "secondary_ad_ratio_ranged", "total_ad_ratio"}
    for item in items:
        name = str(item.get("name", ""))
        values = ITEM_EFFECTS.get(name, {})
        if values.get("type") == "active" and required.issubset(values):
            return name
    return None

def cleave_on_hit_item_name(items: Sequence[Mapping[str, Any]]) -> str | None:
    for item in items:
        name = str(item.get("name", ""))
        if ITEM_EFFECTS.get(name, {}).get("cleave_on_hit"):
            return name
    return None

item_bonus_health_multiplier = partial(_held_item_multiplier, item="Warmog's Armor", key="item_bonus_health_ratio")

muramana_bonus_ad = partial(_held_item_conversion, item="Muramana", key="max_mana_to_ad_ratio")

def endless_hunger_ability_haste(items: list[dict[str, Any]], *, bonus_attack_damage: float, is_melee: bool,) -> float:
    if "Endless Hunger" not in _item_names(items):
        return 0.0
    base = required_effect_value("Endless Hunger", "famine_base_ability_haste")
    suffix = "melee" if is_melee else "ranged"
    ratio = required_effect_value("Endless Hunger", f"famine_bonus_ad_to_ability_haste_{suffix}")
    return float(base) + max(0.0, float(bonus_attack_damage)) * float(ratio)

def bloodmail_bonus_ad(items: list[dict[str, Any]], bonus_health: float,) -> float:
    if "Overlord's Bloodmail" not in _item_names(items):
        return 0.0
    ratio = required_effect_value("Overlord's Bloodmail", "bonus_health_to_ad_ratio")
    return ratio * bonus_health

def bloodmail_retribution_bonus_ad(
    *,
    total_attack_damage: float,
    missing_health_fraction: float,
    item_name: str = "Overlord's Bloodmail",
) -> float:
    if item_name not in ITEM_EFFECTS:
        raise KeyError(f"ITEM_EFFECTS[{item_name!r}] is missing")
    missing = max(0.0, min(1.0, float(missing_health_fraction)))
    minimum = required_effect_value(item_name, "retribution_missing_health_min")
    maximum = required_effect_value(item_name, "retribution_missing_health_max")
    return float(total_attack_damage) * (minimum + (maximum - minimum) * missing)

def input_option_retribution_bonus_ad(
    items: list[dict[str, Any]],
    item_options: Mapping[str, Mapping[str, int]] | None,
    *,
    total_attack_damage: float,
) -> float:
    if "Overlord's Bloodmail" not in _item_names(items) or not item_options:
        return 0.0
    options = item_options.get("Overlord's Bloodmail")
    if not options:
        return 0.0
    missing_percent = options.get("missing_health_percent", 0)
    return bloodmail_retribution_bonus_ad(total_attack_damage=total_attack_damage, missing_health_fraction=float(missing_percent) / 100.0,)

def riftmaker_bonus_ap(*, bonus_health: float, item_name: str = "Riftmaker") -> float:
    if item_name not in ITEM_EFFECTS:
        raise KeyError(f"ITEM_EFFECTS[{item_name!r}] is missing")
    ratio = required_effect_value(item_name, "bonus_health_to_ap_ratio")
    return max(0.0, float(bonus_health)) * ratio

_SATURATION_EPSILON = 1e-9

def saturated_grant(granted: float, *, per_second: float, maximum: float, elapsed_seconds: float,) -> float:
    if per_second <= 0.0 or maximum <= 0.0:
        return 0.0
    saturation_seconds = maximum / per_second
    if elapsed_seconds + _SATURATION_EPSILON < saturation_seconds:
        return 0.0
    return float(granted)

def hubris_eminence_bonus_ad(*, stacks: int, active: bool = True, item_name: str = "Hubris") -> float:
    if item_name not in ITEM_EFFECTS:
        raise KeyError(f"ITEM_EFFECTS[{item_name!r}] is missing")
    if isinstance(stacks, bool) or stacks < 0:
        raise ValueError("Hubris Eminence stacks must be a non-negative integer")
    if not active:
        return 0.0
    base = required_effect_value(item_name, "eminence_base_ad")
    per_stack = required_effect_value(item_name, "eminence_ad_per_stack")
    return float(base) + float(stacks) * float(per_stack)

def axiom_arc_ultimate_refund_fraction(*, lethality: float, item_name: str = "Axiom Arc") -> float:
    if item_name not in ITEM_EFFECTS:
        raise KeyError(f"ITEM_EFFECTS[{item_name!r}] is missing")
    base = required_effect_value(item_name, "ultimate_refund_base_ratio")
    per_lethality = required_effect_value(item_name, "ultimate_refund_per_lethality_ratio")
    return max(0.0, float(base) + max(0.0, float(lethality)) * float(per_lethality))

def essence_reaver_mana_restore_per_proc(
    *,
    base_attack_damage: float,
    critical_strike_chance: float,
    item_name: str = "Essence Reaver",
) -> float:
    if item_name not in ITEM_EFFECTS:
        raise KeyError(f"ITEM_EFFECTS[{item_name!r}] is missing")
    base_ratio = required_effect_value(item_name, "mana_restore_base_ad_ratio")
    crit_ratio = required_effect_value(item_name, "mana_restore_crit_ratio")
    crit_fraction = min(1.0, max(0.0, float(critical_strike_chance) / 100.0))
    return max(0.0, float(base_attack_damage)) * base_ratio + crit_ratio * crit_fraction

def yun_tal_permanent_crit_chance(*, stacks: int, is_melee: bool, item_name: str = "Yun Tal Wildarrows") -> float:
    if item_name not in ITEM_EFFECTS:
        raise KeyError(f"ITEM_EFFECTS[{item_name!r}] is missing")
    if isinstance(stacks, bool) or stacks < 0:
        raise ValueError("Yun Tal stacks must be a non-negative integer")
    suffix = "melee" if is_melee else "ranged"
    per_stack = required_effect_value(item_name, f"crit_chance_per_stack_{suffix}")
    maximum = int(required_effect_value(item_name, f"crit_stack_max_{suffix}"))
    cap = required_effect_value(item_name, "crit_chance_cap")
    return min(float(cap), min(stacks, maximum) * float(per_stack))

@dataclass(frozen=True, slots=True)
class ThornsEffect:
    item_name: str
    damage_type: DamageType
    damage: float
    grievous_duration: float
    bonus_armor_ratio: float = 0.0

steraks_bonus_ad = partial(_held_item_conversion, item="Sterak's Gage", key="base_ad_to_bonus_ad_ratio")

def terminus_max_stack_bonuses(items: list[dict[str, Any]], level: int,) -> tuple[float, float]:
    if "Terminus" not in _item_names(items):
        return 0.0, 0.0
    max_stacks = required_effect_value("Terminus", "dark_max_stacks")
    low_resist = required_effect_value("Terminus", "light_resist_min")
    high_resist = required_effect_value("Terminus", "light_resist_max")
    clamped_level = max(1, min(level, 18))
    resist_per_stack = (low_resist + (high_resist - low_resist) * (clamped_level - 1) / 17.0)
    bonus_resist = resist_per_stack * max_stacks
    pen_percent = (required_effect_value("Terminus", "dark_pen_per_stack") * max_stacks * 100.0)
    return bonus_resist, pen_percent

def basic_ability_haste(items: list[dict[str, Any]]) -> float:
    if "Spear of Shojin" not in _item_names(items):
        return 0.0
    return required_effect_value("Spear of Shojin", "basic_ability_haste")

CONTROL_ABILITY_HASTE_KEY = "control_ability_haste"

def immobilize_ability_haste(items: list[dict[str, Any]]) -> float:
    return sum(
        ally_item_effect_value(name, CONTROL_ABILITY_HASTE_KEY)
        for name in _item_names(items)
        if CONTROL_ABILITY_HASTE_KEY in ALLY_ITEM_EFFECTS.get(name, {})
    )

@dataclass(frozen=True)
class StatBonuses:
    bonus_ap: float
    bonus_health: float
    ap_multiplier: float
    bonus_ad: float
    attack_speed_percent: float
    bonus_resists: float
    bonus_pen_percent: float
    basic_ability_haste: float
    ability_haste: float
    ultimate_haste: float
    bonus_omnivamp: float
    bonus_heal_shield_power: float
    item_bonus_health_multiplier: float
    adaptive_force: float
    permanent_bonus_ap: float
    permanent_ap_multiplier: float
    permanent_bonus_ad: float
    adaptive_excluded_ap: float
    adaptive_excluded_ad: float

def resolve_stat_effects(
    items: list[dict[str, Any]],
    *,
    bonus_mana: float,
    max_mana: float,
    bonus_health: float,
    base_attack_damage: float,
    bonus_mana_regen_percent: float,
    is_melee: bool,
    level: int,
    item_options: Mapping[str, Mapping[str, int]] | None = None,
    bonus_attack_damage: float = 0.0,
    total_move_speed: float = 0.0,
) -> StatBonuses:
    terminus_resists, terminus_pen = terminus_max_stack_bonuses(items, level)
    input_bonus_ap = input_option_stat_bonuses(items, item_options).bonus_ap
    health_multiplier = item_bonus_health_multiplier(items)
    mana_bonus_ap = mana_to_ap_bonus(items, bonus_mana)
    mana_bonus_health = mana_to_health_bonus(items, bonus_mana)
    effective_bonus_health = (bonus_health + mana_bonus_health) * health_multiplier
    dawncore_ap = dawncore_bonus_ap(items, bonus_mana_regen_percent)
    permanent_bonus_ap = mana_bonus_ap + dawncore_ap + input_bonus_ap
    void_infusion_ap = (
        riftmaker_bonus_ap(bonus_health=effective_bonus_health, item_name="Riftmaker")
        if "Riftmaker" in _item_names(items)
        else 0.0
    )
    permanent_bonus_ap += void_infusion_ap
    rapids_ap = flowing_water_bonus_ap(items)
    awe_ad = muramana_bonus_ad(items, max_mana)
    permanent_bonus_ad = (awe_ad + bloodmail_bonus_ad(items, effective_bonus_health) + steraks_bonus_ad(items, base_attack_damage))
    hubris_ad = hubris_input_bonus_ad(items, item_options)
    feast_omnivamp = endless_hunger_input_omnivamp(items, item_options)
    slay_omnivamp = sum(
        slay_takedown_omnivamp(items, item_options, name)
        for name in _item_names(items)
        if SLAY_OMNIVAMP_KEY in entry_schema_keys(name)
    )
    famine_ability_haste = endless_hunger_ability_haste(
        items,
        bonus_attack_damage=bonus_attack_damage + permanent_bonus_ad + hubris_ad,
        is_melee=is_melee,
    )
    ultimate_haste = sum(_declared_effect_value(name, "ultimate_haste") for name in _item_names(items) if name in ITEM_EFFECTS)
    harmony_ratio = (
        required_effect_value("Whispering Circlet", "bonus_mana_to_heal_shield_power_ratio")
        if "Whispering Circlet" in _item_names(items)
        else 0.0
    )
    harmony_power = (harmony_ratio * bonus_mana if "Whispering Circlet" in _item_names(items) else 0.0)
    return StatBonuses(
        bonus_ap=permanent_bonus_ap + rapids_ap,
        bonus_health=mana_bonus_health,
        ap_multiplier=ap_multiplier(items),
        bonus_ad=permanent_bonus_ad + hubris_ad,
        attack_speed_percent=passive_attack_speed_bonus(items, is_melee),
        bonus_resists=terminus_resists,
        bonus_pen_percent=terminus_pen,
        basic_ability_haste=basic_ability_haste(items),
        ability_haste=famine_ability_haste,
        ultimate_haste=ultimate_haste,
        bonus_omnivamp=feast_omnivamp + slay_omnivamp,
        bonus_heal_shield_power=harmony_power,
        item_bonus_health_multiplier=health_multiplier,
        adaptive_force=swiftmarch_adaptive_force(items, total_move_speed=total_move_speed),
        permanent_bonus_ap=permanent_bonus_ap,
        permanent_ap_multiplier=permanent_ap_multiplier(items),
        permanent_bonus_ad=permanent_bonus_ad,
        adaptive_excluded_ap=rapids_ap + void_infusion_ap + mana_bonus_ap,
        adaptive_excluded_ad=awe_ad,
    )
