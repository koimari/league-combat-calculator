import base64
import binascii
import functools
import hashlib
import hmac
import ipaddress
import json
import math
import os
import re
import secrets
import sqlite3
import sys
import tempfile
import time
from collections.abc import Callable, Collection, Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from flask import Flask, Response, after_this_request, jsonify, redirect, render_template, request, url_for
from flask.typing import ResponseReturnValue
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from src.calculator.application_errors import ApplicationError
from src.calculator.bis import bis_batch_payload, bis_payload
from src.calculator.bis_objective import bis_objective_contract
from src.calculator.calculate import calculate_payload, compare_payload
from src.calculator.capabilities import public_capability_contract
from src.calculator.cast_dependency import BASE_CAST_SLOTS
from src.calculator.certainty import CERTAINTY_BOUNDARY, classify_assumption, derive_certainty
from src.calculator.champion_loadout import ChampionLoadout, load_public_champion, resolve_named_item
from src.calculator.champions import (
    champion_options_meta_map,
    engine_registration_kind,
    get_champion_module_meta,
    registered_champion_names,
)
from src.calculator.champions.skill_orders import get_ability_rank
from src.calculator.combat_events import combat_event_contract
from src.calculator.data_fetcher import fetch_champion_data, fetch_item_data
from src.calculator.fight_request_bounds import (
    DEFAULT_AUTO_ATTACK_UPTIME,
    DEFAULT_AUTO_ATTACK_UPTIME_MODE,
    DEFAULT_FIGHT_DURATION,
    DEFAULT_FIGHT_MODE,
    DEFAULT_TARGET,
    ONE_ROTATION_DURATION,
    PUBLIC_INPUT_LIMITS,
    rank_allocation_contract,
)
from src.calculator.item_coverage import ATTACKER_LANES, item_model_coverage, target_item_model_coverage
from src.calculator.item_effects import item_input_options_meta, refresh_item_effects, stat_conversion_metadata
from src.calculator.item_source import effect_entries, effect_text
from src.calculator.item_stat_block import get_item_stats
from src.calculator.loadout_rules import exclusivity_groups, validate_resolved_loadout
from src.calculator.optimizer import optimize_build
from src.calculator.optimizer_candidates import get_eligible_boots, get_selectable_items, item_gold
from src.calculator.program.views.view_tag import UnrankableNumber
from src.calculator.public_response import ICON_HOSTS, https_icon, public_loadout_summary
from src.calculator.purchase_search import optimize_purchase
from src.calculator.quantity import StarvedSignal
from src.calculator.request_parsing import request_bool, request_int, request_optional_int, request_string, request_string_list
from src.calculator.role_quests import (
    boot_upgrade_contract,
    inventory_capacity,
    required_boots_tier,
    role_quest_domain_contract,
    support_quest_item_contract,
    support_quest_item_stage,
)
from src.calculator.rune_effects import keystone_input_options_meta, refresh_rune_effects, rune_catalog, shard_catalog
from src.calculator.scenario import parse_scenario_request, resolve_scenario
from src.calculator.stats import MAX_LEVEL
from src.calculator.validation_receipts import VALIDATION_SOURCES, evaluate_validation_receipt
from src.db import (
    METRIC_EVENT_MAX_TOOK_MS,
    METRIC_EVENT_NAMES,
    CacheUnavailable,
    add_feedback,
    cache_backend,
    cache_delete_all,
    cache_get,
    cache_set,
    cache_stats,
    create_share_link,
    get_share_link,
    is_configured,
    is_postgres,
    list_feedback,
    record_metric_event,
    redis_configured,
    save_build,
    session,
    stable_cache_key,
    validation_summary,
)
from src.rate_limit import TokenBucketStore
from src.service_auth import authorize_service_request

app = Flask(
    __name__,
    template_folder=str(Path(__file__).resolve().parent.parent / "templates"),
    static_folder=str(Path(__file__).resolve().parent.parent / "static"),
)
app.json.sort_keys = False
app.config.update(MAX_CONTENT_LENGTH=32 * 1024, RATE_LIMIT_ENABLED=True, OPTIMIZER_INSTRUMENTATION={})
if app.config.get("TESTING"):
    app.config["RATE_LIMIT_ENABLED"] = False

_sentry = None


def _configure_sentry() -> None:
    global _sentry
    dsn = os.environ.get("SENTRY_DSN", "").strip()
    if not dsn:
        _sentry = None
        return
    try:
        import sentry_sdk
    except ImportError:
        app.logger.warning("SENTRY_DSN is set but the sentry-sdk package is not installed")
        _sentry = None
        return
    sentry_sdk.init(dsn=dsn, environment=os.environ.get("SENTRY_ENVIRONMENT", "production"), traces_sample_rate=0.0, send_default_pii=False)
    _sentry = sentry_sdk


def _capture_exception(error: BaseException) -> None:
    if _sentry is not None:
        _sentry.capture_exception(error)


_configure_sentry()

_AUTH_COOKIE = "scryglass_session"
_AUTH_TTL_SECONDS = 7 * 24 * 60 * 60

_RATE_LIMIT_POLICIES = {"calculate": (40, 20.0), "optimize": (2, 0.1), "metrics_event": (60, 0.2), "build_write": (20, 0.5)}
_SCOPE_LABELS = {"calculate": "Calculator", "optimize": "Optimizer", "metrics_event": "Metrics", "build_write": "Build sharing"}
_OPERATION_POLICY = {
    "calculate": {"rate_limit_scope": "calculate", "cache_namespace": "calculate"},
    "compare": {"rate_limit_scope": "calculate", "cache_namespace": "compare"},
    "bis": {"rate_limit_scope": "calculate", "cache_namespace": "bis"},
    "bis_batch": {"rate_limit_scope": "calculate", "cache_namespace": "bis_batch"},
    "optimize": {"rate_limit_scope": "optimize", "cache_namespace": "optimize"},
}

