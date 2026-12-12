"""Mongo-backed optional auth tests using only mongomock."""

from __future__ import annotations

import builtins
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import mongomock
import pytest
from fastapi.testclient import TestClient

from scoutline.auth import reserve_usage
from scoutline.config import load_settings
from scoutline.db import MongoCollections as DatabaseCollections

ORIGIN = {"Origin": "http://testserver"}


@pytest.fixture(autouse=True)
def clear_auth_limits(monkeypatch):
    from scoutline import auth

    auth._attempts.clear()
    monkeypatch.setattr(auth, "_dummy_hash", None)


def _settings(mode: str = "required", **updates):
    values = {
        "auth_mode": mode,
        "mongodb_uri": "mongodb://fake.invalid",
        "mongodb_db": "scoutline_test",
        "session_secret": "test-session-secret-that-is-longer-than-32-bytes",
        "email_backend": "console",
        "environment": "development",
    }
    values.update(updates)
    return replace(load_settings(env_file=None), **values)


def _app(monkeypatch, mode: str = "required", **updates):
    import scoutline.app as app_module

    database = mongomock.MongoClient()[f"auth-{mode}-{id(monkeypatch)}"]
    store = DatabaseCollections(database)
    settings = _settings(mode, **updates)
    monkeypatch.setattr("scoutline.auth._send_code", lambda _s, email, code: _codes.__setitem__(email, code))
    _codes.clear()
    app = app_module.create_app(
        settings_provider=lambda: settings,
        auth_store_factory=lambda: store,
        graph_factory=lambda: SimpleNamespace(
            get_state=lambda _config: SimpleNamespace(values={"telemetry": []}, next=("pending",), tasks=[])
        ),
    )
    return app, store, settings


_codes: dict[str, str] = {}


def _signup(client: TestClient, email: str) -> str:
    response = client.post("/api/auth/signup", headers=ORIGIN, json={"email": email, "password": "a-long-test-password"})
    assert response.status_code == 202, response.text
    return response.json()["challenge_id"]


def _verify(client: TestClient, challenge_id: str, email: str):
    response = client.post(
        "/api/auth/verify", headers=ORIGIN,
        json={"challenge_id": challenge_id, "code": _codes[email]},
    )
    return response


def test_signup_verify_session_and_me(monkeypatch):
    app, store, _settings_value = _app(monkeypatch)
    with TestClient(app) as client:
        challenge = _signup(client, "Analyst@Example.com")
        assert store.users.find_one({"email": "analyst@example.com"})["verified"] is False
        verified = _verify(client, challenge, "analyst@example.com")
        assert verified.status_code == 200
        assert verified.json()["user"]["email"] == "analyst@example.com"
        cookie = verified.headers["set-cookie"]
        assert "HttpOnly" in cookie and "SameSite=lax" in cookie and "Path=/" in cookie
        assert "scoutline_session" in cookie
        session = store.sessions.find_one({})
        assert len(session["token_hash"]) == 64
        assert session["token_hash"] not in cookie
        me = client.get("/api/auth/me")
        assert me.status_code == 200
        assert me.json()["user"]["verified"] is True
        assert me.json()["quota"]["limit"] == 10
        assert store.users.find_one({"email": "analyst@example.com"})["verified"] is True
        assert _verify(client, challenge, "analyst@example.com").status_code == 400


def test_login_unknown_and_wrong_password_share_generic_401(monkeypatch):
    app, store, _settings_value = _app(monkeypatch)
    from scoutline.auth import _password_hasher

    with TestClient(app) as client:
        challenge = _signup(client, "known@example.com")
        _verify(client, challenge, "known@example.com")
        user = store.users.find_one({"email": "known@example.com"})
        user["password_hash"] = _password_hasher().hash("correct-password")
        store.users.replace_one({"_id": user["_id"]}, user)
        wrong = client.post("/api/auth/login", headers=ORIGIN, json={"email": "known@example.com", "password": "incorrect"})
        unknown = client.post("/api/auth/login", headers=ORIGIN, json={"email": "missing@example.com", "password": "incorrect"})
        assert wrong.status_code == unknown.status_code == 401
        assert wrong.json() == unknown.json() == {"code": "invalid_credentials", "message": "Email or password is incorrect."}


def test_login_code_and_secure_cookie_flag(monkeypatch):
    app, _store, _settings_value = _app(monkeypatch, cookie_secure=True)
    with TestClient(app) as client:
        challenge = _signup(client, "secure@example.com")
        assert _verify(client, challenge, "secure@example.com").status_code == 200
        login = client.post(
            "/api/auth/login", headers=ORIGIN,
            json={"email": "secure@example.com", "password": "a-long-test-password"},
        )
        assert login.status_code == 202
        verified = _verify(client, login.json()["challenge_id"], "secure@example.com")
        assert verified.status_code == 200
        cookie = verified.headers["set-cookie"]
        assert "HttpOnly" in cookie and "SameSite=lax" in cookie and "Secure" in cookie


