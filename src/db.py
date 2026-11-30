from __future__ import annotations

import hashlib
import json
import math
import os
import secrets
import threading
from collections.abc import Mapping
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import JSON, Boolean, DateTime, Float, ForeignKey, Integer, String, Text, create_engine, inspect, select, text, update
from sqlalchemy.dialects.postgresql import insert as postgres_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.engine import Engine
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, sessionmaker

_FALLBACK_SQLITE_URL = "sqlite:////tmp/lol-calculator-fallback.sqlite3"
_DEFAULT_CACHE_TTL_SECONDS = 24 * 60 * 60
_VALID_FEEDBACK_SOURCES = frozenset({"manual", "combat_log", "practice_tool"})


def _utcnow() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


def _resolve_database_url() -> str:
    url = os.environ.get("DATABASE_URL", "").strip()
    if not url:
        return _FALLBACK_SQLITE_URL
    if url.startswith("postgres://"):
        return "postgresql+psycopg://" + url[len("postgres://") :]
    if url.startswith("postgresql://"):
        return "postgresql+psycopg://" + url[len("postgresql://") :]
    return url


def cache_ttl_seconds() -> int:
    raw = os.environ.get("CACHE_TTL_SECONDS", "").strip()
    if raw.isdigit() and int(raw) > 0:
        return int(raw)
    return _DEFAULT_CACHE_TTL_SECONDS


class Base(DeclarativeBase):
    pass


class Build(Base):
    __tablename__ = "builds"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    session_id: Mapped[str | None] = mapped_column(String(100), nullable=True, index=True)
    champion: Mapped[str] = mapped_column(String(100), nullable=False, index=True)
    level: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    role: Mapped[str | None] = mapped_column(String(20), nullable=True)
    items: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    item_options: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    ability_ranks: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    champion_options: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    enemies: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    allies: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    fight_params: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(), nullable=False, default=_utcnow)


class ShareLink(Base):
    __tablename__ = "share_links"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    token: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    build_id: Mapped[int] = mapped_column(ForeignKey("builds.id", ondelete="CASCADE"), nullable=False, index=True)
    slug: Mapped[str | None] = mapped_column(String(50), nullable=True)
    session_id: Mapped[str | None] = mapped_column(String(100), nullable=True, index=True)
    views: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(), nullable=False, default=_utcnow)


class CachedResult(Base):
    __tablename__ = "cached_results"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    cache_key: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    payload: Mapped[dict] = mapped_column(JSON, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(), nullable=False, default=_utcnow)
    expires_at: Mapped[datetime] = mapped_column(DateTime(), nullable=False)


class ValidationFeedback(Base):
    __tablename__ = "validation_feedback"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    champion: Mapped[str] = mapped_column(String(100), nullable=False, index=True)
    session_id: Mapped[str | None] = mapped_column(String(100), nullable=True, index=True)
    loadout: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    expected: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    actual: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    source: Mapped[str] = mapped_column(String(20), nullable=False, default="manual")
    matched: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    delta: Mapped[float | None] = mapped_column(Float, nullable=True)
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(), nullable=False, default=_utcnow)


class CacheCounter(Base):
    __tablename__ = "cache_counters"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    hits: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    misses: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    updated_at: Mapped[datetime] = mapped_column(DateTime(), nullable=False, default=_utcnow)


class MetricsEvent(Base):
    __tablename__ = "metrics_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    event: Mapped[str] = mapped_column(String(50), nullable=False, index=True)
    session_id: Mapped[str | None] = mapped_column(String(100), nullable=True, index=True)
    took_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    payload: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(), nullable=False, default=_utcnow, index=True)


_engine: Engine | None = None
_session_factory: sessionmaker | None = None
_engine_lock = threading.Lock()


def _ensure_metrics_schema(engine: Engine) -> None:
    for table_name, column_name in (("builds", "session_id"), ("share_links", "session_id"), ("validation_feedback", "session_id")):
        inspector = inspect(engine)
        if table_name not in inspector.get_table_names():
            continue
        existing = {column["name"] for column in inspector.get_columns(table_name)}
        if column_name in existing:
            continue
        with engine.begin() as connection:
            connection.execute(text(f"ALTER TABLE {table_name} ADD COLUMN {column_name} VARCHAR(100)"))


def get_engine() -> Engine:
    global _engine, _session_factory
    with _engine_lock:
        if _engine is None:
            url = _resolve_database_url()
            kwargs: dict[str, Any] = {}
            if url.startswith("sqlite"):
                kwargs["connect_args"] = {"check_same_thread": False}
            else:
                kwargs["pool_pre_ping"] = True
            _engine = create_engine(url, future=True, **kwargs)
            Base.metadata.create_all(_engine)
            _ensure_metrics_schema(_engine)
            _session_factory = sessionmaker(bind=_engine, expire_on_commit=False, future=True)
        return _engine