_DEV_UPDATE_COOKIE = "lol_calc_dev_update"
_ICON_SOURCES = " ".join(f"https://{host}" for host in sorted(ICON_HOSTS))
_SECURITY_HEADERS = {
    "Content-Security-Policy": "; ".join(
        (
            "default-src 'self'",
            "base-uri 'none'",
            "object-src 'none'",
            "frame-ancestors 'none'",
            "script-src 'self'",
            "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com",
            "font-src 'self' https://fonts.gstatic.com",
            f"img-src 'self' {_ICON_SOURCES}",
            "connect-src 'self'",
            "form-action 'self'",
            "upgrade-insecure-requests",
        )
    ),
    "Strict-Transport-Security": "max-age=31536000; includeSubDomains",
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "strict-origin-when-cross-origin",
    "Permissions-Policy": "camera=(), geolocation=(), microphone=()",
    "Cross-Origin-Opener-Policy": "same-origin",
    "Cross-Origin-Resource-Policy": "same-origin",
}
_rate_limiter = TokenBucketStore(Path(tempfile.gettempdir()) / "lol-calculator-rate-limits.sqlite3")


def _auth_enabled() -> bool:
    return os.environ.get("SCRYGLASS_AUTH_REQUIRED", "0").strip().lower() in {"1", "true", "yes", "on"}


def _auth_secret() -> bytes:
    secret = os.environ.get("SCRYGLASS_AUTH_SECRET", "").strip()
    if not secret and _auth_enabled():
        raise RuntimeError("SCRYGLASS_AUTH_SECRET is required when auth is enabled")
    return (secret or "local-development-only-secret").encode("utf-8")


def _pack_signed(value: Mapping[str, object]) -> str:
    raw = json.dumps(value, separators=(",", ":"), sort_keys=True).encode("utf-8")
    payload = base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")
    signature = hmac.new(_auth_secret(), payload.encode("ascii"), hashlib.sha256).digest()
    signed = base64.urlsafe_b64encode(signature).rstrip(b"=").decode("ascii")
    return f"{payload}.{signed}"


def _unpack_signed(value: str | None) -> dict | None:
    if not value or "." not in value:
        return None
    payload, supplied_signature = value.split(".", 1)
    expected_signature = (
        base64.urlsafe_b64encode(hmac.new(_auth_secret(), payload.encode("ascii"), hashlib.sha256).digest()).rstrip(b"=").decode("ascii")
    )
    if not hmac.compare_digest(supplied_signature, expected_signature):
        return None
    try:
        padded = payload + "=" * (-len(payload) % 4)
        result = json.loads(base64.urlsafe_b64decode(padded).decode("utf-8"))
    except (ValueError, TypeError, binascii.Error, json.JSONDecodeError):
        return None
    if not isinstance(result, dict) or float(result.get("exp", 0)) < time.time():
        return None
    return result


def _current_session() -> dict | None:
    try:
        return _unpack_signed(request.cookies.get(_AUTH_COOKIE))
    except RuntimeError:
        return None


_ANON_SESSION_COOKIE = "scryglass_anon"
_ANON_SESSION_MAX_AGE = 90 * 24 * 60 * 60


def _anon_session_id() -> str:
    existing = request.cookies.get(_ANON_SESSION_COOKIE, "")
    if existing and len(existing) <= 100 and re.fullmatch(r"[A-Za-z0-9_-]+", existing):
        return existing

    session_id = secrets.token_urlsafe(24)

    @after_this_request
    def _persist_anon_cookie(response):
        response.set_cookie(
            _ANON_SESSION_COOKIE,
            session_id,
            max_age=_ANON_SESSION_MAX_AGE,
            httponly=True,
            secure=request.is_secure or os.environ.get("VERCEL") == "1",
            samesite="Lax",
            path="/",
        )
        return response

    return session_id


def _auth_users() -> dict[str, str]:
    raw = os.environ.get("SCRYGLASS_AUTH_USERS", "").strip()
    if not raw:
        raise RuntimeError("SCRYGLASS_AUTH_USERS is required when auth is enabled")
    try:
        users = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise RuntimeError("SCRYGLASS_AUTH_USERS must be valid JSON") from exc
    if (
        not isinstance(users, dict)
        or not users
        or any(
            not isinstance(username, str)
            or not username.strip()
            or not isinstance(password_hash, str)
            or not password_hash.startswith("scrypt$")
            for username, password_hash in users.items()
        )
    ):
        raise RuntimeError("SCRYGLASS_AUTH_USERS must map account names to scrypt$ password hashes")
    return dict(users.items())


def _invite_codes() -> tuple[str, ...]:
    raw = os.environ.get("SCRYGLASS_INVITE_CODES", "")
    return tuple(dict.fromkeys(code.strip() for code in raw.split(",") if code.strip()))


def _invite_mode() -> bool:
    return _auth_enabled() and bool(_invite_codes())


def _verify_password(password: str, encoded: str) -> bool:
    try:
        _, n_text, r_text, p_text, salt_text, digest_text = encoded.split("$", 5)
        n, r, p = int(n_text), int(r_text), int(p_text)
        salt = base64.urlsafe_b64decode((salt_text + "=" * (-len(salt_text) % 4)).encode("ascii"))
        expected = base64.urlsafe_b64decode((digest_text + "=" * (-len(digest_text) % 4)).encode("ascii"))
        actual = hashlib.scrypt(password.encode("utf-8"), salt=salt, n=n, r=r, p=p, dklen=len(expected))
    except (ValueError, TypeError, binascii.Error):
        return False
    return hmac.compare_digest(actual, expected)


def _safe_next_path(value: str | None) -> str:
    path = value or "/"
    return path if path.startswith("/") and not path.startswith("//") else "/"


def _auth_error(message: str, status: int = 503) -> tuple[Response, int]:
    return jsonify({"error": message}), status


def _login_page(message: str = "", status: int = 200, next_path: str = "/") -> tuple[str, int]:
    return (render_template("beta_landing.html", message=message, next_path=next_path, invite_required=_invite_mode()), status)


@app.before_request
def _enforce_authentication():
    service_access = authorize_service_request(
        request.headers.get("Authorization", ""),
        method=request.method,
        path=request.path,
        configured_token=os.environ.get("CALCULATOR_SERVICE_TOKEN", ""),
    )
    if service_access is not None:
        if service_access:
            return None
        response = jsonify({"error": "Calculator service authentication failed"})
        response.status_code = 401
        response.headers["WWW-Authenticate"] = 'Bearer realm="calculator"'
        return response
    if not _auth_enabled():
        return None
    if (
        request.path == "/healthz"
        or request.path.startswith("/api/health/")
        or request.path in {"/privacy", "/terms", "/riot-disclaimer", "/api/auth/invite", "/api/metrics/event"}
        or request.path.startswith("/auth/")
    ):
        return None
    if _current_session():
        return None
    next_path = request.full_path.rstrip("?") if request.full_path else "/"
    return redirect(url_for("auth_login", next=next_path))


