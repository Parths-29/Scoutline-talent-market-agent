"""Optional password authentication, sessions, quotas, and owner helpers."""

from __future__ import annotations

import hashlib
import logging
import secrets
import threading
import time
import uuid
from collections import defaultdict, deque
from datetime import UTC, datetime, timedelta
from math import ceil
from typing import Any, Literal
from urllib.parse import urlsplit

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, EmailStr, Field
from starlette.responses import JSONResponse

from scoutline.config import Settings
from scoutline.db import MongoCollections

logger = logging.getLogger("scoutline.auth")
_auth_requests: dict[str, deque[float]] = defaultdict(deque)
_login_failures: dict[str, deque[float]] = defaultdict(deque)
_signup_counts: dict[tuple[str, str], int] = {}
_rate_lock = threading.Lock()
_DUMMY_PASSWORD = "scoutline dummy password that is never accepted"
_dummy_hash: str | None = None
_dummy_hash_lock = threading.Lock()
_AUTH_WINDOW_SECONDS = 15 * 60
_LOGIN_FAILURE_LIMIT = 5


class SignupBody(BaseModel):
    email: EmailStr
    password: str = Field(min_length=8, max_length=128)


class LoginBody(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=128)


class Principal(BaseModel):
    owner_id: str
    owner_type: Literal["user", "guest"]
    email: str | None = None
    user: dict[str, Any] | None = None


def validate_auth_settings(settings: Settings) -> None:
    """Fail early on unsafe or incomplete selected auth/database configuration."""
    if settings.auth_mode == "off" and settings.checkpoint_backend == "sqlite":
        return
    if (settings.checkpoint_backend == "mongo" or settings.auth_mode != "off") and not settings.mongodb_uri:
        raise RuntimeError("MONGODB_URI must be set for the selected MongoDB feature.")
    if settings.auth_mode == "off":
        return
    if len(settings.session_secret.encode("utf-8")) < 32:
        raise RuntimeError("SESSION_SECRET must contain at least 32 bytes when authentication is enabled.")
    _password_hasher()
    if settings.environment == "production" and not settings.cookie_secure:
        raise RuntimeError("COOKIE_SECURE=true is required when ENV=production and authentication is enabled.")


def check_csrf(request: Request) -> None:
    """Require JSON and a same-host Origin for browser state-changing requests."""
    content_type = request.headers.get("content-type", "").split(";", 1)[0].strip().lower()
    origin = request.headers.get("origin")
    host = request.headers.get("host", "")
    if content_type != "application/json" or not origin or not host:
        raise HTTPException(status_code=403, detail={"code": "csrf_rejected", "message": "Use a same-origin JSON request."})
    origin_netloc = urlsplit(origin).netloc
    if not origin_netloc or origin_netloc.casefold() != host.casefold():
        raise HTTPException(status_code=403, detail={"code": "csrf_rejected", "message": "Use a same-origin JSON request."})


def _client_ip(request: Request) -> str:
    return request.client.host if request.client else "unknown"


def _rate_limit(request: Request, email: str | None = None) -> None:
    """Keep the existing short-window request limits for auth endpoints."""
    now = time.monotonic()
    keys = [f"ip:{_client_ip(request)}"]
    if email:
        keys.append(f"email:{email}")
    with _rate_lock:
        for key in keys:
            queue = _auth_requests[key]
            while queue and now - queue[0] >= _AUTH_WINDOW_SECONDS:
                queue.popleft()
            limit = 30 if key.startswith("ip:") else 20
            if len(queue) >= limit:
                retry_after = max(1, ceil(_AUTH_WINDOW_SECONDS - (now - queue[0])))
                raise HTTPException(
                    status_code=429,
                    detail={"code": "auth_rate_limited", "message": "Too many authentication requests. Try again later."},
                    headers={"Retry-After": str(retry_after)},
                )
        for key in keys:
            _auth_requests[key].append(now)


