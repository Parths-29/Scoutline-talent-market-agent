"""Optional email-code authentication, sessions, quotas, and owner helpers."""

from __future__ import annotations

import hashlib
import hmac
import html
import logging
import secrets
import smtplib
import threading
import time
import uuid
from collections import defaultdict, deque
from datetime import UTC, datetime, timedelta
from email.message import EmailMessage
from typing import Any, Literal
from urllib.parse import urlsplit

import httpx
from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, EmailStr, Field

from scoutline.config import Settings
from scoutline.db import MongoCollections

logger = logging.getLogger("scoutline.auth")
_attempts: dict[str, deque[float]] = defaultdict(deque)
_attempts_lock = threading.Lock()
_DUMMY_PASSWORD = "scoutline dummy password that is never accepted"
_dummy_hash: str | None = None
_dummy_hash_lock = threading.Lock()


class SignupBody(BaseModel):
    email: EmailStr
    password: str = Field(min_length=8, max_length=128)


class LoginBody(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=128)


class VerifyBody(BaseModel):
    challenge_id: str = Field(min_length=20, max_length=100)
    code: str = Field(pattern=r"^\d{6}$")


class ChallengeBody(BaseModel):
    challenge_id: str = Field(min_length=20, max_length=100)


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
    if settings.email_backend == "console" and settings.environment == "production":
        raise RuntimeError("EMAIL_BACKEND=console is not allowed when ENV=production and authentication is enabled.")
    if settings.environment == "production" and not settings.cookie_secure:
        raise RuntimeError("COOKIE_SECURE=true is required when ENV=production and authentication is enabled.")
    if settings.email_backend != "console" and not settings.email_from:
        raise RuntimeError("EMAIL_FROM must be configured for the selected email backend.")
    if settings.email_backend == "brevo" and not settings.brevo_api_key:
        raise RuntimeError("BREVO_API_KEY must be set when EMAIL_BACKEND=brevo.")
    if settings.email_backend == "resend" and not settings.resend_api_key:
        raise RuntimeError("RESEND_API_KEY must be set when EMAIL_BACKEND=resend.")
    if settings.email_backend == "smtp" and not settings.smtp_host:
        raise RuntimeError("SMTP_HOST must be set when EMAIL_BACKEND=smtp.")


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


def _rate_limit(request: Request, email: str | None = None) -> None:
    now = time.monotonic()
    keys = [f"ip:{request.client.host if request.client else 'unknown'}"]
    if email:
        keys.append(f"email:{email}")
    with _attempts_lock:
        for key in keys:
            queue = _attempts[key]
            while queue and now - queue[0] >= 900:
                queue.popleft()
            limit = 30 if key.startswith("ip:") else 20
            if len(queue) >= limit:
                raise HTTPException(status_code=429, detail={"code": "auth_rate_limited", "message": "Too many authentication attempts. Try again later."})
        for key in keys:
            _attempts[key].append(now)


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


def _code_hash(secret: str, challenge_id: str, purpose: str, email: str, code: str) -> str:
    message = f"{challenge_id}:{purpose}:{email}:{code}".encode()
    return hmac.new(secret.encode("utf-8"), message, hashlib.sha256).hexdigest()


def _set_session_cookie(response: Response, token: str, settings: Settings) -> None:
    response.set_cookie(
        "scoutline_session", token, max_age=settings.session_ttl_days * 86400,
        httponly=True, secure=settings.cookie_secure, samesite="lax", path="/",
    )


