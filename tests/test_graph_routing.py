"""Pure conditional-routing and broadening tests for the research graph."""

from dataclasses import replace

from langchain_core.messages import AIMessage
from langgraph.types import Send

from scoutline.config import load_settings
from scoutline.nodes.broadening import broaden_search_plan
from scoutline.nodes.routing import (
    route_after_clarity,
    route_after_dedupe,
    route_after_fetch_agent,
    route_after_verify,
)
from scoutline.schemas import SearchPlan


def plan() -> SearchPlan:
    return SearchPlan(
        title_variants=["Senior Data Analyst", "Senior Analytics Specialist"],
        location="Bangalore", country_code="IN", exclude_terms=[], seniority="senior",
        work_mode="remote", max_age_days=30, target_postings=40, pages_per_query=2,
        rationale="Related analytics titles cover the requested role.",
    )


def test_route_after_clarity_honors_clear_and_round_limit() -> None:
    assert route_after_clarity({"is_clear": True, "clarification_rounds": 0}) == "plan_search"
    assert route_after_clarity({"is_clear": False, "clarification_rounds": 0}) == "clarify_with_user"
    assert route_after_clarity({"is_clear": False, "clarification_rounds": 2}) == "plan_search"


def test_dedupe_route_broadens_then_sends_postings_in_bounded_batches() -> None:
    settings = replace(load_settings(env_file=None), min_unique_postings=2, max_broaden_retries=2, batch_size=1)
    posting = lambda uid: type("Posting", (), {"uid": uid})()
    assert route_after_dedupe({"unique_postings": [posting("a")], "search_attempts": 0}, settings) == "broaden_plan"
    sends = route_after_dedupe({"unique_postings": [posting("a"), posting("b")], "search_attempts": 2}, settings)
    assert all(isinstance(send, Send) for send in sends)
    assert [send.arg["batch_id"] for send in sends] == ["batch-001", "batch-002"]
    assert route_after_dedupe({"unique_postings": [], "search_attempts": 2}, settings) == "compute_stats"


def test_send_fanout_batches_only_unique_postings() -> None:
    settings = replace(load_settings(env_file=None), min_unique_postings=1, batch_size=2)
    first, duplicate, second, third = [type("Posting", (), {"uid": uid})() for uid in ("a", "a", "b", "c")]
    sends = route_after_dedupe(
        {"unique_postings": [first, duplicate, second, third], "search_attempts": 2}, settings,
    )

    assert len(sends) == 2
    assert [posting.uid for send in sends for posting in send.arg["postings"]] == ["a", "b", "c"]


def test_default_minimum_unique_threshold_of_15_controls_broadening() -> None:
    settings = replace(load_settings(env_file=None), max_broaden_retries=2)
    assert settings.min_unique_postings == 15
    postings = lambda count: [type("Posting", (), {"uid": str(index)})() for index in range(count)]
    assert route_after_dedupe({"unique_postings": postings(14), "search_attempts": 0}, settings) == "broaden_plan"
    assert isinstance(route_after_dedupe({"unique_postings": postings(15), "search_attempts": 0}, settings), list)


def test_other_routes_bound_tool_loop_and_brief_repair() -> None:
    assert route_after_fetch_agent({"fetch_messages": [AIMessage(content="done")]}) == "dedupe_and_evaluate"
    assert route_after_fetch_agent({"fetch_messages": [AIMessage(content="", tool_calls=[{"name": "search_jobs", "args": {}, "id": "c1"}])], "fetch_tool_rounds": 1}) == "tools"
    assert route_after_verify({"verification_errors": ["bad evidence"], "repair_attempts": 0}) == "write_brief"
    assert route_after_verify({"verification_errors": ["still bad"], "repair_attempts": 1}) == "end"


def test_plan_broadening_uses_two_fixed_stages() -> None:
    first, note_one = broaden_search_plan(plan(), 1, "Data Analyst")
    second, note_two = broaden_search_plan(first, 2, "Data Analyst")
    assert first.seniority is None and first.work_mode == "any"
    assert len(first.title_variants) >= 2
    assert "Step 1" in note_one
    assert second.location == "Karnataka, India" and second.max_age_days == 60
    assert "Step 2" in note_two
