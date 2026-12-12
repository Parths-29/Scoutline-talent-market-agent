"""Unit tests for provider parsing, retry behavior, and routing."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import httpx
import pytest

from scoutline.schemas import RawJobPosting, SearchPlan
from scoutline.tools.jobs_api import (
    AdzunaAdapter,
    JobSourceError,
    JobSourceRouter,
    build_search_jobs_tool,
    normalize_adzuna_location,
    parse_adzuna_record,
    strip_snippet,
)

FIXTURES = Path(__file__).parent / "fixtures"


def adzuna_record(**updates: Any) -> dict[str, Any]:
    """Return one representative Adzuna record matching its documented shape."""
    record: dict[str, Any] = {
        "id": 123,
        "title": "Data Analyst",
        "description": "<p>Use **SQL** and <b>Python</b>.</p>",
        "created": "2026-12-01T10:30:00Z",
        "redirect_url": "https://example.test/job/123",
        "location": {"display_name": "Bangalore, Karnataka", "area": ["India", "Karnataka", "Bangalore"]},
        "company": {"display_name": "Example Analytics"},
        "category": {"label": "IT Jobs", "tag": "it-jobs"},
        "salary_min": 800000,
        "salary_max": 1200000,
        "salary_is_predicted": "1",
        "contract_time": "full_time",
        "contract_type": "permanent",
    }
    record.update(updates)
    return record


def test_parse_adzuna_record_maps_fields_and_salary_flag() -> None:
    posting = parse_adzuna_record(adzuna_record(), "in")

    assert posting.uid == "adzuna:123"
    assert posting.company == "Example Analytics"
    assert posting.city == "Bangalore"
    assert posting.salary_min == 800000
    assert posting.salary_currency is None
    assert posting.salary_period == "unknown"
    assert posting.salary_is_predicted is True
    assert posting.contract_time == "full_time"
    assert posting.created is not None


def test_strip_snippet_removes_highlights_and_html() -> None:
    assert strip_snippet("<p>Use **SQL** &amp; <b>Python</b></p>") == "Use SQL & Python"


def test_adzuna_retries_429_then_succeeds() -> None:
    statuses = iter([429, 200])
    calls: list[int] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(int(request.url.params["results_per_page"]))
        status = next(statuses)
        body = {"results": [adzuna_record()]} if status == 200 else {"message": "rate limited"}
        return httpx.Response(status, json=body)

    client = httpx.Client(transport=httpx.MockTransport(handler))
    adapter = AdzunaAdapter("id", "secret", client=client, sleep=lambda _: None, jitter=lambda *_: 0)

    results = adapter.search("data analyst", "Bangalore", "in", 1, 100, 30)

    assert len(calls) == 2
    assert calls == [50, 50]
    assert len(results) == 1


def test_adzuna_total_failure_raises_safe_job_source_error() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(503, json={"error": "unavailable"})

    adapter = AdzunaAdapter(
        "id", "secret", client=httpx.Client(transport=httpx.MockTransport(handler)),
        sleep=lambda _: None, jitter=lambda *_: 0,
    )

    with pytest.raises(JobSourceError, match="after 3 attempts") as exc_info:
        adapter.search("engineer", "Austin", "us", 1, 20, 30)
    assert "secret" not in str(exc_info.value)


def test_adzuna_rejects_bad_key_without_echoing_credentials() -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, json={"error": "invalid credentials"})

    adapter = AdzunaAdapter(
        "private-app-id", "private-app-key",
        client=httpx.Client(transport=httpx.MockTransport(handler)),
    )

    with pytest.raises(JobSourceError, match="HTTP 401") as exc_info:
        adapter.search("analyst", "Bangalore", "in", 1, 1, 30)

    assert "private-app-id" not in str(exc_info.value)
    assert "private-app-key" not in str(exc_info.value)


class FakeProvider:
    """Configurable in-memory provider for router tests."""

    def __init__(self, name: str, behavior: Any) -> None:
        self.name = name
        self.behavior = behavior

    def search(self, query: str, location: str, country_code: str, page: int, results_per_page: int, max_age_days: int) -> list[RawJobPosting]:
        result = self.behavior(page) if callable(self.behavior) else self.behavior
        if isinstance(result, Exception):
            raise result
        return result


def sample_posting(source_id: str, source: str = "adzuna") -> RawJobPosting:
    return RawJobPosting(
        source=source, source_id=source_id, title=f"Engineer {source_id}", company="Example",
        location_display="Austin", country_code="US", description_snippet="", redirect_url="",
        salary_is_predicted=False,
    )


def test_router_falls_back_when_adzuna_returns_zero() -> None:
    router = JobSourceRouter(FakeProvider("adzuna", []), FakeProvider("jooble", [sample_posting("j1", "jooble")]))

    result = router.search_page("engineer", "Austin", "us", 1, 20, 30)

    assert result.provider == "jooble"
    assert [posting.uid for posting in result.postings] == ["jooble:j1"]
    assert "returned zero results" in (result.error or "")


def test_router_falls_back_when_adzuna_fails() -> None:
    router = JobSourceRouter(
        FakeProvider("adzuna", JobSourceError("service unavailable")),
        FakeProvider("jooble", [sample_posting("j2", "jooble")]),
    )

    result = router.search_page("engineer", "Austin", "us", 1, 20, 30)

    assert result.provider == "jooble"
    assert "service unavailable" in (result.error or "")


def test_router_preserves_page_one_when_page_two_fails() -> None:
    provider = FakeProvider("adzuna", lambda page: [sample_posting("a1")] if page == 1 else JobSourceError("temporary"))
    router = JobSourceRouter(provider)

    pages = router.search_pages("engineer", "Austin", "us", 3, 20, 30)

    assert pages[0].postings[0].uid == "adzuna:a1"
    assert len(pages) == 2
    assert "temporary" in (pages[1].error or "")


def test_search_jobs_tool_returns_summary_and_writes_full_records_to_state() -> None:
    router = JobSourceRouter(FakeProvider("adzuna", [sample_posting("a1")]))
    search_tool = build_search_jobs_tool(router, results_per_page=20, max_total_raw_postings=2)

    command = search_tool.func(
        "engineer", "Austin", "us", pages=1, max_age_days=30,
        tool_call_id="tool-123", raw_postings=[],
    )

    assert command.update["raw_postings"][0].uid == "adzuna:a1"
    message = command.update["fetch_messages"][0]
    assert message.tool_call_id == "tool-123"
    assert "Fetched 1 new postings" in message.content
    assert "Adzuna calls: 1" in message.content
    assert "Engineer a1" in message.content
    assert "Austin" not in message.content


def test_search_jobs_tool_respects_total_run_cap() -> None:
    calls: list[int] = []

    def records(page: int) -> list[RawJobPosting]:
        calls.append(page)
        return [sample_posting(f"{page}-{index}") for index in range(3)]

    search_tool = build_search_jobs_tool(JobSourceRouter(FakeProvider("adzuna", records)), max_total_raw_postings=4)
    command = search_tool.func(
        "engineer", "Austin", "us", pages=3, max_age_days=30,
        tool_call_id="tool-cap", raw_postings=[sample_posting("prior")],
    )

    assert calls == [1]
    assert len(command.update["raw_postings"]) == 3
    assert "raw-posting cap reached" in command.update["fetch_errors"][-1]
    assert command.update["source_api_calls"] == 1


def test_real_probe_fixtures_have_adzuna_response_shape_when_available() -> None:
    """Validate live probe fixtures after credentials are supplied and the probe is run."""
    fixture_paths = [
        FIXTURES / "adzuna_in_data_analyst.json",
        FIXTURES / "adzuna_us_software_engineer.json",
    ]
    if not all(path.is_file() for path in fixture_paths):
        pytest.skip("Live Adzuna fixtures require ADZUNA_APP_KEY; run scripts/probe_adzuna.py first.")
    observed = {}
    for fixture_path in fixture_paths:
        payload = json.loads(fixture_path.read_text(encoding="utf-8"))
        assert isinstance(payload.get("results"), list)
        observed[fixture_path.name] = payload
        if payload["results"]:
            mapped = parse_adzuna_record(payload["results"][0], "in" if "_in_" in fixture_path.name else "us")
            assert mapped.source_id
            assert mapped.created is not None

    india = observed["adzuna_in_data_analyst.json"]
    us = observed["adzuna_us_software_engineer.json"]
    assert len(india["results"]) == 50
    assert sum(row.get("salary_min") is not None and row.get("salary_max") is not None for row in india["results"]) == 6
    assert all(str(row.get("salary_is_predicted")) == "0" for row in india["results"])
    assert len(us["results"]) == 50
    assert sum(row.get("salary_min") is not None and row.get("salary_max") is not None for row in us["results"]) == 50
    assert sum(str(row.get("salary_is_predicted")) == "1" for row in us["results"]) == 44


def test_adzuna_location_aliases_preserve_region_scope() -> None:
    assert normalize_adzuna_location("Bangalore", "in") == "Bengaluru"
    assert normalize_adzuna_location("Bengaluru", "in") == "Bengaluru"
    assert normalize_adzuna_location("Bangalore, Karnataka", "in") == "Bengaluru, Karnataka"
    assert normalize_adzuna_location("Austin", "us") == "Austin, Texas"
    assert normalize_adzuna_location("Texas", "us") == "Texas"


def test_tool_pages_all_approved_variants_until_target_is_met() -> None:
    calls: list[tuple[str, int, str]] = []

    class PagingProvider:
        name = "adzuna"

        def search(self, query, location, country_code, page, results_per_page, max_age_days):
            calls.append((query, page, location))
            return [sample_posting(f"{query}-{page}")]

    plan = SearchPlan(
        title_variants=["Software Engineer", "Software Developer", "Application Engineer"],
        location="Austin", country_code="US", exclude_terms=[], seniority=None,
        work_mode="unknown", max_age_days=30, target_postings=5, pages_per_query=3,
        rationale="The titles are close role synonyms.",
    )
    tool = build_search_jobs_tool(JobSourceRouter(PagingProvider()), results_per_page=10, max_pages_per_query=3)
    command = tool.func(
        "Software Engineer", "Austin", "US", pages=1, search_plan=plan,
        search_attempts=0, searched_query_keys=[], source_api_calls=0,
    )

    assert calls == [
        ("Software Engineer", 1, "Austin, Texas"),
        ("Software Developer", 1, "Austin, Texas"),
        ("Application Engineer", 1, "Austin, Texas"),
        ("Software Engineer", 2, "Austin, Texas"),
        ("Software Developer", 2, "Austin, Texas"),
        ("Application Engineer", 2, "Austin, Texas"),
    ]
    assert len(command.update["raw_postings"]) == 6
    assert command.update["source_api_calls"] == 6
    assert command.update["search_pass_complete"] is True


def test_tool_stops_each_query_on_first_empty_page() -> None:
    calls: list[tuple[str, int]] = []

    class EmptyProvider:
        name = "adzuna"

        def search(self, query, location, country_code, page, results_per_page, max_age_days):
            calls.append((query, page))
            return []

    plan = SearchPlan(
        title_variants=["Data Analyst", "Data Analytics Specialist", "BI Analyst"],
        location="Bengaluru", country_code="IN", exclude_terms=[], seniority=None,
        work_mode="unknown", max_age_days=30, target_postings=50, pages_per_query=3,
        rationale="The titles are synonyms.",
    )
    tool = build_search_jobs_tool(JobSourceRouter(EmptyProvider()), max_pages_per_query=3)
    tool.func("Data Analyst", "Bengaluru", "IN", search_plan=plan)
    assert calls == [(title, 1) for title in plan.title_variants]
