"""Conservative evidence-to-confidence mapping for narrative insight validation."""

from typing import Literal

from scoutline.analytics.constants import (
    DEMAND_SKILL_HIGH_MIN_POSTINGS,
    DEMAND_SKILL_MEDIUM_MIN_POSTINGS,
    SALARY_HIGH_MIN_DISCLOSED,
    SALARY_MEDIUM_MIN_DISCLOSED,
)

InsightCategory = Literal["demand", "compensation", "skills", "ad_strategy"]
Confidence = Literal["High", "Medium", "Low"]


def confidence_for(
    category: InsightCategory | str,
    evidence_count: int,
    *,
    broadening_steps_taken: int = 0,
    predicted_only: bool = False,
) -> Confidence:
    """Map evidence volume to a defendable confidence label.

    Demand and skill claims need at least 40 postings and no more than one
    broadening retry for High confidence; 15–39 (or 40+ after two retries) is
    Medium. Compensation requires
    15 disclosed salary observations for High and five for Medium because its
    median and quartiles are more sensitive to small samples. Predicted-only
    compensation remains Low regardless of the prediction count.
    """
    count = max(0, evidence_count)
    within_broadening_limit = broadening_steps_taken <= 1
    if category == "compensation":
        if predicted_only or count < SALARY_MEDIUM_MIN_DISCLOSED:
            return "Low"
        if count >= SALARY_HIGH_MIN_DISCLOSED:
            return "High"
        return "Medium"
    if count >= DEMAND_SKILL_HIGH_MIN_POSTINGS and within_broadening_limit:
        return "High"
    if count >= DEMAND_SKILL_MEDIUM_MIN_POSTINGS:
        return "Medium"
    return "Low"
