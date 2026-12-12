"""Confidence threshold and brief evidence verifier tests."""

from datetime import UTC, datetime

from scoutline.analytics.confidence import confidence_for
from scoutline.analytics.verifier import verify_brief
from scoutline.nodes.brief import normalize_brief_evidence
from scoutline.schemas import (
    DemandStats,
    FxRateInfo,
    HiringOutlook,
    InsightItem,
    MarketBrief,
    MarketStats,
    Recommendations,
    RunNotes,
    SalaryBand,
    SalaryStats,
    SkillStat,
)


def test_confidence_thresholds_cover_sample_size_retry_and_predicted_fallback() -> None:
    assert confidence_for("demand", 40) == "High"
    assert confidence_for("demand", 40, broadening_steps_taken=1) == "High"
    assert confidence_for("demand", 40, broadening_steps_taken=2) == "Medium"
    assert confidence_for("skills", 15) == "Medium"
    assert confidence_for("demand", 14, broadening_steps_taken=2) == "Low"
    assert confidence_for("compensation", 15) == "High"
    assert confidence_for("compensation", 5) == "Medium"
    assert confidence_for("compensation", 20, predicted_only=True) == "Low"


def sample_stats() -> MarketStats:
    return MarketStats(
        demand=DemandStats(
            total_relevant=50,
            posted_last_7d=10,
            posted_last_30d=40,
            pct_last_30d=80,
            top_employers=[],
        ),
        salary=SalaryStats(
            disclosed_count=20,
            predicted_count=5,
            total_with_any_salary=25,
            disclosed_share_pct=40,
            currency="USD",
            period="annual",
            median=100_000,
            p25=80_000,
            p75=120_000,
            supporting_ids=[f"adzuna:{index}" for index in range(20)],
            outliers_flagged=[],
            used_predicted_fallback=False,
            notes=[],
        ),
        skills=[
            SkillStat(
                skill="SQL",
                count=30,
                share_pct=60,
                posting_ids=[f"adzuna:{index}" for index in range(30)],
            )
        ],
        data_quality_notes=[],
        fx_rates_used=FxRateInfo(timestamp=datetime(2026, 12, 11, tzinfo=UTC), label="test rates"),
    )


def sample_brief() -> MarketBrief:
    all_ids = [f"adzuna:{index}" for index in range(50)]
    return MarketBrief(
        role="Data Analyst",
        location="Austin",
        summary="There is active demand for data analysts. SQL is common and disclosed compensation centers near $100,000.",
        insights=[
            InsightItem(
                category="demand",
                finding="Many postings were observed.",
                confidence="High",
                supporting_posting_count=50,
                evidence_ids=all_ids,
            ),
            InsightItem(
                category="compensation",
                finding="The interquartile pay band is $80,000–$120,000.",
                confidence="High",
                supporting_posting_count=20,
                evidence_ids=all_ids[:20],
            ),
            InsightItem(
                category="skills",
                finding="SQL appears frequently.",
                confidence="Medium",
                supporting_posting_count=30,
                evidence_ids=all_ids[:30],
            ),
        ],
        recommendations=Recommendations(
            suggested_job_title="Data Analyst",
            recommended_salary_band=SalaryBand(
                minimum=80_000,
                maximum=120_000,
                currency="USD",
                period="annual",
                rationale="Use the observed middle half.",
            ),
            top_skills_to_lead_jd=["SQL"],
            ad_strategy_tip="Lead with SQL and analytics scope.",
        ),
        hiring_outlook=HiringOutlook(
            rating="Competitive", reason="Demand is active across many postings."
        ),
        run_notes=RunNotes(
            questions_asked=[],
            answers_received=[],
            raw_postings_fetched=50,
            unique_relevant_postings_analyzed=50,
            duplicates_removed=0,
            irrelevant_removed=0,
            broadening_steps_taken=[],
            assumptions_and_caveats=[],
            plan_edited_by_user=False,
            llm_model_used="test",
            fallback_used=False,
        ),
        generated_at=datetime(2026, 12, 12, tzinfo=UTC),
    )


def test_verifier_accepts_consistent_brief_and_evidence() -> None:
    brief = sample_brief()
    stats = sample_stats()
    unique_ids = {f"adzuna:{index}" for index in range(50)}

    assert verify_brief(brief, stats, unique_ids) == []


def test_verifier_rejects_salary_numbers_without_market_quartiles() -> None:
    stats = sample_stats()
    stats = stats.model_copy(update={
        "salary": stats.salary.model_copy(update={"p25": None, "p75": None}),
    })

    problems = verify_brief(sample_brief(), stats, {f"adzuna:{index}" for index in range(50)})

    assert any("without supported market quartiles" in problem for problem in problems)


def test_verifier_flags_missing_evidence_excess_count_and_confidence_mismatch() -> None:
    brief = sample_brief()
    brief.insights[0].evidence_ids.append("adzuna:missing")
    brief.insights[0].supporting_posting_count = 51
    brief.insights[0].confidence = "Low"

    problems = verify_brief(brief, sample_stats(), {f"adzuna:{index}" for index in range(50)})

    assert any("absent from the unique fetched set" in problem for problem in problems)
    assert any("exceeds 50 relevant postings" in problem for problem in problems)
    assert any("confidence is Low" in problem and "require High" in problem for problem in problems)


def test_verifier_flags_salary_band_that_does_not_match_quartiles() -> None:
    brief = sample_brief()
    brief.recommendations.recommended_salary_band.minimum = 75_000
    brief.recommendations.recommended_salary_band.maximum = 125_000

    problems = verify_brief(brief, sample_stats(), {f"adzuna:{index}" for index in range(50)})

    assert any("does not match market p25" in problem for problem in problems)
    assert any("does not match market p75" in problem for problem in problems)


def test_verifier_rejects_ungrounded_numbers_and_mismatched_evidence_count() -> None:
    brief = sample_brief()
    brief.insights[1].finding = "SQL appears in 91.95 percent of postings."
    brief.insights[1].supporting_posting_count = 23

    problems = verify_brief(brief, sample_stats(), {f"adzuna:{index}" for index in range(50)})

    assert any("ungrounded number 91.95" in problem for problem in problems)
    assert any("supporting count does not match" in problem for problem in problems)


def test_brief_evidence_normalization_recounts_and_relabels_confidence() -> None:
    brief = sample_brief()
    stats = sample_stats()
    stats.salary.evidence_by_metric["disclosed_count"] = [f"adzuna:{index}" for index in range(20)]
    brief.insights[2].supporting_posting_count = 45
    brief.insights[2].confidence = "High"

    normalized = normalize_brief_evidence(
        brief, stats, {f"adzuna:{index}" for index in range(50)}, 0,
    )

    assert normalized.insights[2].supporting_posting_count == 30
    assert normalized.insights[2].confidence == "Medium"
    assert normalized.insights[1].supporting_posting_count == 20
