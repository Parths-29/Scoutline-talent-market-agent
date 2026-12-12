"""Flat LangGraph workflow and persistent SQLite checkpoint construction."""

from __future__ import annotations

import sqlite3
from typing import Any

from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.graph import END, START, StateGraph

from scoutline.config import Settings, load_settings
from scoutline.nodes.workflow import build_nodes
from scoutline.state import ScoutState
from scoutline.tools.jobs_api import build_search_jobs_tool


def build_graph(
    *,
    settings: Settings | None = None,
    checkpointer: Any | None = None,
    search_tool: Any | None = None,
):
    """Compile the flat human-in-the-loop research graph.

    A SQLite checkpointer is created by default and retained by the compiled
    graph through its saver connection. Supply a checkpointer to use an
    application-managed connection or an in-memory saver in tests.
    """
    configured = settings or load_settings()
    tool = search_tool or build_search_jobs_tool(
        results_per_page=configured.results_per_page,
        max_total_raw_postings=300,
    )
    nodes = build_nodes(configured, tool)
    graph = StateGraph(ScoutState)
    for name in (
        "assess_request", "clarify_request", "create_search_plan", "approve_search_plan",
        "search_jobs_agent", "tools", "filter_postings", "dispatch_batches",
        "extract_skill_batch", "compute_market_stats", "draft_market_brief",
        "verify_market_brief", "cancel_run",
    ):
        graph.add_node(name, nodes[name])

    graph.add_edge(START, "assess_request")
    graph.add_conditional_edges(
        "assess_request",
        lambda state: "clarify_request" if not state.get("is_clear") and state.get("clarification_rounds", 0) < 2 else "create_search_plan",
        {"clarify_request": "clarify_request", "create_search_plan": "create_search_plan"},
    )
    graph.add_edge("clarify_request", "assess_request")
    graph.add_edge("create_search_plan", "approve_search_plan")
    graph.add_conditional_edges(
        "approve_search_plan",
        lambda state: "search_jobs_agent" if state.get("plan_approved") else "cancel_run",
        {"search_jobs_agent": "search_jobs_agent", "cancel_run": "cancel_run"},
    )
    graph.add_edge("cancel_run", END)
    graph.add_conditional_edges(
        "search_jobs_agent", nodes["search_route"],
        {"tools": "tools", "filter_postings": "filter_postings"},
    )
    graph.add_edge("tools", "search_jobs_agent")
    graph.add_conditional_edges(
        "filter_postings", nodes["filter_route"],
        {"search_jobs_agent": "search_jobs_agent", "dispatch_batches": "dispatch_batches"},
    )
    graph.add_conditional_edges("dispatch_batches", nodes["dispatch_batches"])
    graph.add_edge("extract_skill_batch", "compute_market_stats")
    graph.add_edge("compute_market_stats", "draft_market_brief")
    graph.add_edge("draft_market_brief", "verify_market_brief")
    graph.add_conditional_edges(
        "verify_market_brief", nodes["verify_route"],
        {"draft_market_brief": "draft_market_brief", "end": END},
    )

    saver = checkpointer or _persistent_saver(configured)
    return graph.compile(checkpointer=saver)


def _persistent_saver(settings: Settings) -> SqliteSaver:
    """Open a durable checkpoint database and retain its connection on the saver."""
    settings.checkpoint_db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(settings.checkpoint_db_path), check_same_thread=False)
    saver = SqliteSaver(conn)
    saver.setup()
    # SqliteSaver itself owns the connection reference for this process lifetime.
    return saver


__all__ = ["build_graph"]