def _result_cache_enabled() -> bool:
    return not app.config.get("TESTING") and (is_configured() or redis_configured())


def _spend_rate_limit(scope: str) -> Response | None:
    if not app.config["RATE_LIMIT_ENABLED"] or app.config.get("TESTING"):
        return None
    capacity, refill_per_second = _RATE_LIMIT_POLICIES[scope]
    try:
        allowed, retry_after = _rate_limiter.consume(scope, capacity=capacity, refill_per_second=refill_per_second)
    except sqlite3.Error:
        app.logger.exception("Shared rate-limit store is unavailable")
        response = jsonify({"error": "Rate-limit service unavailable"})
        response.status_code = 503
        response.headers["Retry-After"] = "1"
        return response

    if allowed:
        return None

    label = _SCOPE_LABELS.get(scope, scope.replace("_", " ").title())
    response = jsonify({"error": f"{label} is busy; retry shortly"})
    response.status_code = 429
    response.headers["Retry-After"] = str(max(1, math.ceil(retry_after)))
    return response


@app.errorhandler(413)
def _request_too_large(_error):
    return jsonify({"error": "Request body exceeds 32 KiB"}), 413


@app.errorhandler(UnrankableNumber)
def _unrankable_number(error):
    return jsonify({"error": str(error)}), 400


@app.errorhandler(500)
def _internal_error(error):
    _capture_exception(getattr(error, "original_exception", error))
    return jsonify({"error": "Internal server error"}), 500


def _within_starvation_boundary(view):
    @functools.wraps(view)
    def _guarded(*args, **kwargs):
        try:
            return view(*args, **kwargs)
        except StarvedSignal as starved:
            _capture_exception(starved)
            return (
                jsonify(
                    {
                        "error": "Internal server error",
                        "disposition": starved.disposition.value,
                        "starved": {"field": starved.field, "producer": starved.producer, "reason": starved.reason},
                    }
                ),
                500,
            )

    return _guarded


@app.errorhandler(429)
def _rate_limited(_error):
    return jsonify({"error": "Rate limit exceeded"}), 429


@app.after_request
def _add_security_headers(response):
    for name, header in _SECURITY_HEADERS.items():
        value = header
        if name == "Content-Security-Policy" and request.scheme == "http" and request.remote_addr:
            try:
                if ipaddress.ip_address(request.remote_addr).is_loopback:
                    value = value.replace("; upgrade-insecure-requests", "")
            except ValueError:
                pass
        response.headers[name] = value
    return response


def _json_object() -> dict:
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        raise ValueError("Request body must be a JSON object")
    return data


def _dev_mode() -> bool:
    return os.environ.get("LOL_CALC_DEV") == "1" and os.environ.get("RENDER") != "true"


def _dev_update_token() -> str:
    return os.environ.get("LOL_CALC_DEV_UPDATE_TOKEN", "").strip()


def _local_dev_request() -> bool:
    if not _dev_mode() or not request.remote_addr:
        return False
    try:
        peer_is_loopback = ipaddress.ip_address(request.remote_addr).is_loopback
        host = urlsplit(f"//{request.host}").hostname
        host_is_local = host == "localhost" or (host is not None and ipaddress.ip_address(host).is_loopback)
    except ValueError:
        return False
    return peer_is_loopback and host_is_local


def _run_data_update():
    from scripts.data_pull.data_updater import update_data

    return update_data()


@app.route("/auth/login", methods=["GET", "POST"])
def auth_login() -> ResponseReturnValue:
    try:
        _auth_secret()
        users = _auth_users()
    except RuntimeError as exc:
        return _auth_error(str(exc))
    next_path = _safe_next_path(request.form.get("next") if request.method == "POST" else request.args.get("next"))
    if request.method == "GET":
        return _login_page(next_path=next_path)
    invite = None
    if _invite_mode():
        invite = request.form.get("invite_code", "").strip()
        if not invite or invite not in _invite_codes():
            return _login_page("Enter a valid invite code.", 401, next_path)
    username = request.form.get("username", "").strip()
    password = request.form.get("password", "")
    encoded = users.get(username)
    if not encoded or not _verify_password(password, encoded):
        return _login_page("Username or password was not recognised.", 401, next_path)
    session = _pack_signed({"username": username, "exp": time.time() + _AUTH_TTL_SECONDS, "invite": invite})
    response = redirect(next_path)
    response.set_cookie(
        _AUTH_COOKIE,
        session,
        max_age=_AUTH_TTL_SECONDS,
        httponly=True,
        secure=request.is_secure or os.environ.get("VERCEL") == "1",
        samesite="Lax",
        path="/",
    )
    return response


@app.route("/auth/logout", methods=["GET", "POST"])
def auth_logout() -> ResponseReturnValue:
    response = redirect("/")
    response.delete_cookie(_AUTH_COOKIE, path="/")
    return response


@app.route("/auth/status")
def auth_status() -> Response:
    session = _current_session()
    return jsonify(
        {"required": _auth_enabled(), "authenticated": bool(session), "user": session or None, "invite_required": _invite_mode()}
    )


@app.route("/api/auth/invite", methods=["GET", "POST"])
def api_auth_invite() -> Response | tuple[Response, int]:
    if request.method == "GET":
        return jsonify({"invite_required": _invite_mode(), "configured": bool(_invite_codes())})
    try:
        data = _json_object()
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    code = data.get("code")
    if not isinstance(code, str) or not code.strip():
        return jsonify({"error": "code is required"}), 400
    if not _invite_codes():
        return (jsonify({"error": "Invite codes are not configured on this deployment"}), 503)
    normalized = code.strip()
    if normalized not in _invite_codes():
        return jsonify({"error": "Invalid invite code"}), 401
    return jsonify({"valid": True, "invite": normalized})


@app.route("/privacy")
def privacy() -> str:
    return render_template("privacy.html")


@app.route("/terms")
def terms() -> str:
    return render_template("terms.html")


@app.route("/riot-disclaimer")
def riot_disclaimer() -> str:
    return render_template("riot_disclaimer.html")


@app.route("/")
def index() -> str:
    if request.args.get("share"):
        return advanced_calculator()
    session = _current_session()
    return render_template("calculator.html", auth_user=session.get("username") if session else None)


