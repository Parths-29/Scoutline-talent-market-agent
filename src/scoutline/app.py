"""FastAPI API for asynchronous, checkpointed Scoutline research runs."""

from __future__ import annotations

import json
import logging
import os
import threading
import time
import uuid
from collections import defaultdict, deque
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from functools import lru_cache
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, Response
from langgraph.types import Command
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from scoutline.config import Settings, load_settings
from scoutline.graph import build_graph
from scoutline.render import render_markdown
from scoutline.schemas import MarketBrief, MarketStats, RawJobPosting, SearchPlan, WorkMode

logger = logging.getLogger("scoutline.api")
_executor = ThreadPoolExecutor(max_workers=max(1, int(os.getenv("API_MAX_CONCURRENT_RUNS", "2"))))
_run_slots = threading.BoundedSemaphore(max(1, int(os.getenv("API_MAX_CONCURRENT_RUNS", "2"))))
_resume_locks: dict[str, threading.Lock] = defaultdict(threading.Lock)
_rate_guard = threading.Lock()
_run_starts: dict[str, deque[float]] = defaultdict(deque)
_last_deep_health = 0.0
_replay_runs: dict[str, dict[str, Any]] = {}
_progress_labels = [
    ("intake_request", "Intake"), ("assess_clarity", "Clarity check"),
    ("plan_search", "Plan"), ("approve_plan", "Your approval"),
    ("fetch_agent", "Fetch postings"), ("dedupe_and_evaluate", "Clean and dedupe"),
    ("analyze_batch", "Analyse batches"), ("compute_stats", "Compute stats"),
    ("write_brief", "Write brief"), ("verify_brief", "Verify"),
]


class StartRunRequest(BaseModel):
    """The UI request that starts one graph thread."""

    model_config = ConfigDict(populate_by_name=True)
    request: str = Field(min_length=3, max_length=2000)
    currency: str | None = Field(default=None, min_length=3, max_length=3, pattern="^[A-Za-z]{3}$")
    seniority: str | None = Field(default=None, max_length=100)
    work_mode: WorkMode = "unknown"


class LegacyStartRunRequest(BaseModel):
    """Input shape used by the first Copilot UI iteration at /runs."""

    raw_request: str = Field(min_length=3, max_length=2000)
    target_currency: str | None = Field(default=None, min_length=3, max_length=3, pattern="^[A-Za-z]{3}$")
    seniority: str | None = Field(default=None, max_length=100)
    work_mode: WorkMode = "unknown"


class ResumeRunRequest(BaseModel):
    """Human response to a currently pending graph interrupt."""

    value: Any


@lru_cache(maxsize=1)
def _graph():
    """Use the same persistent graph factory and SQLite checkpoint path as the CLI."""
    return build_graph(settings=load_settings())


def _config(thread_id: str) -> dict[str, Any]:
    settings = load_settings()
    return {"configurable": {"thread_id": thread_id}, "max_concurrency": settings.max_parallel_batches}


def _model_json(value: Any) -> Any:
    return value.model_dump(mode="json") if hasattr(value, "model_dump") else value


def _snapshot(thread_id: str, current_graph=None):
    try:
        snapshot = (current_graph or _graph()).get_state(_config(thread_id))
    except (ValueError, KeyError) as exc:
        raise HTTPException(status_code=404, detail="Research run was not found.") from exc
    if not snapshot or not snapshot.values:
        raise HTTPException(status_code=404, detail="Research run was not found.")
    return snapshot


def _interrupt(snapshot) -> dict[str, Any] | None:
    interrupts = [interrupt for task in (snapshot.tasks or ()) for interrupt in task.interrupts]
    if not interrupts:
        return None
    payload = interrupts[0].value
    if payload.get("type") in {"search_plan", "plan_approval"}:
        return {"type": "plan_approval", "plan": _model_json(payload.get("plan"))}
    return {"type": "clarification", "questions": payload.get("questions", [])}