def _signup_rate_limit(request: Request, limit: int) -> None:
    """Allow a bounded number of account creations per client IP and UTC day."""
    now = _utc_now()
    ip = _client_ip(request)
    day = now.date().isoformat()
    key = (ip, day)
    with _rate_lock:
        count = _signup_counts.get(key, 0)
        if count >= limit:
            reset = datetime.combine(now.date() + timedelta(days=1), datetime.min.time(), tzinfo=UTC)
            retry_after = max(1, ceil((reset - now).total_seconds()))
            raise HTTPException(
                status_code=429,
                detail={"code": "signup_rate_limited", "message": "The daily account creation limit has been reached. Try again tomorrow."},
                headers={"Retry-After": str(retry_after)},
            )
        _signup_counts[key] = count + 1


def _login_lockout(request: Request, email: str, *, failed: bool = False) -> None:
    """Lock an IP and normalized email after five failed logins in 15 minutes."""
    now = time.monotonic()
    keys = (f"ip:{_client_ip(request)}", f"email:{email}")
    with _rate_lock:
        if failed:
            for key in keys:
                _login_failures[key].append(now)
        blocked_until = []
        for key in keys:
            queue = _login_failures[key]
            while queue and now - queue[0] >= _AUTH_WINDOW_SECONDS:
                queue.popleft()
            if len(queue) >= _LOGIN_FAILURE_LIMIT:
                blocked_until.append(queue[0] + _AUTH_WINDOW_SECONDS)
        if blocked_until:
            retry_after = max(1, ceil(max(blocked_until) - now))
            raise HTTPException(
                status_code=429,
                detail={"code": "login_rate_limited", "message": "Too many sign-in failures. Try again after the short lockout."},
                headers={"Retry-After": str(retry_after)},
            )


def _clear_login_failures(request: Request, email: str) -> None:
    with _rate_lock:
        _login_failures.pop(f"ip:{_client_ip(request)}", None)
        _login_failures.pop(f"email:{email}", None)


def _email(value: str) -> str:
    return value.strip().casefold()


def _get_dummy_hash(hasher) -> str:
    global _dummy_hash
    if _dummy_hash is None:
        with _dummy_hash_lock:
            if _dummy_hash is None:
                _dummy_hash = hasher.hash(_DUMMY_PASSWORD)
    return _dummy_hash


def _password_hasher():
    try:
        from argon2 import PasswordHasher
        from argon2.low_level import Type
    except ImportError as exc:
        raise RuntimeError("Install Scoutline with the auth extra to enable accounts.") from exc
    return PasswordHasher(type=Type.ID)


def _utc_now() -> datetime:
    return datetime.now(UTC)


def _digest_token(token: str) -> str:
    return hashlib.sha256(token.encode("ascii")).hexdigest()


def _set_session_cookie(response: Response, token: str, settings: Settings) -> None:
    response.set_cookie(
        "scoutline_session", token, max_age=settings.session_ttl_days * 86400,
        httponly=True, secure=settings.cookie_secure, samesite="lax", path="/",
    )


def _user_response(user: dict[str, Any]) -> dict[str, str]:
    return {"id": str(user["_id"]), "email": user["email"]}


def _start_user_session(user: dict[str, Any], response: Response, settings: Settings, store: MongoCollections) -> dict[str, Any]:
    token = secrets.token_urlsafe(32)
    store.sessions.insert_one({
        "token_hash": _digest_token(token), "owner_id": str(user["_id"]), "owner_type": "user",
        "expires_at": _utc_now() + timedelta(days=settings.session_ttl_days),
    })
    _set_session_cookie(response, token, settings)
    return {"user": _user_response(user)}


