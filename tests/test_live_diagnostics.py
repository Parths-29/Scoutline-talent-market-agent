"""Tests for offline numeric claim checks used by the live shakedown."""

from scripts.check_brief_numbers import ungrounded_numbers


def test_number_checker_ignores_dates_headings_and_evidence_appendix() -> None:
    markdown = """# Brief
**Generated:** 2026-12-12 00:00 UTC
### 1. Demand
There are 35 relevant postings, representing 18% of the sample.
## Evidence appendix
- [Posting](https://example.test/123) (`adzuna:123`)
"""

    findings = ungrounded_numbers(markdown, {"market_stats": {"demand": {"total_relevant": 35}}})

    assert findings == [{
        "number": "18%",
        "line": "There are 35 relevant postings, representing 18% of the sample.",
    }]
