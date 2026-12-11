"""Tests for deterministic graph-state reducers."""

from scoutline.schemas import RawJobPosting
from scoutline.state import merge_postings


def posting(source_id: str, title: str | None = None) -> RawJobPosting:
    """Build a small valid posting for reducer tests."""
    return RawJobPosting(
        source="adzuna",
        source_id=source_id,
        title=title or f"Role {source_id}",
        company="Example Co",
        location_display="London",
        country_code="GB",
        description_snippet="A role description.",
        redirect_url=f"https://example.test/jobs/{source_id}",
        salary_is_predicted=False,
    )


def test_merge_postings_is_idempotent() -> None:
    """Reapplying an already merged batch does not add duplicate records."""
    first = posting("1")
    second = posting("2")
    merged = merge_postings([first, second], [first, second])

    assert merged == [first, second]


def test_merge_postings_preserves_first_seen_order() -> None:
    """Existing records stay in order and only new UIDs append."""
    first = posting("1")
    second = posting("2")
    third = posting("3")
    same_uid_later = posting("2", title="Updated duplicate")

    merged = merge_postings([first, second], [third, same_uid_later])

    assert [item.uid for item in merged] == ["adzuna:1", "adzuna:2", "adzuna:3"]
    assert merged[1].title == "Role 2"