def test_otp_expiry_and_attempt_limit(monkeypatch):
    app, store, _settings_value = _app(monkeypatch)
    with TestClient(app) as client:
        expired_id = _signup(client, "expired@example.com")
        store.otp_challenges.update_one({"challenge_id": expired_id}, {"$set": {"expires_at": datetime.now(UTC) - timedelta(seconds=1)}})
        expired = client.post("/api/auth/verify", headers=ORIGIN, json={"challenge_id": expired_id, "code": _codes["expired@example.com"]})
        assert expired.status_code == 400

        challenge = _signup(client, "limited@example.com")
        for _ in range(5):
            response = client.post("/api/auth/verify", headers=ORIGIN, json={"challenge_id": challenge, "code": "000000"})
            assert response.status_code == 400
        from scoutline import auth
        auth._attempts["email:limited@example.com"].clear()
        correct_after_limit = client.post("/api/auth/verify", headers=ORIGIN, json={"challenge_id": challenge, "code": _codes["limited@example.com"]})
        assert correct_after_limit.status_code == 400
        assert store.otp_challenges.find_one({"challenge_id": challenge})["attempts"] == 5


def test_resend_cooldown_and_csrf_origin(monkeypatch):
    app, _store, _settings_value = _app(monkeypatch)
    with TestClient(app) as client:
        challenge = _signup(client, "resend@example.com")
        blocked = client.post("/api/auth/resend", headers=ORIGIN, json={"challenge_id": challenge})
        assert blocked.status_code == 429
        wrong_origin = client.post(
            "/api/auth/signup", headers={"Origin": "https://evil.example"},
            json={"email": "csrf@example.com", "password": "a-long-test-password"},
        )
        absent_origin = client.post("/api/auth/guest", json={})
        assert wrong_origin.status_code == absent_origin.status_code == 403


def test_resend_limit(monkeypatch):
    app, store, _settings_value = _app(monkeypatch)
    with TestClient(app) as client:
        challenge = _signup(client, "resend-limit@example.com")
        for _ in range(3):
            store.otp_challenges.update_one(
                {"challenge_id": challenge},
                {"$set": {"last_sent_at": datetime.now(UTC) - timedelta(seconds=31)}},
            )
            response = client.post("/api/auth/resend", headers=ORIGIN, json={"challenge_id": challenge})
            assert response.status_code == 200
        store.otp_challenges.update_one(
            {"challenge_id": challenge},
            {"$set": {"last_sent_at": datetime.now(UTC) - timedelta(seconds=31)}},
        )
        limited = client.post("/api/auth/resend", headers=ORIGIN, json={"challenge_id": challenge})
        assert limited.status_code == 429
        assert limited.json()["code"] == "resend_limit"


def test_guest_session_quota_and_owner_isolation(monkeypatch):
    app, store, _settings_value = _app(monkeypatch, "guest")
    with TestClient(app) as client:
        guest = client.post("/api/auth/guest", headers=ORIGIN, json={})
        assert guest.status_code == 200
        guest_id = guest.json()["guest_id"]
        guest_token = client.cookies.get("scoutline_session")
        assert client.get("/api/auth/me").json()["quota"]["limit"] == 2
        client.cookies.clear()
        assert client.get("/api/runs/private-thread").status_code == 401

        owner_a = "owner-a"
        owner_b = "owner-b"
        store.sessions.insert_one({"token_hash": "a" * 64, "owner_id": owner_a, "owner_type": "guest", "expires_at": datetime.now(UTC) + timedelta(days=1)})
        store.sessions.insert_one({"token_hash": "b" * 64, "owner_id": owner_b, "owner_type": "guest", "expires_at": datetime.now(UTC) + timedelta(days=1)})
        store.runs_index.insert_one({"thread_id": "owned-by-a", "owner_id": owner_a, "owner_type": "guest", "created_at": datetime.now(UTC), "status": "running"})
        client.cookies.set("scoutline_session", "a-token")
        from scoutline.auth import _digest_token
        store.sessions.update_one({"owner_id": owner_a}, {"$set": {"token_hash": _digest_token("a-token")}})
        assert client.get("/api/runs/owned-by-a").status_code == 200
        client.cookies.set("scoutline_session", "b-token")
        store.sessions.update_one({"owner_id": owner_b}, {"$set": {"token_hash": _digest_token("b-token")}})
        assert client.get("/api/runs/owned-by-a").status_code == 404

        client.cookies.set("scoutline_session", guest_token)
        assert reserve_usage(store, guest_id, 2, 10)[0]
        assert reserve_usage(store, guest_id, 2, 10)[0]
        denied = client.post("/api/runs", headers=ORIGIN, json={"request": "Analyst, Austin"})
        assert denied.status_code == 429
        assert denied.json()["code"] == "quota_exceeded"


