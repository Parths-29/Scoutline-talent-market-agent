"""Documented thresholds, heuristics, and immutable FX constants for analytics."""

from datetime import date

# Small samples make quartile-based market guidance unstable; the confidence
# rules keep labels conservative until there is enough coverage to compare.
DEMAND_SKILL_HIGH_MIN_POSTINGS = 40
DEMAND_SKILL_MEDIUM_MIN_POSTINGS = 15
SALARY_HIGH_MIN_DISCLOSED = 15
SALARY_MEDIUM_MIN_DISCLOSED = 5
PREDICTED_FALLBACK_MIN_DISCLOSED = 5


# Fallback salary magnitude rules, using the highest supplied bound in the
# currency's native units. Explicit period text or a source period always wins.
# Rows are (maximum inclusive amount, inferred period); the final row is annual.
SALARY_MAGNITUDE_RULES: dict[str, tuple[tuple[float, str], ...]] = {
    "USD": (
        (4.99, "unknown"),
        (250, "hourly"),
        (2_500, "daily"),
        (25_000, "monthly"),
        (float("inf"), "annual"),
    ),
    "CAD": (
        (4.99, "unknown"),
        (250, "hourly"),
        (2_500, "daily"),
        (25_000, "monthly"),
        (float("inf"), "annual"),
    ),
    "AUD": (
        (4.99, "unknown"),
        (300, "hourly"),
        (3_000, "daily"),
        (30_000, "monthly"),
        (float("inf"), "annual"),
    ),
    "GBP": (
        (4.99, "unknown"),
        (200, "hourly"),
        (2_000, "daily"),
        (20_000, "monthly"),
        (float("inf"), "annual"),
    ),
    "EUR": (
        (4.99, "unknown"),
        (250, "hourly"),
        (2_500, "daily"),
        (25_000, "monthly"),
        (float("inf"), "annual"),
    ),
    "INR": (
        (49.99, "unknown"),
        (500, "hourly"),
        (10_000, "daily"),
        (500_000, "monthly"),
        (float("inf"), "annual"),
    ),
}


# ECB reference rates for 2026-12-11, quoted as units of each currency per EUR.
# Reference rates are for information, not transaction pricing. Keeping this
# table static and versioned makes a report reproducible; replace the provider
# boundary in a later change if live FX is needed.
FX_RATES_PER_EUR_V1: dict[str, float] = {
    "EUR": 1.0,
    "USD": 1.0820,
    "GBP": 0.83505,
    "INR": 100.0040,
    "CAD": 1.5524,
    "AUD": 1.6561,
}
FX_RATES_AS_OF: date = date(2026, 12, 11)
FX_RATES_LABEL = "Scoutline FX v1 / ECB reference rates, 2026-12-11 (currency units per EUR)"


# Country defaults are used only when a posting source omits its currency.
COUNTRY_CURRENCY: dict[str, str] = {
    "au": "AUD",
    "ca": "CAD",
    "gb": "GBP",
    "in": "INR",
    "us": "USD",
}