def _progress(
    snapshot, interrupt: dict[str, Any] | None, values: dict[str, Any], *, completed_run: bool = False
) -> list[dict[str, Any]]:
    telemetry = values.get("telemetry", [])
    completed = {entry.get("node") for entry in telemetry}
    active = set(snapshot.next or ())
    failed = values.get("run_error")
    result = []
    for node, label in _progress_labels:
        status = "done" if node in completed or any(str(item).startswith(node + ":") for item in completed) else "pending"
        detail = None
        if node in active:
            status = "running"
        if node == "assess_clarity":
            if interrupt and interrupt["type"] == "clarification":
                status, detail = "running", "Waiting for clarification answers"
            elif values.get("clarification_rounds", 0):
                detail = "Clarification answers received"
            elif values.get("is_clear"):
                detail = "Request is clear; clarification skipped"
        if node == "approve_plan" and values.get("plan_approved"):
            status = "done"
        if node == "approve_plan" and interrupt and interrupt["type"] == "plan_approval":
            status, detail = "running", "Waiting for search plan approval"
        if node == "fetch_agent" and "raw_postings" in values:
            detail = f"Fetched {len(values.get('raw_postings', []))} postings"
        if node == "dedupe_and_evaluate" and "duplicates_removed" in values:
            detail = f"Removed {values.get('duplicates_removed', 0)} duplicates; {len(values.get('unique_postings', []))} relevant postings"
        if node == "analyze_batch" and values.get("batch_extractions"):
            detail = f"Analysed {len(values['batch_extractions'])} batch result(s)"
        if node == "write_brief" and values.get("broadening_notes"):
            detail = "Broadening search: " + "; ".join(values["broadening_notes"])
        if failed and node in active:
            status, detail = "failed", "This step failed"
        if completed_run:
            status = "done"
        result.append({"node": label, "status": status, **({"detail": detail} if detail else {})})
    return result


def _posting_map(values: dict[str, Any], brief: Any, stats: Any) -> dict[str, Any]:
    """Return only postings referenced by narrative or computed evidence, with bounded snippets."""
    ids: list[str] = []
    if isinstance(brief, MarketBrief):
        for insight in brief.insights:
            ids.extend(insight.evidence_ids)
    if isinstance(stats, MarketStats):
        for employer in stats.demand.top_employers:
            ids.extend(employer.posting_ids)
        for skill in stats.skills:
            ids.extend(skill.posting_ids)
        ids.extend(stats.salary.supporting_ids)
        for evidence_ids in stats.salary.evidence_by_metric.values():
            ids.extend(evidence_ids)
        for evidence_ids in stats.demand.evidence_by_metric.values():
            ids.extend(evidence_ids)
    source = {posting.uid: posting for posting in [*values.get("unique_postings", []), *values.get("raw_postings", [])]}
    result = {}
    for uid in dict.fromkeys(ids):
        posting = source.get(uid)
        if posting is None or len(result) >= 400:
            continue
        result[uid] = {
            "uid": uid, "title": posting.title, "company": posting.company,
            "location": posting.location_display, "url": posting.redirect_url,
            "snippet": posting.description_snippet[:400],
            "posted": posting.created.isoformat() if posting.created else None,
            "salary_text": _salary_text(posting),
        }
    return result


def _sample_replay_payload() -> dict[str, Any]:
    sample = Path(__file__).resolve().parents[2] / "samples" / "replay_data_analyst"
    brief = json.loads((sample / "brief.json").read_text(encoding="utf-8"))
    stats_document = json.loads((sample / "stats.json").read_text(encoding="utf-8"))
    stats = stats_document["market_stats"]
    brief.setdefault("llm_unavailable", False)
    notes = brief["run_notes"]
    notes.setdefault("llm_unavailable", False)
    notes.setdefault("deterministic_fallbacks", [])
    evidence = {
        item["posting_id"]: {"uid": item["posting_id"], "title": item["title"], "company": item["company"],
            "url": item["url"], "location": "Bengaluru", "snippet": "Saved sample evidence; replay contains no live provider calls.",
            "posted": None, "salary_text": None}
        for item in stats.get("evidence_postings", [])
    }
    return {"brief": brief, "stats": stats, "markdown": (sample / "brief.md").read_text(encoding="utf-8"), "evidence": evidence}


def _salary_text(posting: RawJobPosting) -> str | None:
    if posting.salary_min is None and posting.salary_max is None:
        return None
    bounds = "–".join(str(round(value)) for value in (posting.salary_min, posting.salary_max) if value is not None)
    return f"{bounds} {posting.salary_currency or ''} {posting.salary_period or ''}".strip()


