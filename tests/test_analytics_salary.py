"""Hand-calculated salary period, FX, fallback, and outlier tests."""

from __future__ import annotations

from scoutline.analytics.salary_norm import compute_salary_stats, convert_currency, normalize_salary
from scoutline.schemas import RawJobPosting


def salary_posting(
    source_id: str,
    amount_min: float | None,
    amount_max: float | None = None,
    *,
    text: str = "Compensation per annum.",
    currency: str = "USD",
    country: str = "US",
    predicted: bool = False,
    period: str = "unknown",
) -> RawJobPosting:
    """Build one salary-bearing posting with explicit audit-friendly fields."""
    return RawJobPosting(
        source="test",
        source_id=source_id,
        title="Data Analyst",
        company="Example",
        location_display="Test City",
        country_code=country,
        description_snippet=text,
        redirect_url=f"https://example.test/{source_id}",
        salary_min=amount_min,
        salary_max=amount_max,
        salary_currency=currency,
        salary_period=period,  # type: ignore[arg-type]
        salary_is_predicted=predicted,
    )


def test_explicit_periods_are_annualized_before_midpoint_calculation() -> None:
    hourly = normalize_salary(salary_posting("hour", 20, 30, text="$20–$30 per hour"), "USD")
    daily = normalize_salary(salary_posting("day", 200, 400, text="$200 to $400 per day"), "USD")
    monthly = normalize_salary(
        salary_posting(
            "month",
            80_000,
            100_000,
            text="₹80,000–₹100,000 per month",
            currency="INR",
            country="IN",
        ),
        "INR",
    )
    lpa = normalize_salary(
        salary_posting("lpa", 8, 12, text="Compensation: 8–12 LPA", currency="INR", country="IN"),
        "INR",
    )

    assert hourly is not None and hourly.annual_amount == 52_000
    assert daily is not None and daily.annual_amount == 78_000
    assert monthly is not None and monthly.annual_amount == 1_080_000
    assert lpa is not None and lpa.annual_amount == 1_000_000


def test_magnitude_heuristic_is_documented_and_can_infer_annual_salary() -> None:
    annual = normalize_salary(
        salary_posting("magnitude", 80_000, text="Data analyst salary"), "USD"
    )
    assert annual is not None
    assert annual.annual_amount == 80_000
    assert annual.period_source == "documented magnitude heuristic"


def test_incidental_daily_word_does_not_override_magnitude_period() -> None:
    posting = salary_posting(
        "daily-transactions",
        175_000,
        225_000,
        text="Build systems handling 200M Daily Transactions.",
    )
    normalized = normalize_salary(posting, "USD")

    assert normalized is not None
    assert normalized.annual_amount == 200_000
    assert normalized.period_source == "documented magnitude heuristic"


def test_conflicting_explicit_salary_periods_are_excluded_as_ambiguous() -> None:
    posting = salary_posting("conflict", 30, 3_000, text="Pay $30 per hour or $3,000 per month")

    assert normalize_salary(posting, "USD") is None


def test_fx_conversion_uses_pinned_ecb_cross_rates() -> None:
    # On the pinned date, 100.004 INR equals 1 EUR and EUR/USD is 1.0820.
    assert convert_currency(100_004, "INR", "USD") == 1_082
    salary = normalize_salary(
        salary_posting("fx-salary", 100_004, text="Salary per annum", currency="INR", country="IN"),
        "USD",
    )
    assert salary is not None and salary.annual_amount == 1_082


def test_primary_stats_exclude_predicted_pay_and_include_hand_computed_quartiles() -> None:
    postings = [
        salary_posting(str(amount), amount, text="Pay per annum")
        for amount in (10_000, 20_000, 30_000, 40_000, 50_000)
    ]
    postings.append(salary_posting("predicted", 1_000_000, predicted=True))
    postings.extend(
        [
            salary_posting("none-a", None),
            salary_posting("none-b", None),
        ]
    )

    stats = compute_salary_stats(postings, "USD")

    assert stats.disclosed_count == 5
    assert stats.predicted_count == 1
    assert stats.total_with_any_salary == 6
    assert stats.disclosed_share_pct == 62.5
    assert stats.no_salary_share_pct == 25.0
    assert stats.used_predicted_fallback is False
    assert stats.median == 30_000
    assert stats.p25 == 20_000
    assert stats.p75 == 40_000
    assert stats.supporting_ids == [
        f"test:{amount}" for amount in (10_000, 20_000, 30_000, 40_000, 50_000)
    ]
    assert "test:predicted" not in stats.supporting_ids
    assert stats.evidence_by_metric["disclosed_share_pct"] == [item.uid for item in postings]
    assert stats.evidence_by_metric["median"] == stats.supporting_ids


def test_predicted_values_are_used_only_as_separate_labelled_fallback() -> None:
    postings = [salary_posting("one-disclosed", 25_000)]
    postings.extend(
        salary_posting(f"p-{amount}", amount, predicted=True)
        for amount in (40_000, 50_000, 60_000, 70_000)
    )

    stats = compute_salary_stats(postings, "USD")

    assert stats.disclosed_count == 1
    assert stats.predicted_count == 4
    assert stats.used_predicted_fallback is True
    assert stats.median == 55_000
    assert stats.p25 == 47_500
    assert stats.p75 == 62_500
    assert stats.supporting_ids == ["test:p-40000", "test:p-50000", "test:p-60000", "test:p-70000"]
    assert any("were not mixed" in note for note in stats.notes)


def test_tukey_fence_flags_and_excludes_outlier_before_final_statistics() -> None:
    postings = [salary_posting(str(value), value) for value in (50, 51, 52, 53, 1_000)]

    stats = compute_salary_stats(postings, "USD")

    assert stats.outliers_flagged == ["test:1000"]
    assert stats.median == 51.5
    assert stats.p25 == 50.75
    assert stats.p75 == 52.25
    assert "test:1000" not in stats.supporting_ids


def test_fewer_than_four_values_keeps_median_and_explains_missing_quartiles() -> None:
    stats = compute_salary_stats(
        [salary_posting(str(value), value) for value in (20_000, 30_000, 40_000)], "USD"
    )

    assert stats.median == 30_000
    assert stats.p25 is None
    assert stats.p75 is None
    assert any("four are required" in note for note in stats.notes)
