"""API projection tests that guard raw job records from client responses."""

from scoutline.app import _public_state


def test_public_state_returns_summary_counts_without_raw_postings() -> None:
    projection = _public_state({
        "values": {
            "raw_postings": [{"uid": "adzuna:private-record"}],
            "unique_postings": [{"uid": "adzuna:private-record"}],
            "fetch_errors": ["adzuna: page timed out"],
        },
        "__interrupt__": (),
    })

    assert projection["status"] == "running"
    assert projection["raw_postings_fetched"] == 1
    assert projection["unique_relevant_postings"] == 1
    assert projection["fetch_errors"] == ["adzuna: page timed out"]
    assert "raw_postings" not in projection
    assert "private-record" not in str(projection)