def test_global_daily_quota_is_atomic(monkeypatch):
    _app_value, store, _settings_value = _app(monkeypatch, "guest")
    assert reserve_usage(store, "guest-a", 10, 2)[0]
    assert reserve_usage(store, "guest-b", 10, 2)[0]
    denied = reserve_usage(store, "guest-c", 10, 2)
    assert denied == (False, "global", 2)
    assert store.get_usage("__scoutline_global_runs__") == 2


def test_run_kill_switch_and_production_guard(monkeypatch):
    import scoutline.app as app_module
    from scoutline.auth import validate_auth_settings

    disabled_app = app_module.create_app(settings_provider=lambda: _settings("off", runs_enabled=False))
    with TestClient(disabled_app) as client:
        response = client.post("/api/runs", json={"request": "Analyst, Austin"})
        assert response.status_code == 503
        assert response.json()["code"] == "runs_disabled"
        assert "X-Content-Type-Options" in client.get("/health").headers
    with pytest.raises(RuntimeError, match="MONGODB_URI"):
        validate_auth_settings(_settings("required", environment="production", session_secret="", mongodb_uri=""))
    with pytest.raises(RuntimeError, match="SESSION_SECRET"):
        validate_auth_settings(_settings("required", environment="production", session_secret="short"))
    with pytest.raises(RuntimeError, match="EMAIL_BACKEND=console"):
        validate_auth_settings(_settings("required", environment="production", cookie_secure=True))


def test_auth_off_does_not_import_mongo(monkeypatch):
    import scoutline.app as app_module

    original_import = builtins.__import__

    def guarded_import(name, *args, **kwargs):
        if name == "pymongo" or name.startswith("langgraph.checkpoint.mongodb"):
            raise AssertionError("optional MongoDB module imported while disabled")
        return original_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", guarded_import)
    app = app_module.create_app(settings_provider=lambda: _settings("off", mongodb_uri="", checkpoint_backend="sqlite"))
    with TestClient(app) as client:
        result = client.get("/api/auth/me")
        assert result.json()["mode"] == "off"


def test_checkpointer_factory_selects_sqlite_and_mongo(monkeypatch, tmp_path):
    from langgraph.checkpoint.sqlite import SqliteSaver

    from scoutline import db
    from scoutline.graph import create_checkpointer

    sqlite_settings = _settings("off", checkpoint_backend="sqlite", checkpoint_db_path=tmp_path / "checkpoints.db")
    sqlite_saver = create_checkpointer(sqlite_settings)
    assert isinstance(sqlite_saver, SqliteSaver)
    sqlite_saver.conn.close()

    mongodb = pytest.importorskip("langgraph.checkpoint.mongodb")
    MongoDBSaver = mongodb.MongoDBSaver
    mongo_client = mongomock.MongoClient()
    monkeypatch.setattr(db, "get_mongo_client", lambda _uri: mongo_client)
    mongo_settings = _settings("off", checkpoint_backend="mongo")
    mongo_saver = create_checkpointer(mongo_settings)
    assert isinstance(mongo_saver, MongoDBSaver)


def test_mongodb_checkpoint_survives_graph_recreation(monkeypatch):
    from langgraph.graph import END, START, StateGraph
    from langgraph.types import Command, interrupt
    from mongomock.collection import BulkOperationBuilder

    from scoutline import db

    mongodb = pytest.importorskip("langgraph.checkpoint.mongodb")
    MongoDBSaver = mongodb.MongoDBSaver
    # PyMongo 4.18 adds sort= to UpdateOne's internal bulk call; mongomock 4.3
    # does not use that option and has not added the keyword yet.
    add_update = BulkOperationBuilder.add_update

    def mongomock_update(self, *args, sort=None, **kwargs):
        return add_update(self, *args, **kwargs)

    monkeypatch.setattr(BulkOperationBuilder, "add_update", mongomock_update)

    client = mongomock.MongoClient()
    monkeypatch.setattr(db, "get_mongo_client", lambda _uri: client)
    settings = _settings("off", checkpoint_backend="mongo")

    def pause_node(_state):
        answer = interrupt({"question": "continue?"})
        return {"answer": answer}

    builder = StateGraph(dict)
    builder.add_node("pause", pause_node)
    builder.add_edge(START, "pause")
    builder.add_edge("pause", END)
    first = builder.compile(checkpointer=MongoDBSaver(client, db_name=settings.mongodb_db))
    config = {"configurable": {"thread_id": "pause-restart-test"}}
    first.invoke({}, config)
    assert first.get_state(config).next == ("pause",)

    restarted = builder.compile(checkpointer=MongoDBSaver(client, db_name=settings.mongodb_db))
    assert restarted.get_state(config).next == ("pause",)
    result = restarted.invoke(Command(resume="confirmed"), config)
    assert result["answer"] == "confirmed"
