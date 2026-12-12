"""Flat Scoutline StateGraph, checkpoint construction, and pure routing exports."""

from __future__ import annotations

import sqlite3
from typing import Any

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer
from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.graph import END, START, StateGraph
from langgraph.store.base import BaseStore
from langgraph.types import RetryPolicy

from scoutline.config import Settings, load_settings
from scoutline.nodes.analysis import BatchInput
from scoutline.nodes.routing import (
    route_after_clarity,
    route_after_dedupe,
    route_after_fetch_agent,
    route_after_verify,
)
from scoutline.nodes.workflow import build_nodes
from scoutline.state import ScoutState
from scoutline.tools.jobs_api import build_search_jobs_tool

_CHECKPOINT_SCHEMA_TYPES = [
    ("scoutline.schemas", "ClarityAssessment"),
    ("scoutline.schemas", "MarketBrief"),
    ("scoutline.schemas", "MarketStats"),
    ("scoutline.schemas", "RawJobPosting"),
    ("scoutline.schemas", "SearchPlan"),
]


def build_graph(
    *,
    settings: Settings | None = None,
    checkpointer: Any | None = None,
    in_memory: bool = False,
    search_tool: Any | None = None,
    store: BaseStore | None = None,
):
    """Assemble and compile Scoutline with durable or in-memory checkpointing.

    Pass ``in_memory=True`` or an explicit saver for isolated tests. The
    optional Store is injected only when an application configures preferences.
    """
    configured = settings or load_settings()
    tool = search_tool or build_search_jobs_tool(
        results_per_page=min(configured.results_per_page, 50),
        max_total_raw_postings=300,
        max_pages_per_query=configured.max_pages_per_query,
        max_source_calls=configured.max_job_source_calls,
    )
    nodes = build_nodes(configured, tool, store=store)
    builder = StateGraph(ScoutState)

    for name in (
        "intake_request", "assess_clarity", "clarify_with_user", "plan_search",
        "approve_plan", "fetch_agent", "tools", "dedupe_and_evaluate",
        "broaden_plan", "analyze_batch", "compute_stats", "write_brief",
        "verify_brief", "cancel_run",
    ):
        if name == "analyze_batch":
            builder.add_node(
                name,
                nodes[name],
                input_schema=BatchInput,
                retry_policy=RetryPolicy(
                    initial_interval=0.1,
                    backoff_factor=2,
                    max_interval=0.5,
                    max_attempts=2,
                    jitter=False,
                ),
                error_handler=nodes["analyze_batch_error"],
            )
        else:
            builder.add_node(name, nodes[name])

    builder.add_edge(START, "intake_request")
    builder.add_edge("intake_request", "assess_clarity")
    builder.add_conditional_edges(
        "assess_clarity",
        route_after_clarity,
        {"plan_search": "plan_search", "clarify_with_user": "clarify_with_user"},
    )
    builder.add_edge("clarify_with_user", "assess_clarity")
    builder.add_edge("plan_search", "approve_plan")
    builder.add_conditional_edges(
        "approve_plan",
        lambda state: "fetch_agent" if state.get("plan_approved") else "cancel_run",
        {"fetch_agent": "fetch_agent", "cancel_run": "cancel_run"},
    )
    builder.add_edge("cancel_run", END)
    builder.add_conditional_edges(
        "fetch_agent",
        route_after_fetch_agent,
        {"tools": "tools", "dedupe_and_evaluate": "dedupe_and_evaluate"},
    )
    builder.add_edge("tools", "fetch_agent")
    builder.add_conditional_edges(
        "dedupe_and_evaluate",
        lambda state: route_after_dedupe(state, configured),
        {
            "broaden_plan": "broaden_plan",
            "compute_stats": "compute_stats",
            "analyze_batch": "analyze_batch",
        },
    )
    builder.add_edge("broaden_plan", "fetch_agent")
    builder.add_edge("analyze_batch", "compute_stats")
    builder.add_edge("compute_stats", "write_brief")
    builder.add_edge("write_brief", "verify_brief")
    builder.add_conditional_edges(
        "verify_brief",
        route_after_verify,
        {"write_brief": "write_brief", "end": END},
    )

    saver = checkpointer or (InMemorySaver() if in_memory else create_checkpointer(configured))
    return builder.compile(checkpointer=saver, store=store)


def create_checkpointer(settings: Settings | None = None) -> Any:
    """Choose the configured saver, importing Mongo support only when selected."""
    configured = settings or load_settings()
    if configured.checkpoint_backend == "mongo":
        from langgraph.checkpoint.mongodb import MongoDBSaver

        from scoutline.db import get_mongo_client

        client = get_mongo_client(configured.mongodb_uri)
        try:
            client.admin.command("ping")
        except Exception:  # noqa: BLE001 - driver errors can contain the URI.
            raise RuntimeError("Unable to connect to MongoDB; check the URI and network access.") from None
        try:
            saver = MongoDBSaver(
                client,
                db_name=configured.mongodb_db,
                serde=JsonPlusSerializer(allowed_msgpack_modules=_CHECKPOINT_SCHEMA_TYPES),
            )
        except Exception:  # noqa: BLE001 - saver setup errors may include database details.
            raise RuntimeError("Unable to initialize the MongoDB graph checkpointer.") from None
        return saver
    return _sqlite_saver(configured)


def _sqlite_saver(settings: Settings) -> SqliteSaver:
    """Open the configured SQLite file and retain its connection for graph use."""
    settings.checkpoint_db_path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(str(settings.checkpoint_db_path), check_same_thread=False)
    saver = SqliteSaver(
        connection,
        serde=JsonPlusSerializer(allowed_msgpack_modules=_CHECKPOINT_SCHEMA_TYPES),
    )
    saver.setup()
    return saver


__all__ = [
    "build_graph",
    "create_checkpointer",
    "route_after_clarity",
    "route_after_dedupe",
    "route_after_fetch_agent",
    "route_after_verify",
]
