"""Guard the Gemini tool binding against provider-specific kwargs."""

import ast
from dataclasses import replace
from types import SimpleNamespace

from langchain_core.messages import AIMessage, HumanMessage
from langchain_core.tools import tool

import scoutline.nodes.search as search_nodes
from scoutline.config import load_settings
from scoutline.schemas import SearchPlan


def test_search_model_uses_provider_supported_tool_binding(monkeypatch) -> None:
    calls = []

    class FakeModel:
        def bind_tools(self, tools, **kwargs):
            calls.append((tools, kwargs))
            return self

    monkeypatch.setattr(search_nodes, "get_llm", lambda *_args, **_kwargs: FakeModel())

    @tool
    def search_jobs(query: str) -> str:
        """Search fake postings."""
        return query

    search_nodes.build_search_nodes(replace(load_settings(), gemini_fallback_model=""), search_jobs)

    assert calls == [([search_jobs], {})]


def test_fetch_agent_sends_a_user_content_message_to_gemini(monkeypatch) -> None:
    class FakeModel:
        def bind_tools(self, _tools, **_kwargs):
            return self

        def invoke(self, messages):
            assert isinstance(messages[-1], HumanMessage)
            assert "Approved plan" in messages[-1].content
            return AIMessage(content="Done.")

    monkeypatch.setattr(search_nodes, "get_llm", lambda *_args, **_kwargs: FakeModel())

    @tool
    def search_jobs(query: str) -> str:
        """Search fake postings."""
        return query

    nodes = search_nodes.build_search_nodes(replace(load_settings(), gemini_fallback_model=""), search_jobs)
    result = nodes["fetch_agent"]({
        "search_plan": SearchPlan(
            title_variants=["Data Analyst", "Business Analyst"],
            location="Bangalore",
            country_code="IN",
            exclude_terms=[],
            work_mode="unknown",
            target_postings=10,
            pages_per_query=1,
            rationale="Find analyst postings in the requested city.",
        ),
        "fetch_messages": [AIMessage(content="A prior search pass completed.")],
        "fetch_tool_rounds": 0,
        "raw_postings": [],
    })

    assert isinstance(result["fetch_messages"][0], HumanMessage)
    assert isinstance(result["fetch_messages"][1], AIMessage)
    assert result["fetch_messages"][1].content == "Done."


def test_fetch_agent_uses_fallback_after_primary_error(monkeypatch) -> None:
    class FailingModel:
        def bind_tools(self, _tools, **_kwargs):
            return self

        def invoke(self, _messages):
            raise RuntimeError("primary quota exceeded")

    class WorkingModel:
        def bind_tools(self, _tools, **_kwargs):
            return self

        def invoke(self, messages):
            assert isinstance(messages[-1], HumanMessage)
            return AIMessage(content="Fallback completed the search.")

    monkeypatch.setattr(
        search_nodes,
        "get_llm",
        lambda role, **_kwargs: FailingModel() if role == "primary" else WorkingModel(),
    )

    @tool
    def search_jobs(query: str) -> str:
        """Search fake postings."""
        return query

    settings = replace(load_settings(), gemini_fallback_model="test-fallback")
    nodes = search_nodes.build_search_nodes(settings, search_jobs)
    result = nodes["fetch_agent"]({
        "search_plan": SearchPlan(
            title_variants=["Data Analyst", "Business Intelligence Analyst"],
            location="Austin",
            country_code="US",
            exclude_terms=[],
            work_mode="unknown",
            target_postings=10,
            pages_per_query=1,
            rationale="Search analyst roles in Austin.",
        ),
        "fetch_messages": [],
        "fetch_tool_rounds": 0,
        "raw_postings": [],
    })

    assert result["fetch_messages"][1].content == "Fallback completed the search."
    assert result["telemetry"][-1]["model"] == "test-fallback"


def test_fetch_agent_records_both_model_failures_without_raising(monkeypatch) -> None:
    class FailingModel:
        def bind_tools(self, _tools, **_kwargs):
            return self

        def invoke(self, _messages):
            raise RuntimeError("provider failure")

    monkeypatch.setattr(search_nodes, "get_llm", lambda *_args, **_kwargs: FailingModel())

    @tool
    def search_jobs(query: str) -> str:
        """Search fake postings."""
        return query

    settings = replace(load_settings(), gemini_fallback_model="test-fallback")
    nodes = search_nodes.build_search_nodes(settings, search_jobs)
    result = nodes["fetch_agent"]({
        "search_plan": SearchPlan(
            title_variants=["Data Analyst", "Business Intelligence Analyst"],
            location="Austin",
            country_code="US",
            exclude_terms=[],
            work_mode="unknown",
            target_postings=10,
            pages_per_query=1,
            rationale="Search analyst roles in Austin.",
        ),
        "fetch_messages": [],
        "fetch_tool_rounds": 0,
        "raw_postings": [],
    })

    assert "RuntimeError" in result["fetch_errors"][0]
    assert result["fetch_messages"][-1].tool_calls == []


def test_search_plan_preserves_seniority_from_clarification_answers(monkeypatch) -> None:
    def fake_structured(_schema, messages, **_kwargs):
        context = ast.literal_eval(messages[-1].content)
        assert context["clarification_answers"] == [
            "Software engineer, Austin area, USD, mid-level"
        ]
        plan = SearchPlan(
            title_variants=["Software Engineer", "Software Developer"],
            location="Austin, TX",
            country_code="US",
            exclude_terms=["civil engineer"],
            seniority="mid-level",
            work_mode="unknown",
            max_age_days=30,
            target_postings=20,
            pages_per_query=1,
            rationale="These titles target mid-level software engineering roles in Austin.",
        )
        return SimpleNamespace(output=plan, telemetry=[])

    monkeypatch.setattr(search_nodes, "structured_call", fake_structured)

    class FakeModel:
        def bind_tools(self, _tools, **_kwargs):
            return self

    monkeypatch.setattr(search_nodes, "get_llm", lambda *_args, **_kwargs: FakeModel())

    @tool
    def search_jobs(query: str) -> str:
        """Search fake postings."""
        return query

    nodes = search_nodes.build_search_nodes(replace(load_settings(), gemini_fallback_model=""), search_jobs)
    result = nodes["plan_search"]({
        "raw_request": "Engineer, Texas",
        "role": "Software Engineer",
        "location": "Austin, TX",
        "country_code": "US",
        "seniority": None,
        "clarification_answers": ["Software engineer, Austin area, USD, mid-level"],
        "work_mode": "unknown",
        "target_currency": "USD",
    })

    assert result["search_plan"].seniority == "mid-level"
