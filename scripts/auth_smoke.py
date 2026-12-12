"""Interactive Atlas-backed auth and live-run smoke check (never prints secrets)."""

from __future__ import annotations

import getpass
import logging
import os
import sys
import time
from pathlib import Path

from dotenv import load_dotenv
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
load_dotenv(ROOT / ".env", override=False)


def main() -> int:
    required = ("MONGODB_URI", "SESSION_SECRET", "GEMINI_API_KEY", "ADZUNA_APP_ID", "ADZUNA_APP_KEY")
    missing = [name for name in required if not os.getenv(name, "").strip()]
    if missing:
        print("Set these variables in .env before running the live smoke check: " + ", ".join(missing))
        return 2

    # Exercise Atlas for auth and checkpoints, while retaining local-only console OTP delivery.
    os.environ.update({
        "AUTH_MODE": "required",
        "ENV": "development",
        "EMAIL_BACKEND": "console",
        "CHECKPOINT_BACKEND": "mongo",
        "COOKIE_SECURE": "false",
    })
    logging.basicConfig(level=logging.INFO, format="%(message)s")

    import scoutline.app as app_module

    app_module._graph.cache_clear()
    client_context = TestClient(app_module.create_app())
    origin = {"Origin": "http://testserver"}
    email = input("Test account email: ").strip()
    password = getpass.getpass("Test account password (hidden): ")
    request_text = input("Search request [Engineer, Texas]: ").strip() or "Engineer, Texas"

    with client_context as client:
        signup = client.post(
            "/api/auth/signup", headers=origin,
            json={"email": email, "password": password},
        )
        if signup.status_code != 202:
            print(f"Signup stopped with HTTP {signup.status_code}; check the response and account state.")
            return 1
        challenge_id = signup.json()["challenge_id"]
        code = input("Enter the 6-digit development code printed above: ").strip()
        verified = client.post(
            "/api/auth/verify", headers=origin,
            json={"challenge_id": challenge_id, "code": code},
        )
        if verified.status_code != 200:
            print(f"Verification stopped with HTTP {verified.status_code}.")
            return 1
        print("Email-code verification passed.")

        started = client.post("/api/runs", headers=origin, json={"request": request_text})
        if started.status_code != 202:
            print(f"Run start stopped with HTTP {started.status_code}.")
            return 1
        thread_id = started.json()["thread_id"]
        deadline = time.monotonic() + 300
        last_progress = None

        while time.monotonic() < deadline:
            state = client.get(f"/api/runs/{thread_id}")
            if state.status_code != 200:
                print(f"Run polling stopped with HTTP {state.status_code}.")
                return 1
            data = state.json()
            progress = [(item["node"], item["status"]) for item in data.get("progress", [])]
            if progress != last_progress:
                current = ", ".join(f"{name}: {status}" for name, status in progress if status != "pending")
                print("Progress: " + (current or "starting"))
                last_progress = progress
            if data["status"] == "paused":
                pause = data.get("interrupt", {})
                if pause.get("type") == "clarification":
                    answers = [input(f"{question}\nAnswer: ").strip() for question in pause.get("questions", [])]
                    resumed = client.post(
                        f"/api/runs/{thread_id}/resume", headers=origin,
                        json={"value": answers},
                    )
                elif pause.get("type") == "plan_approval":
                    print("Review the proposed plan shown below:")
                    print(pause.get("plan", {}))
                    decision = input("Type approve to continue: ").strip().casefold()
                    if decision != "approve":
                        print("Smoke run stopped before plan approval.")
                        return 1
                    resumed = client.post(
                        f"/api/runs/{thread_id}/resume", headers=origin,
                        json={"value": "approve"},
                    )
                else:
                    print("Run paused with an unrecognized interaction.")
                    return 1
                if resumed.status_code != 200:
                    print(f"Resume stopped with HTTP {resumed.status_code}.")
                    return 1
                time.sleep(0.5)
                continue
            if data["status"] == "error":
                print("The live run ended in an error; inspect the safe error message in the local app.")
                return 1
            if data["status"] == "done":
                break
            time.sleep(1)
        else:
            print("The live run exceeded the five-minute smoke-check window.")
            return 1

        history = client.get("/api/me/runs")
        if history.status_code != 200:
            print(f"Run history stopped with HTTP {history.status_code}.")
            return 1
        print(f"Live run completed; owner history contains {len(history.json().get('runs', []))} run(s).")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except KeyboardInterrupt:
        print("Live smoke check stopped by user.")
        raise SystemExit(130)
