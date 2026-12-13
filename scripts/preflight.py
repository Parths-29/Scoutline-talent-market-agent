"""Check configured providers and local persistence before a live demonstration."""

from __future__ import annotations

import sys
import tempfile
from pathlib import Path
from time import perf_counter

from dotenv import load_dotenv
from langchain_core.messages import HumanMessage

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
load_dotenv(ROOT / ".env", override=False)

from scoutline.config import load_settings
from scoutline.llm import get_llm
from scoutline.tools.jobs_api import AdzunaAdapter


def main() -> int:
    settings = load_settings(env_file=ROOT / ".env")
    checks: list[tuple[str, bool, str]] = []
    checks.append(("Gemini primary key", bool(settings.gemini_api_key), "Configured" if settings.gemini_api_key else "Set GEMINI_API_KEY locally."))
    checks.append(("Gemini fallback model", bool(settings.gemini_fallback_model), "Configured" if settings.gemini_fallback_model else "Set GEMINI_FALLBACK_MODEL."))
    for label, role in (("Gemini primary call", "primary"), ("Gemini fallback call", "fallback")):
        started = perf_counter()
        try:
            reply = get_llm(role, settings=settings, temperature=0).invoke([HumanMessage(content="Reply with OK only.")])
            checks.append((label, True, f"OK in {perf_counter() - started:.2f}s; response length {len(str(reply.content))} characters"))
        except Exception as exc:  # noqa: BLE001 - the preflight reports service failures and continues.
            detail = " ".join(str(exc).split())[:180]
            for key in (settings.gemini_api_key, settings.adzuna_app_id, settings.adzuna_app_key, settings.jooble_api_key):
                if key:
                    detail = detail.replace(key, "[REDACTED]")
            checks.append((label, False, f"{type(exc).__name__}: {detail}"))
    adapter = AdzunaAdapter(settings.adzuna_app_id, settings.adzuna_app_key)
    for location, country in (("Bengaluru", "in"), ("Austin, Texas", "us")):
        try:
            rows = adapter.search("data analyst" if country == "in" else "software engineer", location, country, 1, 1, 30)
            checks.append((f"Adzuna {country.upper()}", True, f"Returned {len(rows)} posting(s)"))
        except Exception as exc:  # noqa: BLE001 - check both markets even when one fails.
            checks.append((f"Adzuna {country.upper()}", False, f"{type(exc).__name__}: {str(exc)[:180]}"))
    for path in (settings.checkpoint_db_path, settings.store_db_path):
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile(dir=path.parent, prefix=".scoutline-preflight-", delete=True):
                pass
            checks.append((f"SQLite path {path}", True, "Parent directory is writable"))
        except OSError as exc:
            checks.append((f"SQLite path {path}", False, f"{exc}; choose a writable CHECKPOINT_DB_PATH / STORE_DB_PATH"))
    print("Scoutline preflight (credentials are never printed):")
    for label, passed, detail in checks:
        print(f"{'PASS' if passed else 'FAIL'}  {label}: {detail}")
    return 0 if all(passed for _, passed, _ in checks) else 1


if __name__ == "__main__":
    raise SystemExit(main())
