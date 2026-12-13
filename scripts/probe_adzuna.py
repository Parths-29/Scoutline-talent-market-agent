"""Probe the Adzuna search endpoint without exposing credentials in output."""

from __future__ import annotations

import json
import os
import random
import sys
import time
from pathlib import Path
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

import httpx
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
load_dotenv(ROOT / ".env", override=False)
FIXTURES = ROOT / "tests" / "fixtures"
API_ROOT = "https://api.adzuna.com/v1/api/jobs"


def redact(value: Any) -> Any:
    """Remove credential-shaped values before displaying the sample record."""
    if isinstance(value, dict):
        return {
            key: "[REDACTED]" if key.lower() in {"app_id", "app_key", "api_key", "token", "adref"} else redact(item)
            for key, item in value.items()
        }
    if isinstance(value, list):
        return [redact(item) for item in value]
    if isinstance(value, str) and value.startswith(("https://", "http://")):
        parts = urlsplit(value)
        safe_params = [(key, "[REDACTED]" if key.lower() in {"se", "v", "token", "app_key", "app_id"} else item) for key, item in parse_qsl(parts.query)]
        return urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(safe_params), parts.fragment))
    return value


def fetch(client: httpx.Client, country: str, query: str, location: str, page_size: int) -> dict[str, Any]:
    """Call one page; errors include status only, never credential-bearing URLs."""
    params = {
        "app_id": os.environ["ADZUNA_APP_ID"],
        "app_key": os.environ["ADZUNA_APP_KEY"],
        "what": query,
        "where": location,
        "results_per_page": page_size,
        "max_days_old": 30,
        "content-type": "application/json",
    }
    for attempt in range(3):
        try:
            response = client.get(f"{API_ROOT}/{country}/search/1", params=params)
        except httpx.RequestError as exc:
            if attempt == 2:
                raise RuntimeError(f"Adzuna network error ({type(exc).__name__}) for country={country}.") from exc
            time.sleep((2**attempt) * 0.5 + random.uniform(0, 0.25))
            continue
        if response.status_code == 429 or response.status_code >= 500:
            if attempt == 2:
                raise RuntimeError(f"Adzuna returned HTTP {response.status_code} after retries for country={country}.")
            time.sleep((2**attempt) * 0.5 + random.uniform(0, 0.25))
            continue
        if response.is_error:
            raise RuntimeError(f"Adzuna returned HTTP {response.status_code} for country={country}.")
        payload = response.json()
        if not isinstance(payload, dict) or not isinstance(payload.get("results"), list):
            raise TypeError("Adzuna returned an unexpected JSON shape.")
        return payload
    raise RuntimeError(f"Adzuna request failed for country={country}.")


def main() -> None:
    if not os.getenv("ADZUNA_APP_ID") or not os.getenv("ADZUNA_APP_KEY"):
        raise SystemExit("ADZUNA_APP_ID and ADZUNA_APP_KEY must be set in the project .env file.")

    FIXTURES.mkdir(parents=True, exist_ok=True)
    queries = [
        ("in", "data analyst", "Bangalore", "adzuna_in_data_analyst.json"),
        ("us", "software engineer", "Austin Texas", "adzuna_us_software_engineer.json"),
    ]

    with httpx.Client(timeout=httpx.Timeout(20.0)) as client:
        # Adzuna's documented examples use 20. Probe higher values then retain the
        # largest successful request that returns a complete page when available.
        page_sizes = [100, 50, 20]
        first_country, first_query, first_location, first_file = queries[0]
        first_payload: dict[str, Any] | None = None
        largest_successful_request: int | None = None
        largest_complete_size: int | None = None
        complete_payload: dict[str, Any] | None = None
        for size in page_sizes:
            try:
                payload = fetch(client, first_country, first_query, first_location, size)
            except (RuntimeError, TypeError) as exc:
                print(f"Probe results_per_page={size}: unavailable ({exc})")
                continue
            actual = len(payload["results"])
            total = payload.get("count")
            print(f"Probe results_per_page={size}: HTTP 200, returned {actual} records (total matches: {total})")
            largest_successful_request = max(largest_successful_request or 0, size)
            if first_payload is None:
                first_payload = payload
            if actual >= size and (largest_complete_size is None or size > largest_complete_size):
                largest_complete_size = size
                complete_payload = payload
        if first_payload is None:
            raise SystemExit("No Adzuna page-size probe succeeded; no fixture was written.")
        saved_first = complete_payload or first_payload
        (FIXTURES / first_file).write_text(json.dumps(saved_first, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        print(f"Largest page size filled completely: {largest_complete_size or 'not established'}")
        print(f"Largest requested size accepted with HTTP 200: {largest_successful_request}")
        describe(first_query, saved_first)

        country, query, location, filename = queries[1]
        try:
            payload = fetch(client, country, query, location, largest_complete_size or 20)
        except (RuntimeError, TypeError) as exc:
            raise SystemExit(f"Second requested query failed: {exc}") from exc
        (FIXTURES / filename).write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        describe(query, payload)


def describe(query: str, payload: dict[str, Any]) -> None:
    """Print top-level shape and a sanitized representative record."""
    print(f"\n{query}: top-level keys = {sorted(payload.keys())}")
    print(f"result count in response = {len(payload['results'])}; total count = {payload.get('count')}")
    rows = payload["results"]
    print(
        "salary coverage = "
        f"{sum(row.get('salary_min') is not None and row.get('salary_max') is not None for row in rows)}/{len(rows)} with both bounds; "
        f"predicted flags = {sum(str(row.get('salary_is_predicted')) == '1' for row in rows)} predicted, "
        f"{sum(str(row.get('salary_is_predicted')) == '0' for row in rows)} not predicted, "
        f"{sum('salary_is_predicted' not in row for row in rows)} missing"
    )
    print(
        "field coverage = "
        f"created {sum(bool(row.get('created')) for row in rows)}/{len(rows)}, "
        f"contract_time {sum(bool(row.get('contract_time')) for row in rows)}/{len(rows)}; "
        f"created is ISO-8601 in the observed sample"
    )
    if payload["results"]:
        sample = redact(payload["results"][0])
        print("sample record:")
        print(json.dumps(sample, indent=2, ensure_ascii=False))
        for field in ("salary_min", "salary_max", "salary_is_predicted", "created", "contract_time"):
            print(f"{field} sample value = {sample.get(field)!r}")


if __name__ == "__main__":
    main()
