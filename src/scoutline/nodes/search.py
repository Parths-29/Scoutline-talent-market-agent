"""Search planning, approval, and bounded tool-calling nodes."""

from __future__ import annotations

from time import perf_counter
from typing import Any

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage
from langchain_core.tools import BaseTool
from langgraph.prebuilt import ToolNode
from langgraph.types import interrupt
from pydantic import ValidationError

from scoutline.config import Settings
from scoutline.llm import get_llm, structured_call
from scoutline.nodes.routing import MAX_FETCH_TOOL_TURNS
from scoutline.prompts.search_planner import SEARCH_PLANNER_PROMPT
from scoutline.schemas import SearchPlan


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
        outcome = structured_call(
            SearchPlan,
            [SystemMessage(content=SEARCH_PLANNER_PROMPT), HumanMessage(content=str(context))],
            node_name="plan_search",
            settings=settings,
            temperature=0.1,
        )
        plan = outcome.output.model_copy(update={
            "location": state.get("location") or outcome.output.location,
            "country_code": (state.get("country_code") or outcome.output.country_code).upper(),
            "seniority": state.get("seniority") or outcome.output.seniority,
            "work_mode": state.get("work_mode", "unknown"),
            "pages_per_query": min(outcome.output.pages_per_query, settings.max_pages_per_query),
        })
        return {
            "search_plan": plan,
            "plan_approved": False,
            "telemetry": [*outcome.telemetry, {"node": "plan_search", "elapsed_ms": round((perf_counter() - started) * 1000, 1)}],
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
        return {
            "search_plan": edited_plan,
            "plan_approved": approved,
            "plan_edited_by_user": state.get("plan_edited_by_user", False) or edited_plan != original,
            "assumptions_and_caveats": [*state.get("assumptions_and_caveats", []), *caveats],
        }

    def fetch_agent(state: dict[str, Any]) -> dict[str, Any]:
        """Ask the model for one next tool call, stopping after a fixed turn limit."""
        started = perf_counter()
        turn = state.get("fetch_tool_rounds", 0)
        if turn >= MAX_FETCH_TOOL_TURNS:
            return {
                "assumptions_and_caveats": [
                    *state.get("assumptions_and_caveats", []),
                    f"Job search stopped after the {MAX_FETCH_TOOL_TURNS}-turn tool-call limit.",
                ],
                "fetch_messages": [AIMessage(content="The bounded search-tool turn limit was reached.")],
            }
        plan = state["search_plan"]
        prompt = (
            "Search for postings for each title variant in this approved plan using search_jobs. "
            "Call one title variant per tool call, and continue until all variants have been searched or the target is met. "
            "Respect pages_per_query and max_age_days. The tool returns summaries only; all posting records are stored in state. "
            "Do not repeat an already searched query. When done, respond with a short completion message and no tool call.\n"
            f"Approved plan: {plan.model_dump_json()}\n"
            f"Raw postings saved so far: {len(state.get('raw_postings', []))}; target: {plan.target_postings}."
        )
        # Gemini rejects a request containing only a system instruction; keep
        # the per-turn task in a user message so every invocation has content.
        # The fetch history may end with an assistant completion (for example
        # after a broadening pass), so the next user turn must come last.
        messages = [*state.get("fetch_messages", []), HumanMessage(content=prompt)]
        model_name = settings.gemini_model
        try:
            response = tool_model.invoke(messages)
        except Exception as primary_error:
            if fallback_tool_model is None:
                raise
            try:
                response = fallback_tool_model.invoke(messages)
                model_name = settings.gemini_fallback_model
            except Exception as fallback_error:  # noqa: BLE001 - source failures should preserve the run.
                return {
                    "fetch_messages": [
                        HumanMessage(content=prompt),
                        AIMessage(content="The job search model could not continue; using postings already collected."),
                    ],
                    "fetch_errors": [
                        (
                            "Primary Gemini search model failed "
                            f"({type(primary_error).__name__}); fallback model failed "
                            f"({type(fallback_error).__name__})."
                        )
                    ],
                    "telemetry": [{
                        "node": "fetch_agent",
                        "elapsed_ms": round((perf_counter() - started) * 1000, 1),
                        "model": settings.gemini_model,
                        "attempt": 1,
                        "note": f"primary and fallback failed: {type(fallback_error).__name__}",
                    }],
                }
        return {
            # Keep the user turn in state: Gemini requires every function-call
            # response to remain paired with the user request that preceded it.
            "fetch_messages": [HumanMessage(content=prompt), response],
            "fetch_tool_rounds": turn + (1 if getattr(response, "tool_calls", None) else 0),
            "telemetry": [{
                "node": "fetch_agent",
                "elapsed_ms": round((perf_counter() - started) * 1000, 1),
                "model": model_name,
                "attempt": 1 if model_name == settings.gemini_model else 2,
                "note": "fallback model" if model_name != settings.gemini_model else "primary model",
            }],
        }

    return {
        "plan_search": plan_search,
        "approve_plan": approve_plan,
        "fetch_agent": fetch_agent,
        "tools": ToolNode([search_tool], messages_key="fetch_messages", handle_tool_errors=True),
    }
