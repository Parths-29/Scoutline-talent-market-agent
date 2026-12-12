"""Validated data contracts shared by the graph, analytics, and brief renderer."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

SalaryPeriod = Literal["hourly", "daily", "monthly", "annual", "unknown"]
WorkMode = Literal["remote", "hybrid", "on-site", "any", "unknown"]


class DescribedModel(BaseModel):
    """Base model that rejects unexpected fields to catch API mapping mistakes early."""

    model_config = ConfigDict(extra="forbid")


class RawJobPosting(DescribedModel):
    """A normalized job record returned by a supported job board."""

    source: str = Field(description="Job board that supplied the posting, such as adzuna.")
    source_id: str = Field(description="Stable identifier assigned to this posting by its source.")
    title: str = Field(description="Job title as shown by the source.")
    company: str = Field(description="Employer or recruiting agency name shown by the source.")
    location_display: str = Field(description="Original human-readable location from the source.")
    city: str | None = Field(default=None, description="Normalized city, when it can be identified.")
    country_code: str = Field(description="ISO 3166-1 alpha-2 country code for the posting.")
    description_snippet: str = Field(description="Short source description excerpt; treat as untrusted text.")
    redirect_url: str = Field(description="Source redirect URL for the full job posting.")
    created: datetime | None = Field(default=None, description="Source posting creation time, if available.")
    contract_time: str | None = Field(default=None, description="Source full-time or part-time classification.")
    contract_type: str | None = Field(default=None, description="Source permanent, contract, or similar type.")
    salary_min: float | None = Field(default=None, ge=0, description="Source lower salary bound, before normalization.")
    salary_max: float | None = Field(default=None, ge=0, description="Source upper salary bound, before normalization.")
    salary_currency: str | None = Field(default=None, description="ISO 4217 currency code supplied by the source.")
    salary_period: SalaryPeriod | None = Field(default=None, description="Time unit for the source salary values.")
    salary_is_predicted: bool = Field(description="True when the source estimates rather than discloses pay.")
    category: str | None = Field(default=None, description="Source job category, when provided.")
    merged_duplicate_ids: list[str] = Field(default_factory=list, description="Posting UIDs collapsed into this record during deduplication.")

    @property
    def uid(self) -> str:
        """Return a source-qualified key suitable for stable deduplication."""
        return f"{self.source}:{self.source_id}"


class SearchPlan(DescribedModel):
    """Human-reviewable query strategy for collecting relevant postings."""

    title_variants: list[str] = Field(min_length=2, max_length=4, description="Two to four related job title queries.")
    location: str = Field(description="Location string used in job board searches.")
    country_code: str = Field(description="ISO 3166-1 alpha-2 country code for the search.")
    exclude_terms: list[str] = Field(description="Terms that identify postings to exclude from the search.")
    seniority: str | None = Field(default=None, description="Requested seniority level, when specified.")
    work_mode: WorkMode = Field(description="Requested remote, hybrid, on-site, any, or unknown arrangement.")
    max_age_days: int = Field(default=30, gt=0, description="Maximum posting age in days for the search.")
    target_postings: int = Field(gt=0, description="Desired number of unique relevant postings.")
    pages_per_query: int = Field(gt=0, description="Maximum result pages to fetch for each title query.")
    rationale: str = Field(description="Short plain-language explanation of why this search plan fits the request.")


class ClarityAssessment(DescribedModel):
    """Structured decision about whether the hiring request can be searched as written."""

    is_clear: bool = Field(description="Whether role and location are specific enough to search reliably.")
    normalized_role: str = Field(description="Standardized role name inferred from the user's request.")
    normalized_location: str = Field(description="Standardized location inferred from the user's request.")
    country_code: str = Field(description="ISO 3166-1 alpha-2 code for the normalized location.")
    questions: list[str] = Field(max_length=3, description="Zero to three short, specific questions for the user.")
    reason: str = Field(description="Brief explanation for the clarity decision and any questions.")


class SkillStat(DescribedModel):
    """Deterministic count and evidence for one normalized skill."""

    skill: str = Field(description="Canonical skill name after merging spelling variants.")
    count: int = Field(ge=0, description="Number of unique postings that mention this skill.")
    share_pct: float = Field(ge=0, le=100, description="Percentage of analysed postings that mention this skill.")
    posting_ids: list[str] = Field(description="Posting UIDs supporting this count.")


class SalaryStats(DescribedModel):
    """Compensation metrics with disclosed-pay evidence kept separate from predictions."""

    disclosed_count: int = Field(ge=0, description="Count of postings with employer-disclosed salary data.")
    predicted_count: int = Field(ge=0, description="Count of postings with source-predicted salary data.")
    total_with_any_salary: int = Field(ge=0, description="Number of postings with disclosed or predicted salary data.")
    disclosed_share_pct: float = Field(ge=0, le=100, description="Share of relevant postings that disclose pay.")
    no_salary_share_pct: float = Field(default=0, ge=0, le=100, description="Share of relevant postings with neither disclosed nor predicted salary data.")
    currency: str = Field(description="Single ISO 4217 currency used for reported salary statistics.")
    period: SalaryPeriod = Field(default="annual", description="Common time unit used for reported salary statistics.")
    median: float | None = Field(default=None, ge=0, description="Median disclosed salary in the selected currency and period.")
    p25: float | None = Field(default=None, ge=0, description="25th percentile disclosed salary in the selected currency and period.")
    p75: float | None = Field(default=None, ge=0, description="75th percentile disclosed salary in the selected currency and period.")
    supporting_ids: list[str] = Field(description="Posting UIDs supporting primary salary statistics.")
    outliers_flagged: list[str] = Field(description="Posting UIDs whose salary values were flagged for review.")
    used_predicted_fallback: bool = Field(description="Whether predictions were used because disclosed data was unavailable.")
    notes: list[str] = Field(description="Caveats about missing, converted, inconsistent, or sparse salary data.")
    evidence_by_metric: dict[str, list[str]] = Field(default_factory=dict, description="Posting UIDs supporting each salary count, share, percentile, and median.")


class EmployerCount(DescribedModel):
    """Employer posting count and its supporting evidence."""

    name: str = Field(description="Normalized employer name.")
    count: int = Field(ge=0, description="Number of relevant postings attributed to this employer.")
    posting_ids: list[str] = Field(description="Posting UIDs counted for this employer.")


class DemandStats(DescribedModel):
    """Deterministic measures of posting volume, recency, and employer mix."""

    total_relevant: int = Field(ge=0, description="Number of unique relevant postings analysed.")
    posted_last_7d: int = Field(ge=0, description="Relevant postings created within the last seven days.")
    posted_last_30d: int = Field(ge=0, description="Relevant postings created within the last 30 days.")
    pct_last_30d: float = Field(ge=0, le=100, description="Share of relevant postings created in the last 30 days.")
    top_employers: list[EmployerCount] = Field(description="Employers with the most relevant postings and evidence.")
    agency_share_pct: float | None = Field(default=None, ge=0, le=100, description="Share attributed to recruiting agencies, if known.")
    direct_employer_share_pct: float | None = Field(default=None, ge=0, le=100, description="Share attributed to direct employers, if known.")
    evidence_by_metric: dict[str, list[str]] = Field(default_factory=dict, description="Posting UIDs supporting each demand statistic; ratios include numerator and denominator evidence.")


class FxRateInfo(DescribedModel):
    """Provenance label and time for exchange rates used in salary conversion."""

    timestamp: datetime | None = Field(default=None, description="Timestamp of the exchange rate snapshot, when available.")
    label: str | None = Field(default=None, description="Rate provider or source label, or reason no FX rate was needed.")


class PostingEvidence(DescribedModel):
    """Minimal posting identity used to make market evidence auditable."""

    posting_id: str = Field(description="Stable source-qualified posting UID used in insight citations.")
    title: str = Field(description="Job title from the posting supporting the cited finding.")
    company: str = Field(description="Employer or agency name from the supporting posting.")
    url: str = Field(description="Source redirect URL for reviewing the supporting posting.")


class MarketStats(DescribedModel):
    """Computed market metrics and notes passed to narrative generation."""

    demand: DemandStats = Field(description="Posting volume, recency, and employer mix statistics.")
    salary: SalaryStats = Field(description="Compensation statistics and evidence provenance.")
    skills: list[SkillStat] = Field(max_length=15, description="Up to 15 most frequently requested normalized skills.")
    data_quality_notes: list[str] = Field(description="Limitations and coverage notes for this dataset.")
    fx_rates_used: FxRateInfo = Field(description="Timestamp and source label for rates applied to salary conversion.")
    evidence_postings: list[PostingEvidence] = Field(default_factory=list, description="Minimal title, company, and URL evidence ledger for citations in insights.")


class PostingSkillExtraction(DescribedModel):
    """Explicit skills and employer-type hint for one source posting."""

    posting_id: str = Field(description="UID of the input posting, copied exactly.")
    skills: list[str] = Field(description="Canonical names of skills explicitly present in the supplied snippet.")
    is_agency_post: bool = Field(description="Whether the posting explicitly identifies a recruitment agency as the poster.")


class BatchExtraction(DescribedModel):
    """Per-posting extraction result for one compact batch."""

    postings: list[PostingSkillExtraction] = Field(description="One extraction entry for each input posting, keyed by its posting UID.")


class InsightItem(DescribedModel):
    """One evidence-backed narrative observation in the final brief."""

    category: Literal["demand", "compensation", "skills", "ad_strategy"] = Field(description="Market dimension this insight addresses.")
    finding: str = Field(description="Concise insight grounded in the computed market statistics.")
    confidence: Literal["High", "Medium", "Low"] = Field(description="Confidence level supported by evidence volume and quality.")
    supporting_posting_count: int = Field(ge=0, description="Number of distinct postings supporting this insight.")
    evidence_ids: list[str] = Field(description="Posting UIDs that substantiate this insight.")
    caveat: str | None = Field(default=None, description="Important limitation or qualification for this insight.")


class SalaryBand(DescribedModel):
    """Recommended compensation interval, or unavailable when evidence is absent."""

    minimum: float | None = Field(default=None, ge=0, description="Recommended lower salary bound; null when reliable salary evidence is unavailable.")
    maximum: float | None = Field(default=None, ge=0, description="Recommended upper salary bound; null when reliable salary evidence is unavailable.")
    currency: str = Field(description="ISO 4217 currency code for the recommended range.")
    period: SalaryPeriod = Field(description="Time unit for the recommended salary range.")
    rationale: str = Field(description="Short explanation tying the range to market evidence and the request.")


class Recommendations(DescribedModel):
    """Practical title, compensation, and job-ad recommendations."""

    suggested_job_title: str = Field(description="Suggested title likely to match candidate search behavior.")
    recommended_salary_band: SalaryBand = Field(description="Suggested compensation range and its units.")
    top_skills_to_lead_jd: list[str] = Field(min_length=1, max_length=8, description="One to eight skills to feature prominently in the job description.")
    ad_strategy_tip: str = Field(description="One actionable job advertising recommendation.")


class HiringOutlook(DescribedModel):
    """Single categorical summary of expected hiring difficulty."""

    rating: Literal["Favourable", "Competitive", "Hard to fill"] = Field(description="Exactly one allowed hiring outlook label.")
    reason: str = Field(description="One-line reason for the selected hiring outlook.")


class RunNotes(DescribedModel):
    """Audit trail describing the user interaction and data gathered for a run."""

    questions_asked: list[str] = Field(description="Clarifying questions presented to the user.")
    answers_received: list[str] = Field(description="User answers to clarifying questions, in order.")
    raw_postings_fetched: int = Field(ge=0, description="Total raw postings fetched across all queries and pages.")
    unique_relevant_postings_analyzed: int = Field(ge=0, description="Unique relevant postings included in analysis.")
    duplicates_removed: int = Field(ge=0, description="Number of duplicate postings removed.")
    irrelevant_removed: int = Field(ge=0, description="Number of irrelevant postings filtered out.")
    broadening_steps_taken: list[str] = Field(description="Search broadening adjustments applied during the run.")
    assumptions_and_caveats: list[str] = Field(description="Assumptions and material limits on interpreting the results.")
    plan_edited_by_user: bool = Field(description="Whether the user changed the proposed search plan.")
    llm_model_used: str = Field(description="Model name used to draft the narrative, if any.")
    fallback_used: bool = Field(description="Whether a fallback model was used in this run.")
    adzuna_calls: int = Field(default=0, ge=0, description="Number of Adzuna HTTP requests made, including retries and pages.")
    source_api_calls: int = Field(default=0, ge=0, description="Total job-provider HTTP requests made during this run.")
    fallback_nodes: list[str] = Field(default_factory=list, description="Graph nodes that needed the configured fallback model.")
    input_tokens: int = Field(default=0, ge=0, description="Total input tokens reported for all model calls in this run.")
    output_tokens: int = Field(default=0, ge=0, description="Total output tokens reported for all model calls in this run.")
    total_tokens: int = Field(default=0, ge=0, description="Total input plus output tokens reported for all model calls in this run.")
    llm_unavailable: bool = Field(default=False, description="Whether a deterministic narrative was used because language models were unavailable.")
    deterministic_fallbacks: list[str] = Field(default_factory=list, description="Nodes that used deterministic fallback logic after a model failure.")


class MarketBrief(DescribedModel):
    """Complete client-ready talent market brief and its supporting run record."""

    role: str = Field(description="Role researched for the hiring request.")
    location: str = Field(description="Location researched for the hiring request.")
    summary: str = Field(description="Two to three sentences summarizing the market and main implication.")
    insights: list[InsightItem] = Field(min_length=3, description="At least three evidence-backed market observations.")
    recommendations: Recommendations = Field(description="Recommended title, pay range, lead skills, and ad strategy.")
    hiring_outlook: HiringOutlook = Field(description="One hiring difficulty label with a concise explanation.")
    run_notes: RunNotes = Field(description="Audit notes about clarification, data collection, and assumptions.")
    llm_unavailable: bool = Field(default=False, description="Whether narrative generation used deterministic content because model services were unavailable.")
    generated_at: datetime = Field(description="Timestamp when this brief was generated.")
