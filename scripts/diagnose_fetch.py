"""Probe Adzuna paging and location/date behavior without exposing credentials.

Run with ``python scripts/diagnose_fetch.py`` from the repository root. The
probe stores only aggregate counts and page sizes; it does not save job records.
"""

from __future__ import annotations

import json
import os
import random
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
load_dotenv(ROOT / ".env", override=False)

API_ROOT = "https://api.adzuna.com/v1/api/jobs"
RESULTS_PER_PAGE = 50
MAX_PAGES = 3
MAX_HTTP_CALLS = 100
PAUSE_BETWEEN_CALLS = 0.12
AGES: tuple[int | None, ...] = (7, 30, 60, None)
SEARCHES = (
    ("data analyst", "Bangalore", "in"),
    ("data analyst", "Bengaluru", "in"),
    ("data analyst", "Bangalore, Karnataka", "in"),
    ("data analyst", "Karnataka", "in"),
    ("software engineer", "Austin, Texas", "us"),
    ("software engineer", "Texas", "us"),
)


@dataclass
class ProbeResult:
    query: str
    location: str
    country: str
    age: int | None
    total: int | None
    page_sizes: list[int]
    stop_reason: str


def _safe_parameters(params: dict[str, Any]) -> dict[str, Any]:
    """Show request parameters while redacting both Adzuna credentials."""
    return {key: "[REDACTED]" if key in {"app_id", "app_key"} else value for key, value in params.items()}


def probe() -> list[ProbeResult]:
    """Fetch one matrix of bounded page probes and print request-level evidence."""
    app_id, app_key = os.getenv("ADZUNA_APP_ID", ""), os.getenv("ADZUNA_APP_KEY", "")
    if not app_id or not app_key:
        raise SystemExit("Set ADZUNA_APP_ID and ADZUNA_APP_KEY in .env before probing.")

    results: list[ProbeResult] = []
    calls = 0
    with httpx.Client(timeout=httpx.Timeout(20)) as client:
        for query, location, country in SEARCHES:
            for age in AGES:
                counts: list[int] = []
                total: int | None = None
                stopped = "page limit reached"
                for page in range(1, MAX_PAGES + 1):
                    if calls >= MAX_HTTP_CALLS:
                        stopped = f"diagnostic HTTP call cap ({MAX_HTTP_CALLS}) reached"
                        break
                    params: dict[str, Any] = {
                        "app_id": app_id,
                        "app_key": app_key,
                        "what": query,
                        "where": location,
                        "results_per_page": RESULTS_PER_PAGE,
                        "content-type": "application/json",
                    }
                    if age is not None:
                        params["max_days_old"] = age
                    safe_args = {
                        "query": query,
                        "location": location,
                        "country_code": country,
                        "page": page,
                        "results_per_page": RESULTS_PER_PAGE,
                        "max_age_days": age,
                    }
                    safe_url_params = _safe_parameters(params)
                    url = f"{API_ROOT}/{country}/search/{page}"
                    calls += 1
                    try:
                        response = client.get(url, params=params)
                    except httpx.RequestError as exc:
                        print(json.dumps({
                            "args": safe_args,
                            "url": url,
                            "url_params": safe_url_params,
                            "http_status": None,
                            "error_class": type(exc).__name__,
                        }, ensure_ascii=False))
                        stopped = f"network error ({type(exc).__name__})"
                        break
                    time.sleep(PAUSE_BETWEEN_CALLS + random.uniform(0, 0.08))
                    if response.status_code != 200:
                        print(json.dumps({
                            "args": safe_args,
                            "url": url,
                            "url_params": safe_url_params,
                            "http_status": response.status_code,
                        }, ensure_ascii=False))
                        stopped = f"HTTP {response.status_code}"
                        break
                    try:
                        payload = response.json()
                    except ValueError:
                        print(json.dumps({
                            "args": safe_args,
                            "url": url,
                            "url_params": safe_url_params,
                            "http_status": response.status_code,
                            "error_class": "InvalidJSON",
                        }, ensure_ascii=False))
                        stopped = "invalid JSON"
                        break
                    page_total = payload.get("count")
                    if total is None and isinstance(page_total, int):
                        total = page_total
                    rows = payload.get("results") if isinstance(payload, dict) else None
                    rows = rows if isinstance(rows, list) else []
                    counts.append(len(rows))
                    print(json.dumps({
                        "args": safe_args,
                        "url": url,
                        "url_params": safe_url_params,
                        "http_status": response.status_code,
                        "adzuna_total_count": page_total,
                        "results_returned": len(rows),
                    }, ensure_ascii=False))
                    if not rows:
                        stopped = "empty page"
                        break
                results.append(ProbeResult(query, location, country, age, total, counts, stopped))

    print(f"\nTotal HTTP calls: {calls} (diagnostic cap {MAX_HTTP_CALLS}).")
    print("\n| Query | Location | Age filter | Adzuna total | Results per page | Pages pulled | Stop reason |")
    print("|---|---|---:|---:|---|---:|---|")
    for row in results:
        age_label = "none" if row.age is None else str(row.age)
        print(
            f"| {row.query} | {row.location} ({row.country}) | {age_label} | "
            f"{row.total if row.total is not None else 'unknown'} | "
            f"{', '.join(map(str, row.page_sizes)) or 'none'} | {len(row.page_sizes)} | {row.stop_reason} |"
        )
    return results


if __name__ == "__main__":
    probe()