def reset() -> None:
    global _engine, _session_factory, _redis_state
    with _engine_lock:
        if _engine is not None:
            _engine.dispose()
        _engine = None
        _session_factory = None
        _redis_state = {"client": None, "error_type": None}


def is_configured() -> bool:
    return bool(os.environ.get("DATABASE_URL", "").strip())


def is_postgres() -> bool:
    return _resolve_database_url().startswith("postgresql")


def session() -> Session:
    get_engine()
    assert _session_factory is not None
    return _session_factory()


_REDIS_ENTRY_PREFIX = "scryglass:cache:entry:"
_REDIS_COUNTER_KEY = "scryglass:cache:counters"

_redis_state: dict[str, Any] = {"client": None, "error_type": None}


class CacheUnavailable(RuntimeError):
    pass


def redis_url() -> str | None:
    url = os.environ.get("REDIS_URL", "").strip()
    return url or None


def redis_configured() -> bool:
    return redis_url() is not None


def cache_backend() -> str:
    if redis_configured():
        return "redis"
    return "postgresql" if is_postgres() else "sqlite"


def _redis_client() -> Any:
    if _redis_state["client"] is None:
        try:
            import redis as redis_lib
        except ImportError as exc:
            raise RuntimeError("REDIS_URL is set but the redis package is not installed") from exc
        _redis_state["error_type"] = redis_lib.exceptions.RedisError
        _redis_state["client"] = redis_lib.Redis.from_url(redis_url(), decode_responses=True)
    return _redis_state["client"]


def _redis_call(method: str, *args: Any, **kwargs: Any) -> Any:
    client = _redis_client()
    try:
        return getattr(client, method)(*args, **kwargs)
    except Exception as exc:
        raise CacheUnavailable(f"Redis cache unavailable: {exc}") from exc


def _redis_entry_key(cache_key: str) -> str:
    return _REDIS_ENTRY_PREFIX + cache_key


def _redis_record_counter(*, hits: bool) -> None:
    _redis_call("hincrby", _REDIS_COUNTER_KEY, "hits" if hits else "misses", 1)


def serialize_datetime(value: datetime | None) -> str | None:
    if value is None:
        return None
    return value.replace(tzinfo=UTC).isoformat().replace("+00:00", "Z")


_BUILD_COLUMNS = (
    "champion",
    "level",
    "role",
    "items",
    "item_options",
    "ability_ranks",
    "champion_options",
    "enemies",
    "allies",
    "fight_params",
)

_BUILD_TOP_LEVEL_KEYS = frozenset(
    {"champion", "level", "role", "items", "item_options", "ability_ranks", "champion_options", "enemies", "allies"}
)


def save_build(payload: Mapping[str, Any], session_id: str | None = None) -> int:
    values: dict[str, Any] = {}
    for key in _BUILD_COLUMNS:
        if key == "level":
            values[key] = int(payload.get("level", 1))
        elif key in {"items", "enemies", "allies"}:
            values[key] = list(payload.get(key, []) or [])
        elif key in {"item_options", "ability_ranks", "champion_options", "fight_params"}:
            values[key] = dict(payload.get(key, {}) or {})
        else:
            values[key] = payload.get(key)
    remainder = {key: value for key, value in payload.items() if key not in _BUILD_TOP_LEVEL_KEYS}
    values["fight_params"].update(remainder)
    values["session_id"] = session_id
    with session() as db_session:
        build = Build(**values)
        db_session.add(build)
        db_session.commit()
        return build.id


def _build_to_dict(build: Build) -> dict[str, Any]:
    request = {key: getattr(build, key) for key in _BUILD_TOP_LEVEL_KEYS}
    request.update(build.fight_params or {})
    return {
        "build_id": build.id,
        "champion": build.champion,
        "level": build.level,
        "role": build.role,
        "items": build.items or [],
        "item_options": build.item_options or {},
        "ability_ranks": build.ability_ranks or {},
        "champion_options": build.champion_options or {},
        "enemies": build.enemies or [],
        "allies": build.allies or [],
        "fight_params": build.fight_params or {},
        "created_at": serialize_datetime(build.created_at),
        "request": request,
    }


def _generate_token() -> str:
    return secrets.token_urlsafe(16)


def create_share_link(build_id: int, slug: str | None = None, session_id: str | None = None) -> dict[str, Any]:
    with session() as db_session:
        build = db_session.get(Build, int(build_id))
        if build is None:
            raise KeyError(build_id)
        for _attempt in range(3):
            token = _generate_token()
            share = ShareLink(token=token, build_id=build.id, slug=slug or None, session_id=session_id)
            db_session.add(share)
            try:
                db_session.commit()
            except SQLAlchemyError:
                db_session.rollback()
                continue
            return {"token": share.token, "build_id": share.build_id, "slug": share.slug, "url": f"/api/share/{share.token}"}
        raise SQLAlchemyError("could not allocate a unique share token")