def _public_state(thread_id: str | dict[str, Any], snapshot=None) -> dict[str, Any]:
    # Keep the previous internal projection helper shape for existing integrations/tests.
    if isinstance(thread_id, dict):
        legacy = thread_id
        values = legacy.get("values", {})
        pauses = legacy.get("__interrupt__", ())
        return {
            "status": "paused" if pauses else "complete" if values.get("market_brief") else "running",
            "interrupt": pauses[0].value if pauses else None,
            "role": values.get("role"), "location": values.get("location"),
            "search_plan": _model_json(values.get("search_plan")),
            "market_stats": _model_json(values.get("market_stats")),
            "market_brief": _model_json(values.get("market_brief")),
            "raw_postings_fetched": len(values.get("raw_postings", [])),
            "unique_relevant_postings": len(values.get("unique_postings", [])),
            "fetch_errors": values.get("fetch_errors", []),
            "verification_errors": values.get("verification_errors", []),
            "telemetry": values.get("telemetry", []),
        }
    assert snapshot is not None
    values = snapshot.values
    interrupt = _interrupt(snapshot)
    brief = values.get("market_brief")
    stats = values.get("market_stats")
    if values.get("run_error"):
        status = "error"
    elif interrupt:
        status = "paused"
    elif brief and not snapshot.next:
        status = "done"
    else:
        status = "running"
    response: dict[str, Any] = {
        "thread_id": thread_id, "status": status,
        "progress": _progress(snapshot, interrupt, values, completed_run=status == "done"),
    }
    if interrupt:
        response["interrupt"] = interrupt
    if status == "error":
        response["error"] = values["run_error"]
        response["retryable"] = values.get("run_retryable", True)
        response["message"] = (
            "The AI model or a service is unavailable. Your search results are saved; you can retry."
            if response["retryable"] else "The model configuration is invalid. Correct the configured model name before starting a new run."
        )
    if status == "done":
        response.update({
            "brief": _model_json(brief), "markdown": render_markdown(brief, stats),
            "stats": _model_json(stats), "evidence": _posting_map(values, brief, stats),
        })
    return response


def _safe_error(exc: Exception) -> str:
    """Avoid returning provider exception text, which can contain URLs or credentials."""
    message = str(exc).casefold()
    if "configured primary model" in message:
        return "The configured primary Gemini model is invalid. Correct GEMINI_MODEL before retrying."
    if "configured fallback model" in message:
        return "The configured fallback Gemini model is invalid. Correct GEMINI_FALLBACK_MODEL before retrying."
    if isinstance(exc, (ValidationError, ValueError)):
        return "The request or model output could not be validated. Please review the input and try again."
    return "The research run failed while contacting a configured service. Please retry later."


def _redacted_provider_message(exc: Exception, settings: Settings) -> str:
    message = " ".join(str(exc).split())
    for secret in (settings.gemini_api_key, settings.adzuna_app_id, settings.adzuna_app_key, settings.jooble_api_key):
        if secret:
            message = message.replace(secret, "[REDACTED]")
    return message[:160]


def _run_graph(
    graph, command: Any, config: dict[str, Any], thread_id: str,
    release_slot: bool = True, on_finish: Callable[[], None] | None = None,
) -> None:
    try:
        for _ in graph.stream(command, config=config, stream_mode="updates"):
            pass
    except Exception as exc:  # persist a safe failure so clients survive worker exceptions/restarts
        logger.exception("Research run failed thread_id=%s", thread_id, exc_info=False)
        try:
            error_text = str(exc).casefold()
            retryable = not ("configured primary model" in error_text or "configured fallback model" in error_text)
            graph.update_state(config, {"run_error": _safe_error(exc), "run_retryable": retryable})
        except Exception:  # noqa: BLE001 - a failed failure-write must not escape the worker.
            logger.error("Unable to persist safe run failure thread_id=%s", thread_id)
    finally:
        if on_finish is not None:
            try:
                on_finish()
            except Exception as exc:  # noqa: BLE001 - a failed index update must not strand the worker.
                logger.error("Unable to update run history (%s).", type(exc).__name__)
        if release_slot:
            _run_slots.release()
        lock = _resume_locks.get(thread_id)
        if lock and lock.locked():
            lock.release()


def _rate_check(ip: str) -> None:
    limit = max(1, int(os.getenv("API_RUNS_PER_HOUR", "5")))
    now = time.monotonic()
    with _rate_guard:
        starts = _run_starts[ip]
        while starts and now - starts[0] >= 3600:
            starts.popleft()
        if len(starts) >= limit:
            raise HTTPException(status_code=429, detail="Run limit reached. Please try again later.")
        starts.append(now)


