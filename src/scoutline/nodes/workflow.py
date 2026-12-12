"""Collect node implementations without coupling them to graph control flow."""

from __future__ import annotations

from langchain_core.tools import BaseTool
from langgraph.store.base import BaseStore

from scoutline.config import Settings
from scoutline.nodes.analysis import build_analysis_nodes
from scoutline.nodes.brief import build_brief_nodes
from scoutline.nodes.broadening import build_broadening_node
from scoutline.nodes.intake import build_intake_nodes
from scoutline.nodes.search import build_search_nodes


def build_nodes(
    settings: Settings,
    search_tool: BaseTool,
    *,
    store: BaseStore | None = None,
):
    """Build all graph nodes in their logical node modules."""
    nodes = {
        **build_intake_nodes(settings, store),
        **build_search_nodes(settings, search_tool),
        **build_analysis_nodes(settings),
        **build_brief_nodes(settings),
        "broaden_plan": build_broadening_node(),
    }

    def dedupe_and_evaluate(state):
        """Run deterministic duplicate and relevance filters."""
        from time import perf_counter

        from scoutline.analytics.dedupe import deduplicate_postings
        from scoutline.analytics.relevance import filter_relevant

        started = perf_counter()
        unique, duplicates, _duplicate_log = deduplicate_postings(state.get("raw_postings", []))
        relevant, irrelevant, _irrelevant_log = filter_relevant(unique, state["search_plan"])
        return {
            "unique_postings": relevant,
            "duplicates_removed": duplicates,
            "irrelevant_removed": irrelevant,
            "telemetry": [{"node": "dedupe_and_evaluate", "elapsed_ms": round((perf_counter() - started) * 1000, 1)}],
        }

    def cancel_run(state):
        """Record that the human declined the proposed plan."""
        return {
            "assumptions_and_caveats": [
                *state.get("assumptions_and_caveats", []),
                "Search plan was not approved; no market research was run.",
            ]
        }

    nodes["dedupe_and_evaluate"] = dedupe_and_evaluate
    nodes["cancel_run"] = cancel_run
    return nodes
