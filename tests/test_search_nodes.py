"""Guard the Gemini tool binding against provider-specific kwargs."""

from langchain_core.tools import tool

import scoutline.nodes.search as search_nodes
from scoutline.config import load_settings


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
