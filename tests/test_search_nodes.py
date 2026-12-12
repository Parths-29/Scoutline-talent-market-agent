"""Guard the Gemini tool binding against provider-specific kwargs."""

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

    search_nodes.build_search_nodes(load_settings(), search_jobs)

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

    nodes = search_nodes.build_search_nodes(load_settings(), search_jobs)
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