def _send_code(settings: Settings, email: str, code: str) -> None:
    text = f"Your Scoutline code is {code}. It expires in {settings.otp_ttl_minutes} minutes."
    html_body = f"<p>Your Scoutline code is <strong>{html.escape(code)}</strong>.</p><p>It expires in {settings.otp_ttl_minutes} minutes.</p>"
    backend = settings.email_backend
    try:
        if backend == "console":
            if settings.environment == "production":
                raise RuntimeError("Console email is disabled in production.")
            logger.info("Development verification code: %s", code)
        elif backend == "brevo":
            result = httpx.post(
                "https://api.brevo.com/v3/smtp/email", timeout=10,
                headers={"api-key": settings.brevo_api_key, "accept": "application/json"},
                json={"sender": {"email": settings.email_from}, "to": [{"email": email}],
                      "subject": "Your Scoutline verification code", "textContent": text, "htmlContent": html_body},
            )
            result.raise_for_status()
        elif backend == "resend":
            result = httpx.post(
                "https://api.resend.com/emails", timeout=10,
                headers={"Authorization": f"Bearer {settings.resend_api_key}"},
                json={"from": settings.email_from, "to": [email], "subject": "Your Scoutline verification code",
                      "text": text, "html": html_body},
            )
            result.raise_for_status()
        else:
            message = EmailMessage()
            message["From"] = settings.email_from
            message["To"] = email
            message["Subject"] = "Your Scoutline verification code"
            message.set_content(text)
            message.add_alternative(html_body, subtype="html")
            with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=10) as client:
                client.ehlo()
                if settings.smtp_starttls:
                    client.starttls()
                    client.ehlo()
                if settings.smtp_username:
                    client.login(settings.smtp_username, settings.smtp_password)
                client.send_message(message)
    except Exception as exc:  # noqa: BLE001 - redact provider details before returning the error.
        logger.warning("Verification email delivery failed (%s).", type(exc).__name__)
        raise HTTPException(status_code=502, detail={"code": "email_delivery_failed", "message": "We could not send the verification email. Try again later."}) from None