def create_app(
    *, graph_factory: Callable[[], Any] | None = None,
    settings_provider: Callable[[], Settings] = load_settings,
    auth_store_factory: Callable[[], Any] | None = None,
) -> FastAPI:
    """Create the API; factories make the full HTTP contract testable with fake graphs."""
    from scoutline.auth import (
        AuthService,
        Principal,
        check_csrf,
        next_reset,
        register_auth_routes,
        release_usage,
        reserve_usage,
        validate_auth_settings,
    )

    @asynccontextmanager
    async def lifespan(application: FastAPI):
        settings = settings_provider()
        validate_auth_settings(settings)
        if settings.auth_mode != "off":
            if auth_store_factory is not None:
                store = auth_store_factory()
                store.create_indexes()
            else:
                from scoutline.db import create_mongo_collections

                store = create_mongo_collections(settings)
            application.state.auth_store = store
        if settings.checkpoint_backend == "mongo" and graph_factory is None:
            graph()
        yield

    api = FastAPI(title="Scoutline API", description="Evidence-backed talent market research", lifespan=lifespan)
    api.state.auth_store = None
    if os.getenv("API_DEV_CORS", "false").lower() in {"1", "true", "yes"}:
        api.add_middleware(CORSMiddleware, allow_origins=["http://localhost:5173"], allow_methods=["*"], allow_headers=["*"])

    def graph():
        return graph_factory() if graph_factory else _graph()

    def store_provider(request: Request):
        store = request.app.state.auth_store
        if store is None:
            raise HTTPException(status_code=404, detail={"code": "auth_disabled", "message": "Accounts are disabled."})
        return store

    def current_owner(request: Request, *, required: bool = True):
        settings = settings_provider()
        if settings.auth_mode == "off":
            return None
        store = store_provider(request)
        principal = AuthService(settings, store).principal(request)
        if principal is None or (settings.auth_mode == "required" and principal.owner_type != "user"):
            if required:
                raise HTTPException(status_code=401, detail={"code": "auth_required", "message": "Sign in to continue."})
            return None
        return principal

    def check_run_owner(request: Request, thread_id: str):
        owner = current_owner(request)
        if owner is None:
            return None
        replay_run = _replay_runs.get(thread_id)
        if replay_run is not None:
            if replay_run.get("owner_id") == owner.owner_id and replay_run.get("owner_type") == owner.owner_type:
                return owner
            raise HTTPException(status_code=404, detail="Research run was not found.")
        run = store_provider(request).runs_index.find_one({"thread_id": thread_id, "owner_id": owner.owner_id, "owner_type": owner.owner_type})
        if not run:
            raise HTTPException(status_code=404, detail="Research run was not found.")
        return owner

    def run_index_callback(current_graph, thread_id: str):
        store = api.state.auth_store
        if store is None:
            return None

        def update() -> None:
            snapshot = current_graph.get_state(_config(thread_id))
            values = snapshot.values or {}
            brief = values.get("market_brief")
            if values.get("run_error"):
                status = "error"
            elif _interrupt(snapshot):
                status = "paused"
            elif brief and not snapshot.next:
                status = "done"
            else:
                status = "running"
            summary = {"status": status}
            if brief is not None:
                summary.update({
                    "role": brief.role, "location": brief.location,
                    "outlook": brief.hiring_outlook.rating,
                    "confidence_tags": [item.confidence for item in brief.insights],
                    "relevant_postings_count": brief.run_notes.unique_relevant_postings_analyzed,
                    "summary": brief.summary[:500],
                })
            store.runs_index.update_one({"thread_id": thread_id}, {"$set": summary})

        return update

    register_auth_routes(api, settings_provider, store_provider)

    @api.middleware("http")
    async def security_headers(request: Request, call_next):
        response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        response.headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
        return response

    @api.middleware("http")
    async def request_log(request: Request, call_next):
        started = time.perf_counter()
        response = await call_next(request)
        logger.info("%s %s %s %.1fms", request.method, request.url.path, response.status_code, (time.perf_counter() - started) * 1000)
        return response

    @api.exception_handler(HTTPException)
    async def http_error(_request: Request, exc: HTTPException):
        content = exc.detail if isinstance(exc.detail, dict) else {"detail": exc.detail}
        return JSONResponse(status_code=exc.status_code, content=content, headers=exc.headers)

    @api.exception_handler(RequestValidationError)
    async def validation_error(request: Request, exc: RequestValidationError):
        if request.url.path.startswith("/api/auth/"):
            errors = [{"loc": error.get("loc", []), "msg": error.get("msg", "Invalid value"), "type": error.get("type", "value_error")} for error in exc.errors()]
            return JSONResponse(status_code=422, content={"detail": errors})
        from fastapi.exception_handlers import request_validation_exception_handler

        return await request_validation_exception_handler(request, exc)

    @api.get("/health")
    def health(deep: bool = False):
        global _last_deep_health
        settings = settings_provider()
        result = {"status": "ok", "llm_configured": bool(settings.gemini_api_key), "jobs_configured": bool(settings.adzuna_app_id and settings.adzuna_app_key or settings.jooble_api_key)}
        if not deep:
            return result
        with _rate_guard:
            now = time.monotonic()
            if now - _last_deep_health < 900:
                return {**result, "deep": "rate_limited", "message": "Deep checks ran recently; try again in 15 minutes."}
            _last_deep_health = now
        from langchain_core.messages import HumanMessage

        from scoutline.llm import get_llm
        from scoutline.tools.jobs_api import AdzunaAdapter
        checks = {}
        for role in ("primary", "fallback"):
            try:
                get_llm(role, settings=settings, temperature=0).invoke([HumanMessage(content="Reply OK.")])
                checks[f"gemini_{role}"] = "ok"
            except Exception as exc:  # noqa: BLE001 - collect both provider check results.
                checks[f"gemini_{role}"] = {"error": type(exc).__name__, "message": _redacted_provider_message(exc, settings)}
        adapter = AdzunaAdapter(settings.adzuna_app_id, settings.adzuna_app_key)
        for location, country, query in (("Bengaluru", "in", "data analyst"), ("Austin, Texas", "us", "software engineer")):
            try:
                rows = adapter.search(query, location, country, 1, 1, 30)
                checks[f"adzuna_{country}"] = {"status": "ok", "results": len(rows)}
            except Exception as exc:  # noqa: BLE001 - collect both market check results.
                checks[f"adzuna_{country}"] = {"error": type(exc).__name__, "message": _redacted_provider_message(exc, settings)}
        for name, path in (("checkpoint_db", settings.checkpoint_db_path), ("store_db", settings.store_db_path)):
            try:
                path.parent.mkdir(parents=True, exist_ok=True)
                probe = path.parent / ".scoutline-health-check"
                probe.write_text("ok", encoding="utf-8")
                probe.unlink()
                checks[name] = "writable"
            except OSError:
                checks[name] = "not_writable"
        return {**result, "deep": checks}

    @api.post("/api/runs", status_code=202)
    def start_run(body: StartRunRequest, request: Request):
        owner = current_owner(request) if settings_provider().auth_mode != "off" else None
        if settings_provider().auth_mode != "off":
            check_csrf(request)
        return _start_run(body.request, body.currency, body.seniority, body.work_mode, request, owner)

    def _start_run(
        raw_request: str, currency: str | None, seniority: str | None, work_mode: str,
        request: Request, owner: Principal | None = None,
    ):
        settings = settings_provider()
        if not settings.runs_enabled:
            raise HTTPException(status_code=503, detail={"code": "runs_disabled", "message": "Research runs are temporarily disabled. Please try again later."})
        _rate_check(request.client.host if request.client else "unknown")
        if not _run_slots.acquire(blocking=False):
            raise HTTPException(status_code=429, detail="The service is at its concurrent run limit. Try again shortly.")
        thread_id = str(uuid.uuid4())
        store = api.state.auth_store if owner is not None else None
        if owner is not None:
            limit = settings.guest_runs_per_day if owner.owner_type == "guest" else settings.user_runs_per_day
            try:
                reserved, which, effective_limit = reserve_usage(
                    store, owner.owner_id, limit, settings.global_runs_per_day,
                )
            except Exception as exc:  # noqa: BLE001 - hide database details from the client.
                _run_slots.release()
                logger.error("Unable to reserve run quota (%s).", type(exc).__name__)
                raise HTTPException(status_code=503, detail={"code": "quota_store_unavailable", "message": "The run could not start. Try again later."}) from None
            if not reserved:
                _run_slots.release()
                reset_at = next_reset()
                if which == "global":
                    effective_limit = settings.global_runs_per_day
                raise HTTPException(status_code=429, detail={
                    "code": "quota_exceeded", "limit": effective_limit,
                    "resets_at": reset_at.isoformat(),
                    "message": "The daily research-run limit has been reached. Try again after the UTC reset.",
                })
            try:
                store.runs_index.insert_one({
                    "thread_id": thread_id, "owner_id": owner.owner_id, "owner_type": owner.owner_type,
                    "request": raw_request, "created_at": datetime.now(UTC), "status": "running",
                })
            except Exception as exc:  # noqa: BLE001 - hide database details from the client.
                release_usage(store, owner.owner_id)
                _run_slots.release()
                logger.error("Unable to record run ownership (%s).", type(exc).__name__)
                raise HTTPException(status_code=503, detail={"code": "run_index_unavailable", "message": "The run could not be recorded. Try again later."}) from None
        initial = {
            "raw_request": raw_request, "target_currency": currency.upper() if currency else None,
            "seniority": seniority, "work_mode": work_mode,
            "clarification_answers": [], "clarification_rounds": 0, "fetch_messages": [],
            "raw_postings": [], "fetch_errors": [], "telemetry": [], "batch_extractions": [],
            "broadening_notes": [], "assumptions_and_caveats": [], "broadening_steps_taken": [],
            "search_attempts": 0, "fetch_tool_rounds": 0, "repair_attempts": 0,
            "plan_edited_by_user": False,
        }
        try:
            current_graph = graph()
            _executor.submit(
                _run_graph, current_graph, initial, _config(thread_id), thread_id,
                **({"on_finish": run_index_callback(current_graph, thread_id)} if store else {}),
            )
        except Exception as exc:
            if store is not None and owner is not None:
                store.runs_index.delete_one({"thread_id": thread_id, "owner_id": owner.owner_id})
                release_usage(store, owner.owner_id)
            _run_slots.release()
            logger.error("Unable to start research worker (%s)", type(exc).__name__)
            raise HTTPException(status_code=500, detail="Unable to start the research run.") from exc
        return {"thread_id": thread_id, "status": "running"}

    @api.get("/api/runs/{thread_id}")
    def get_run(thread_id: str, request: Request):
        check_run_owner(request, thread_id)
        if thread_id in _replay_runs:
            run = _replay_runs[thread_id]
            if run["phase"] == "clarification":
                return {"thread_id": thread_id, "status": "paused", "replay": True,
                    "interrupt": {"type": "clarification", "questions": ["This is a saved demo. Press Continue to view the sample search plan."]}}
            if run["phase"] == "plan_approval":
                return {"thread_id": thread_id, "status": "paused", "replay": True,
                    "interrupt": {"type": "plan_approval", "plan": {"title_variants": ["Data Analyst", "Business Intelligence Analyst"], "location": "Bengaluru", "country_code": "IN"}}}
            return {"thread_id": thread_id, "status": "done", "replay": True, **_sample_replay_payload()}
        return _public_state(thread_id, _snapshot(thread_id, graph()))

    @api.post("/api/replay", status_code=202)
    def start_replay(request: Request):
        """Create an explicitly labelled local replay with the normal two pauses."""
        owner = current_owner(request) if settings_provider().auth_mode != "off" else None
        if settings_provider().auth_mode != "off":
            check_csrf(request)
        if os.getenv("DEMO_REPLAY", "false").strip().lower() not in {"1", "true", "yes"}:
            raise HTTPException(status_code=404, detail="Saved replay mode is disabled. Set DEMO_REPLAY=true to enable it.")
        thread_id = f"replay-{uuid.uuid4()}"
        _replay_runs[thread_id] = {"phase": "clarification", "owner_id": owner.owner_id if owner else None, "owner_type": owner.owner_type if owner else None}
        if owner is not None:
            replay_payload = _sample_replay_payload()
            replay_brief = replay_payload["brief"]
            replay_stats = replay_payload["stats"]
            api.state.auth_store.runs_index.insert_one({
                "thread_id": thread_id, "owner_id": owner.owner_id, "owner_type": owner.owner_type,
                "request": "Saved replay", "created_at": datetime.now(UTC), "status": "paused",
                "role": replay_brief["role"], "location": replay_brief["location"],
                "outlook": replay_brief["hiring_outlook"]["rating"],
                "confidence_tags": [item["confidence"] for item in replay_brief["insights"]],
                "relevant_postings_count": replay_stats["demand"]["total_relevant"],
                "summary": replay_brief["summary"][:500],
            })
        return {"thread_id": thread_id, "status": "paused", "replay": True,
            "interrupt": {"type": "clarification", "questions": ["This is a saved demo. Press Continue to view the sample search plan."]}}

    def _known(thread_id: str, current_graph) -> bool:
        try:
            snapshot = current_graph.get_state(_config(thread_id))
        except (ValueError, KeyError):
            return False
        return bool(snapshot and snapshot.values)

    def _not_found():
        raise HTTPException(status_code=404, detail="Research run was not found.")

    @api.post("/api/runs/{thread_id}/resume")
    def resume_run(thread_id: str, body: ResumeRunRequest, request: Request):
        check_run_owner(request, thread_id)
        if settings_provider().auth_mode != "off":
            check_csrf(request)
        if thread_id in _replay_runs:
            run = _replay_runs[thread_id]
            run["phase"] = "plan_approval" if run["phase"] == "clarification" else "done"
            if run["phase"] == "done" and run.get("owner_id"):
                api.state.auth_store.runs_index.update_one(
                    {"thread_id": thread_id, "owner_id": run["owner_id"]}, {"$set": {"status": "done"}},
                )
            return {"thread_id": thread_id, "status": "paused" if run["phase"] == "plan_approval" else "done", "replay": True}
        lock = _resume_locks[thread_id]
        if not lock.acquire(blocking=False):
            raise HTTPException(status_code=409, detail="A response is already being processed for this run.")
        try:
            current_graph = graph()
            if not _known(thread_id, current_graph):
                raise HTTPException(status_code=404, detail="Research run was not found.")
            snapshot = current_graph.get_state(_config(thread_id))
            pending = _interrupt(snapshot)
            if pending is None:
                raise HTTPException(status_code=409, detail="This run is not waiting for input.")
            value = body.value
            if pending["type"] == "clarification":
                if not isinstance(value, list) or not all(isinstance(answer, str) for answer in value):
                    raise HTTPException(status_code=409, detail="Clarification requires a list of text answers.")
            elif value != "approve":
                try:
                    SearchPlan.model_validate(value)
                except (ValidationError, TypeError):
                    raise HTTPException(status_code=409, detail="Plan approval requires 'approve' or a valid edited search plan.")
            if not _run_slots.acquire(blocking=False):
                raise HTTPException(status_code=429, detail="The service is at its concurrent run limit. Try again shortly.")
            _executor.submit(
                _run_graph, current_graph, Command(resume=value), _config(thread_id), thread_id,
                **({"on_finish": run_index_callback(current_graph, thread_id)} if api.state.auth_store else {}),
            )
            return {"status": "running"}
        except Exception:
            if lock.locked():
                lock.release()
            raise

    @api.post("/api/runs/{thread_id}/retry", status_code=202)
    def retry_run(thread_id: str, request: Request):
        """Clear the persisted worker error and continue from the last checkpoint."""
        check_run_owner(request, thread_id)
        if settings_provider().auth_mode != "off":
            check_csrf(request)
        lock = _resume_locks[thread_id]
        if not lock.acquire(blocking=False):
            raise HTTPException(status_code=409, detail="A response is already being processed for this run.")
        try:
            current_graph = graph()
            snapshot = _snapshot(thread_id, current_graph)
            if not snapshot.values.get("run_error"):
                raise HTTPException(status_code=409, detail="This run is not in an error state.")
            if snapshot.values.get("run_retryable") is False:
                raise HTTPException(status_code=409, detail="This run has a configuration error that must be corrected before retrying.")
            if not _run_slots.acquire(blocking=False):
                raise HTTPException(status_code=429, detail="The service is at its concurrent run limit. Try again shortly.")
            config = _config(thread_id)
            current_graph.update_state(config, {"run_error": ""})
            _executor.submit(
                _run_graph, current_graph, None, config, thread_id,
                **({"on_finish": run_index_callback(current_graph, thread_id)} if api.state.auth_store else {}),
            )
            return {"thread_id": thread_id, "status": "running"}
        except Exception:
            if lock.locked():
                lock.release()
            raise

    @api.get("/api/evidence/{thread_id}/{posting_uid}")
    @api.get("/evidence/{thread_id}/{posting_uid}")
    def get_evidence(thread_id: str, posting_uid: str, request: Request):
        check_run_owner(request, thread_id)
        snapshot = _snapshot(thread_id, graph())
        for posting in [*snapshot.values.get("unique_postings", []), *snapshot.values.get("raw_postings", [])]:
            if posting.uid == posting_uid:
                return {"uid": posting.uid, "title": posting.title, "company": posting.company,
                        "location": posting.location_display, "location_display": posting.location_display,
                        "url": posting.redirect_url, "redirect_url": posting.redirect_url,
                        "snippet": posting.description_snippet[:400], "description_snippet": posting.description_snippet,
                        "posted": posting.created.isoformat() if posting.created else None,
                        "created": posting.created.isoformat() if posting.created else None,
                        "salary_text": _salary_text(posting)}
        raise HTTPException(status_code=404, detail="Evidence posting was not found.")

    @api.get("/api/runs/{thread_id}/download.json")
    def download_json(thread_id: str, request: Request):
        check_run_owner(request, thread_id)
        if thread_id in _replay_runs:
            sample = _sample_replay_payload()
            return Response(
                content=__import__("json").dumps(sample["brief"], ensure_ascii=False, indent=2),
                media_type="application/json",
                headers={"Content-Disposition": f'attachment; filename="scoutline-{thread_id}.json"'},
            )
        state = _public_state(thread_id, _snapshot(thread_id, graph()))
        if state["status"] != "done":
            raise HTTPException(status_code=409, detail="The brief is not ready for download.")
        return Response(content=__import__("json").dumps(state["brief"], ensure_ascii=False, indent=2), media_type="application/json", headers={"Content-Disposition": f'attachment; filename="scoutline-{thread_id}.json"'})

    @api.get("/api/runs/{thread_id}/download.md")
    def download_markdown(thread_id: str, request: Request):
        check_run_owner(request, thread_id)
        if thread_id in _replay_runs:
            sample = _sample_replay_payload()
            return Response(
                content=sample["markdown"],
                media_type="text/markdown; charset=utf-8",
                headers={"Content-Disposition": f'attachment; filename="scoutline-{thread_id}.md"'},
            )
        state = _public_state(thread_id, _snapshot(thread_id, graph()))
        if state["status"] != "done":
            raise HTTPException(status_code=409, detail="The brief is not ready for download.")
        return Response(content=state["markdown"], media_type="text/markdown; charset=utf-8", headers={"Content-Disposition": f'attachment; filename="scoutline-{thread_id}.md"'})

    @api.get("/api/me/runs")
    def my_runs(request: Request):
        owner = current_owner(request)
        if owner is None:
            raise HTTPException(status_code=404, detail={"code": "auth_disabled", "message": "Run history is available when accounts are enabled."})
        rows = list(store_provider(request).runs_index.find(
            {"owner_id": owner.owner_id, "owner_type": owner.owner_type},
            {"_id": 0, "thread_id": 1, "request": 1, "created_at": 1, "status": 1,
             "role": 1, "location": 1, "outlook": 1, "confidence_tags": 1,
             "relevant_postings_count": 1, "summary": 1},
        ).sort("created_at", -1).limit(20))
        return {"runs": rows}

    # Preserve the current Copilot UI's original non-/api contract during its migration.
    def _legacy_response(thread_id: str):
        snapshot = _snapshot(thread_id, graph())
        state = _public_state(thread_id, snapshot)
        interrupt = state.get("interrupt")
        if interrupt and interrupt["type"] == "clarification":
            interrupt = {"kind": "clarification", "questions": interrupt["questions"]}
        elif interrupt:
            interrupt = {"kind": "search_plan", "plan": interrupt["plan"]}
        values = snapshot.values
        return {
            "thread_id": thread_id, "status": "complete" if state["status"] == "done" else state["status"],
            "interrupt": interrupt, "search_plan": _model_json(values.get("search_plan")),
            "market_stats": state.get("stats"), "market_brief": state.get("brief"),
            "raw_postings_fetched": len(values.get("raw_postings", [])),
            "unique_relevant_postings": len(values.get("unique_postings", [])),
            "fetch_errors": values.get("fetch_errors", []),
            "verification_errors": values.get("verification_errors", []),
            "telemetry": values.get("telemetry", []),
        }

    def _legacy_running_response(thread_id: str):
        """Supply fields the older UI reads immediately, before its first status poll."""
        return {
            "thread_id": thread_id, "status": "running", "interrupt": None,
            "search_plan": None, "market_stats": None, "market_brief": None,
            "raw_postings_fetched": 0, "unique_relevant_postings": 0,
            "fetch_errors": [], "verification_errors": [], "telemetry": [],
        }

    @api.post("/runs", status_code=202)
    def legacy_start(body: LegacyStartRunRequest, request: Request):
        owner = current_owner(request) if settings_provider().auth_mode != "off" else None
        if settings_provider().auth_mode != "off":
            check_csrf(request)
        response = _start_run(body.raw_request, body.target_currency, body.seniority, body.work_mode, request, owner)
        return _legacy_running_response(response["thread_id"])

    @api.get("/runs/{thread_id}")
    def legacy_run(thread_id: str, request: Request):
        check_run_owner(request, thread_id)
        return _legacy_response(thread_id)

    @api.post("/runs/{thread_id}/resume")
    def legacy_resume(thread_id: str, body: ResumeRunRequest, request: Request):
        value = body.value
        if isinstance(value, dict) and value.get("approved") is True:
            value = value.get("plan") or "approve"
        elif value is True:
            value = "approve"
        elif value is False:
            raise HTTPException(status_code=409, detail="Plan approval must approve the proposed plan.")
        resume_run(thread_id, ResumeRunRequest(value=value), request)
        return _legacy_running_response(thread_id)

    @api.get("/", include_in_schema=False)
    def root():
        dist = Path(__file__).resolve().parents[2] / "frontend" / "dist"
        if not dist.is_dir():
            return {"message": "Frontend build not found. Start the Vite dev server at http://localhost:5173."}
        return FileResponse(dist / "index.html")

    @api.get("/{path:path}", include_in_schema=False)
    def spa_fallback(path: str):
        if path.startswith("api/"):
            raise HTTPException(status_code=404, detail="Not found.")
        dist = Path(__file__).resolve().parents[2] / "frontend" / "dist"
        candidate = (dist / path).resolve()
        if dist.is_dir() and candidate.is_relative_to(dist.resolve()) and candidate.is_file():
            return FileResponse(candidate)
        if dist.is_dir():
            return FileResponse(dist / "index.html")
        return {"message": "Frontend build not found. Start the Vite dev server at http://localhost:5173."}

    return api


app = create_app()
