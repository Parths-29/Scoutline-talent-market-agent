"""Flat graph node implementations for the Scoutline research run."""

from __future__ import annotations

from time import perf_counter
from typing import Any

from langchain_core.messages import HumanMessage, SystemMessage
from langchain_core.tools import BaseTool
from langgraph.prebuilt import ToolNode
from langgraph.types import Send, interrupt
from pydantic import BaseModel, Field

from scoutline.analytics.dedupe import deduplicate_postings
from scoutline.analytics.metrics import compute_market_stats
from scoutline.analytics.relevance import filter_relevant
from scoutline.config import Settings
from scoutline.llm import build_model, model_name, structured_model
from scoutline.schemas import ClarityAssessment, MarketBrief, SearchPlan
from scoutline.state import ScoutState


class SkillBatch(BaseModel):
    """Long-tail skills mentioned by a single posting in a batch."""

    posting_id: str = Field(description="UID of the input posting.")
    skills: list[str] = Field(description="Specific job skills explicitly required or preferred.")


class SkillBatchResult(BaseModel):
    """Per-posting skill outputs for one extraction batch."""

    postings: list[SkillBatch] = Field(description="Skill labels for each supplied posting.")


def _telemetry(node: str, started: float, note: str = "") -> dict[str, Any]:
    """Build a privacy-safe timing note for one completed node."""
    return {"telemetry": [{"node": node, "elapsed_ms": round((perf_counter() - started) * 1000, 1), "note": note}]}


