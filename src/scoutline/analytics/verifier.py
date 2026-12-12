"""Evidence and consistency checks for an LLM-authored market brief."""

from __future__ import annotations

import math
import re
from typing import Any

from scoutline.analytics.confidence import confidence_for
from scoutline.schemas import MarketBrief, MarketStats

_NUMBER = re.compile(r"(?<![\w:])[-+]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?%?(?![\w:])")


def _numeric_stats(value: Any) -> set[float]:
    """Collect numeric values from deterministic statistics, excluding booleans."""
    if isinstance(value, bool):
        return set()
    if isinstance(value, (int, float)):
        return {float(value), round(float(value), 2), float(round(value))}
    if isinstance(value, dict):
        return set().union(*(_numeric_stats(child) for child in value.values())) if value else set()
    if isinstance(value, (list, tuple)):
        return set().union(*(_numeric_stats(child) for child in value)) if value else set()
    return set()


def verify_brief(
    brief: MarketBrief,
    stats: MarketStats,
    unique_ids: set[str],
) -> list[str]:
    """Return human-readable problems in an otherwise schema-valid brief."""
    problems: list[str] = []
    total = stats.demand.total_relevant
    broadening = len(brief.run_notes.broadening_steps_taken)
    grounded_numbers = _numeric_stats(stats.model_dump(mode="json")) | {2.0, 3.0, 7.0, 30.0}

    if brief.hiring_outlook is None or brief.hiring_outlook.rating not in {
        "Favourable",
        "Competitive",
        "Hard to fill",
    }:
        problems.append("Hiring outlook is missing or has an unsupported rating.")
    if len(brief.insights) < 3:
        problems.append(f"Brief has {len(brief.insights)} insights; at least 3 are required.")

    for index, insight in enumerate(brief.insights, start=1):
        unknown_ids = sorted(set(insight.evidence_ids) - unique_ids)
        if unknown_ids:
            problems.append(
                f"Insight {index} cites posting IDs absent from the unique fetched set: {', '.join(unknown_ids)}."
            )
        if insight.supporting_posting_count > total:
            problems.append(
                f"Insight {index} supporting count {insight.supporting_posting_count} exceeds {total} relevant postings."
            )
        if insight.supporting_posting_count != len(set(insight.evidence_ids)):
            problems.append(
                f"Insight {index} supporting count does not match its distinct evidence IDs."
            )

        if insight.category == "compensation":
            evidence_count = stats.salary.disclosed_count
            predicted_only = stats.salary.used_predicted_fallback
        else:
            evidence_count = insight.supporting_posting_count
            predicted_only = False
        expected = confidence_for(
            insight.category,
            evidence_count,
            broadening_steps_taken=broadening,
            predicted_only=predicted_only,
        )
        if insight.confidence != expected:
            problems.append(
                f"Insight {index} confidence is {insight.confidence}, but the evidence thresholds require {expected}."
            )

    band = brief.recommendations.recommended_salary_band
    if stats.salary.p25 is not None and stats.salary.p75 is not None:
        if band.minimum is None or not math.isclose(band.minimum, stats.salary.p25, abs_tol=0.5):
            problems.append(
                f"Recommended salary minimum {band.minimum} does not match market p25 {stats.salary.p25} within rounding."
            )
        if band.maximum is None or not math.isclose(band.maximum, stats.salary.p75, abs_tol=0.5):
            problems.append(
                f"Recommended salary maximum {band.maximum} does not match market p75 {stats.salary.p75} within rounding."
            )
    elif band.minimum is not None or band.maximum is not None:
        problems.append("A numerical salary band was recommended without supported market quartiles.")
    if band.currency.upper() != stats.salary.currency.upper():
        problems.append(
            f"Recommended salary currency {band.currency} does not match stats currency {stats.salary.currency}."
        )
    if band.period != stats.salary.period:
        problems.append(
            f"Recommended salary period {band.period} does not match stats period {stats.salary.period}."
        )

    narrative_fields = [brief.summary, brief.hiring_outlook.reason]
    narrative_fields.extend(insight.finding for insight in brief.insights)
    narrative_fields.extend(insight.caveat for insight in brief.insights if insight.caveat)
    narrative_fields.extend((
        brief.recommendations.ad_strategy_tip,
        brief.recommendations.recommended_salary_band.rationale,
    ))
    for text in narrative_fields:
        for match in _NUMBER.finditer(text):
            token = match.group().rstrip("%")
            number = float(token.replace(",", ""))
            if not any(math.isclose(number, candidate, abs_tol=0.005) for candidate in grounded_numbers):
                problems.append(f"Brief contains ungrounded number {match.group()}.")
    return problems
