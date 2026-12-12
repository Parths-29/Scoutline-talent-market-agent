"""Hand-calculated tests for deterministic deduplication, relevance, and skills."""

from __future__ import annotations

from datetime import UTC, datetime

from scoutline.analytics.dedupe import clean_text, deduplicate_postings, normalize_company
from scoutline.analytics.relevance import filter_relevant
from scoutline.analytics.skills import (
    count_skills,
    extract_dictionary_skills,
    merge_llm_skills,
)
from scoutline.analytics.taxonomy import SKILL_ALIASES
from scoutline.schemas import RawJobPosting, SearchPlan


def posting(
    source_id: str,
    *,
    title: str = "Data Analyst",
    company: str = "Acme Inc.",
    city: str = "Austin",
    snippet: str = "SQL and Python reporting.",
    url: str | None = None,
    created: datetime | None = None,
    salary_min: float | None = None,
) -> RawJobPosting:
    """Build a compact normalized posting for analytics tests."""
    return RawJobPosting(
        source="adzuna",
        source_id=source_id,
        title=title,
        company=company,
        location_display=city,
        city=city,
        country_code="US",
        description_snippet=snippet,
        redirect_url=url or f"https://jobs.example/{source_id}",
        created=created,
        salary_min=salary_min,
        salary_is_predicted=False,
    )


def plan() -> SearchPlan:
    """Return an interview-style hiring plan for data analysts."""
    return SearchPlan(
        title_variants=["data analyst", "analytics analyst"],
        location="Austin",
        country_code="US",
        exclude_terms=["intern", "manager"],
        work_mode="any",
        target_postings=20,
        pages_per_query=2,
        rationale="The role and market are explicit.",
    )


def test_clean_text_and_company_suffix_normalization() -> None:
    assert clean_text("Data Analyst - Remote (Contract)") == "data analyst"
    assert normalize_company("ACME, Inc.") == "acme"


def test_exact_duplicates_choose_more_complete_and_log_removed_uid() -> None:
    sparse = posting("first", snippet="SQL", url="https://same.example/job")
    complete = posting(
        "second",
        title="Data Analyst - Remote",
        snippet="SQL, Python, and Tableau reporting for the revenue team.",
        url="https://same.example/job",
        created=datetime(2026, 1, 1, tzinfo=UTC),
        salary_min=90_000,
    )

    unique, removed_count, removal_log = deduplicate_postings([sparse, complete])

    assert unique == [complete.model_copy(update={"merged_duplicate_ids": ["adzuna:first"]})]
    assert removed_count == 1
    assert removal_log == [
        {
            "removed_uid": "adzuna:first",
            "kept_uid": "adzuna:second",
            "reason": "url",
            "title": "Data Analyst",
        }
    ]


def test_same_uid_is_an_exact_duplicate_even_if_url_or_title_changed() -> None:
    older = posting("same-id", title="Analyst", url="https://jobs.example/old")
    newer = posting(
        "same-id", title="Senior Data Analyst", url="https://jobs.example/new", salary_min=90_000
    )

    unique, removed_count, removal_log = deduplicate_postings([older, newer])

    assert len(unique) == 1
    assert unique[0].title == "Senior Data Analyst"
    assert removed_count == 1
    assert removal_log[0]["removed_uid"] == removal_log[0]["kept_uid"] == "adzuna:same-id"


def test_exact_normalized_company_title_city_key_collapses_cross_posts() -> None:
    first = posting("a", url="https://board-a.example/1")
    cross_post = posting("b", url="https://board-b.example/2", company="Acme Limited")

    unique, removed_count, log = deduplicate_postings([first, cross_post])

    assert removed_count == 1
    assert len(unique) == 1
    assert unique[0].merged_duplicate_ids == ["adzuna:b"]
    assert log[0]["reason"] == "company_title_city"


def test_near_duplicates_keep_most_complete_record_and_audit_collapsed_uid() -> None:
    earlier = posting(
        "old",
        title="Data Analyst",
        snippet="SQL Python Tableau reporting",
        created=datetime(2025, 1, 1, tzinfo=UTC),
    ).model_copy(update={"city": None})
    richer = posting(
        "new",
        title="Data Analyst",
        snippet="SQL Python Tableau reporting for sales dashboards and planning.",
        created=datetime(2026, 1, 1, tzinfo=UTC),
        salary_min=100_000,
    ).model_copy(update={"city": None})

    unique, removed_count, log = deduplicate_postings(
        [earlier, richer], near_duplicate_threshold=85
    )

    assert removed_count == 1
    assert len(unique) == 1
    assert unique[0].uid == "adzuna:new"
    assert unique[0].merged_duplicate_ids == ["adzuna:old"]
    assert log[0]["reason"] == "near_duplicate"


def test_near_duplicate_does_not_merge_different_titles_from_same_employer() -> None:
    vector_search = posting(
        "vector", title="Principal Software Engineer - Vector Search",
        company="Elastic", snippet="Build distributed search and platform software.",
    )
    storage_engine = posting(
        "storage", title="Principal Software Engineer - Storage Engine",
        company="Elastic", snippet="Build distributed storage and platform software.",
    )

    unique, removed_count, _log = deduplicate_postings([vector_search, storage_engine])

    assert len(unique) == 2
    assert removed_count == 0


def test_relevance_filters_excluded_roles_and_logs_only_first_twenty() -> None:
    records = [posting("good", title="Senior Data Analyst")]
    records += [posting(f"bad-{n}", title=f"Unrelated sales intern {n}") for n in range(25)]
    records.append(posting("excluded", title="Data Analyst Manager"))

    kept, removed_count, log = filter_relevant(records, plan())

    assert [item.uid for item in kept] == ["adzuna:good"]
    assert removed_count == 26
    assert len(log) == 20
    assert log[0]["uid"] == "adzuna:bad-0"
    assert log[-1]["uid"] == "adzuna:bad-19"


def test_taxonomy_has_at_least_150_canonical_skills() -> None:
    assert len(SKILL_ALIASES) >= 150


def test_skill_alias_variants_are_merged_and_counted_once_per_posting() -> None:
    first = posting(
        "one",
        snippet="PostgreSQL, Postgres, pgsql, JavaScript JS, Node.js NodeJS, K8s Kubernetes, ML Machine Learning, Power BI PowerBI.",
    )
    second = posting("two", title="Power BI Analyst", snippet="PowerBI SQL")
    extracted = extract_dictionary_skills(first)

    assert {
        "PostgreSQL",
        "JavaScript",
        "Node.js",
        "Kubernetes",
        "Machine Learning",
        "Power BI",
    } <= extracted
    merged = merge_llm_skills({"Postgres", "PostgreSQL"}, ["pgsql", "FastAPI"])
    assert merged == {"PostgreSQL", "FastAPI"}

    stats = count_skills([(first, extracted), (second, extract_dictionary_skills(second))])
    by_name = {stat.skill: stat for stat in stats}
    assert by_name["PostgreSQL"].count == 1
    assert by_name["PostgreSQL"].share_pct == 50.0
    assert by_name["PostgreSQL"].posting_ids == ["adzuna:one"]
    assert by_name["Power BI"].count == 2
    assert by_name["Power BI"].share_pct == 100.0


def test_single_letter_languages_need_context_not_common_words() -> None:
    ordinary_text = posting("ordinary", snippet="I can go to the office and use the report.")
    contextual_text = posting(
        "context", snippet="Built C programming tools, used R language, and wrote Go programs."
    )

    assert not ({"C", "R", "Go"} & extract_dictionary_skills(ordinary_text))
    assert {"C", "R", "Go"} <= extract_dictionary_skills(contextual_text)