class AuthService:
    """Synchronous account and session operations backed by MongoDB."""

    def __init__(self, settings: Settings, store: MongoCollections) -> None:
        self.settings = settings
        self.store = store
        self.hasher = _password_hasher()

    def signup(self, body: SignupBody, response: Response, request: Request) -> dict[str, Any]:
        email = _email(str(body.email))
        _rate_limit(request, email)
        _signup_rate_limit(request, self.settings.signups_per_ip_per_day)
        user = {"email": email, "password_hash": self.hasher.hash(body.password), "created_at": _utc_now()}
        try:
            self.store.users.insert_one(user)
        except Exception as exc:  # noqa: BLE001 - driver errors may include MongoDB connection details.
            from pymongo.errors import DuplicateKeyError

            if isinstance(exc, DuplicateKeyError):
                raise HTTPException(
                    status_code=409,
                    detail={"code": "email_already_registered", "message": "An account with this email already exists. Sign in instead."},
                ) from None
            logger.error("Account creation failed (%s).", type(exc).__name__)
            raise HTTPException(status_code=503, detail={"code": "account_store_unavailable", "message": "We could not create the account. Try again later."}) from None
        return _start_user_session(user, response, self.settings, self.store)

    def login(self, body: LoginBody, response: Response, request: Request) -> dict[str, Any]:
        from argon2.exceptions import VerificationError

        email = _email(str(body.email))
        _rate_limit(request, email)
        _login_lockout(request, email)
        user = self.store.users.find_one({"email": email})
        stored_hash = user.get("password_hash") if user else _get_dummy_hash(self.hasher)
        try:
            valid = self.hasher.verify(stored_hash, body.password)
        except VerificationError:
            valid = False
        if not user or not valid:
            _login_lockout(request, email, failed=True)
            raise HTTPException(status_code=401, detail={"code": "invalid_credentials", "message": "Email or password is wrong"})
        _clear_login_failures(request, email)
        return _start_user_session(user, response, self.settings, self.store)

    def guest(self, response: Response) -> dict[str, str | None]:
        if self.settings.auth_mode != "guest":
            raise HTTPException(status_code=404, detail="Guest sessions are disabled.")
        token = secrets.token_urlsafe(32)
        owner_id = str(uuid.uuid4())
        now = _utc_now()
        self.store.sessions.insert_one({"token_hash": _digest_token(token), "owner_id": owner_id,
            "owner_type": "guest", "expires_at": now + timedelta(days=self.settings.session_ttl_days)})
        _set_session_cookie(response, token, self.settings)
        return {"user": None, "guest_id": owner_id}

    def principal(self, request: Request) -> Principal | None:
        token = request.cookies.get("scoutline_session")
        if not token:
            return None
        session = self.store.sessions.find_one({"token_hash": _digest_token(token), "expires_at": {"$gt": _utc_now()}})
        if not session:
            return None
        user = None
        email = None
        if session["owner_type"] == "user":
            try:
                from bson import ObjectId
                from bson.errors import InvalidId

                user_doc = self.store.users.find_one({"_id": ObjectId(session["owner_id"])} )
            except (InvalidId, TypeError, ValueError):
                user_doc = None
            if not user_doc:
                return None
            email = user_doc["email"]
            user = _user_response(user_doc)
        return Principal(owner_id=session["owner_id"], owner_type=session["owner_type"], email=email, user=user)


def register_auth_routes(api: Any, settings_provider, store_provider) -> None:
    """Add the documented auth endpoints to an existing FastAPI application."""
    router = APIRouter(prefix="/api/auth", tags=["auth"])

    @api.middleware("http")
    async def auth_request_guard(request: Request, call_next):
        if request.method in {"POST", "PUT", "PATCH", "DELETE"} and request.url.path in {
            "/api/auth/signup", "/api/auth/login", "/api/auth/guest", "/api/auth/logout",
        }:
            content_type = request.headers.get("content-type", "").split(";", 1)[0].strip().lower()
            origin = request.headers.get("origin")
            host = request.headers.get("host", "")
            if content_type != "application/json" or not origin or not host or urlsplit(origin).netloc.casefold() != host.casefold():
                return JSONResponse(
                    status_code=403,
                    content={"code": "csrf_rejected", "message": "Use a same-origin JSON request."},
                )
        return await call_next(request)

    def service(request: Request) -> AuthService:
        return AuthService(settings_provider(), store_provider(request))

    @router.post("/signup", status_code=201)
    def signup(body: SignupBody, request: Request, response: Response):
        check_csrf(request)
        return service(request).signup(body, response, request)

    @router.post("/login")
    def login(body: LoginBody, request: Request, response: Response):
        check_csrf(request)
        return service(request).login(body, response, request)

    @router.post("/guest")
    def guest(request: Request, response: Response):
        check_csrf(request)
        _rate_limit(request)
        return service(request).guest(response)

    @router.post("/logout")
    def logout(request: Request, response: Response):
        check_csrf(request)
        token = request.cookies.get("scoutline_session")
        if token:
            store_provider(request).sessions.delete_one({"token_hash": _digest_token(token)})
        response.delete_cookie("scoutline_session", path="/", httponly=True, secure=settings_provider().cookie_secure, samesite="lax")
        return {"ok": True}

    @router.get("/me")
    def me(request: Request):
        settings = settings_provider()
        if settings.auth_mode == "off":
            return {"user": None, "mode": "off", "quota": _quota(None, settings, None)}
        auth_service = service(request)
        principal = auth_service.principal(request)
        if settings.auth_mode == "required" and principal and principal.owner_type == "guest":
            principal = None
        return {"user": principal.user if principal and principal.owner_type == "user" else None,
                "mode": settings.auth_mode,
                "quota": _quota(principal, settings, auth_service.store)}

    api.include_router(router)