@app.route("/advanced")
def advanced_calculator() -> str:
    session = _current_session()
    return render_template(
        "index.html",
        default_target=DEFAULT_TARGET,
        default_fight_duration=DEFAULT_FIGHT_DURATION,
        default_auto_attack_uptime=DEFAULT_AUTO_ATTACK_UPTIME,
        max_level=MAX_LEVEL,
        input_limits=PUBLIC_INPUT_LIMITS,
        auth_user=session.get("username") if session else None,
    )


@app.route("/healthz")
def health() -> Response:
    return jsonify({"status": "ok"})


_HEALTH_GOLDEN_STALE_DAYS = 14


def _health_db_check() -> dict:
    backend = "postgresql" if is_postgres() else "sqlite"
    try:
        with session() as db_session:
            db_session.execute(text("SELECT 1"))
    except Exception as exc:
        app.logger.exception("Deep health: database check failed")
        return {"status": "error", "backend": backend, "configured": is_configured(), "error": str(exc)}
    return {"status": "ok", "backend": backend, "configured": is_configured()}


def _health_cache_check() -> dict:
    try:
        stats = cache_stats()
    except (SQLAlchemyError, CacheUnavailable) as exc:
        app.logger.exception("Deep health: cache check failed")
        return {"status": "error", "enabled": _result_cache_enabled(), "backend": cache_backend(), "error": str(exc)}
    hits = int(stats.get("hits") or 0)
    misses = int(stats.get("misses") or 0)
    total = hits + misses
    return {
        "status": "ok",
        "enabled": _result_cache_enabled(),
        "backend": cache_backend(),
        "hits": hits,
        "misses": misses,
        "hit_ratio": round(hits / total, 4) if total else None,
        "cached_entries": int(stats.get("cached_entries") or 0),
    }


def _health_golden_check() -> dict:
    report = _read_staleness()
    path = _staleness_path()
    if report is None:
        return {"status": "missing", "path": str(path), "stale_threshold_days": _HEALTH_GOLDEN_STALE_DAYS}
    checked_at = report.get("checked_at")
    age_days = None
    if isinstance(checked_at, str):
        try:
            parsed = datetime.fromisoformat(checked_at)
            if parsed.tzinfo is None:
                parsed = parsed.replace(tzinfo=UTC)
            age_days = max(0.0, (datetime.now(UTC) - parsed).total_seconds() / 86400.0)
        except ValueError:
            age_days = None
    if age_days is None:
        try:
            age_days = max(0.0, (time.time() - path.stat().st_mtime) / 86400.0)
        except OSError:
            age_days = None
    stale = age_days is None or age_days >= _HEALTH_GOLDEN_STALE_DAYS
    return {
        "status": "stale" if stale else "ok",
        "patch": report.get("patch"),
        "checked_at": checked_at,
        "age_days": round(age_days, 2) if age_days is not None else None,
        "stale_threshold_days": _HEALTH_GOLDEN_STALE_DAYS,
    }


def _health_engine_check() -> dict:
    registered = len(registered_champion_names())
    return {"status": "ok" if registered else "degraded", "registered": registered, "module_contract": "champion_module_v1"}


@app.route("/api/health/deep")
def api_health_deep() -> Response:
    checks = {"db": _health_db_check(), "cache": _health_cache_check(), "golden": _health_golden_check(), "engine": _health_engine_check()}
    statuses = {check["status"] for check in checks.values()}
    if "error" in statuses:
        overall = "error"
    elif statuses - {"ok"}:
        overall = "degraded"
    else:
        overall = "ok"
    return jsonify({"status": overall, "checks": checks, "generated_at": datetime.now(UTC).isoformat()})


def _cached_champion_field(champ_data: Mapping[str, Any], key: str) -> Any:
    if key not in champ_data:
        name = champ_data.get("name", "unknown champion")
        raise KeyError(f"{name}: cached champion record has no {key}")
    return champ_data[key]


def _public_ability_entry(ability_list: object, slot: str) -> dict[str, object]:
    entries = ability_list if isinstance(ability_list, list) else []
    first = entries[0] if entries and isinstance(entries[0], dict) else {}
    return {
        "slot": slot,
        "name": first.get("name", slot),
        "icon": https_icon(first.get("icon", "")),
        "ingested": bool(first),
        "description": "\n\n".join(
            effect["description"] for entry in entries for effect in entry.get("effects", []) if effect.get("description")
        ),
        "rank_values": [
            {
                "label": leveling["attribute"],
                "values": [f"{value}{unit}" for value, unit in zip(modifier.get("values", []), modifier.get("units", []), strict=True)],
            }
            for entry in entries
            for effect in entry.get("effects", [])
            for leveling in effect.get("leveling", [])
            for modifier in leveling.get("modifiers", [])
            if leveling.get("attribute")
        ]
        + [
            {
                "label": label,
                "values": [f"{value}{unit}" for value, unit in zip(modifier.get("values", []), modifier.get("units", []), strict=True)],
            }
            for entry in entries
            for key, label in (("cost", "Cost"), ("cooldown", "Cooldown (seconds)"))
            if isinstance(entry.get(key), dict)
            for modifier in entry[key].get("modifiers", [])
        ],
    }


@app.route("/api/champions")
def api_champions() -> Response:
    champions = fetch_champion_data()
    result = []
    for champ_data in champions.values():
        registration = engine_registration_kind(champ_data["name"])
        ability_slots = {}
        for slot in BASE_CAST_SLOTS:
            ability_slots[slot] = _public_ability_entry(champ_data.get("abilities", {}).get(slot, []), slot)
        result.append(
            {
                "name": champ_data["name"],
                "icon": https_icon(_cached_champion_field(champ_data, "icon")),
                "engine_registration": registration,
                "patch_last_changed": _cached_champion_field(champ_data, "patchLastChanged"),
                "abilities": ability_slots,
                "resource": champ_data.get("resource"),
                "rank_defaults_by_level": {
                    str(level): {slot: get_ability_rank(slot, level, champ_data["name"]) for slot in ("Q", "W", "E", "R")}
                    for level in range(1, 21)
                },
                "ability_ingestion": {
                    "complete": all(entry["ingested"] for entry in ability_slots.values()),
                    "slot_count": sum(entry["ingested"] for entry in ability_slots.values()),
                    "source": "Local Wiki cache",
                },
            }
        )
    result = sorted(result, key=lambda c: (c["engine_registration"] is None, c["name"]))
    return jsonify(result)


