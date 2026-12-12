"""Graph integration tests with fake models, a fake job provider, and saved job shapes."""

from __future__ import annotations

import ast
import json
import re
import uuid
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path

from langchain_core.messages import AIMessage
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command

from scoutline import graph as graph_module
from scoutline.config import load_settings
from scoutline.llm import StructuredCallError, StructuredCallResult
from scoutline.schemas import (
    BatchExtraction,
    ClarityAssessment,
    HiringOutlook,
    InsightItem,
    MarketBrief,
    MarketStats,
    PostingSkillExtraction,
    RawJobPosting,
    Recommendations,
    RunNotes,
    SalaryBand,
    SearchPlan,
)
from scoutline.tools.jobs_api import JobSourceRouter, build_search_jobs_tool, parse_adzuna_record

_FIXTURE = json.loads((Path(__file__).parent / "fixtures" / "adzuna_in_data_analyst.json").read_text(encoding="utf-8"))


def _posting(index: int) -> RawJobPosting:
    """Build a unique source posting with explicit deterministic skill evidence."""
    fixture_row = _FIXTURE["results"][index]
    posting = parse_adzuna_record(fixture_row, "in")
    return posting.model_copy(update={
        "source_id": "bad" if index == 0 else str(index),
        "title": "Data Analyst",
        "company": f"Example Employer {index}",
        "location_display": "Bengaluru",
        "city": "Bengaluru",
        "description_snippet": posting.description_snippet + " SQL and Python are required.",
        "redirect_url": f"https://example.test/jobs/{index}",
        "created": datetime(2026, 12, 1, tzinfo=UTC),
        "salary_min": None,
        "salary_max": None,
        "salary_currency": None,
        "salary_period": None,
        "salary_is_predicted": False,
        "merged_duplicate_ids": [],
    })


class _Provider:
    name = "adzuna"

    def __init__(self, postings: list[RawJobPosting]):
        self.postings = postings
        self.calls = 0
        self.searches = []

    def search(self, query, location, country_code, page, results_per_page, max_age_days):
        self.calls += 1
        self.searches.append((query, location, country_code, page, max_age_days))
        return self.postings[:results_per_page]