def get_share_link(token: str, *, increment_views: bool = False) -> dict[str, Any] | None:
    with session() as db_session:
        share = db_session.execute(select(ShareLink).where(ShareLink.token == token)).scalar_one_or_none()
        if share is None:
            return None
        if increment_views:
            db_session.execute(update(ShareLink).where(ShareLink.id == share.id).values(views=ShareLink.views + 1))
            db_session.commit()
            db_session.refresh(share)
        build = db_session.get(Build, share.build_id)
        if build is None:
            return None
        payload = _build_to_dict(build)
        payload.update(
            {"share": {"token": share.token, "slug": share.slug, "views": share.views, "created_at": serialize_datetime(share.created_at)}}
        )
        return payload


def add_feedback(
    *,
    champion: str,
    loadout: Mapping[str, Any] | None = None,
    expected: Mapping[str, Any] | None = None,
    actual: Mapping[str, Any] | None = None,
    source: str = "manual",
    matched: bool = False,
    delta: float | None = None,
    note: str | None = None,
    session_id: str | None = None,
) -> int:
    if source not in _VALID_FEEDBACK_SOURCES:
        raise ValueError(f"source must be one of {sorted(_VALID_FEEDBACK_SOURCES)}")
    if delta is not None:
        delta = float(delta)
        if not math.isfinite(delta):
            raise ValueError("delta must be finite")
    with session() as db_session:
        feedback = ValidationFeedback(
            champion=champion,
            loadout=dict(loadout or {}),
            expected=dict(expected or {}),
            actual=dict(actual or {}),
            source=source,
            matched=bool(matched),
            delta=delta,
            note=note,
            session_id=session_id,
        )
        db_session.add(feedback)
        db_session.commit()
        return feedback.id


def list_feedback(champion: str | None = None, source: str | None = None, limit: int = 50) -> list[dict[str, Any]]:
    statement = select(ValidationFeedback).order_by(ValidationFeedback.id.desc())
    if champion:
        statement = statement.where(ValidationFeedback.champion == champion)
    if source:
        if source not in _VALID_FEEDBACK_SOURCES:
            raise ValueError(f"source must be one of {sorted(_VALID_FEEDBACK_SOURCES)}")
        statement = statement.where(ValidationFeedback.source == source)
    statement = statement.limit(limit)
    with session() as db_session:
        rows = db_session.execute(statement).scalars().all()
        return [
            {
                "feedback_id": row.id,
                "champion": row.champion,
                "loadout": row.loadout or {},
                "expected": row.expected or {},
                "actual": row.actual or {},
                "source": row.source,
                "matched": row.matched,
                "delta": row.delta,
                "note": row.note,
                "created_at": serialize_datetime(row.created_at),
            }
            for row in rows
        ]


def validation_summary(champion: str | None = None, limit: int = 200) -> list[dict[str, Any]]:
    statement = select(ValidationFeedback)
    if champion:
        statement = statement.where(ValidationFeedback.champion == champion)
    with session() as db_session:
        rows = db_session.execute(statement).scalars().all()

    by_champion: dict[str, dict[str, Any]] = {}
    for row in rows:
        entry = by_champion.setdefault(
            row.champion, {"champion": row.champion, "count": 0, "receipts": 0, "bias": None, "n": 0, "flagged": False}
        )
        entry["count"] += 1
        if row.delta is None:
            continue
        entry["receipts"] += 1
        expected_tdd = None
        if isinstance(row.expected, dict):
            raw = row.expected.get("tdd")
            if isinstance(raw, (int, float)) and not isinstance(raw, bool):
                expected_tdd = float(raw)
        if expected_tdd is None or expected_tdd <= 0:
            continue
        entry["n"] += 1
        entry.setdefault("_bias_sum", 0.0)
        entry["_bias_sum"] += row.delta / expected_tdd * 100.0

    summary: list[dict[str, Any]] = []
    for entry in by_champion.values():
        if entry["n"]:
            entry["bias"] = round(entry.pop("_bias_sum") / entry["n"], 2)
            entry["flagged"] = entry["n"] >= 5 and abs(entry["bias"]) > 15.0
        summary.append(entry)
    summary.sort(key=lambda entry: (-entry["flagged"], entry["champion"]))
    return summary[:limit]