def _item_shop_fields(item: Mapping[str, Any], sources: Mapping[str, Any], catalog_ids: Collection[int]) -> dict[str, Any]:

    def relations(key: str) -> list[dict[str, Any]]:
        result = []
        for item_id in item.get(key, []):
            source = sources.get(str(item_id))
            result.append(
                {
                    "id": item_id,
                    "name": source["name"] if source else None,
                    "icon": https_icon(source["icon"]) if source else None,
                    "price": item_gold(source) if source else None,
                    "catalog_available": item_id in catalog_ids,
                }
            )
        return result

    return {
        "rank": item.get("rank"),
        "shop_tags": item.get("shop", {}).get("tags", []),
        "effects": [
            {"kind": kind, "name": entry.get("name"), "text": effect_text(entry), "text_format": "wikitext"}
            for kind, entry in effect_entries(item)
        ],
        "builds_from": relations("buildsFrom"),
        "builds_into": relations("buildsInto"),
    }


def _item_picker_stat_fields(item: Mapping[str, Any]) -> dict[str, Any]:
    stats = get_item_stats(item)
    return {
        "ap": stats["ability_power"],
        "hp": stats["health"],
        "mana": stats["mana"],
        "ad": stats["attack_damage"],
        "armor": stats["armor"],
        "mr": stats["magic_resistance"],
        "haste": stats["ability_haste"],
        "pen": stats["magic_penetration_flat"],
        "percentPen": stats["magic_penetration_percent"],
        "lethality": stats["lethality"],
        "percentArmorPen": stats["armor_penetration_percent"] + stats["armor_penetration_bonus_percent"],
        "attackSpeed": stats["attack_speed_percent"],
        "crit": stats["critical_strike_chance"],
        "price": item_gold(item),
        "lifesteal": stats["lifesteal_percent"],
        "omnivamp": stats["omnivamp_percent"],
        "healAndShieldPower": stats["heal_and_shield_power_percent"],
        "healthRegen": stats["health_regen_percent"],
        "tenacity": stats["tenacity_percent"],
        "moveSpeed": stats["move_speed_flat"],
        "moveSpeedPercent": stats["move_speed_percent"],
        "manaRegen": stats["mana_regen_percent"],
        "goldPer10": stats["gold_per_10"],
        "critDamage": stats["critical_strike_damage_percent"],
        "statConversions": stat_conversion_metadata(str(item.get("name", ""))),
    }


@app.route("/api/items")
def api_items() -> Response:
    selectable = get_selectable_items()
    catalog_ids = {item["id"] for item in [*selectable, *get_eligible_boots(tier=None)]}
    sources = fetch_item_data()
    result = sorted(
        [
            {
                "id": item["id"],
                "name": item["name"],
                "icon": https_icon(item.get("icon", "")),
                **_item_picker_stat_fields(item),
                **_item_shop_fields(item, sources, catalog_ids),
                "tier": item["tier"],
                "support_quest_stage": support_quest_item_stage(item.get("name")),
                "model_coverage": item_model_coverage(str(item.get("name", "")), ATTACKER_LANES).as_payload(),
                "target_model_coverage": target_item_model_coverage(item),
            }
            for item in selectable
        ],
        key=lambda i: i["name"],
    )
    return jsonify(result)


@app.route("/api/boots")
def api_boots() -> Response:
    boots = get_eligible_boots(tier=None)
    catalog_ids = {item["id"] for item in [*get_selectable_items(), *boots]}
    sources = fetch_item_data()
    upgrade_pairs = boot_upgrade_contract()
    upgrade_from = {pair["upgraded"]: pair["base"] for pair in upgrade_pairs.values()}
    result = sorted(
        [
            {
                "id": item["id"],
                "name": item["name"],
                "icon": https_icon(item.get("icon", "")),
                **_item_picker_stat_fields(item),
                **_item_shop_fields(item, sources, catalog_ids),
                "tier": item["tier"],
                "upgrade_from": upgrade_from.get(item.get("name")),
                "upgrade_to": next((pair["upgraded"] for pair in upgrade_pairs.values() if pair["base"] == item.get("name")), None),
                "model_coverage": item_model_coverage(str(item.get("name", "")), ATTACKER_LANES).as_payload(),
                "target_model_coverage": target_item_model_coverage(item),
            }
            for item in boots
        ],
        key=lambda i: i["name"],
    )
    return jsonify(result)


@app.route("/api/config")
def api_config() -> Response:
    local_dev = _local_dev_request()
    cache_meta_path = Path(__file__).resolve().parent.parent / "data" / ".champions.json.meta"
    cache_meta: dict = {}
    try:
        cache_meta = json.loads(cache_meta_path.read_text(encoding="utf-8"))
        fetched_at = datetime.fromtimestamp(float(cache_meta["fetched_at"]), tz=UTC).isoformat()
    except (OSError, KeyError, TypeError, ValueError, json.JSONDecodeError):
        fetched_at = None
    runes = rune_catalog()
    response = jsonify(
        {
            "exclusivity_groups": exclusivity_groups(),
            "default_target": DEFAULT_TARGET,
            "fight_defaults": {
                "mode": DEFAULT_FIGHT_MODE,
                "duration_seconds": DEFAULT_FIGHT_DURATION,
                "auto_attack_uptime": DEFAULT_AUTO_ATTACK_UPTIME,
                "auto_attack_uptime_mode": DEFAULT_AUTO_ATTACK_UPTIME_MODE,
                "one_rotation_duration_seconds": ONE_ROTATION_DURATION,
            },
            "input_limits": PUBLIC_INPUT_LIMITS,
            "champion_options": champion_options_meta_map(),
            "item_options": item_input_options_meta(),
            "keystone_options": keystone_input_options_meta(),
            "role_quest": {"support_item": support_quest_item_contract(), "boot_upgrades": boot_upgrade_contract()},
            "domain_contract": {
                "role_quest": role_quest_domain_contract(),
                "rank_allocation": rank_allocation_contract(),
                "bis_objectives": bis_objective_contract(),
                "combat_events": combat_event_contract(),
            },
            "capabilities": public_capability_contract(
                input_limits=PUBLIC_INPUT_LIMITS,
                champion_option_count=len(champion_options_meta_map()),
                item_option_count=len(item_input_options_meta()),
            ),
            "champion_engine": {"registered_count": len(registered_champion_names()), "module_contract": "champion_module_v1"},
            "runes": runes,
            "keystones": [entry for entry in runes if entry["row"] == 0],
            "rune_shards": shard_catalog(),
            "dev_mode": local_dev,
            "data_snapshot": {
                "source": "League of Legends Wiki cache",
                "fetched_at": fetched_at,
                "champion_count": len(fetch_champion_data()),
                "patch": {
                    "public": cache_meta.get("public_patch"),
                    "client": cache_meta.get("client_patch"),
                    "source_version": cache_meta.get("source_version"),
                },
            },
        }
    )
    dev_update_token = _dev_update_token()
    if local_dev and dev_update_token:
        response.set_cookie(_DEV_UPDATE_COOKIE, dev_update_token, max_age=3600, httponly=True, samesite="Strict", path="/api/update-data")
    return response


