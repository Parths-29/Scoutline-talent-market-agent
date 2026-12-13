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

    auth._auth_requests.clear()
    auth._login_failures.clear()
    auth._signup_counts.clear()
    monkeypatch.setattr(auth, "_dummy_hash", None)


def _settings(mode: str = "required", **updates):
    values = {
        "auth_mode": mode,
        "mongodb_uri": "mongodb://fake.invalid",
        "mongodb_db": "scoutline_test",
        "session_secret": "test-session-secret-that-is-longer-than-32-bytes",
        "environment": "development",
    }
    values.update(updates)
    return replace(load_settings(env_file=None), **values)


def _app(monkeypatch, mode: str = "required", **updates):
    import scoutline.app as app_module

    database = mongomock.MongoClient()[f"auth-{mode}-{id(monkeypatch)}"]
    store = DatabaseCollections(database)
    store.create_indexes()
    settings = _settings(mode, **updates)
    app = app_module.create_app(
        settings_provider=lambda: settings,
        auth_store_factory=lambda: store,
        graph_factory=lambda: SimpleNamespace(
            get_state=lambda _config: SimpleNamespace(values={"telemetry": []}, next=("pending",), tasks=[])
        ),
    )
    return app, store, settings


def _signup(client: TestClient, email: str, password: str = "a-long-test-password"):
    return client.post("/api/auth/signup", headers=ORIGIN, json={"email": email, "password": password})


def _login(client: TestClient, email: str, password: str):
    return client.post("/api/auth/login", headers=ORIGIN, json={"email": email, "password": password})


def test_signup_creates_session_and_me(monkeypatch):
    app, store, _settings_value = _app(monkeypatch)
    with TestClient(app) as client:
        created = _signup(client, "Analyst@Example.com")
        assert created.status_code == 201
        assert created.json()["user"]["email"] == "analyst@example.com"
        assert set(created.json()["user"]) == {"id", "email"}
        cookie = created.headers["set-cookie"]
        assert "HttpOnly" in cookie and "SameSite=lax" in cookie and "Path=/" in cookie
        session = store.sessions.find_one({})
        assert len(session["token_hash"]) == 64
        assert session["token_hash"] not in cookie
        assert store.users.find_one({"email": "analyst@example.com"})["password_hash"]
        me = client.get("/api/auth/me")
        assert me.status_code == 200
        assert me.json()["user"]["email"] == "analyst@example.com"
        assert me.json()["quota"]["limit"] == 10
        assert client.get("/api/auth/me").json()["mode"] == "required"


def test_signup_duplicate_email_conflict(monkeypatch):
    app, _store, _settings_value = _app(monkeypatch)
    with TestClient(app) as client:
        assert _signup(client, "same@example.com").status_code == 201
        duplicate = _signup(client, "SAME@example.com")
        assert duplicate.status_code == 409
        assert duplicate.json()["code"] == "email_already_registered"
        assert "already exists" in duplicate.json()["message"]


def test_login_unknown_and_wrong_password_share_generic_401(monkeypatch):
    app, _store, _settings_value = _app(monkeypatch)
    with TestClient(app) as client:
        assert _signup(client, "known@example.com").status_code == 201
        wrong = _login(client, "known@example.com", "incorrect-password")
        unknown = _login(client, "missing@example.com", "incorrect-password")
        assert wrong.status_code == unknown.status_code == 401
        assert wrong.json() == unknown.json() == {
            "code": "invalid_credentials", "message": "Email or password is wrong",
        }
        success = _login(client, "known@example.com", "a-long-test-password")
        assert success.status_code == 200
        assert success.json()["user"]["email"] == "known@example.com"
        assert "HttpOnly" in success.headers["set-cookie"]


def test_login_failure_lockout_is_per_ip_and_email(monkeypatch):
    app, _store, _settings_value = _app(monkeypatch)
    with TestClient(app) as client:
        assert _signup(client, "lockout@example.com").status_code == 201
        for _ in range(4):
            response = _login(client, "lockout@example.com", "wrong-password")
            assert response.status_code == 401
        locked = _login(client, "lockout@example.com", "wrong-password")
        assert locked.status_code == 429
        assert locked.json()["code"] == "login_rate_limited"
        assert int(locked.headers["retry-after"]) > 0
        assert _login(client, "another@example.com", "wrong-password").status_code == 429


def test_signup_limit_is_per_ip_per_day(monkeypatch):
    app, _store, _settings_value = _app(monkeypatch, signups_per_ip_per_day=2)
    with TestClient(app) as client:
        assert _signup(client, "first@example.com").status_code == 201
        assert _signup(client, "second@example.com").status_code == 201
        limited = _signup(client, "third@example.com")
        assert limited.status_code == 429
        assert limited.json()["code"] == "signup_rate_limited"
        assert int(limited.headers["retry-after"]) > 0


def test_session_cookie_secure_flag_and_logout(monkeypatch):
    app, store, _settings_value = _app(monkeypatch, cookie_secure=True)
    with TestClient(app, base_url="https://testserver") as client:
        created = _signup(client, "secure@example.com")
        assert created.status_code == 201
        cookie = created.headers["set-cookie"]
        assert "HttpOnly" in cookie and "SameSite=lax" in cookie and "Secure" in cookie
        assert client.get("/api/auth/me").json()["user"]["email"] == "secure@example.com"
        result = client.post("/api/auth/logout", headers=ORIGIN, json={})
        assert result.status_code == 200
        assert result.json() == {"ok": True}
        assert client.get("/api/auth/me").json()["user"] is None
        assert store.sessions.count_documents({}) == 0


def test_csrf_origin_and_content_type(monkeypatch):
    app, _store, _settings_value = _app(monkeypatch)
    with TestClient(app) as client:
        wrong_origin = client.post(
            "/api/auth/signup", headers={"Origin": "https://evil.example"},
            json={"email": "csrf@example.com", "password": "a-long-test-password"},
        )
        absent_origin = client.post("/api/auth/guest", json={})
        wrong_type = client.post(
            "/api/auth/signup", headers={"Origin": "http://testserver", "Content-Type": "text/plain"},
            content='{"email":"csrf@example.com","password":"a-long-test-password"}',
        )
        assert wrong_origin.status_code == absent_origin.status_code == wrong_type.status_code == 403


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
        from scoutline.auth import _digest_token
        client.cookies.set("scoutline_session", "a-token")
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
    with pytest.raises(RuntimeError, match="COOKIE_SECURE"):
        validate_auth_settings(_settings("required", environment="production", cookie_secure=False))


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
