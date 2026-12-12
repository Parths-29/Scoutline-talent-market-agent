"""Small pure routing functions for the flat Scoutline graph."""

from __future__ import annotations

from typing import Any

from langgraph.types import Send

from scoutline.config import Settings

MAX_FETCH_TOOL_TURNS = 12


def route_after_clarity(state: dict[str, Any]) -> str:
    """Skip clarification for clear requests or after the two-round limit."""
    if state.get("is_clear") or state.get("clarification_rounds", 0) >= 2:
        return "plan_search"
    return "clarify_with_user"


def route_after_fetch_agent(state: dict[str, Any]) -> str:
    """Run a requested tool call until the bounded fetch-turn limit is reached."""
    messages = state.get("fetch_messages", [])
    latest = messages[-1] if messages else None
    if (
        latest is not None
        and getattr(latest, "tool_calls", None)
        and state.get("fetch_tool_rounds", 0) <= MAX_FETCH_TOOL_TURNS
    ):
        return "tools"
    return "dedupe_and_evaluate"


def route_after_dedupe(state: dict[str, Any], settings: Settings) -> str | list[Send]:
    """Broaden when thin, use a no-data path when empty, otherwise fan out."""
    postings_by_uid = {}
    for posting in state.get("unique_postings", []):
        postings_by_uid.setdefault(posting.uid, posting)
    postings = list(postings_by_uid.values())
    count = len(postings)
    if count < settings.min_unique_postings and state.get("search_attempts", 0) < settings.max_broaden_retries:
        return "broaden_plan"
    if count == 0:
        return "compute_stats"

    batch_size = min(60, max(1, settings.batch_size))
    batches = [postings[index:index + batch_size] for index in range(0, count, batch_size)]
    return [
        Send("analyze_batch", {"batch_id": f"batch-{index + 1:03d}", "postings": batch})
        for index, batch in enumerate(batches)
    ]


def route_after_verify(state: dict[str, Any]) -> str:
    """Allow one repair draft, then finish with any remaining verifier warnings."""
    if state.get("verification_errors") and state.get("repair_attempts", 0) < 1:
        return "write_brief"
    return "end"
