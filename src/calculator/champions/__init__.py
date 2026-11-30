import importlib
from collections.abc import Callable, Iterator, MutableMapping
from types import ModuleType
from typing import Any

from ..cast_dependency import CastDependency
from ..stat_conversion import BonusHealthConversion
from .cast_echo import CastEcho
from .contract_vocabulary import ChampionModuleContract
from .inputs import use_options_rows
from .module_contract import contract_from_module, external_champion_metadata

_CHAMPION_MODULE_NAMES: dict[str, str] = {k: str(v["module"]) for k, v in external_champion_metadata().items() if "module" in v}


class _LazyChampionModules(MutableMapping[str, ModuleType]):
    def __init__(self, names: dict[str, str]) -> None:
        self._names = names
        self._loaded: dict[str, ModuleType] = {}

    def __getitem__(self, key: str) -> ModuleType:
        mod = self._loaded.get(key)
        if mod is not None:
            return mod
        stem = self._names[key]
        mod = importlib.import_module(f".{stem}", __name__)
        self._loaded[key] = mod
        return mod

    def __setitem__(self, key: str, value: ModuleType) -> None:
        self._loaded[key] = value
        self._names.setdefault(key, value.__name__.rpartition(".")[2])

    def __delitem__(self, key: str) -> None:
        self._loaded.pop(key, None)
        del self._names[key]

    def __iter__(self) -> Iterator[str]:
        return iter(self._names)

    def __len__(self) -> int:
        return len(self._names)

    def __contains__(self, key: object) -> bool:
        return key in self._names

    def get(self, key: str, default: Any = None) -> Any:
        if key not in self._names:
            return default
        return self[key]


_CHAMPION_MODULES: MutableMapping[str, ModuleType] = _LazyChampionModules(_CHAMPION_MODULE_NAMES)

_MODULE_CONTRACTS: dict[str, ChampionModuleContract] = {}


def module_basename(module: ModuleType) -> str:
    return module.__name__.rpartition(".")[2]


def get_champion_module_contract(champion_name: str) -> ChampionModuleContract:
    module = _CHAMPION_MODULES.get(champion_name)
    if module is None:
        raise KeyError(f"no registered champion module for {champion_name!r}")
    cached = _MODULE_CONTRACTS.get(champion_name)
    if cached is not None and cached.module is module:
        return cached
    contract = contract_from_module(champion_name, module_basename(module), module)
    _MODULE_CONTRACTS[champion_name] = contract
    return contract


RESERVED_OPTION_KEYS = frozenset({"fight_duration_seconds", "auto_attack_uptime", "auto_attacks_only"})


def parse_abilities(
    champion_name: str,
    champion_data: dict[str, Any],
    level: int,
    total_ability_power: float,
    *,
    ability_ranks: dict[str, int] | None = None,
    champion_stats: dict[str, float] | None = None,
    target_stats: dict[str, float] | None = None,
    champion_options: dict[str, Any] | None = None,
) -> dict[str, dict[str, Any]]:
    contract = get_champion_module_contract(champion_name)
    return contract.parse_abilities(
        champion_data,
        level,
        total_ability_power,
        ability_ranks=ability_ranks,
        champion_options=champion_options,
        champion_stats=champion_stats,
        target_stats=target_stats,
    )


def parse_champion_abilities(
    champion_data: dict[str, Any],
    level: int,
    total_ability_power: float,
    ability_ranks: dict[str, int] | None = None,
    *,
    champion_stats: dict[str, float] | None = None,
    target_stats: dict[str, float] | None = None,
    champion_options: dict[str, Any] | None = None,
) -> dict[str, dict[str, Any]]:
    return parse_abilities(
        champion_data["name"],
        champion_data,
        level,
        total_ability_power,
        ability_ranks=ability_ranks,
        champion_stats=champion_stats,
        target_stats=target_stats,
        champion_options=champion_options,
    )