def _utc_day(now: datetime | None = None) -> str:
    return (now or _utc_now()).astimezone(UTC).date().isoformat()


def next_reset(now: datetime | None = None) -> datetime:
    current = now or _utc_now()
    tomorrow = current.astimezone(UTC).date() + timedelta(days=1)
    return datetime.combine(tomorrow, datetime.min.time(), tzinfo=UTC)


def _quota(principal: Principal | None, settings: Settings, store: MongoCollections | None) -> dict[str, Any]:
    limit = None
    used = 0
    if principal is not None:
        limit = settings.guest_runs_per_day if principal.owner_type == "guest" else settings.user_runs_per_day
        used = quota_for(principal.owner_id, store) if store is not None else 0
    return {"used": used, "limit": limit, "resets_at": next_reset().isoformat()}


def reserve_usage(store: MongoCollections, owner_id: str, owner_limit: int, global_limit: int, now: datetime | None = None) -> tuple[bool, str, int]:
    """Atomically reserve the per-owner and global daily counters."""
    day = _utc_day(now)
    global_id = "__scoutline_global_runs__"
    _ensure_usage_row(store, global_id, day)
    global_doc = store.usage.find_one_and_update(
        {"owner_id": global_id, "day": day, "runs": {"$lt": global_limit}}, {"$inc": {"runs": 1}},
        return_document=True,
    )
    if not global_doc:
        return False, "global", global_limit
    try:
        _ensure_usage_row(store, owner_id, day)
        owner_doc = store.usage.find_one_and_update(
            {"owner_id": owner_id, "day": day, "runs": {"$lt": owner_limit}}, {"$inc": {"runs": 1}},
            return_document=True,
        )
    except Exception:
        store.usage.update_one({"owner_id": global_id, "day": day, "runs": {"$gt": 0}}, {"$inc": {"runs": -1}})
        raise
    if not owner_doc:
        store.usage.update_one({"owner_id": global_id, "day": day, "runs": {"$gt": 0}}, {"$inc": {"runs": -1}})
        return False, "owner", owner_limit
    return True, "", owner_doc["runs"]


def _ensure_usage_row(store: MongoCollections, owner_id: str, day: str) -> None:
    from pymongo.errors import DuplicateKeyError

    try:
        store.usage.update_one(
            {"owner_id": owner_id, "day": day}, {"$setOnInsert": {"runs": 0}}, upsert=True,
        )
    except DuplicateKeyError:
        pass


def release_usage(store: MongoCollections, owner_id: str, now: datetime | None = None) -> None:
    day = _utc_day(now)
    store.usage.update_one({"owner_id": owner_id, "day": day, "runs": {"$gt": 0}}, {"$inc": {"runs": -1}})
    store.usage.update_one({"owner_id": "__scoutline_global_runs__", "day": day, "runs": {"$gt": 0}}, {"$inc": {"runs": -1}})


def quota_for(owner_id: str, store: MongoCollections, now: datetime | None = None) -> int:
    doc = store.usage.find_one({"owner_id": owner_id, "day": _utc_day(now)})
    return int(doc.get("runs", 0)) if doc else 0