def build_nodes(settings: Settings, search_tool: BaseTool) -> dict[str, Any]:
    """Create graph nodes with one shared, injected configuration."""
    # Sequential tool calls ensure each invocation sees the latest posting cap.
    tool_model = build_model(settings=settings).bind_tools([search_tool], parallel_tool_calls=False)

    def assess(state: ScoutState) -> dict[str, Any]:
        started = perf_counter()
        llm = structured_model(ClarityAssessment, settings=settings)
        answers = state.get("clarification_answers", [])
        context = f"Original request: {state.get('raw_request', '')}\nAnswers so far: {answers}"
        result: ClarityAssessment = llm.invoke([
            SystemMessage(content="Assess whether the role and location are specific enough to research. Ask only essential, answerable questions. Infer ISO country code. Mark clear when reasonable assumptions suffice."),
            HumanMessage(content=context),
        ])
        assessment = result.model_dump(mode="json")
        return {
            "clarity_assessment": assessment,
            "is_clear": result.is_clear,
            "role": result.normalized_role,
            "location": result.normalized_location,
            "country_code": result.country_code.upper(),
            "clarifying_questions": result.questions,
            **_telemetry("assess_request", started),
        }

    def clarify(state: ScoutState) -> dict[str, Any]:
        started = perf_counter()
        rounds = state.get("clarification_rounds", 0)
        questions = state.get("clarifying_questions", [])
        answer = interrupt({"kind": "clarification", "questions": questions, "round": rounds + 1})
        answers = answer if isinstance(answer, list) else [str(answer)]
        return {
            "clarification_answers": answers,
            "clarification_rounds": rounds + 1,
            "raw_request": state.get("raw_request", "") + "\nClarification: " + "; ".join(map(str, answers)),
            **_telemetry("clarify_request", started),
        }

    def plan(state: ScoutState) -> dict[str, Any]:
        started = perf_counter()
        planner = structured_model(SearchPlan, settings=settings)
        request = (
            f"Request: {state.get('raw_request', '')}\nNormalized role: {state.get('role', '')}\n"
            f"Location: {state.get('location', '')} ({state.get('country_code', '')})\n"
            f"Seniority: {state.get('seniority')}\nWork mode: {state.get('work_mode', 'unknown')}\n"
            "Create 2-4 concise title queries. Keep target and page limits moderate."
        )
        result: SearchPlan = planner.invoke([
            SystemMessage(content="Prepare a practical, bounded job-board search plan. Exclusions should only remove clearly irrelevant roles."),
            HumanMessage(content=request),
        ])
        return {"search_plan": result, "plan_approved": False, **_telemetry("create_search_plan", started)}

    def approve_plan(state: ScoutState) -> dict[str, Any]:
        started = perf_counter()
        response = interrupt({"kind": "search_plan", "plan": state["search_plan"].model_dump(mode="json")})
        if isinstance(response, dict):
            approved = bool(response.get("approved", False))
            edited = response.get("plan")
            if edited:
                state_plan = SearchPlan.model_validate(edited)
            else:
                state_plan = state["search_plan"]
        else:
            approved = response is True or str(response).strip().lower() in {"yes", "approve", "approved", "true"}
            state_plan = state["search_plan"]
        changed = state_plan.model_dump() != state["search_plan"].model_dump()
        return {"plan_approved": approved, "search_plan": state_plan, "plan_edited_by_user": state.get("plan_edited_by_user", False) or changed, **_telemetry("approve_search_plan", started)}

    def search_agent(state: ScoutState) -> dict[str, Any]:
        started = perf_counter()
        plan_value = state["search_plan"]
        prompt = (
            "Use the search_jobs tool to gather current job postings. Make a separate concise query for each title variant, "
            "and request no more than the plan's page limit. Never ask for raw records: the tool stores them in graph state. "
            "When enough search variants have been tried or the source returns no results, stop and summarize briefly. "
            f"Plan: {plan_value.model_dump_json()}\nFetched so far: {len(state.get('raw_postings', []))}. "
            f"Target: {plan_value.target_postings}. Attempts so far: {state.get('fetch_tool_rounds', 0)}."
        )
        messages = list(state.get("fetch_messages", []))
        # The latest system instruction keeps the tool loop bounded and the payload small.
        response = tool_model.invoke([SystemMessage(content=prompt), *messages])
        return {"fetch_messages": [response], "fetch_tool_rounds": state.get("fetch_tool_rounds", 0) + 1, **_telemetry("search_jobs_agent", started)}

    tool_node = ToolNode([search_tool], messages_key="fetch_messages")

    def search_route(state: ScoutState) -> str:
        messages = state.get("fetch_messages", [])
        latest = messages[-1] if messages else None
        if latest is not None and getattr(latest, "tool_calls", None) and state.get("fetch_tool_rounds", 0) <= 12:
            return "tools"
        return "filter_postings"

    def filter_postings(state: ScoutState) -> dict[str, Any]:
        started = perf_counter()
        unique, duplicates, duplicate_log = deduplicate_postings(state.get("raw_postings", []))
        plan_value = state["search_plan"]
        relevant, irrelevant, removal_log = filter_relevant(unique, plan_value)
        retries = settings.max_broaden_retries
        attempts = state.get("search_attempts", 0) + 1
        needs_more = len(relevant) < settings.min_unique_postings and attempts <= retries
        updates: dict[str, Any] = {
            "unique_postings": relevant,
            "duplicates_removed": duplicates,
            "irrelevant_removed": irrelevant,
            "search_attempts": attempts,
            "batch_extractions": [],
            **_telemetry("filter_postings", started, f"{len(duplicate_log)} duplicate and {len(removal_log)} irrelevant decisions logged"),
        }
        if needs_more:
            title = plan_value.title_variants[min(attempts, len(plan_value.title_variants) - 1)]
            broadened = plan_value.model_copy(update={"title_variants": list(dict.fromkeys([*plan_value.title_variants, title + " jobs"]))[:4], "max_age_days": min(90, plan_value.max_age_days * 2)})
            updates["search_plan"] = broadened
            updates["broadening_notes"] = [f"Attempt {attempts}: extended posting age to {broadened.max_age_days} days and widened role queries."]
            updates["broadening_steps_taken"] = [*state.get("broadening_steps_taken", []), f"Extended posting age to {broadened.max_age_days} days and widened role queries."]
        elif len(relevant) < settings.min_unique_postings:
            updates["assumptions_and_caveats"] = [*state.get("assumptions_and_caveats", []), f"Only {len(relevant)} relevant unique postings were found after {attempts} search pass(es)."]
        return updates

    def filter_route(state: ScoutState) -> str:
        if len(state.get("unique_postings", [])) < settings.min_unique_postings and state.get("search_attempts", 0) <= settings.max_broaden_retries:
            return "search_jobs_agent"
        return "dispatch_batches"

    def dispatch_batches(state: ScoutState) -> list[Send]:
        postings = state.get("unique_postings", [])
        size = min(200, max(1, settings.batch_size))
        return [Send("extract_skill_batch", {"postings": postings[index:index + size]}) for index in range(0, len(postings), size)] or [Send("extract_skill_batch", {"postings": []})]

    class BatchInput(dict):
        """Small Send payload type for a skill extraction worker."""

    def extract_skill_batch(state: BatchInput) -> dict[str, Any]:
        postings = state.get("postings", [])
        if not postings:
            return {"batch_extractions": []}
        started = perf_counter()
        extractor = structured_model(SkillBatchResult, settings=settings)
        data = [{"posting_id": p.uid, "title": p.title, "snippet": p.description_snippet[:900]} for p in postings]
        result: SkillBatchResult = extractor.invoke([
            SystemMessage(content="Extract explicit technical and job-related skills from each posting. Return only skills supported by the supplied text. Preserve each posting_id exactly."),
            HumanMessage(content=str(data)),
        ])
        valid = {p.uid for p in postings}
        rows = [{"posting_id": item.posting_id, "skills": item.skills} for item in result.postings if item.posting_id in valid]
        return {"batch_extractions": rows, "telemetry": [{"node": "extract_skill_batch", "elapsed_ms": round((perf_counter() - started) * 1000, 1), "input_tokens": 0, "output_tokens": 0, "note": f"{len(postings)} postings"}]}

    def compute_stats(state: ScoutState) -> dict[str, Any]:
        started = perf_counter()
        by_uid: dict[str, set[str]] = {}
        for row in state.get("batch_extractions", []):
            by_uid.setdefault(row["posting_id"], set()).update(row["skills"])
        stats = compute_market_stats(
            state.get("unique_postings", []), state["search_plan"], state.get("target_currency", "USD"),
            skills_by_posting=by_uid, broadening_steps_taken=len(state.get("broadening_steps_taken", [])),
        )
        return {"market_stats": stats, **_telemetry("compute_market_stats", started)}

    def draft_brief(state: ScoutState) -> dict[str, Any]:
        started = perf_counter()
        stats = state["market_stats"]
        posting_ids = [{"uid": posting.uid, "url": posting.redirect_url} for posting in state.get("unique_postings", [])]
        prior = state.get("market_brief")
        repair = state.get("verification_errors", [])
        schema_llm = structured_model(MarketBrief, settings=settings)
        payload = {
            "role": state.get("role", ""), "location": state.get("location", ""),
            "statistics": stats.model_dump(mode="json"), "available_evidence_ids_and_urls": posting_ids,
            "run_data": {"raw_count": len(state.get("raw_postings", [])), "unique_relevant": len(state.get("unique_postings", [])),
                         "duplicates_removed": state.get("duplicates_removed", 0), "irrelevant_removed": state.get("irrelevant_removed", 0),
                         "questions": state.get("clarifying_questions", []), "answers": state.get("clarification_answers", []),
                         "broadening": state.get("broadening_steps_taken", []), "caveats": state.get("assumptions_and_caveats", [])},
            "fetch_errors": state.get("fetch_errors", []),
            "previous_draft": prior.model_dump(mode="json") if prior else None,
            "verification_errors_to_fix": repair,
        }
        brief: MarketBrief = schema_llm.invoke([
            SystemMessage(content=("Write a client-ready 2-3 sentence market summary and at least three concise, evidence-backed insights. "
                "Use only supplied metrics and evidence IDs; do not invent counts. The salary band must exactly use p25 and p75 when available, with the reported currency and period. "
                "If salary quartiles are unavailable, use a cautious reasonable band and explain the limitation. Cite valid posting UIDs. "
                "Set run notes from the supplied run data. Include 'Jobs by Adzuna' attribution in the summary. "
                f"Model for run notes: {model_name(settings)}.")),
            HumanMessage(content=str(payload)),
        ])
        run_data = payload["run_data"]
        caveats = list(dict.fromkeys([
            *run_data["caveats"], *stats.data_quality_notes,
            *[f"Job source fetch issue: {error}" for error in payload["fetch_errors"]],
        ]))
        notes = brief.run_notes.model_copy(update={
            "questions_asked": run_data["questions"],
            "answers_received": run_data["answers"],
            "raw_postings_fetched": run_data["raw_count"],
            "unique_relevant_postings_analyzed": run_data["unique_relevant"],
            "duplicates_removed": run_data["duplicates_removed"],
            "irrelevant_removed": run_data["irrelevant_removed"],
            "broadening_steps_taken": run_data["broadening"],
            "assumptions_and_caveats": caveats,
            "plan_edited_by_user": state.get("plan_edited_by_user", False),
            "llm_model_used": model_name(settings),
            "fallback_used": bool(settings.gemini_fallback_model),
        })
        brief = brief.model_copy(update={"run_notes": notes})
        return {"market_brief": brief, **_telemetry("draft_market_brief", started)}

    def verify(state: ScoutState) -> dict[str, Any]:
        from scoutline.analytics.verifier import verify_brief
        started = perf_counter()
        errors = verify_brief(state["market_brief"], state["market_stats"], {p.uid for p in state.get("unique_postings", [])})
        return {"verification_errors": errors, "repair_attempts": state.get("repair_attempts", 0) + (1 if errors else 0), **_telemetry("verify_brief", started, f"{len(errors)} issue(s)")}

    def verify_route(state: ScoutState) -> str:
        if state.get("verification_errors") and state.get("repair_attempts", 0) < 2:
            return "draft_market_brief"
        return "end"

    def cancel(state: ScoutState) -> dict[str, Any]:
        return {"assumptions_and_caveats": [*state.get("assumptions_and_caveats", []), "Search plan was not approved; no market research was run."]}

    return {
        "assess_request": assess, "clarify_request": clarify, "create_search_plan": plan,
        "approve_search_plan": approve_plan, "search_jobs_agent": search_agent, "tools": tool_node,
        "filter_postings": filter_postings, "dispatch_batches": dispatch_batches,
        "extract_skill_batch": extract_skill_batch, "compute_market_stats": compute_stats,
        "draft_market_brief": draft_brief, "verify_market_brief": verify, "cancel_run": cancel,
        "search_route": search_route, "filter_route": filter_route, "verify_route": verify_route,
    }