@app.route("/api/loadout-stats", methods=["POST"])
def api_loadout_stats() -> Response | tuple[Response, int]:
    try:
        data = _json_object()
        loadout = ChampionLoadout.from_request(data, field="loadout").resolve()
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    except KeyError as exc:
        missing = exc.args[0] if exc.args else "requested data"
        return jsonify({"error": f"'{missing}' not found"}), 404
    return jsonify(public_loadout_summary(loadout))


def _pure_payload_response(
    policy_key: str, payload_fn: Callable[[dict], dict], *, missing_data_message: str | None = None
) -> Response | tuple[Response, int]:
    try:
        data = _json_object()
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400

    policy = _OPERATION_POLICY[policy_key]
    cache_key = None
    if _result_cache_enabled():
        cache_key = stable_cache_key(policy["cache_namespace"], data)
        cached_payload = cache_get(cache_key)
        if cached_payload is not None:
            return jsonify(cached_payload)

    rate_limit_response = _spend_rate_limit(policy["rate_limit_scope"])
    if rate_limit_response is not None:
        return rate_limit_response

    try:
        payload = payload_fn(data)
    except LookupError as exc:
        if missing_data_message is not None and isinstance(exc, KeyError):
            missing = exc.args[0] if exc.args else "requested data"
            reason = missing_data_message.format(missing)
        else:
            reason = str(exc)
        return jsonify({"error": reason}), 404
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    if cache_key is not None:
        cache_set(cache_key, payload)
    return jsonify(payload)


_MISSING_SCENARIO_DATA = "Scenario data '{}' not found"


@app.route("/api/calculate", methods=["POST"])
def api_calculate() -> Response | tuple[Response, int]:
    def _deterministic_calculate(data: dict) -> dict:
        return calculate_payload(data, deterministic=True)

    return _pure_payload_response("calculate", _deterministic_calculate)


@app.route("/api/compare", methods=["POST"])
def api_compare() -> Response | tuple[Response, int]:
    return _pure_payload_response("compare", compare_payload)


@app.route("/api/bis", methods=["POST"])
def api_bis() -> Response | tuple[Response, int]:
    return _pure_payload_response("bis", bis_payload, missing_data_message=_MISSING_SCENARIO_DATA)


@app.route("/api/bis/batch", methods=["POST"])
def api_bis_batch() -> Response | tuple[Response, int]:
    return _pure_payload_response("bis_batch", bis_batch_payload, missing_data_message=_MISSING_SCENARIO_DATA)


@app.route("/api/optimize", methods=["POST"])
def api_optimize() -> Response | tuple[Response, int]:
    try:
        data = _json_object()
        request = parse_scenario_request(data, deterministic=True, parse_crossover=False)
        objective = request_string(data, "objective", "total_damage")
        locked_items = request_string_list(data, "locked_items", maximum=6)
        locked_boots = request_string(data, "locked_boots")
        include_boots = request_bool(data, "include_boots", True)
        max_legendary_slots = request_int(data, "max_legendary_slots", 5, minimum=1, maximum=6)
        gold_budget = request_optional_int(data, "gold_budget", maximum=30_000)
        optimization_scope = request_string(data, "optimization_scope", "build")
        if optimization_scope not in {"build", "purchase"}:
            raise ValueError("optimization_scope must be 'build' or 'purchase'")
        available_gold = request_optional_int(data, "available_gold", maximum=30_000)
        if optimization_scope == "purchase" and available_gold is None:
            raise ValueError("available_gold is required for purchase optimization")
        max_purchase_items = request_optional_int(data, "max_purchase_items", maximum=7)
        allow_sell = request_bool(data, "allow_sell", False)
        max_sell_items = request_int(data, "max_sell_items", 1, minimum=0, maximum=1)
        combine_policy = request_string(data, "combine_policy", "shop_combine")
        if combine_policy not in {"shop_combine", "component_accumulate"}:
            raise ValueError("combine_policy must be 'shop_combine' or 'component_accumulate'")
        include_starters = request_bool(data, "include_starters", False)
        time_budget_ms = request_int(data, "time_budget_ms", 12_000, minimum=100, maximum=60_000)
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400

    cache_key = None
    if _result_cache_enabled():
        cache_key = stable_cache_key(_OPERATION_POLICY["optimize"]["cache_namespace"], data)
        cached_payload = cache_get(cache_key)
        if cached_payload is not None:
            return jsonify(cached_payload)

    try:
        resolved = resolve_scenario(request)
    except LookupError as exc:
        return jsonify({"error": str(exc)}), 404
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400

    champion_data = resolved.champion_data
    level = request.level
    fight_params = resolved.fight_params
    enemies = list(resolved.enemies)
    allies = list(resolved.allies)
    target_fight_params = resolved.target_fight_params

    if objective not in ("total_damage", "physical_damage", "magic_damage", "team_outcome"):
        return jsonify({"error": "Invalid objective"}), 400
    if objective == "team_outcome" and not (enemies or allies):
        return jsonify({"error": "team_outcome objective requires enemies or allies"}), 400
    if optimization_scope == "build" and len(locked_items) > max_legendary_slots:
        return (jsonify({"error": (f"{len(locked_items)} locked items don't fit in " f"{max_legendary_slots} legendary slots")}), 400)

    allowed_slots = min(6, inventory_capacity(fight_params.role, fight_params.role_quest_complete) - int(include_boots))
    if max_legendary_slots > allowed_slots:
        return (jsonify({"error": ("Six ordinary items require a completed bottom role quest")}), 400)

    try:
        resolved_locked = [resolve_named_item(name) for name in locked_items]
        resolved_boots = resolve_named_item(locked_boots, kind="Boots") if locked_boots else None
        validate_resolved_loadout(
            resolved_locked, boots=resolved_boots, role=fight_params.role, role_quest_complete=fight_params.role_quest_complete
        )
    except LookupError as exc:
        return jsonify({"error": str(exc)}), 404
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400

    rate_limit_response = _spend_rate_limit(_OPERATION_POLICY["optimize"]["rate_limit_scope"])
    if rate_limit_response is not None:
        return rate_limit_response

    instrumentation = app.config.get("OPTIMIZER_INSTRUMENTATION") or {}
    try:
        common_optimizer_args = {
            "work_counters": instrumentation.get("work_counters"),
            "use_compiled_walk": instrumentation.get("use_compiled_walk", True),
            "champion_data": champion_data,
            "level": level,
            "fight_params": fight_params,
            "objective": objective,
            "locked_items": locked_items or None,
            "locked_boots": locked_boots or None,
            "target_fight_params": target_fight_params or None,
            "boots_tier": required_boots_tier(fight_params.role, fight_params.role_quest_complete),
            "require_complete_timeline": True,
            "enemy_loadouts": enemies,
            "ally_loadouts": allies,
            "include_boots": include_boots,
        }
        if optimization_scope == "purchase":
            result = optimize_purchase(
                **common_optimizer_args,
                available_gold=available_gold or 0,
                max_purchase_items=max_purchase_items,
                allow_sell=allow_sell,
                max_sell_items=max_sell_items,
                combine_policy=combine_policy,
                include_starters=include_starters,
                time_budget_ms=time_budget_ms,
            )
        else:
            result = optimize_build(**common_optimizer_args, max_legendary_slots=max_legendary_slots, gold_budget=gold_budget)
    except ApplicationError as exc:
        return jsonify(exc.public_payload()), 400
    except (KeyError, ValueError) as exc:
        return jsonify({"error": str(exc)}), 400

    if cache_key is not None:
        cache_set(cache_key, result)
    return jsonify(result)


