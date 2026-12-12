"""Tests for market metric evidence and fixture-level analytics flow."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from scoutline.analytics.dedupe import deduplicate_postings
from scoutline.analytics.metrics import compute_demand_stats, compute_market_stats
from scoutline.analytics.relevance import filter_relevant
from scoutline.schemas import RawJobPosting, SearchPlan
from scoutline.tools.jobs_api import parse_adzuna_record

FIXTURES = Path(__file__).parent / "fixtures"


def make_posting(
    source_id: str,
    *,
    company: str = "Direct Company",
    created: datetime | None = None,
    title: str = "Data Analyst",
    snippet: str = "SQL and Python analysis",
) -> RawJobPosting:
    """Create a small test posting with controllable date and employer text."""
    return RawJobPosting(
        source="test",
        source_id=source_id,
        title=title,
        company=company,
        location_display="Austin, TX",
        city="Austin",
        country_code="US",
        description_snippet=snippet,
        redirect_url=f"https://example.test/{source_id}",
        created=created,
        salary_is_predicted=False,
    )


def analyst_plan(
    country_code: str = "US",
    location: str = "Austin",
    title_variants: list[str] | None = None,
) -> SearchPlan:
    """Create a narrow plan used by deterministic pipeline tests."""
    return SearchPlan(
        title_variants=title_variants or ["data analyst", "analytics analyst"],
        location=location,
        country_code=country_code,
        exclude_terms=["intern"],
        work_mode="any",
        target_postings=20,
        pages_per_query=2,
        rationale="Fixture pipeline test.",
    )


def test_demand_counts_recency_employers_and_agency_heuristic_with_evidence() -> None:
    now = datetime(2026, 12, 12, tzinfo=UTC)
    postings = [
        make_posting("a", company="Blue Staffing", created=now - timedelta(days=2)),
        make_posting("b", company="Blue Staffing", created=now - timedelta(days=7)),
        make_posting("c", company="Direct Inc.", created=now - timedelta(days=8)),
        make_posting("d", company="Direct Inc.", created=now - timedelta(days=30)),
        make_posting("e", company="Direct Inc.", created=now - timedelta(days=31)),
        make_posting("f", company="Direct Inc.", created=now + timedelta(days=1)),
        make_posting("g", company="Missing Date"),
    ]

    stats = compute_demand_stats(postings, now)

    assert stats.total_relevant == 7
    assert stats.posted_last_7d == 2
    assert stats.posted_last_30d == 4
    assert stats.pct_last_30d == 57.14
    assert stats.top_employers[0].name == "Direct Inc."
    assert stats.top_employers[0].count == 4
    assert stats.top_employers[0].posting_ids == ["test:c", "test:d", "test:e", "test:f"]
    assert stats.agency_share_pct == 28.57
    assert stats.direct_employer_share_pct == 71.43
    assert stats.evidence_by_metric["posted_last_7d"] == ["test:a", "test:b"]
    assert stats.evidence_by_metric["pct_last_30d"] == [item.uid for item in postings]


def test_compute_market_stats_assembles_salary_skills_fx_and_evidence() -> None:
    postings = [
        make_posting("1", snippet="SQL and PostgreSQL"),
        make_posting("2", snippet="SQL and Python"),
        make_posting("3", snippet="Power BI and SQL"),
    ]
    plan = analyst_plan()
    stats = compute_market_stats(
        postings,
        plan,
        "USD",
        now=datetime(2026, 12, 12, tzinfo=UTC),
        skills_by_posting={"test:1": {"Postgres", "K8s"}},
    )

    by_skill = {item.skill: item for item in stats.skills}
    assert stats.demand.total_relevant == 3
    assert by_skill["SQL"].count == 3
    assert by_skill["PostgreSQL"].count == 1
    assert by_skill["Kubernetes"].count == 1
    assert by_skill["PostgreSQL"].posting_ids == ["test:1"]
    assert stats.salary.total_with_any_salary == 0
    assert stats.fx_rates_used.timestamp == datetime(2026, 12, 11, tzinfo=UTC)
    assert "ECB reference rates" in (stats.fx_rates_used.label or "")


@pytest.mark.parametrize(
    ("filename", "country", "location"),
    [
        ("adzuna_in_data_analyst.json", "in", "Bangalore"),
        ("adzuna_us_software_engineer.json", "us", "Austin"),
    ],
)
def test_saved_adzuna_fixture_runs_through_full_analytics_pipeline(
    filename: str,
    country: str,
    location: str,
) -> None:
    payload = json.loads((FIXTURES / filename).read_text(encoding="utf-8"))
    raw = [parse_adzuna_record(record, country) for record in payload["results"]]
    unique, duplicate_count, duplicate_log = deduplicate_postings(raw)
    title_variants = (
        ["software engineer", "software developer"]
        if country == "us"
        else ["data analyst", "analytics analyst"]
    )
    plan = analyst_plan(country.upper(), location, title_variants)
    relevant, irrelevant_count, relevance_log = filter_relevant(unique, plan)
    target_currency = "INR" if country == "in" else "USD"

    stats = compute_market_stats(
        relevant,
        plan,
        target_currency,
        now=datetime(2026, 12, 12, tzinfo=UTC),
    )

    relevant_ids = {posting.uid for posting in relevant}
    assert len(raw) == 50
    assert duplicate_count == len(duplicate_log)
    assert len(relevance_log) == min(20, irrelevant_count)
    assert stats.demand.total_relevant == len(relevant)
    assert set(stats.demand.evidence_by_metric["total_relevant"]) == relevant_ids
    assert set(stats.salary.supporting_ids) <= relevant_ids
    assert all(set(skill.posting_ids) <= relevant_ids for skill in stats.skills)
    assert stats.salary.currency == target_currency
    assert stats.fx_rates_used.timestamp is not None
    if filename == "adzuna_us_software_engineer.json":
        assert stats.demand.total_relevant == 50
        assert stats.salary.disclosed_count == 6
        assert stats.salary.predicted_count == 44
        assert stats.salary.median == 169_000
        assert stats.salary.p25 == 138_750
        assert stats.salary.p75 == 197_000
        assert any("Currency was inferred" in note for note in stats.salary.notes)
        assert any("documented magnitude heuristic" in note for note in stats.salary.notes)