def stable_cache_key(namespace: str, payload: Mapping[str, Any]) -> str:
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str).encode("utf-8")
    digest = hashlib.sha256()
    digest.update(namespace.encode("utf-8"))
    digest.update(b"\x00")
    digest.update(canonical)
    return digest.hexdigest()


def _record_cache_counter(db_session: Any, *, hits: bool) -> None:
    insert_cls = postgres_insert if is_postgres() else sqlite_insert
    statement = (
        insert_cls(CacheCounter)
        .values(id=1, hits=1 if hits else 0, misses=0 if hits else 1)
        .on_conflict_do_update(
            index_elements=[CacheCounter.id],
            set_={
                "hits": CacheCounter.hits + (1 if hits else 0),
                "misses": CacheCounter.misses + (1 if not hits else 0),
                "updated_at": _utcnow(),
            },
        )
    )
    db_session.execute(statement)


def cache_get(cache_key: str) -> dict[str, Any] | None:
    if redis_configured():
        raw = _redis_call("get", _redis_entry_key(cache_key))
        if raw is None:
            _redis_record_counter(hits=False)
            return None
        _redis_record_counter(hits=True)
        return json.loads(raw)
    now = _utcnow()
    with session() as db_session:
        row = db_session.execute(select(CachedResult).where(CachedResult.cache_key == cache_key)).scalar_one_or_none()
        if row is None:
            _record_cache_counter(db_session, hits=False)
            db_session.commit()
            return None
        if row.expires_at <= now:
            db_session.delete(row)
            _record_cache_counter(db_session, hits=False)
            db_session.commit()
            return None
        _record_cache_counter(db_session, hits=True)
        db_session.commit()
        return dict(row.payload)


def cache_set(cache_key: str, payload: Mapping[str, Any], ttl_seconds: int | None = None) -> None:
    ttl = int(ttl_seconds) if ttl_seconds is not None else cache_ttl_seconds()
    if ttl <= 0:
        return
    if redis_configured():
        _redis_call("set", _redis_entry_key(cache_key), json.dumps(payload), ex=ttl)
        return
    now = _utcnow()
    entry = {"payload": dict(payload), "created_at": now, "expires_at": now + timedelta(seconds=ttl)}
    insert_cls = postgres_insert if is_postgres() else sqlite_insert
    statement = (
        insert_cls(CachedResult)
        .values(cache_key=cache_key, **entry)
        .on_conflict_do_update(index_elements=[CachedResult.cache_key], set_=entry)
    )
    with session() as db_session:
        db_session.execute(statement)
        db_session.commit()


def cache_delete_all() -> int:
    if redis_configured():
        keys = list(_redis_call("scan_iter", match=_REDIS_ENTRY_PREFIX + "*"))
        if keys:
            _redis_call("delete", *keys)
        return len(keys)
    with session() as db_session:
        rows = db_session.execute(select(CachedResult.id)).scalars().all()
        count = len(rows)
        if count:
            db_session.execute(CachedResult.__table__.delete().where(CachedResult.id.in_(rows)))
            db_session.commit()
        return count


def cache_stats() -> dict[str, Any]:
    if redis_configured():
        counters = _redis_call("hgetall", _REDIS_COUNTER_KEY) or {}
        hits = int(counters.get("hits") or 0)
        misses = int(counters.get("misses") or 0)
        live = sum(1 for _ in _redis_call("scan_iter", match=_REDIS_ENTRY_PREFIX + "*"))
        return {"hits": hits, "misses": misses, "cached_entries": live}
    now = _utcnow()
    with session() as db_session:
        row = db_session.get(CacheCounter, 1)
        live = db_session.execute(select(CachedResult).where(CachedResult.expires_at > now)).scalars().all()
        return {"hits": row.hits if row else 0, "misses": row.misses if row else 0, "cached_entries": len(live)}


METRIC_EVENT_NAMES = frozenset({"page_view"})
METRIC_EVENT_MAX_TOOK_MS = 3_600_000


def record_metric_event(*, event: str, session_id: str, took_ms: int | None = None, payload: Mapping[str, Any] | None = None) -> int:
    if event not in METRIC_EVENT_NAMES:
        raise ValueError(f"event must be one of {sorted(METRIC_EVENT_NAMES)}")
    if not session_id or len(session_id) > 100:
        raise ValueError("session_id must be a non-empty string of at most 100 chars")
    if took_ms is not None:
        took_ms = int(took_ms)
        if took_ms < 0 or took_ms > METRIC_EVENT_MAX_TOOK_MS:
            raise ValueError(f"took_ms must be between 0 and {METRIC_EVENT_MAX_TOOK_MS}")
    with session() as db_session:
        row = MetricsEvent(event=event, session_id=session_id, took_ms=took_ms, payload=dict(payload or {}))
        db_session.add(row)
        db_session.commit()
        return row.id
