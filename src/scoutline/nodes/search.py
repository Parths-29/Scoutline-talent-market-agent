"""Search planning, approval, and bounded tool-calling nodes."""

from __future__ import annotations

import re
from time import perf_counter
from typing import Any

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage
from langchain_core.tools import BaseTool
from langgraph.prebuilt import ToolNode
from langgraph.types import interrupt
from pydantic import ValidationError

from scoutline.config import Settings
from scoutline.llm import (
    ModelInvocationError,
    StructuredCallError,
    get_llm,
    invoke_with_fallback,
    structured_call,
)
from scoutline.nodes.routing import MAX_FETCH_TOOL_TURNS
from scoutline.prompts.search_planner import SEARCH_PLANNER_PROMPT
from scoutline.schemas import SearchPlan
from scoutline.tools.jobs_api import normalize_adzuna_location


def build_search_nodes(settings: Settings, search_tool: BaseTool) -> dict[str, Any]:
    """Create the bounded job-search model loop and human approval gate."""
    # ChatGoogleGenerativeAI does not accept the OpenAI-only
    # ``parallel_tool_calls`` option; passing it leaks into Gemini's request
    # config and fails before the first live search.
    tool_model = get_llm("primary", temperature=0.1, settings=settings).bind_tools([search_tool])
    fallback_tool_model = (
        get_llm("fallback", temperature=0.1, settings=settings).bind_tools([search_tool])
        if settings.gemini_fallback_model
        else None
    )
    alternate_tool_models = [
        get_llm("fallback", temperature=0.1, settings=settings, api_key=key).bind_tools([search_tool])
        for key in settings.gemini_extra_api_keys
    ] if settings.gemini_fallback_model else []

    def plan_search(state: dict[str, Any]) -> dict[str, Any]:
        """Generate a bounded plan from the normalized request context."""
        started = perf_counter()
        context = {
            "raw_request": state.get("raw_request", ""),
            "role": state.get("role", ""),
            "location": state.get("location", ""),
            "country_code": state.get("country_code", "US"),
            "seniority": state.get("seniority"),
            "clarification_answers": state.get("clarification_answers", []),
            "work_mode": state.get("work_mode", "unknown"),
            "target_currency": state.get("target_currency", "USD"),
            "max_pages_per_query": settings.max_pages_per_query,
            "max_results_per_page": min(settings.results_per_page, 50),
        }
        try:
            outcome = structured_call(
                SearchPlan,
                [SystemMessage(content=SEARCH_PLANNER_PROMPT), HumanMessage(content=str(context))],
                node_name="plan_search", settings=settings, temperature=0.1,
            )
            planned = outcome.output
            llm_telemetry = outcome.telemetry
            deterministic = False
        except StructuredCallError as exc:
            role = state.get("role", "Professional")
            variants = [role]
            if "data analyst" in role.casefold():
                variants.extend(["Business Intelligence Analyst", "Data Analytics Specialist"])
            elif "software engineer" in role.casefold() or "software developer" in role.casefold():
                variants.extend(["Software Developer", "Application Engineer"])
            else:
                base = re.sub(r"\s+", " ", role).strip()
                variants.extend([f"{base} Specialist", f"{base} Associate"])
            planned = SearchPlan(
                title_variants=list(dict.fromkeys(variants))[:3], location=state.get("location", ""),
                country_code=state.get("country_code", "US"), exclude_terms=[], seniority=state.get("seniority"),
                work_mode=state.get("work_mode", "unknown"), max_age_days=30, target_postings=100,
                pages_per_query=settings.max_pages_per_query,
                rationale="Deterministic plan fallback based on the requested role and location because the model service was unavailable.",
            )
            llm_telemetry = [*exc.telemetry, {"node": "plan_search", "note": "deterministic plan fallback"}]
            deterministic = True
        source_location = state.get("location") or planned.location
        normalized_location = normalize_adzuna_location(source_location, state.get("country_code", planned.country_code))
        assumptions = list(state.get("assumptions_and_caveats", []))
        if normalized_location.casefold() != source_location.casefold():
            assumptions.append(
                f"Search location normalized from {source_location} to {normalized_location} for Adzuna; the original request is retained."
            )
        plan = planned.model_copy(update={
            "location": normalized_location,
            "country_code": (state.get("country_code") or planned.country_code).upper(),
            "seniority": state.get("seniority") or planned.seniority,
            "work_mode": state.get("work_mode", "unknown"),
            # Paging is deterministic Python policy; the planner cannot reduce it
            # to one page. The human can still approve a smaller plan limit.
            "pages_per_query": settings.max_pages_per_query,
        })
        return {
            "search_plan": plan,
            "plan_approved": False,
            "assumptions_and_caveats": assumptions,
            "telemetry": [*llm_telemetry, {"node": "plan_search", "elapsed_ms": round((perf_counter() - started) * 1000, 1)}],
            **({"deterministic_fallbacks": ["plan_search"]} if deterministic else {}),
        }

    def approve_plan(state: dict[str, Any]) -> dict[str, Any]:
        """Show the plan and safely validate an optional human-edited version."""
        original = state["search_plan"]
        response = interrupt({"type": "search_plan", "plan": original.model_dump(mode="json")})
        approved = False
        edited_plan = original
        caveats: list[str] = []
        if isinstance(response, dict):
            if "plan" in response:
                approved = bool(response.get("approved", True))
                candidate = response.get("plan")
            elif "title_variants" in response:
                approved = True
                candidate = response
            else:
                approved = bool(response.get("approved", False))
                candidate = None
            if candidate is not None:
                try:
                    edited_plan = SearchPlan.model_validate(candidate)
                except (ValidationError, TypeError, ValueError):
                    edited_plan = original
                    caveats.append("The edited search plan was invalid, so the original proposed plan was retained.")
        else:
            approved = response is True or str(response).strip().casefold() in {"yes", "approve", "approved", "true"}
        normalized = normalize_adzuna_location(edited_plan.location, edited_plan.country_code)
        if normalized.casefold() != edited_plan.location.casefold():
            caveats.append(
                f"Approved search location normalized from {edited_plan.location} to {normalized} for Adzuna; the original request is retained."
            )
            edited_plan = edited_plan.model_copy(update={"location": normalized})
        edited_plan = edited_plan.model_copy(update={
            "pages_per_query": min(edited_plan.pages_per_query, settings.max_pages_per_query),
        })
        return {
            "search_plan": edited_plan,
            "plan_approved": approved,
            "plan_edited_by_user": state.get("plan_edited_by_user", False) or edited_plan != original,
            "assumptions_and_caveats": [*state.get("assumptions_and_caveats", []), *caveats],
        }

    def fetch_agent(state: dict[str, Any]) -> dict[str, Any]:
        """Ask the model for one next tool call, stopping after a fixed turn limit."""
        turn = state.get("fetch_tool_rounds", 0)
        if state.get("search_pass_complete"):
            return {
                "fetch_messages": [AIMessage(content="All approved title variants and required pages have been searched.")],
            }
        if state.get("source_api_calls", 0) >= settings.max_job_source_calls:
            return {
                "search_pass_complete": True,
                "assumptions_and_caveats": [
                    *state.get("assumptions_and_caveats", []),
                    f"Job-source search stopped at the {settings.max_job_source_calls}-call per-run limit.",
                ],
                "fetch_messages": [AIMessage(content="The provider call budget is exhausted; analyzing postings already collected.")],
            }
        if turn >= MAX_FETCH_TOOL_TURNS:
            return {
                "assumptions_and_caveats": [
                    *state.get("assumptions_and_caveats", []),
                    f"Job search stopped after the {MAX_FETCH_TOOL_TURNS}-turn tool-call limit.",
                ],
                "fetch_messages": [AIMessage(content="The bounded search-tool turn limit was reached.")],
            }
        plan = state["search_plan"]
        if state.get("search_attempts", 0) > 0:
            # Broadening is a deterministic graph decision after plan approval.
            # Reuse the already-approved tool permission without another model
            # round, so a model cannot silently skip an approved broader pass.
            call_id = f"python-search-pass-{state['search_attempts']}"
            call = {
                "name": search_tool.name,
                "args": {
                    "query": plan.title_variants[0], "location": plan.location,
                    "country_code": plan.country_code, "pages": 1,
                    "max_age_days": plan.max_age_days,
                },
                "id": call_id,
            }
            return {
                "fetch_messages": [AIMessage(content="Continuing the approved broadened search.", tool_calls=[call])],
                "fetch_tool_rounds": turn + 1,
                "telemetry": [{
                    "node": "fetch_agent", "elapsed_ms": 0.0,
                    "note": f"deterministic search pass after broadening step {state['search_attempts']}",
                }],
            }
        prompt = (
            "When the approved search pass needs work, call search_jobs once. Python will search every approved title variant and page up to the approved limit until the target is met or results run out. "
            "Use pages=1; Python controls paging. The tool returns summaries only; all posting records are stored in state. "
            "When done, respond with a short completion message and no tool call.\n"
            f"Approved plan: {plan.model_dump_json()}\n"
            f"Raw postings saved so far: {len(state.get('raw_postings', []))}; target: {plan.target_postings}."
        )
        # Gemini rejects a request containing only a system instruction; keep
        # the per-turn task in a user message so every invocation has content.
        # The fetch history may end with an assistant completion (for example
        # after a broadening pass), so the next user turn must come last.
        messages = [*state.get("fetch_messages", []), HumanMessage(content=prompt)]
        try:
            response, llm_telemetry = invoke_with_fallback(
                tool_model, fallback_tool_model, messages,
                node_name="fetch_agent", settings=settings, alternate_fallbacks=alternate_tool_models,
            )
        except ModelInvocationError as failure:
            attempts = failure.telemetry
            latest_error = attempts[-1].get("error_message", type(failure.original).__name__) if attempts else str(failure.original)
            return {
                "fetch_messages": [
                    HumanMessage(content=prompt),
                    AIMessage(content="The job search model could not continue; using postings already collected."),
                ],
                "fetch_errors": [f"Search model call failed after retry/fallback ({type(failure.original).__name__}): {latest_error}"],
                "telemetry": attempts,
            }
        if getattr(response, "tool_calls", None):
            # One model tool call triggers deterministic fan-out across every
            # approved title/location. Extra model-issued calls would duplicate
            # work and bypass the per-run budget.
            response = response.model_copy(update={"tool_calls": response.tool_calls[:1]})
        return {
            # Keep the user turn in state: Gemini requires every function-call
            # response to remain paired with the user request that preceded it.
            "fetch_messages": [HumanMessage(content=prompt), response],
            "fetch_tool_rounds": turn + (1 if getattr(response, "tool_calls", None) else 0),
            "telemetry": llm_telemetry,
        }

    return {
        "plan_search": plan_search,
        "approve_plan": approve_plan,
        "fetch_agent": fetch_agent,
        "tools": ToolNode([search_tool], messages_key="fetch_messages", handle_tool_errors=True),
    }