@app.route("/api/builds", methods=["POST"])
def api_save_build() -> Response | tuple[Response, int]:
    try:
        data = _json_object()
        request_string(data, "champion", required=True)
        request_int(data, "level", 1, minimum=1, maximum=MAX_LEVEL)
        role = request_string(data, "role")
        items = data.get("items", [])
        if not isinstance(items, list) or not all(isinstance(entry, str) and 0 < len(entry.strip()) <= 100 for entry in items):
            raise ValueError("items must be a list of item names")
        if len(items) > 20:
            raise ValueError("items may contain at most 20 entries")
        for key in ("item_options", "ability_ranks", "champion_options", "keystone_options"):
            value = data.get(key, {})
            if not isinstance(value, dict):
                raise ValueError(f"{key} must be a JSON object")
        for key in ("enemies", "allies"):
            value = data.get(key, [])
            if not isinstance(value, list):
                raise ValueError(f"{key} must be a list")
        if role and len(role) > 20:
            raise ValueError("role must be at most 20 characters")
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400

    rate_limit_response = _spend_rate_limit("build_write")
    if rate_limit_response is not None:
        return rate_limit_response

    try:
        build_id = save_build(data, session_id=_anon_session_id())
    except SQLAlchemyError as exc:
        app.logger.exception("Failed to save build")
        return jsonify({"error": f"Database unavailable: {exc}"}), 503
    return jsonify({"build_id": build_id}), 201


@app.route("/api/share", methods=["POST"])
def api_create_share() -> Response | tuple[Response, int]:
    try:
        data = _json_object()
        build_id = request_int(data, "build_id", 0, minimum=1, maximum=1_000_000_000)
        slug = request_string(data, "slug")
        if slug and not all(character.isalnum() or character in "-_" for character in slug):
            raise ValueError("slug may contain only letters, digits, dashes, underscores")
        if len(slug) > 50:
            raise ValueError("slug must be at most 50 characters")
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400

    rate_limit_response = _spend_rate_limit("build_write")
    if rate_limit_response is not None:
        return rate_limit_response

    try:
        share = create_share_link(build_id, slug=slug or None, session_id=_anon_session_id())
    except KeyError:
        return jsonify({"error": f"Build {build_id} not found"}), 404
    except SQLAlchemyError as exc:
        app.logger.exception("Failed to create share link")
        return jsonify({"error": f"Database unavailable: {exc}"}), 503
    return jsonify(share), 201


@app.route("/api/share/<token>")
def api_get_share(token: str) -> Response | tuple[Response, int]:
    if not token or len(token) > 100:
        return jsonify({"error": "Invalid share token"}), 404
    try:
        payload = get_share_link(token, increment_views=True)
    except SQLAlchemyError as exc:
        app.logger.exception("Failed to resolve share link")
        return jsonify({"error": f"Database unavailable: {exc}"}), 503
    if payload is None:
        return jsonify({"error": "Share link not found"}), 404
    return jsonify(payload)


_FEEDBACK_PAGE_MAX = 200


@app.route("/api/feedback")
def api_list_feedback() -> Response | tuple[Response, int]:
    try:
        champion = request_string(request.args, "champion") or None
        source = request_string(request.args, "source") or None
        limit = request_int(request.args, "limit", 50, minimum=1, maximum=_FEEDBACK_PAGE_MAX)
        rows = list_feedback(champion=champion, source=source, limit=limit)
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    except SQLAlchemyError as exc:
        app.logger.exception("Failed to list feedback")
        return jsonify({"error": f"Database unavailable: {exc}"}), 503
    return jsonify({"feedback": rows, "count": len(rows)})


