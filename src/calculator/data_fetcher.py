import json
from functools import lru_cache, partial
from pathlib import Path
from typing import Any

RESERVED_CACHE_KEYS = ("shards", "adaptive_force")

DEFAULT_DATA_DIR = Path(__file__).resolve().parent.parent.parent / "data"


@lru_cache(maxsize=8)
def _read_json_version(data_path: Path, _modified_ns: int) -> dict[str, Any]:
    with Path(data_path).open(encoding="utf-8") as data_file:
        return json.load(data_file)


@lru_cache(maxsize=8)
def _resolved(data_directory: Path, filename: str) -> Path:
    return (data_directory / filename).resolve()


def _cache_version(data_directory: Path, filename: str) -> tuple[Path, int]:
    data_path = _resolved(data_directory, filename)
    return data_path, data_path.stat().st_mtime_ns


def _read_cache(data_directory: Path, filename: str) -> dict[str, Any]:
    return _read_json_version(*_cache_version(data_directory, filename))


def _validate_cache(data: dict[str, Any], what: str) -> None:
    if not isinstance(data, dict):
        raise ValueError(f"{what.capitalize()} data must be a dictionary")

    if len(data) == 0:
        raise ValueError(f"{what.capitalize()} data is empty")

    sample_key = next(iter(data))
    sample = data[sample_key]

    required_fields = ["name", "stats"]
    for field in required_fields:
        if field not in sample:
            raise ValueError(f"{what.capitalize()} data missing required field: '{field}'")


def _fetch_cache(data_directory: Path = DEFAULT_DATA_DIR, *, filename: str, what: str) -> dict[str, Any]:
    cache_path = data_directory / filename

    if not cache_path.exists():
        raise FileNotFoundError(f"No {what} data found. Click 'Update to latest patch' to fetch data.")

    data = _read_cache(data_directory, filename)
    _validate_cache(data, what)
    return data


fetch_champion_data = partial(_fetch_cache, filename="champions.json", what="champion")

fetch_item_data = partial(_fetch_cache, filename="items.json", what="item")


def fetch_rune_data(data_directory: Path = DEFAULT_DATA_DIR) -> dict[str, Any]:
    filename = "runes.json"
    cache_path = data_directory / filename

    if not cache_path.exists():
        raise FileNotFoundError("No rune data found. Click 'Update to latest patch' to fetch data.")

    data = _read_cache(data_directory, filename)
    if not isinstance(data, dict) or not data:
        raise ValueError("Rune data must be a non-empty dictionary")
    runes = [entry for name, entry in data.items() if name not in RESERVED_CACHE_KEYS]
    if not runes:
        raise ValueError("Rune data holds no runes")
    if "name" not in runes[0]:
        raise ValueError("Rune data missing required field: 'name'")
    return data


def get_champion(name: str, data_directory: Path = DEFAULT_DATA_DIR) -> dict[str, Any]:
    champions = fetch_champion_data(data_directory=data_directory)
    if name in champions:
        return champions[name]
    for champ_data in champions.values():
        if champ_data.get("name") == name:
            return champ_data
    raise KeyError(f"Champion '{name}' not found in data")


@lru_cache(maxsize=8)
def _item_name_index(data_path: Path, _modified_ns: int) -> dict[str, dict[str, Any]]:
    index: dict[str, dict[str, Any]] = {}
    for item_data in _read_json_version(data_path, _modified_ns).values():
        index.setdefault(item_data.get("name", "").lower(), item_data)
    return index


def get_item_by_name(name: str, data_directory: Path = DEFAULT_DATA_DIR) -> dict[str, Any]:
    fetch_item_data(data_directory=data_directory)
    found = _item_name_index(*_cache_version(data_directory, "items.json")).get(name.lower())
    if found is None:
        raise KeyError(f"Item '{name}' not found in data")
    return found
