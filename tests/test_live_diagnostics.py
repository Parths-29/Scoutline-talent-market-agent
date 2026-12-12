"""Tests for offline numeric claim checks used by the live shakedown."""

from scripts.check_brief_numbers import ungrounded_numbers
from scripts.live_smoke import _pause_events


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


def test_number_checker_accepts_support_count_grounded_by_valid_evidence_ids() -> None:
    markdown = """## Insights
**Supporting postings:** 2
**Evidence IDs:** `adzuna:1`, `adzuna:2`
The market covers 999 postings.
"""
    stats = {"market_stats": {"evidence_postings": [{"posting_id": "adzuna:1"}, {"posting_id": "adzuna:2"}]}}

    findings = ungrounded_numbers(markdown, stats)

    assert findings == [{"number": "999", "line": "The market covers 999 postings."}]


def test_pause_log_labels_clarification_and_plan_approval() -> None:
    events = _pause_events([
        {"prompt": "Which engineering discipline?", "response": "Software"},
        {"prompt": "Approve, edit, or reject? [a/e/r]", "response": "a"},
    ])

    assert [event["type"] for event in events] == ["clarification", "plan_approval"]