def get_champion_cast_order(champion_name: str) -> list[str] | None:
    return _optional_declaration(champion_name, "CAST_ORDER", list)


def _cast_echo(declared: Any) -> CastEcho:
    if not isinstance(declared, CastEcho):
        raise TypeError(f"CAST_ECHO must be a CastEcho, not {type(declared).__name__}")
    return declared


def get_champion_cast_echo(champion_name: str) -> CastEcho | None:
    return _optional_declaration(champion_name, "CAST_ECHO", _cast_echo)


def _module_declaration(champion_name: str, attribute: str) -> Any:
    try:
        return getattr(get_champion_module_contract(champion_name).module, attribute, None)
    except KeyError:
        return None


def _optional_declaration[Declaration](champion_name: str, attribute: str, coerce: Callable[[Any], Declaration]) -> Declaration | None:
    declared = _module_declaration(champion_name, attribute)
    return coerce(declared) if declared else None


def get_champion_ultimate_recasts(champion_name: str) -> bool:
    try:
        return get_champion_module_contract(champion_name).ultimate_recasts
    except KeyError:
        return False


def get_champion_cast_dependencies(champion_name: str) -> tuple[CastDependency, ...]:
    try:
        return get_champion_module_contract(champion_name).cast_dependencies
    except KeyError:
        return ()


def get_champion_stat_conversion(champion_name: str) -> BonusHealthConversion | None:
    try:
        return get_champion_module_contract(champion_name).stat_conversion
    except KeyError:
        return None


def get_champion_options_meta(champion_name: str) -> dict[str, Any]:
    try:
        contract = get_champion_module_contract(champion_name)
    except KeyError:
        return {"options": [], "assumptions": [], "sources": []}
    return {"options": list(contract.options), "assumptions": list(contract.assumptions), "sources": list(contract.sources)}


_ROTATION_ROLES = frozenset({"setup", "consume", "self_state", "execute", "irrelevant", "unsupported"})


def get_champion_option_rotation(champion_name: str) -> dict[str, dict[str, Any] | None]:
    try:
        contract = get_champion_module_contract(champion_name)
    except KeyError:
        return {}
    result: dict[str, dict[str, Any] | None] = {}
    for opt in contract.options:
        decl = opt.get("rotation")
        classified = isinstance(decl, dict) and decl.get("role") in _ROTATION_ROLES
        result[str(opt.get("key", ""))] = dict(decl) if classified else None
    return result


def get_champion_module_meta(champion_name: str) -> dict[str, Any]:
    try:
        contract = get_champion_module_contract(champion_name)
    except KeyError:
        return {
            "options": [],
            "assumptions": [],
            "sources": [],
            "slots": [],
            "coverage": {},
            "review_status": "unregistered",
            "registration": "unregistered",
        }
    result = get_champion_options_meta(champion_name)
    result["slots"] = list(contract.slots)
    result["coverage"] = dict(contract.coverage)
    result["review_status"] = contract.review_status
    result["registration"] = contract.review_status
    return result


def get_custom_cast_order_refusal(champion_name: str) -> str | None:
    return _optional_declaration(champion_name, "CUSTOM_CAST_ORDER_REFUSAL", str)


def champion_options_meta_map() -> dict[str, dict[str, list]]:
    result = {}
    for name in _CHAMPION_MODULES:
        meta = get_champion_options_meta(name)
        if meta["options"] or meta["assumptions"] or meta["sources"]:
            result[name] = meta
    return result


def registered_champion_names() -> list[str]:
    return sorted(_CHAMPION_MODULES)


def engine_registration_kind(champion_name: str) -> str | None:
    if champion_name not in _CHAMPION_MODULES:
        return None
    return get_champion_module_contract(champion_name).review_status


def declared_options_rows(champion_name: str) -> list[dict[str, Any]]:
    return get_champion_options_meta(champion_name)["options"]


use_options_rows(declared_options_rows)
