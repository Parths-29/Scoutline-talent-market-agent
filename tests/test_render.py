"""Markdown brief rendering tests using a hand-built evidence-backed brief."""

from datetime import UTC, datetime

from scoutline.render import render_markdown
from scoutline.schemas import (
    DemandStats,
    FxRateInfo,
    HiringOutlook,
    InsightItem,
    MarketBrief,
    MarketStats,
    PostingEvidence,
    Recommendations,
    RunNotes,
    SalaryBand,
    SalaryStats,
)


def test_markdown_includes_sections_confidence_run_notes_and_cited_posting_details() -> None:
    ids = ["adzuna:1", "adzuna:2", "adzuna:3"]
    brief = MarketBrief(
        role="Data Analyst",
        location="Bangalore",
        summary="Demand is visible in the sample. Treat pay estimates cautiously.",
        insights=[
            InsightItem(category="demand", finding="Recent postings are present.", confidence="Medium", supporting_posting_count=3, evidence_ids=ids),
            InsightItem(category="compensation", finding="Few employers disclosed pay.", confidence="Low", supporting_posting_count=1, evidence_ids=ids[:1]),
            InsightItem(category="ad_strategy", finding="Lead with SQL and list a salary range.", confidence="Low", supporting_posting_count=2, evidence_ids=ids[1:]),
        ],
        recommendations=Recommendations(
            suggested_job_title="Data Analyst",
            recommended_salary_band=SalaryBand(minimum=800_000, maximum=1_200_000, currency="INR", period="annual", rationale="Limited disclosed sample."),
            top_skills_to_lead_jd=["SQL", "Python"],
            ad_strategy_tip="Put SQL and the pay range near the top of the advertisement.",
        ),
        hiring_outlook=HiringOutlook(rating="Competitive", reason="Several recent postings indicate active competition."),
        run_notes=RunNotes(
            questions_asked=["What seniority level?"], answers_received=["Mid-level"], raw_postings_fetched=4,
            unique_relevant_postings_analyzed=3, duplicates_removed=1, irrelevant_removed=0,
            broadening_steps_taken=[], assumptions_and_caveats=["Only one posting disclosed salary."],
            plan_edited_by_user=False, llm_model_used="test-model", fallback_used=False,
        ),
        generated_at=datetime(2026, 12, 12, tzinfo=UTC),
    )
    stats = MarketStats(
        demand=DemandStats(total_relevant=3, posted_last_7d=1, posted_last_30d=2, pct_last_30d=66.7, top_employers=[]),
        salary=SalaryStats(disclosed_count=1, predicted_count=1, total_with_any_salary=2, disclosed_share_pct=33.3,
                           currency="INR", period="annual", median=1_000_000, p25=800_000, p75=1_200_000,
                           supporting_ids=ids[:1], outliers_flagged=[], used_predicted_fallback=False, notes=[]),
        skills=[], data_quality_notes=[], fx_rates_used=FxRateInfo(label="test"),
        evidence_postings=[
            PostingEvidence(posting_id=uid, title=f"Data Analyst {i}", company=f"Example Co {i}", url=f"https://jobs.example/{i}")
            for i, uid in enumerate(ids, start=1)
        ],
    )

    markdown = render_markdown(brief, stats)

    for section in ("Summary", "Insights", "Recommendations", "Hiring outlook", "Run notes", "Evidence appendix"):
        assert f"## {section}" in markdown
    assert "🟡 Medium confidence" in markdown
    assert "Supporting postings:** 3" in markdown
    assert "Questions asked: What seniority level?" in markdown
    assert "[Data Analyst 1](https://jobs.example/1) — Example Co 1" in markdown
    assert "Job data provided by Adzuna." in markdown

    no_salary_brief = brief.model_copy(update={
        "recommendations": brief.recommendations.model_copy(update={
            "recommended_salary_band": SalaryBand(
                minimum=None,
                maximum=None,
                currency="INR",
                period="annual",
                rationale="No pay observations were available.",
            ),
        }),
    })
    no_salary_markdown = render_markdown(no_salary_brief, stats)
    assert "**Salary band:** Not available (insufficient salary evidence)" in no_salary_markdown
    assert "INR 0–0" not in no_salary_markdown