class AuthService:
    """Synchronous auth operations backed by the optional Mongo collections."""

    def __init__(self, settings: Settings, store: MongoCollections) -> None:
        self.settings = settings
        self.store = store
        self.hasher = _password_hasher()

    def _new_challenge(self, purpose: str, email: str) -> dict[str, Any]:
        now = _utc_now()
        challenge_id = secrets.token_urlsafe(24)
        code = f"{secrets.randbelow(1_000_000):06d}"
        self.store.otp_challenges.insert_one({
            "challenge_id": challenge_id, "purpose": purpose, "email": email,
            "code_hash": _code_hash(self.settings.session_secret, challenge_id, purpose, email, code),
            "attempts": 0, "resends": 0, "last_sent_at": now,
            "expires_at": now + timedelta(minutes=self.settings.otp_ttl_minutes), "used": False,
        })
        _send_code(self.settings, email, code)
        return {"challenge_id": challenge_id}

    def signup(self, body: SignupBody, request: Request) -> dict[str, str]:
        email = _email(str(body.email))
        _rate_limit(request, email)
        current = self.store.users.find_one({"email": email})
        if current and current.get("verified"):
            raise HTTPException(status_code=409, detail={"code": "email_already_registered", "message": "This email already has a verified Scoutline account. Sign in instead."})
        user = {"email": email, "password_hash": self.hasher.hash(body.password), "verified": False, "created_at": _utc_now()}
        self.store.users.update_one({"email": email}, {"$set": user}, upsert=True)
        self.store.otp_challenges.update_many({"email": email, "purpose": "signup", "used": False}, {"$set": {"used": True}})
        return self._new_challenge("signup", email)

    def login(self, body: LoginBody, request: Request) -> dict[str, str]:
        from argon2.exceptions import VerificationError

        email = _email(str(body.email))
        _rate_limit(request, email)
        user = self.store.users.find_one({"email": email, "verified": True})
        stored_hash = user.get("password_hash") if user else _get_dummy_hash(self.hasher)
        try:
            valid = self.hasher.verify(stored_hash, body.password)
        except VerificationError:
            valid = False
        if not user or not valid:
            raise HTTPException(status_code=401, detail={"code": "invalid_credentials", "message": "Email or password is incorrect."})
        return self._new_challenge("login", email)

    def verify(self, body: VerifyBody, response: Response, request: Request) -> dict[str, Any]:
        now = _utc_now()
        rate_challenge = self.store.otp_challenges.find_one({"challenge_id": body.challenge_id})
        _rate_limit(request, rate_challenge.get("email") if rate_challenge else None)
        challenge = self.store.otp_challenges.find_one_and_update(
            {"challenge_id": body.challenge_id, "used": False, "expires_at": {"$gt": now},
             "attempts": {"$lt": self.settings.otp_max_attempts}},
            {"$inc": {"attempts": 1}},
        )
        if not challenge:
            raise HTTPException(status_code=400, detail={"code": "invalid_or_expired_code", "message": "This code is invalid or expired. Request a new code."})
        expected = challenge["code_hash"]
        actual = _code_hash(self.settings.session_secret, body.challenge_id, challenge["purpose"], challenge["email"], body.code)
        if not hmac.compare_digest(expected, actual):
            raise HTTPException(status_code=400, detail={"code": "invalid_or_expired_code", "message": "This code is invalid or expired. Request a new code."})
        claimed = self.store.otp_challenges.update_one(
            {"challenge_id": body.challenge_id, "used": False, "expires_at": {"$gt": now}},
            {"$set": {"used": True}},
        )
        if claimed.modified_count != 1:
            raise HTTPException(status_code=400, detail={"code": "invalid_or_expired_code", "message": "This code is invalid or expired. Request a new code."})
        user = self.store.users.find_one({"email": challenge["email"]})
        if not user:
            raise HTTPException(status_code=400, detail={"code": "invalid_or_expired_code", "message": "This code is invalid or expired. Request a new code."})
        if challenge["purpose"] == "signup":
            self.store.users.update_one({"_id": user["_id"]}, {"$set": {"verified": True}})
            user["verified"] = True
        if not user.get("verified"):
            raise HTTPException(status_code=400, detail={"code": "invalid_or_expired_code", "message": "This code is invalid or expired. Request a new code."})
        owner_id = str(user["_id"])
        token = secrets.token_urlsafe(32)
        self.store.sessions.insert_one({
            "token_hash": _digest_token(token), "owner_id": owner_id, "owner_type": "user",
            "expires_at": now + timedelta(days=self.settings.session_ttl_days),
        })
        _set_session_cookie(response, token, self.settings)
        return {"user": {"id": owner_id, "email": user["email"], "verified": True}}

    def resend(self, body: ChallengeBody, request: Request) -> dict[str, str]:
        now = _utc_now()
        challenge = self.store.otp_challenges.find_one({"challenge_id": body.challenge_id, "used": False, "expires_at": {"$gt": now}})
        if not challenge:
            raise HTTPException(status_code=400, detail={"code": "invalid_or_expired_challenge", "message": "This code request is invalid or expired."})
        _rate_limit(request, challenge["email"])
        last_sent_at = challenge["last_sent_at"]
        if last_sent_at.tzinfo is None:
            last_sent_at = last_sent_at.replace(tzinfo=UTC)
        if (now - last_sent_at).total_seconds() < 30:
            raise HTTPException(status_code=429, detail={"code": "resend_cooldown", "message": "Wait 30 seconds before requesting another code."})
        if challenge["resends"] >= 3:
            raise HTTPException(status_code=429, detail={"code": "resend_limit", "message": "The resend limit was reached. Start again to request a new code."})
        code = f"{secrets.randbelow(1_000_000):06d}"
        updated = self.store.otp_challenges.update_one(
            {"challenge_id": body.challenge_id, "used": False, "resends": challenge["resends"], "last_sent_at": challenge["last_sent_at"]},
            {"$set": {"code_hash": _code_hash(self.settings.session_secret, body.challenge_id, challenge["purpose"], challenge["email"], code), "last_sent_at": now}, "$inc": {"resends": 1}},
        )
        if updated.modified_count != 1:
            raise HTTPException(status_code=429, detail={"code": "resend_cooldown", "message": "Wait 30 seconds before requesting another code."})
        _send_code(self.settings, challenge["email"], code)
        return {"sent": "true"}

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

                user_doc = self.store.users.find_one({"_id": ObjectId(session["owner_id"]), "verified": True})
            except (InvalidId, TypeError, ValueError):
                user_doc = None
            if not user_doc:
                return None
            email = user_doc["email"]
            user = {"id": session["owner_id"], "email": email, "verified": True}
        return Principal(owner_id=session["owner_id"], owner_type=session["owner_type"], email=email, user=user)


def register_auth_routes(api: Any, settings_provider, store_provider) -> None:
    """Add the documented auth endpoints to an existing FastAPI application."""
    router = APIRouter(prefix="/api/auth", tags=["auth"])

    def service(request: Request) -> AuthService:
        return AuthService(settings_provider(), store_provider(request))

    @router.post("/signup", status_code=202)
    def signup(body: SignupBody, request: Request):
        check_csrf(request)
        return service(request).signup(body, request)

    @router.post("/login", status_code=202)
    def login(body: LoginBody, request: Request):
        check_csrf(request)
        return service(request).login(body, request)

    @router.post("/verify")
    def verify(body: VerifyBody, request: Request, response: Response):
        check_csrf(request)
        return service(request).verify(body, response, request)

    @router.post("/resend")
    def resend(body: ChallengeBody, request: Request):
        check_csrf(request)
        return service(request).resend(body, request)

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
