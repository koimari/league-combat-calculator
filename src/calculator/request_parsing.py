from collections.abc import Mapping


def request_string(data: Mapping[str, object], key: str, default: str = "", *, required: bool = False) -> str:
    return short_string(data.get(key, default), key, required=required)


def short_string(value: object, field: str, *, required: bool = False) -> str:
    if not isinstance(value, str):
        raise ValueError(f"{field} must be a string")
    parsed = value.strip()
    if required and not parsed:
        raise ValueError(f"{field} is required")
    if len(parsed) > 100:
        raise ValueError(f"{field} must be at most 100 characters")
    return parsed


def request_int(data: Mapping[str, object], key: str, default: int, *, minimum: int, maximum: int) -> int:
    value = data.get(key, default)
    if isinstance(value, bool):
        raise ValueError(f"{key} must be an integer")
    if isinstance(value, int):
        parsed = value
    elif isinstance(value, str):
        try:
            parsed = int(value)
        except ValueError as exc:
            raise ValueError(f"{key} must be an integer") from exc
    else:
        raise ValueError(f"{key} must be an integer")
    if not minimum <= parsed <= maximum:
        raise ValueError(f"{key} must be between {minimum} and {maximum}")
    return parsed


def request_optional_int(data: Mapping[str, object], key: str, *, maximum: int) -> int | None:
    if data.get(key) in (None, ""):
        return None
    return request_int(data, key, default=1, minimum=1, maximum=maximum)


def request_bool(data: Mapping[str, object], key: str, default: bool) -> bool:
    value = data.get(key, default)
    if not isinstance(value, bool):
        raise ValueError(f"{key} must be true or false")
    return value


def request_positional_string_list(data: Mapping[str, object], key: str, *, maximum: int) -> list[str]:
    value = data.get(key, [])
    if not isinstance(value, list):
        raise ValueError(f"{key} must be a list")
    if len(value) > maximum:
        raise ValueError(f"{key} may contain at most {maximum} entries")
    names: list[str] = []
    for entry in value:
        if not isinstance(entry, str):
            raise ValueError(f"{key} entries must be strings")
        name = entry.strip()
        if len(name) > 100:
            raise ValueError(f"{key} entries must be at most 100 characters")
        names.append(name)
    return names


def request_string_list(data: Mapping[str, object], key: str, *, maximum: int) -> list[str]:
    value = data.get(key, [])
    if not isinstance(value, list):
        raise ValueError(f"{key} must be a list")
    if len(value) > maximum:
        raise ValueError(f"{key} may contain at most {maximum} entries")

    names: list[str] = []
    for entry in value:
        if not isinstance(entry, str):
            raise ValueError(f"{key} entries must be strings")
        name = entry.strip()
        if len(name) > 100:
            raise ValueError(f"{key} entries must be at most 100 characters")
        if name:
            names.append(name)
    if len(set(names)) != len(names):
        raise ValueError(f"{key} must not contain duplicates")
    return names


def request_index_map(value: object, *, field: str, maximum_index: int, maximum_entries: int = 64) -> dict[str, int]:
    if value is None:
        return {}
    if not isinstance(value, Mapping):
        raise ValueError(f"{field} must be an object")
    if len(value) > maximum_entries:
        raise ValueError(f"{field} may contain at most {maximum_entries} entries")
    parsed: dict[str, int] = {}
    for key, index in value.items():
        if not isinstance(key, str) or not key.strip():
            raise ValueError(f"{field} keys must be non-empty strings")
        normalized_key = key.strip()
        if len(normalized_key) > 160:
            raise ValueError(f"{field} keys must be at most 160 characters")
        if isinstance(index, bool) or not isinstance(index, int):
            raise ValueError(f"{field}.{key} must be an integer")
        if not 0 <= index <= maximum_index:
            raise ValueError(f"{field}.{key} must be between 0 and {maximum_index}")
        if normalized_key in parsed:
            raise ValueError(f"{field} must not contain duplicate normalized keys")
        parsed[normalized_key] = index
    return parsed
