"""Deterministic demand, employer, skill, compensation, and market metrics."""

from __future__ import annotations

import re
from collections import defaultdict
from datetime import UTC, datetime

from scoutline.analytics.constants import FX_RATES_LABEL
from scoutline.analytics.salary_norm import compute_salary_stats, fx_rate_info_timestamp
from scoutline.analytics.skills import count_skills, extract_dictionary_skills, merge_llm_skills
from scoutline.schemas import (
    DemandStats,
    EmployerCount,
    MarketStats,
    PostingEvidence,
    RawJobPosting,
    SearchPlan,
)

_AGENCY_SIGNALS = re.compile(
    r"\b(?:staffing|recruit(?:ment|ing)|talent acquisition|employment agency|consult(?:ing|ancy)|headhunt(?:ing)?)\b",
    re.IGNORECASE,
)


def _utc(value: datetime) -> datetime:
    """Treat naive source timestamps as UTC and normalize aware timestamps."""
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def is_agency_heuristic(posting: RawJobPosting) -> bool:
    """Classify a posting as agency-like using employer/snippet signal words."""
    return bool(_AGENCY_SIGNALS.search(f"{posting.company} {posting.description_snippet}"))


def compute_demand_stats(
    postings: list[RawJobPosting],
    now: datetime | None = None,
    agency_by_posting: dict[str, bool | None] | None = None,
) -> DemandStats:
    """Compute posting volume, recency, employer counts, and agency heuristic shares."""
    current = _utc(now or datetime.now(UTC))
    seven_day: list[str] = []
    thirty_day: list[str] = []
    employers: dict[str, list[str]] = defaultdict(list)
    display_names: dict[str, str] = {}
    agency_ids: list[str] = []

    for posting in postings:
        uid = posting.uid
        if posting.created is not None:
            age = current - _utc(posting.created)
            if 0 <= age.total_seconds() <= 7 * 24 * 60 * 60:
                seven_day.append(uid)
            if 0 <= age.total_seconds() <= 30 * 24 * 60 * 60:
                thirty_day.append(uid)
        employer_name = posting.company.strip() or "Unknown employer"
        key = employer_name.casefold()
        employers[key].append(uid)
        display_names.setdefault(key, employer_name)
        classified = (agency_by_posting or {}).get(uid)
        is_agency = is_agency_heuristic(posting) if classified is None else classified
        if is_agency:
            agency_ids.append(uid)

    ordered_employers = sorted(
        employers.items(), key=lambda row: (-len(row[1]), display_names[row[0]].casefold())
    )
    top_employers = [
        EmployerCount(name=display_names[key], count=len(ids), posting_ids=ids)
        for key, ids in ordered_employers[:5]
    ]
    total = len(postings)
    all_ids = [posting.uid for posting in postings]
    agency_id_set = set(agency_ids)
    direct_ids = [uid for uid in all_ids if uid not in agency_id_set]
    evidence = {
        "total_relevant": all_ids,
        "posted_last_7d": seven_day,
        "posted_last_30d": thirty_day,
        "pct_last_30d": all_ids,
        "agency_share_pct": all_ids,
        "direct_employer_share_pct": all_ids,
    }
    return DemandStats(
        total_relevant=total,
        posted_last_7d=len(seven_day),
        posted_last_30d=len(thirty_day),
        pct_last_30d=round(len(thirty_day) / total * 100.0, 2) if total else 0.0,
        top_employers=top_employers,
        agency_share_pct=round(len(agency_ids) / total * 100.0, 2) if total else None,
        direct_employer_share_pct=round(len(direct_ids) / total * 100.0, 2) if total else None,
        evidence_by_metric=evidence,
    )


def compute_market_stats(
    postings: list[RawJobPosting],
    plan: SearchPlan,
    target_currency: str,
    *,
    now: datetime | None = None,
    skills_by_posting: dict[str, set[str]] | None = None,
    agency_by_posting: dict[str, bool | None] | None = None,
    broadening_steps_taken: int = 0,
) -> MarketStats:
    """Assemble a fully deterministic market statistics object with evidence IDs."""
    demand = compute_demand_stats(postings, now, agency_by_posting)
    by_uid = skills_by_posting or {}
    posting_skills = [
        (
            posting,
            merge_llm_skills(extract_dictionary_skills(posting), by_uid.get(posting.uid, set())),
        )
        for posting in postings
    ]
    skills = count_skills(posting_skills)[:15]
    salary = compute_salary_stats(postings, target_currency)

    quality_notes = [
        "Agency versus direct-employer shares use explicit text classification when available and keyword heuristics otherwise; these employer types are not independently verified."
    ]
    if broadening_steps_taken:
        quality_notes.append(
            f"Search was broadened {broadening_steps_taken} time(s); interpret coverage with that scope change in mind."
        )
    country_mismatches = sum(
        posting.country_code.casefold() != plan.country_code.casefold() for posting in postings
    )
    if country_mismatches:
        quality_notes.append(
            f"{country_mismatches} posting(s) did not match the requested country code {plan.country_code.upper()}."
        )
    missing_dates = sum(posting.created is None for posting in postings)
    if missing_dates:
        quality_notes.append(
            f"Creation date was missing for {missing_dates} of {len(postings)} relevant postings."
        )
    quality_notes.extend(salary.notes)
    quality_notes.append(f"Currency conversions use {FX_RATES_LABEL}.")
    return MarketStats(
        demand=demand,
        salary=salary,
        skills=skills,
        data_quality_notes=quality_notes,
        fx_rates_used={"timestamp": fx_rate_info_timestamp(), "label": FX_RATES_LABEL},
        evidence_postings=[
            PostingEvidence(
                posting_id=posting.uid,
                title=posting.title,
                company=posting.company,
                url=posting.redirect_url,
            )
            for posting in postings
        ],
    )