@app.route("/api/receipts", methods=["POST"])
def api_receipts() -> Response | tuple[Response, int]:
    try:
        data = _json_object()
        champion = request_string(data, "champion", required=True)
        source = request_string(data, "source", "manual")
        if source not in VALIDATION_SOURCES:
            raise ValueError("source must be manual, combat_log, or practice_tool")
        loadout = data.get("loadout")
        if loadout is None:
            loadout = {}
        if not isinstance(loadout, Mapping):
            raise ValueError("loadout must be an object")
        note = data.get("note")
        if note is not None:
            if not isinstance(note, str):
                raise ValueError("note must be a string")
            note = note.strip()
            if len(note) > 2000:
                raise ValueError("note must be at most 2000 characters")
        observed_raw = data.get("observed")
        if observed_raw is None or isinstance(observed_raw, str):
            observed_input = observed_raw
        elif isinstance(observed_raw, Mapping):
            observed_input = dict(observed_raw)
        else:
            raise ValueError("observed must be an object, a paste string, or omitted")
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400

    rate_limit_response = _spend_rate_limit("calculate")
    if rate_limit_response is not None:
        return rate_limit_response

    calculate_data = dict(loadout)
    calculate_data["champion"] = champion
    try:
        predicted_payload = calculate_payload(calculate_data, deterministic=True)
    except LookupError as exc:
        return jsonify({"error": str(exc)}), 404
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400

    try:
        evaluation = evaluate_validation_receipt(predicted_payload, observed_input)
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400

    try:
        feedback_id = add_feedback(
            champion=champion,
            loadout=dict(loadout),
            expected=evaluation["public"]["predicted"],
            actual=evaluation["public"]["observed"],
            source=source,
            matched=evaluation["public"]["matched"],
            delta=evaluation["raw_delta"],
            note=note,
            session_id=_anon_session_id(),
        )
    except SQLAlchemyError as exc:
        app.logger.exception("Failed to record receipt")
        return jsonify({"error": f"Database unavailable: {exc}"}), 503
    return (jsonify({"feedback_id": feedback_id, **evaluation["public"]}), 201)


@app.route("/api/validation")
def api_validation() -> Response | tuple[Response, int]:
    try:
        champion = request_string(request.args, "champion") or None
        limit = request_int(request.args, "limit", 50, minimum=1, maximum=_FEEDBACK_PAGE_MAX)
        rows = list_feedback(champion=champion, limit=limit)
        systematic = validation_summary(champion=champion)
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    except SQLAlchemyError as exc:
        app.logger.exception("Failed to read validation summary")
        return jsonify({"error": f"Database unavailable: {exc}"}), 503
    return jsonify({"feedback": rows, "count": len(rows), "systematic": systematic})


@app.route("/api/validation/champions")
def api_validation_champions() -> Response | tuple[Response, int]:
    try:
        summary = validation_summary()
    except SQLAlchemyError as exc:
        app.logger.exception("Failed to read validation champions")
        return jsonify({"error": f"Database unavailable: {exc}"}), 503
    return jsonify({"champions": summary})


@app.route("/api/metrics/event", methods=["POST"])
def api_metrics_event() -> Response | tuple[Response, int]:
    try:
        data = _json_object()
        event = request_string(data, "event", required=True)
        if event not in METRIC_EVENT_NAMES:
            raise ValueError(f"event must be one of {sorted(METRIC_EVENT_NAMES)}")
        took_ms = data.get("took_ms")
        if took_ms is not None:
            if not isinstance(took_ms, int) or isinstance(took_ms, bool):
                raise ValueError("took_ms must be an integer")
            if took_ms < 0 or took_ms > METRIC_EVENT_MAX_TOOK_MS:
                raise ValueError(f"took_ms must be between 0 and {METRIC_EVENT_MAX_TOOK_MS}")
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400

    rate_limit_response = _spend_rate_limit("metrics_event")
    if rate_limit_response is not None:
        return rate_limit_response

    session_id = _anon_session_id()
    try:
        event_id = record_metric_event(event=event, session_id=session_id, took_ms=took_ms)
    except SQLAlchemyError as exc:
        app.logger.exception("Failed to record metrics event")
        return jsonify({"error": f"Database unavailable: {exc}"}), 503
    return jsonify({"event_id": event_id, "event": event}), 201


@app.route("/api/metrics")
def api_metrics() -> Response | tuple[Response, int]:
    try:
        from src.metrics import compute_scorecard
    except ImportError:
        app.logger.exception("Failed to import the beta metrics scorecard")
        return jsonify({"error": "Metrics module unavailable"}), 503
    try:
        scorecard = compute_scorecard()
    except SQLAlchemyError as exc:
        app.logger.exception("Failed to compute the beta scorecard")
        return jsonify({"error": f"Database unavailable: {exc}"}), 503
    return jsonify(scorecard)


@app.route("/api/certainty")
def api_certainty() -> Response | tuple[Response, int]:
    try:
        champion = request_string(request.args, "champion", required=True)
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    try:
        champion_data = load_public_champion(champion)
    except LookupError as exc:
        return jsonify({"error": str(exc)}), 404
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 422
    try:
        return jsonify(derive_certainty(champion, champion_data))
    except (ImportError, KeyError, ValueError) as exc:
        app.logger.exception("Failed to derive certainty for %s", champion)
        return jsonify({"error": f"Certainty unavailable: {exc}"}), 500


@app.route("/api/not-modeled")
def api_not_modeled() -> Response | tuple[Response, int]:
    try:
        champion = request_string(request.args, "champion", required=True)
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    try:
        _champion_data = load_public_champion(champion)
    except LookupError as exc:
        return jsonify({"error": str(exc)}), 404
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 422
    meta = get_champion_module_meta(champion)
    assumptions = meta.get("assumptions") or []
    items = [line for line in assumptions if classify_assumption(line) == CERTAINTY_BOUNDARY]
    return jsonify({"champion": champion, "items": items})


def _staleness_path() -> Path:
    return Path(__file__).resolve().parent.parent / "data" / "staleness.json"


def _read_staleness() -> dict[str, Any] | None:
    path = _staleness_path()
    if not path.exists():
        return None
    try:
        with Path(path).open(encoding="utf-8") as handle:
            return json.load(handle)
    except (json.JSONDecodeError, OSError):
        return None


@app.route("/api/staleness")
def api_staleness() -> Response | tuple[Response, int]:
    report = _read_staleness()
    if report is None:
        return jsonify({"error": "No staleness report; run patch regression"}), 404
    return jsonify(report)


@app.route("/api/update-data")
def api_update_data() -> Response | tuple[Response, int]:
    token = _dev_update_token()
    supplied_token = request.cookies.get(_DEV_UPDATE_COOKIE, "")
    if not token or not _local_dev_request() or not hmac.compare_digest(supplied_token, token):
        return jsonify({"error": "Data updates are disabled on this server"}), 404

    def generate():
        for event in _run_data_update():
            yield f"data: {json.dumps(event)}\n\n"
        refresh_item_effects()
        refresh_rune_effects()
        cache_delete_all()

    return Response(generate(), mimetype="text/event-stream")


for _endpoint, _view in list(app.view_functions.items()):
    app.view_functions[_endpoint] = _within_starvation_boundary(_view)

if __name__ == "__main__":
    app.run(debug=_dev_mode(), port=5000)
