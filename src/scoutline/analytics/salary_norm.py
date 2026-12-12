"""Deterministic salary period inference, annualization, FX conversion, and stats."""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass
from datetime import UTC, datetime
from statistics import median, quantiles

from scoutline.analytics.constants import (
    COUNTRY_CURRENCY,
    FX_RATES_AS_OF,
    FX_RATES_PER_EUR_V1,
    PREDICTED_FALLBACK_MIN_DISCLOSED,
    SALARY_MAGNITUDE_RULES,
)
from scoutline.schemas import RawJobPosting, SalaryStats

_ANNUAL_CUES = re.compile(
    r"\b(?:per annum|p\.a\.|annually|annual(?:ly)?|yearly|per year)\b", re.IGNORECASE
)
_HOURLY_CUES = re.compile(r"\b(?:hourly|per hour|an hour|/\s*(?:hr|hour)s?)\b", re.IGNORECASE)
_DAILY_CUES = re.compile(r"\b(?:daily|per day|a day|/\s*day)\b", re.IGNORECASE)
_MONTHLY_CUES = re.compile(
    r"\b(?:monthly|per month|a month|/\s*(?:mo|month))\b|\bp\.?m\.?\b", re.IGNORECASE
)
_LAKH_CUES = re.compile(r"\b(?:lpa|lakhs?|lacs?)\b", re.IGNORECASE)
_SALARY_CONTEXT = re.compile(r"\b(?:salary|pay|compensation|wage|rate|earnings?)\b", re.IGNORECASE)
_AMOUNT_CONTEXT = re.compile(
    r"(?:[$₹£€]\s*\d[\d,.]*|\b(?:usd|inr|gbp|cad|aud)\s*\d[\d,.]*|\d[\d,.]*\s*(?:k|lpa|lakhs?|lacs?))",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class NormalizedSalary:
    """One annualized midpoint and its source classification."""

    posting_id: str
    annual_amount: float
    currency: str
    period_source: str
    predicted: bool


def _source_currency(posting: RawJobPosting) -> str | None:
    """Use an explicit source currency or a country-local default when absent."""
    return (
        posting.salary_currency or COUNTRY_CURRENCY.get(posting.country_code.lower()) or ""
    ).upper() or None


def _infer_period(
    posting: RawJobPosting, currency: str | None, amount: float
) -> tuple[str, float, str]:
    """Infer a source pay unit and multiplier, preferring explicit pay wording."""
    title = posting.title
    snippet = posting.description_snippet
    if _has_period_cue(_LAKH_CUES, title, snippet):
        # Adzuna's numeric salary fields are already native numbers, but an
        # LPA cue paired with a small value means the field is expressed in lakh.
        return "annual", (100_000.0 if amount < 1_000 else 1.0), "explicit LPA/lakh cue"
    explicit = [
        (period, multiplier, pattern)
        for period, multiplier, pattern in (
            ("hourly", 2_080.0, _HOURLY_CUES),
            ("daily", 260.0, _DAILY_CUES),
            ("monthly", 12.0, _MONTHLY_CUES),
            ("annual", 1.0, _ANNUAL_CUES),
        )
        if _has_period_cue(pattern, title, snippet)
    ]
    if len(explicit) > 1:
        return "unknown", 1.0, "conflicting explicit period cues"
    if explicit:
        period, multiplier, _ = explicit[0]
        return period, multiplier, f"explicit {period} cue"

    if posting.salary_period not in (None, "unknown"):
        multiplier = {"hourly": 2_080.0, "daily": 260.0, "monthly": 12.0, "annual": 1.0}[
            posting.salary_period
        ]
        return posting.salary_period, multiplier, "source period field"

    if currency is not None:
        for maximum, period in _magnitude_rules(currency):
            if amount <= maximum:
                multiplier = {
                    "hourly": 2_080.0,
                    "daily": 260.0,
                    "monthly": 12.0,
                    "annual": 1.0,
                }.get(period, 1.0)
                return period, multiplier, "documented magnitude heuristic"
    return "unknown", 1.0, "period could not be inferred"


def _has_period_cue(pattern: re.Pattern[str], title: str, snippet: str) -> bool:
    """Require title cues directly, or nearby pay context for description cues."""
    if pattern.search(title):
        return True
    for match in pattern.finditer(snippet):
        start = max(0, match.start() - 50)
        end = min(len(snippet), match.end() + 50)
        nearby = snippet[start:end]
        if _SALARY_CONTEXT.search(nearby) or _AMOUNT_CONTEXT.search(nearby):
            return True
    return False


def _magnitude_rules(currency: str) -> tuple[tuple[float, str], ...]:
    """Load the currency's explicit thresholds from the shared constants table."""
    return SALARY_MAGNITUDE_RULES.get(currency, ())


def convert_currency(amount: float, source: str, target: str) -> float | None:
    """Convert using the pinned ECB reference table; return None if unsupported."""
    source_code, target_code = source.upper(), target.upper()
    if source_code == target_code:
        return amount
    source_rate = FX_RATES_PER_EUR_V1.get(source_code)
    target_rate = FX_RATES_PER_EUR_V1.get(target_code)
    if source_rate is None or target_rate is None:
        return None
    return (amount / source_rate) * target_rate


def normalize_salary(posting: RawJobPosting, target_currency: str) -> NormalizedSalary | None:
    """Return this posting's annualized, converted midpoint, or None if unusable."""
    values = [
        value
        for value in (posting.salary_min, posting.salary_max)
        if value is not None and value > 0
    ]
    if not values:
        return None
    source_currency = _source_currency(posting)
    if source_currency is None:
        return None
    midpoint = sum(values) / len(values)
    period, multiplier, period_source = _infer_period(posting, source_currency, max(values))
    if period == "unknown":
        return None
    annual_amount = midpoint * multiplier
    converted = convert_currency(annual_amount, source_currency, target_currency)
    if converted is None:
        return None
    return NormalizedSalary(
        posting_id=posting.uid,
        annual_amount=converted,
        currency=target_currency.upper(),
        period_source=period_source,
        predicted=posting.salary_is_predicted,
    )


def _quartiles(values: list[float]) -> tuple[float | None, float | None]:
    """Calculate inclusive 25th and 75th percentiles for four or more values."""
    if len(values) < 4:
        return None, None
    result = quantiles(values, n=4, method="inclusive")
    return result[0], result[2]


def compute_salary_stats(
    postings: list[RawJobPosting],
    target_currency: str,
    *,
    fallback_min_disclosed: int = PREDICTED_FALLBACK_MIN_DISCLOSED,
) -> SalaryStats:
    """Compute disclosed-pay statistics, using predictions only as a labelled fallback."""
    if fallback_min_disclosed < 1:
        raise ValueError("fallback_min_disclosed must be positive")

    raw_salaries = [
        posting
        for posting in postings
        if any(
            value is not None and value > 0 for value in (posting.salary_min, posting.salary_max)
        )
    ]
    disclosed = [posting for posting in raw_salaries if not posting.salary_is_predicted]
    predicted = [posting for posting in raw_salaries if posting.salary_is_predicted]
    disclosed_values = [
        normalized
        for posting in disclosed
        if (normalized := normalize_salary(posting, target_currency))
    ]
    predicted_values = [
        normalized
        for posting in predicted
        if (normalized := normalize_salary(posting, target_currency))
    ]
    normalized_values = [*disclosed_values, *predicted_values]

    used_fallback = len(disclosed) < fallback_min_disclosed and bool(predicted_values)
    if used_fallback:
        selected = predicted_values
    elif disclosed_values:
        selected = disclosed_values
    else:
        selected = []

    notes: list[str] = []
    if used_fallback:
        notes.append(
            f"Used predicted salaries as a labelled fallback because disclosed salary count "
            f"({len(disclosed)}) is below {fallback_min_disclosed}; predicted and disclosed values were not mixed."
        )
    if not raw_salaries:
        notes.append("No postings included salary values.")
    elif not selected:
        notes.append(
            "Salary values could not be normalized because period, currency, or FX support was unavailable."
        )
    if raw_salaries and not disclosed:
        notes.append(
            "No employer-disclosed salary values were available; all supplied salary values were predicted."
        )
    inferred_currency_count = sum(
        posting.salary_currency is None
        and posting.country_code.lower() in {"us", "in", "gb", "ca", "au"}
        for posting in raw_salaries
    )
    if inferred_currency_count:
        notes.append(
            f"Currency was inferred from the posting country for {inferred_currency_count} posting(s) because the source omitted it."
        )
    period_sources = Counter(item.period_source for item in normalized_values)
    if period_sources:
        source_summary = ", ".join(
            f"{name}: {count}" for name, count in sorted(period_sources.items())
        )
        notes.append(f"Pay periods were resolved from these sources: {source_summary}.")
    if raw_salaries and not normalized_values:
        notes.append(
            "Source salary records did not include a usable pay period or a supported currency conversion."
        )
    elif len(normalized_values) < len(raw_salaries):
        notes.append(
            f"Excluded {len(raw_salaries) - len(normalized_values)} salary record(s) whose period or currency could not be normalized."
        )
    if len(selected) < 4:
        notes.append(
            f"Quartiles skipped because only {len(selected)} usable salary values were available; four are required."
        )

    outliers: list[str] = []
    inliers = selected
    initial_p25, initial_p75 = _quartiles([item.annual_amount for item in selected])
    if initial_p25 is not None and initial_p75 is not None:
        iqr = initial_p75 - initial_p25
        lower_fence = initial_p25 - 1.5 * iqr
        upper_fence = initial_p75 + 1.5 * iqr
        inliers = [item for item in selected if lower_fence <= item.annual_amount <= upper_fence]
        outliers = [item.posting_id for item in selected if item not in inliers]
        if outliers:
            notes.append(
                f"Excluded {len(outliers)} Tukey-fence outlier(s) from median and quartile calculations."
            )

    values = [item.annual_amount for item in inliers]
    p25, p75 = _quartiles(values)
    if values and p25 is None:
        notes.append("Quartiles skipped after outlier removal left fewer than four salary values.")
    used_ids = [item.posting_id for item in inliers]
    disclosed_ids = [posting.uid for posting in disclosed]
    predicted_ids = [posting.uid for posting in predicted]
    any_salary_ids = [posting.uid for posting in raw_salaries]
    all_relevant_ids = [posting.uid for posting in postings]
    return SalaryStats(
        disclosed_count=len(disclosed),
        predicted_count=len(predicted),
        total_with_any_salary=len(raw_salaries),
        disclosed_share_pct=(len(disclosed) / len(postings) * 100.0) if postings else 0.0,
        no_salary_share_pct=(
            (len(postings) - len(raw_salaries)) / len(postings) * 100.0 if postings else 0.0
        ),
        currency=target_currency.upper(),
        period="annual",
        median=median(values) if values else None,
        p25=p25,
        p75=p75,
        supporting_ids=used_ids,
        outliers_flagged=outliers,
        used_predicted_fallback=used_fallback,
        notes=notes,
        evidence_by_metric={
            "disclosed_count": disclosed_ids,
            "predicted_count": predicted_ids,
            "total_with_any_salary": any_salary_ids,
            "disclosed_share_pct": all_relevant_ids,
            "no_salary_share_pct": all_relevant_ids,
            "median": used_ids,
            "p25": used_ids if p25 is not None else [],
            "p75": used_ids if p75 is not None else [],
            "outliers_flagged": outliers,
        },
    )


def fx_rate_info_timestamp() -> datetime:
    """Return the static FX version date as midnight UTC for MarketStats."""
    return datetime.combine(FX_RATES_AS_OF, datetime.min.time(), tzinfo=UTC)


__all__ = ["NormalizedSalary", "compute_salary_stats", "convert_currency", "normalize_salary"]