class _FakeAgentModel:
    """Call the injected tool on alternating turns to model a short tool loop."""

    def __init__(self):
        self.turns = 0

    def bind_tools(self, tools, **kwargs):
        self.tool_name = tools[0].name
        return self

    def invoke(self, messages):
        self.turns += 1
        if self.turns % 2 == 0:
            return AIMessage(content="All approved title variants have been searched.")
        prompt = messages[0].content
        match = re.search(r"Approved plan: (\{.*?\})\nRaw postings", prompt, re.DOTALL)
        plan = json.loads(match.group(1)) if match else {
            "title_variants": ["Data Analyst"], "location": "Bengaluru, India", "country_code": "IN"
        }
        query = plan["title_variants"][(self.turns // 2) % len(plan["title_variants"])]
        return AIMessage(content="", tool_calls=[{
            "name": self.tool_name,
            "args": {"query": query, "location": plan["location"], "country_code": plan["country_code"], "pages": 1, "max_age_days": 30},
            "id": f"call-{self.turns}",
        }])


def _fake_structured(schema, messages, *, node_name, settings, temperature=0.1):
    """Return deterministic structured outputs or fail the deliberately bad batch."""
    contents = "\n".join(str(getattr(message, "content", message.get("content", "") if isinstance(message, dict) else "")) for message in messages)
    if schema is ClarityAssessment:
        raw = re.search(r"Raw request: (.*?)\nAnswers so far:", contents, re.DOTALL).group(1)
        rounds_match = re.search(r"clarification_rounds: (\d+)", contents)
        rounds = int(rounds_match.group(1)) if rounds_match else 0
        always_vague = "always vague" in raw.casefold()
        clear = not always_vague and ("engineer" not in raw.casefold() or rounds > 0)
        output = ClarityAssessment(
            is_clear=clear,
            normalized_role="Data Analyst" if "analyst" in raw.casefold() else "Engineer",
            normalized_location="Bengaluru, India" if "bangalore" in raw.casefold() or "bengaluru" in raw.casefold() else "Texas",
            country_code="IN" if "bangalore" in raw.casefold() or "bengaluru" in raw.casefold() else "US",
            questions=[] if clear else ["Which engineering discipline should I research?"],
            reason="The role and location are specific." if clear else "Engineer can refer to several different job families.",
        )
    elif schema is SearchPlan:
        context = ast.literal_eval(str(messages[-1].content))
        role = context["role"]
        output = SearchPlan(
            title_variants=[role, f"{role} specialist"], location=context["location"],
            country_code=context["country_code"], exclude_terms=[], seniority=context.get("seniority"),
            work_mode=context["work_mode"], max_age_days=30, target_postings=2,
            pages_per_query=1, rationale="These are related titles for the requested market.",
        )
    elif schema is BatchExtraction:
        compact = ast.literal_eval(str(messages[-1].content))
        if any(row["id"] == "adzuna:bad" for row in compact):
            raise StructuredCallError(
                "deliberate batch failure",
                [{"node": node_name, "model": "fake-primary", "attempt": 3, "elapsed_ms": 2.0}],
            )
        output = BatchExtraction(postings=[
            PostingSkillExtraction(posting_id=row["id"], skills=["Python"], is_agency_post=False)
            for row in compact
        ])
    elif schema is MarketBrief:
        payload = json.loads(str(messages[1].content))
        stats = MarketStats.model_validate(payload["market_stats"])
        context = payload["run_context"]
        all_ids = stats.demand.evidence_by_metric.get("total_relevant", [])
        skill_stat = stats.skills[0] if stats.skills else None
        bands = (stats.salary.p25 or 0, stats.salary.p75 or 0)
        output = MarketBrief(
            role=context["role"], location=context["location"],
            summary="The sample shows a modest hiring market. Use the observed evidence cautiously.",
            insights=[
                InsightItem(category="demand", finding="The sample has some relevant postings.", confidence=context["suggested_confidence_by_category"]["demand"], supporting_posting_count=stats.demand.total_relevant, evidence_ids=all_ids),
                InsightItem(category="compensation", finding="Disclosed pay evidence is limited.", confidence=context["suggested_confidence_by_category"]["compensation"], supporting_posting_count=stats.salary.disclosed_count, evidence_ids=stats.salary.supporting_ids),
                InsightItem(category="skills", finding="Python appears in the job requirements.", confidence=context["suggested_confidence_by_category"]["skills"], supporting_posting_count=skill_stat.count if skill_stat else 0, evidence_ids=skill_stat.posting_ids if skill_stat else []),
                InsightItem(category="ad_strategy", finding="Lead with Python and publish pay details.", confidence=context["suggested_confidence_by_category"]["ad_strategy"], supporting_posting_count=len(all_ids), evidence_ids=all_ids),
            ],
            recommendations=Recommendations(
                suggested_job_title=context["role"],
                recommended_salary_band=SalaryBand(minimum=bands[0], maximum=bands[1], currency=stats.salary.currency, period=stats.salary.period, rationale="Use observed quartiles when available."),
                top_skills_to_lead_jd=[skill_stat.skill if skill_stat else "SQL"],
                ad_strategy_tip="Lead with the measured skill and disclose the salary range.",
            ),
            hiring_outlook=HiringOutlook(rating="Competitive", reason="The observed sample supports a cautious outlook."),
            run_notes=RunNotes(questions_asked=[], answers_received=[], raw_postings_fetched=0, unique_relevant_postings_analyzed=0, duplicates_removed=0, irrelevant_removed=0, broadening_steps_taken=[], assumptions_and_caveats=[], plan_edited_by_user=False, llm_model_used="fake", fallback_used=False),
            generated_at=datetime(2026, 12, 12, tzinfo=UTC),
        )
    else:
        raise AssertionError(f"Unexpected schema in fake: {schema}")
    return StructuredCallResult(output=output, telemetry=[{"node": node_name, "model": "fake-primary", "attempt": 1, "elapsed_ms": 1.0}])


def _build_test_graph(
    monkeypatch, postings, *, minimum=2, batch_size=1, checkpointer=None, checkpoint_path=None,
):
    """Build a real graph/checkpointer/tool loop with only model and provider calls faked."""
    from scoutline.nodes import analysis, brief, intake, search

    settings = replace(
        load_settings(env_file=None), gemini_api_key="fake-key", gemini_model="fake-primary",
        gemini_fallback_model="fake-fallback", min_unique_postings=minimum,
        max_broaden_retries=2, max_pages_per_query=1, results_per_page=50,
        batch_size=batch_size, llm_max_rpm=6000, llm_skill_extraction="on",
    )
    if checkpoint_path is not None:
        settings = replace(settings, checkpoint_db_path=checkpoint_path)
    monkeypatch.setattr(intake, "structured_call", _fake_structured)
    monkeypatch.setattr(search, "structured_call", _fake_structured)
    monkeypatch.setattr(analysis, "structured_call", _fake_structured)
    monkeypatch.setattr(brief, "structured_call", _fake_structured)
    monkeypatch.setattr(search, "get_llm", lambda *args, **kwargs: _FakeAgentModel())
    provider = _Provider(postings)
    tool = build_search_jobs_tool(router=JobSourceRouter(adzuna=provider), results_per_page=50, max_total_raw_postings=300)
    return graph_module.build_graph(
        settings=settings,
        checkpointer=checkpointer if checkpointer is not None else InMemorySaver() if checkpoint_path is None else None,
        search_tool=tool,
    ), provider


def _initial(request: str) -> dict:
    return {"raw_request": request, "work_mode": "unknown"}


def _resume_to_completion(graph, result, config, *, vague=False):
    """Answer clarification pauses and approve the plan on the same thread."""
    clarification_count = 0
    while result.get("__interrupt__"):
        payload = result["__interrupt__"][0].value
        if payload["type"] == "clarification":
            clarification_count += 1
            answer = (
                "not sure"
                if vague and clarification_count == 1
                else "whatever"
                if vague
                else "Software engineering"
            )
            result = graph.invoke(Command(resume=answer), config=config)
        else:
            result = graph.invoke(Command(resume=True), config=config)
    return result


def test_clear_and_ambiguous_requests_resume_the_same_graph_thread(monkeypatch) -> None:
    graph, _provider = _build_test_graph(monkeypatch, [_posting(1), _posting(2)])
    clear_config = {"configurable": {"thread_id": str(uuid.uuid4())}}
    clear_pause = graph.invoke(_initial("Data Analyst, Bangalore"), config=clear_config)
    assert clear_pause["__interrupt__"][0].value["type"] == "search_plan"
    clear_result = _resume_to_completion(graph, clear_pause, clear_config)
    assert clear_result["market_brief"].role == "Data Analyst"
    assert not clear_result.get("clarification_answers")

    ambiguous_config = {"configurable": {"thread_id": str(uuid.uuid4())}}
    paused = graph.invoke(_initial("Engineer, Texas"), config=ambiguous_config)
    assert paused["__interrupt__"][0].value["type"] == "clarification"
    complete = _resume_to_completion(graph, paused, ambiguous_config)
    assert complete["market_brief"].role == "Engineer"
    assert complete["clarification_rounds"] == 1


def test_sqlite_checkpoint_resumes_clarification_after_reopening_connection(monkeypatch, tmp_path) -> None:
    database = tmp_path / "checkpoints.db"
    graph, _provider = _build_test_graph(
        monkeypatch, [_posting(1), _posting(2)], checkpoint_path=database,
    )
    config = {"configurable": {"thread_id": str(uuid.uuid4())}}
    paused = graph.invoke(_initial("Engineer, Texas"), config=config)
    assert paused["__interrupt__"][0].value["type"] == "clarification"
    graph.checkpointer.conn.close()

    restarted_graph, _provider = _build_test_graph(
        monkeypatch, [_posting(1), _posting(2)], checkpoint_path=database,
    )
    persisted = restarted_graph.get_state(config)
    assert persisted.tasks[0].interrupts[0].value["type"] == "clarification"
    resumed = restarted_graph.invoke(Command(resume="Software Engineer, Austin area"), config=config)
    result = _resume_to_completion(restarted_graph, resumed, config)

    assert result["market_brief"] is not None
    assert result["clarification_answers"] == ["Software Engineer, Austin area"]
    restarted_graph.checkpointer.conn.close()


def test_thin_data_broadens_exactly_twice_and_continues(monkeypatch) -> None:
    graph, provider = _build_test_graph(monkeypatch, [_posting(1)], minimum=3)
    config = {"configurable": {"thread_id": str(uuid.uuid4())}}
    paused = graph.invoke(_initial("Data Analyst, Bangalore"), config=config)
    result = _resume_to_completion(graph, paused, config)

    assert result["search_attempts"] == 2
    assert len(result["broadening_steps_taken"]) == 2
    assert provider.calls > 3
    assert any("jobs" in query.casefold() for query, *_ in provider.searches)
    assert any(location == "Karnataka, India" for _, location, *_ in provider.searches)
    assert result["market_brief"] is not None


def test_zero_results_make_a_low_confidence_brief_after_two_broadenings(monkeypatch) -> None:
    graph, provider = _build_test_graph(monkeypatch, [], minimum=2)
    config = {"configurable": {"thread_id": str(uuid.uuid4())}}
    paused = graph.invoke(_initial("Data Analyst, Bangalore"), config=config)
    result = _resume_to_completion(graph, paused, config)

    assert result["search_attempts"] == 2
    assert provider.calls > 3
    assert any(location == "Karnataka, India" for _, location, *_ in provider.searches)
    assert result["market_stats"].demand.total_relevant == 0
    assert all(item.confidence == "Low" for item in result["market_brief"].insights)
    assert "cannot be assessed" in result["market_brief"].summary


def test_failed_skill_batch_is_recorded_without_losing_healthy_batches(monkeypatch) -> None:
    graph, _provider = _build_test_graph(monkeypatch, [_posting(0), _posting(1), _posting(2)], minimum=2, batch_size=1)
    config = {"configurable": {"thread_id": str(uuid.uuid4())}}
    paused = graph.invoke(_initial("Data Analyst, Bangalore"), config=config)
    result = _resume_to_completion(graph, paused, config)

    batches = result["batch_extractions"]
    assert any(batch["status"] == "error" for batch in batches)
    assert sum(batch["status"] == "ok" for batch in batches) == 2
    assert "Python" in {skill.skill for skill in result["market_stats"].skills}
    assert any(entry.get("model") == "fake-primary" and entry.get("attempt") == 3 for entry in result["telemetry"])
    assert result["market_brief"] is not None


def test_failed_brief_repair_keeps_first_draft_and_finishes(monkeypatch) -> None:
    from scoutline.nodes import brief

    def fail_repair(schema, messages, **kwargs):
        if schema is MarketBrief and any("Correct these verification problems" in str(message.content) for message in messages):
            raise StructuredCallError("fallback unavailable", [{"node": "write_brief", "note": "failed"}])
        result = _fake_structured(schema, messages, **kwargs)
        if schema is MarketBrief:
            result = result.__class__(
                output=result.output.model_copy(update={"summary": "The market has 987654321 openings."}),
                telemetry=result.telemetry,
            )
        return result

    graph, _provider = _build_test_graph(monkeypatch, [_posting(1), _posting(2)])
    monkeypatch.setattr(brief, "structured_call", fail_repair)
    config = {"configurable": {"thread_id": str(uuid.uuid4())}}
    paused = graph.invoke(_initial("Data Analyst, Bangalore"), config=config)
    result = _resume_to_completion(graph, paused, config)

    assert result["market_brief"] is not None
    assert result["repair_attempts"] == 1
    assert any("Brief repair failed" in note for note in result["market_brief"].run_notes.assumptions_and_caveats)
    assert any("Unresolved brief verification issue" in note for note in result["market_brief"].run_notes.assumptions_and_caveats)


def test_brief_model_outage_returns_verified_deterministic_brief(monkeypatch) -> None:
    from scoutline.analytics.verifier import verify_brief
    from scoutline.nodes import brief

    def fail_brief(schema, messages, **kwargs):
        if schema is MarketBrief:
            raise StructuredCallError("service unavailable", [{"node": "write_brief", "error_class": "GoogleRateLimitError"}])
        return _fake_structured(schema, messages, **kwargs)

    graph, _provider = _build_test_graph(monkeypatch, [_posting(1), _posting(2)])
    monkeypatch.setattr(brief, "structured_call", fail_brief)
    config = {"configurable": {"thread_id": str(uuid.uuid4())}}
    paused = graph.invoke(_initial("Data Analyst, Bangalore"), config=config)
    result = _resume_to_completion(graph, paused, config)

    market_brief = result["market_brief"]
    assert market_brief.run_notes.llm_unavailable is True
    assert market_brief.llm_unavailable is True
    assert "Narrative generated without an LLM" in " ".join(market_brief.run_notes.assumptions_and_caveats)
    assert verify_brief(market_brief, result["market_stats"], {p.uid for p in result["unique_postings"]}) == []


def test_valid_brief_does_not_need_a_repair_draft(monkeypatch) -> None:
    postings = [
        _posting(1).model_copy(update={
            "salary_min": 90_000, "salary_max": 110_000, "salary_currency": "USD",
            "salary_period": "annual", "salary_is_predicted": False,
        }),
        _posting(2).model_copy(update={
            "salary_min": 100_000, "salary_max": 120_000, "salary_currency": "USD",
            "salary_period": "annual", "salary_is_predicted": False,
        }),
    ]
    graph, _provider = _build_test_graph(monkeypatch, postings)
    config = {"configurable": {"thread_id": str(uuid.uuid4())}}
    paused = graph.invoke(_initial("Data Analyst, Bangalore"), config=config)
    result = _resume_to_completion(graph, paused, config)

    assert result["repair_attempts"] == 0
    assert result["verification_errors"] == []


def test_deterministic_clarity_and_plan_fallbacks(monkeypatch) -> None:
    from scoutline.nodes import intake, search

    def fail(*_args, **_kwargs):
        raise StructuredCallError("service unavailable", [])

    graph, _provider = _build_test_graph(monkeypatch, [_posting(1), _posting(2)])
    monkeypatch.setattr(intake, "structured_call", fail)
    monkeypatch.setattr(search, "structured_call", fail)
    config = {"configurable": {"thread_id": str(uuid.uuid4())}}
    paused = graph.invoke(_initial("Engineer, Texas"), config=config)
    assert paused["__interrupt__"][0].value["type"] == "clarification"
    result = _resume_to_completion(graph, paused, config)
    assert result["search_plan"].title_variants[0] == "Engineer"
    assert "assess_clarity" in result["deterministic_fallbacks"]
    assert "plan_search" in result["deterministic_fallbacks"]


def test_vague_answer_stops_clarifying_at_two_rounds(monkeypatch) -> None:
    graph, _provider = _build_test_graph(monkeypatch, [_posting(1), _posting(2)])
    config = {"configurable": {"thread_id": str(uuid.uuid4())}}
    paused = graph.invoke(_initial("Engineer, Texas always vague"), config=config)
    result = _resume_to_completion(graph, paused, config, vague=True)

    assert result["clarification_rounds"] == 2
    assert result["clarification_answers"] == ["not sure", "whatever"]
    assert result["market_brief"] is not None
