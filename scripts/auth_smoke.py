"""Check Mongo-backed auth and replay behavior without calling paid APIs."""

from __future__ import annotations

import os
import secrets
import sys
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from dotenv import load_dotenv
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
load_dotenv(ROOT / ".env", override=False)


def main() -> int:
    if not os.getenv("MONGODB_URI", "").strip() or not os.getenv("SESSION_SECRET", "").strip():
        print("Set MONGODB_URI and SESSION_SECRET in .env before running this check.")
        return 2

    os.environ.update({
        "AUTH_MODE": "guest", "ENV": "development", "COOKIE_SECURE": "false",
        "CHECKPOINT_BACKEND": "sqlite", "DEMO_REPLAY": "true",
    })
    import scoutline.app as app_module

    app_module._graph.cache_clear()
    email = f"scoutline-smoke-{uuid4().hex}@example.com"
    password = secrets.token_urlsafe(24)

    created_user_id: str | None = None
    guest_id: str | None = None
    replay_id: str | None = None
    origin = {"Origin": "http://testserver"}
    with TestClient(app_module.create_app()) as client:
        try:
            signup = client.post("/api/auth/signup", headers=origin, json={"email": email, "password": password})
            if signup.status_code != 201:
                print(f"Signup stopped with HTTP {signup.status_code}.")
                return 1
            created_user_id = signup.json()["user"]["id"]
            me = client.get("/api/auth/me")
            if me.status_code != 200 or me.json().get("user", {}).get("email") != email:
                print("Signup session check failed.")
                return 1
            print("PASS signup and /me session")

            replay = client.post("/api/replay", headers=origin, json={})
            if replay.status_code != 202:
                print(f"Replay start failed with HTTP {replay.status_code}.")
                return 1
            replay_id = replay.json()["thread_id"]
            history = client.get("/api/me/runs")
            if history.status_code != 200 or not any(row["thread_id"] == replay_id for row in history.json()["runs"]):
                print("Replay run did not appear in owner history.")
                return 1
            print("PASS replay creation and owner history")

            logged_out = client.post("/api/auth/logout", headers=origin, json={})
            if logged_out.status_code != 200 or client.get("/api/auth/me").json().get("user") is not None:
                print("Logout check failed.")
                return 1
            login = client.post("/api/auth/login", headers=origin, json={"email": email, "password": password})
            if login.status_code != 200 or client.get("/api/auth/me").json().get("user", {}).get("email") != email:
                print("Login check failed.")
                return 1
            print("PASS logout and password login")

            guest = client.post("/api/auth/guest", headers=origin, json={})
            if guest.status_code != 200:
                print(f"Guest creation failed with HTTP {guest.status_code}.")
                return 1
            guest_id = guest.json()["guest_id"]
            store = client.app.state.auth_store
            day = datetime.now(UTC).date().isoformat()
            store.usage.update_one(
                {"owner_id": guest_id, "day": day},
                {"$set": {"runs": int(os.getenv("GUEST_RUNS_PER_DAY", "2"))}}, upsert=True,
            )
            quota = client.post("/api/runs", headers=origin, json={"request": "quota smoke; must not start"})
            if quota.status_code != 429 or quota.json().get("code") != "quota_exceeded":
                print(f"Quota check returned HTTP {quota.status_code}, expected 429.")
                return 1
            print("PASS guest session and quota rejection")

            hidden = client.get(f"/api/runs/{replay_id}")
            if hidden.status_code != 404:
                print(f"Ownership check returned HTTP {hidden.status_code}, expected 404.")
                return 1
            print("PASS cross-owner run access returns 404")
            return 0
        finally:
            store = getattr(client.app.state, "auth_store", None)
            if store is not None:
                user_doc = store.users.find_one({"email": email})
                cleanup_user_id = created_user_id or (str(user_doc["_id"]) if user_doc else None)
                if cleanup_user_id:
                    from bson import ObjectId

                    store.sessions.delete_many({"owner_id": cleanup_user_id})
                    store.users.delete_one({"_id": ObjectId(cleanup_user_id)})
                    store.runs_index.delete_many({"owner_id": cleanup_user_id})
                    store.usage.delete_many({"owner_id": cleanup_user_id})
                if guest_id:
                    store.sessions.delete_many({"owner_id": guest_id})
                    store.usage.delete_many({"owner_id": guest_id})
            if replay_id:
                app_module._replay_runs.pop(replay_id, None)


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except KeyboardInterrupt:
        print("Auth smoke check stopped by user.")
        raise SystemExit(130)
    except Exception as exc:  # noqa: BLE001 - provider/database exception text can contain credentials.
        print(f"Auth smoke check failed safely ({type(exc).__name__}).")
        raise SystemExit(1) from None
