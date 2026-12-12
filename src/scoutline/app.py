"""FastAPI endpoints for starting, resuming, and reading research runs."""

from __future__ import annotations

import uuid
from functools import lru_cache
from typing import Any

from fastapi import FastAPI, HTTPException
from langgraph.types import Command
from pydantic import BaseModel, Field

from scoutline.config import load_settings
from scoutline.graph import build_graph
from scoutline.schemas import MarketBrief, MarketStats, SearchPlan, WorkMode

app = FastAPI(title="Scoutline", description="Evidence-backed talent market research")


class StartRunRequest(BaseModel):
    """Human-provided fields used to initialize a graph thread."""

    raw_request: str = Field(min_length=3, max_length=2000)
    target_currency: str = Field(default="USD", min_length=3, max_length=3)
    seniority: str | None = Field(default=None, max_length=100)
    work_mode: WorkMode = "unknown"


class ResumeRunRequest(BaseModel):
    """Value returned from a clarification or plan-approval UI."""

    value: Any


@lru_cache(maxsize=1)
def _graph():
    """Create one process-wide graph and its persistent checkpointer lazily."""
    return build_graph(settings=load_settings())


def _config(thread_id: str) -> dict[str, Any]:
    """Build the durable thread configuration used for invoke and resume."""
    return {"configurable": {"thread_id": thread_id}}


def _public_state(snapshot: dict[str, Any]) -> dict[str, Any]:
    """Expose reviewable outputs and counts, never full raw posting records."""
    values = snapshot.get("values", {})
    pauses = snapshot.get("__interrupt__", ())
    pause = pauses[0].value if pauses else None
    plan = values.get("search_plan")
    stats = values.get("market_stats")
    brief = values.get("market_brief")
    return {
        "status": "paused" if pause else "complete" if brief else "running",
        "interrupt": pause,
        "role": values.get("role"),
        "location": values.get("location"),
        "search_plan": plan.model_dump(mode="json") if isinstance(plan, SearchPlan) else plan,
        "market_stats": stats.model_dump(mode="json") if isinstance(stats, MarketStats) else stats,
        "market_brief": brief.model_dump(mode="json") if isinstance(brief, MarketBrief) else brief,
        "raw_postings_fetched": len(values.get("raw_postings", [])),
        "unique_relevant_postings": len(values.get("unique_postings", [])),
        "fetch_errors": values.get("fetch_errors", []),
        "verification_errors": values.get("verification_errors", []),
        "telemetry": values.get("telemetry", []),
    }


def _read_result(thread_id: str) -> dict[str, Any]:
    """Read only the safe public projection from the persisted graph state."""
    try:
        snapshot = _graph().get_state(_config(thread_id))
    except (ValueError, KeyError) as exc:
        raise HTTPException(status_code=404, detail="Research run was not found.") from exc
    if not snapshot or not snapshot.values:
        raise HTTPException(status_code=404, detail="Research run was not found.")
    return {"thread_id": thread_id, **_public_state({"values": snapshot.values, "__interrupt__": snapshot.tasks[0].interrupts if snapshot.tasks else ()})}


@app.get("/health")
def health() -> dict[str, str]:
    """Liveness endpoint that does not initialize integrations or read secrets."""
    return {"status": "ok"}


@app.post("/runs", status_code=202)
def start_run(request: StartRunRequest) -> dict[str, Any]:
    """Create a run and return immediately with its current pause or progress."""
    thread_id = str(uuid.uuid4())
    initial_state = {
        "raw_request": request.raw_request,
        "target_currency": request.target_currency.upper(),
        "seniority": request.seniority,
        "work_mode": request.work_mode,
        "clarification_answers": [], "clarification_rounds": 0,
        "fetch_messages": [], "raw_postings": [], "fetch_errors": [],
        "telemetry": [], "batch_extractions": [], "broadening_notes": [],
        "assumptions_and_caveats": [], "broadening_steps_taken": [],
        "search_attempts": 0, "fetch_tool_rounds": 0, "repair_attempts": 0,
        "plan_edited_by_user": False,
    }
    try:
        _graph().invoke(initial_state, config=_config(thread_id))
    except ValueError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    return _read_result(thread_id)


@app.get("/runs/{thread_id}")
def get_run(thread_id: str) -> dict[str, Any]:
    """Return status and completed outputs for one checkpointed thread."""
    return _read_result(thread_id)


@app.post("/runs/{thread_id}/resume")
def resume_run(thread_id: str, request: ResumeRunRequest) -> dict[str, Any]:
    """Resume the paused graph using its original thread ID."""
    current = _read_result(thread_id)
    if current["status"] != "paused":
        raise HTTPException(status_code=409, detail="This research run is not waiting for input.")
    try:
        _graph().invoke(Command(resume=request.value), config=_config(thread_id))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return _read_result(thread_id)
