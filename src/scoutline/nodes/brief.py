"""Structured narrative generation, deterministic notes, and verification nodes."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from time import perf_counter
from typing import Any

from langchain_core.messages import HumanMessage, SystemMessage

from scoutline.analytics.confidence import confidence_for
from scoutline.analytics.verifier import verify_brief as check_brief
from scoutline.config import Settings
from scoutline.llm import StructuredCallError, structured_call
from scoutline.prompts.brief_writer import BRIEF_WRITER_PROMPT
from scoutline.schemas import (
    HiringOutlook,
    InsightItem,
    MarketBrief,
    Recommendations,
    RunNotes,
    SalaryBand,
)


def _model_audit(telemetry: list[dict[str, Any]], settings: Settings) -> dict[str, Any]:
    """Summarize provider attempts and token usage from graph telemetry."""
    models = list(dict.fromkeys(row["model"] for row in telemetry if row.get("model")))
    fallback_nodes = list(dict.fromkeys(
        row.get("node", "unknown") for row in telemetry
        if row.get("model") == settings.gemini_fallback_model and settings.gemini_fallback_model
    ))
    input_tokens = sum(int(row.get("input_tokens", 0)) for row in telemetry)
    output_tokens = sum(int(row.get("output_tokens", 0)) for row in telemetry)
    return {
        "models": models,
        "fallback_nodes": fallback_nodes,
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
        "total_tokens": input_tokens + output_tokens,
        "fallback_used": bool(fallback_nodes),
    }


def normalize_brief_evidence(
    brief: MarketBrief,
    stats: Any,
    valid_ids: set[str],
    broadening_steps: int,
) -> MarketBrief:
    """Make citation counts and confidence agree with deterministic evidence."""
    insights = []
    for insight in brief.insights:
        if insight.category == "compensation":
            metric = "disclosed_count" if stats.salary.disclosed_count else "predicted_count"
            candidate_ids = stats.salary.evidence_by_metric.get(metric, [])
            evidence_ids = [uid for uid in dict.fromkeys(candidate_ids) if uid in valid_ids]
        else:
            evidence_ids = [uid for uid in dict.fromkeys(insight.evidence_ids) if uid in valid_ids]
        evidence_count = len(evidence_ids)
        confidence_count = stats.salary.disclosed_count if insight.category == "compensation" else evidence_count
        insights.append(insight.model_copy(update={
            "evidence_ids": evidence_ids,
            "supporting_posting_count": evidence_count,
            "confidence": confidence_for(
                insight.category,
                confidence_count,
                broadening_steps_taken=broadening_steps,
                predicted_only=stats.salary.used_predicted_fallback if insight.category == "compensation" else False,
            ),
        }))
    return brief.model_copy(update={"insights": insights})


def _no_data_brief(state: dict[str, Any], settings: Settings) -> MarketBrief:
    """Build a cautious but complete brief when the source returns no relevant jobs."""
    stats = state["market_stats"]
    ids: list[str] = []
    insights = [
        InsightItem(
            category=category,
            finding=f"No relevant postings were available to assess {label}.",
            confidence="Low",
            supporting_posting_count=0,
            evidence_ids=ids,
            caveat="The search returned no relevant job records.",
        )
        for category, label in (
            ("demand", "demand"),
            ("compensation", "disclosed compensation"),
            ("skills", "requested skills"),
            ("ad_strategy", "advertising strategy"),
        )
    ]
    assumptions = list(state.get("assumptions_and_caveats", []))
    assumptions.append("No relevant postings were returned after the permitted search attempts; market conclusions are unavailable.")
    model_audit = _model_audit(state.get("telemetry", []), settings)
    return MarketBrief(
        role=state.get("role", "Unspecified role"),
        location=state.get("location", "Unspecified location"),
        summary=(
            "The configured job sources returned no relevant postings, even after the permitted broadening steps. "
            "Demand, compensation, and skill requirements cannot be assessed from this run."
        ),
        insights=insights,
        recommendations=Recommendations(
            suggested_job_title=state.get("role", "Role not specified"),
            recommended_salary_band=SalaryBand(
                minimum=None,
                maximum=None,
                currency=stats.salary.currency,
                period=stats.salary.period,
                rationale="No market salary observations were available; no pay range can be recommended.",
            ),
            top_skills_to_lead_jd=["No skills identified"],
            ad_strategy_tip="Collect local postings and validate candidate expectations before setting pay or advertising claims.",
        ),
        hiring_outlook=HiringOutlook(
            rating="Competitive",
            reason="No postings were available, so hiring difficulty cannot be assessed.",
        ),
        run_notes=RunNotes(
            questions_asked=state.get("questions_asked", []),
            answers_received=state.get("clarification_answers", []),
            raw_postings_fetched=len(state.get("raw_postings", [])),
            unique_relevant_postings_analyzed=0,
            duplicates_removed=state.get("duplicates_removed", 0),
            irrelevant_removed=state.get("irrelevant_removed", 0),
            broadening_steps_taken=state.get("broadening_steps_taken", []),
            assumptions_and_caveats=list(dict.fromkeys([
                *assumptions,
                *stats.data_quality_notes,
                *[f"Job source issue: {error}" for error in state.get("fetch_errors", [])],
            ])),
            plan_edited_by_user=state.get("plan_edited_by_user", False),
            llm_model_used=", ".join(model_audit["models"]) or "Not used: no relevant postings",
            fallback_used=model_audit["fallback_used"],
            adzuna_calls=state.get("adzuna_calls", 0),
            source_api_calls=state.get("source_api_calls", 0),
            fallback_nodes=model_audit["fallback_nodes"],
            input_tokens=model_audit["input_tokens"],
            output_tokens=model_audit["output_tokens"],
            total_tokens=model_audit["total_tokens"],
        ),
        generated_at=datetime.now(UTC),
    )


def build_brief_nodes(settings: Settings) -> dict[str, Any]:
    """Create the market brief writer and bounded repair verifier."""

    def write_brief(state: dict[str, Any]) -> dict[str, Any]:
        """Write narrative from statistics only and overwrite known run notes in code."""
        started = perf_counter()
        stats = state["market_stats"]
        if not state.get("unique_postings", []):
            brief = _no_data_brief(state, settings)
            return {
                "market_brief": brief,
                "telemetry": [{"node": "write_brief", "elapsed_ms": round((perf_counter() - started) * 1000, 1), "note": "deterministic no-data brief"}],
            }

        broadening_count = len(state.get("broadening_steps_taken", []))
        context = {
            "role": state.get("role", ""),
            "location": state.get("location", ""),
            "questions_asked": state.get("questions_asked", []),
            "answers_received": state.get("clarification_answers", []),
            "raw_postings_fetched": len(state.get("raw_postings", [])),
            "unique_relevant_postings_analyzed": len(state.get("unique_postings", [])),
            "duplicates_removed": state.get("duplicates_removed", 0),
            "irrelevant_removed": state.get("irrelevant_removed", 0),
            "broadening_steps_taken": state.get("broadening_steps_taken", []),
            "assumptions_and_caveats": state.get("assumptions_and_caveats", []),
            "fetch_errors": state.get("fetch_errors", []),
            "confidence_labels": ["High", "Medium", "Low"],
            "suggested_confidence_by_category": {
                "demand": confidence_for("demand", stats.demand.total_relevant, broadening_steps_taken=broadening_count),
                "skills": confidence_for("skills", stats.demand.total_relevant, broadening_steps_taken=broadening_count),
                "ad_strategy": confidence_for("ad_strategy", stats.demand.total_relevant, broadening_steps_taken=broadening_count),
                "compensation": confidence_for(
                    "compensation", stats.salary.disclosed_count,
                    broadening_steps_taken=broadening_count,
                    predicted_only=stats.salary.used_predicted_fallback,
                ),
            },
        }
        message_payload = {"market_stats": stats.model_dump(mode="json"), "run_context": context}
        repair_message = state.get("verification_errors", [])
        try:
            outcome = structured_call(
                MarketBrief,
                [
                    SystemMessage(content=BRIEF_WRITER_PROMPT),
                    HumanMessage(content=json.dumps(message_payload, ensure_ascii=False)),
                    *([HumanMessage(content=(
                        "Correct these verification problems. Remove any unsupported numeric claims and use only values "
                        f"present in MarketStats: {repair_message}"
                    ))] if repair_message else []),
                ],
                node_name="write_brief",
                settings=settings,
                temperature=0.1,
            )
        except StructuredCallError as exc:
            # If the one repair draft fails, retain the already validated first
            # draft. The verifier will attach the unresolved issues as caveats.
            previous = state.get("market_brief")
            if not repair_message or previous is None:
                raise
            failed_audit = _model_audit([*state.get("telemetry", []), *exc.telemetry], settings)
            notes = previous.run_notes.model_copy(update={
                "assumptions_and_caveats": list(dict.fromkeys([
                    *previous.run_notes.assumptions_and_caveats,
                    f"Brief repair failed after structured-output fallback: {exc}",
                ])),
                "llm_model_used": ", ".join(failed_audit["models"]) or previous.run_notes.llm_model_used,
                "fallback_used": failed_audit["fallback_used"],
                "fallback_nodes": failed_audit["fallback_nodes"],
                "input_tokens": failed_audit["input_tokens"],
                "output_tokens": failed_audit["output_tokens"],
                "total_tokens": failed_audit["total_tokens"],
            })
            return {
                "market_brief": previous.model_copy(update={"run_notes": notes}),
                "repair_attempts": max(1, state.get("repair_attempts", 0)),
                "telemetry": [
                    *exc.telemetry,
                    {"node": "write_brief", "elapsed_ms": round((perf_counter() - started) * 1000, 1), "note": "repair failed; retained prior draft"},
                ],
            }
        brief = outcome.output
        brief = normalize_brief_evidence(
            brief,
            stats,
            {posting.uid for posting in state.get("unique_postings", [])},
            len(state.get("broadening_steps_taken", [])),
        )
        telemetry_history = [*state.get("telemetry", []), *outcome.telemetry]
        model_audit = _model_audit(telemetry_history, settings)
        batch_errors = [
            batch["error"] for batch in state.get("batch_extractions", [])
            if batch.get("status") == "error" and batch.get("error")
        ]
        notes = brief.run_notes.model_copy(update={
            "questions_asked": context["questions_asked"],
            "answers_received": context["answers_received"],
            "raw_postings_fetched": context["raw_postings_fetched"],
            "unique_relevant_postings_analyzed": context["unique_relevant_postings_analyzed"],
            "duplicates_removed": context["duplicates_removed"],
            "irrelevant_removed": context["irrelevant_removed"],
            "broadening_steps_taken": context["broadening_steps_taken"],
            "assumptions_and_caveats": list(dict.fromkeys([
                *context["assumptions_and_caveats"], *stats.data_quality_notes,
                *[f"Job source issue: {error}" for error in context["fetch_errors"]],
                *batch_errors,
            ])),
            "plan_edited_by_user": state.get("plan_edited_by_user", False),
            "adzuna_calls": state.get("adzuna_calls", 0),
            "source_api_calls": state.get("source_api_calls", 0),
            "llm_model_used": ", ".join(model_audit["models"]) or settings.gemini_model,
            "fallback_used": model_audit["fallback_used"],
            "fallback_nodes": model_audit["fallback_nodes"],
            "input_tokens": model_audit["input_tokens"],
            "output_tokens": model_audit["output_tokens"],
            "total_tokens": model_audit["total_tokens"],
        })
        brief = brief.model_copy(update={"run_notes": notes})
        repair_attempts = state.get("repair_attempts", 0)
        if state.get("verification_errors") and repair_attempts < 1:
            repair_attempts += 1
        return {
            "market_brief": brief,
            "repair_attempts": repair_attempts,
            "telemetry": [*outcome.telemetry, {"node": "write_brief", "elapsed_ms": round((perf_counter() - started) * 1000, 1)}],
        }

    def verify_brief(state: dict[str, Any]) -> dict[str, Any]:
        """Check all citations and claims, then preserve unresolved issues as caveats."""
        errors = check_brief(
            state["market_brief"],
            state["market_stats"],
            {posting.uid for posting in state.get("unique_postings", [])},
        )
        if errors and state.get("repair_attempts", 0) >= 1:
            brief = state["market_brief"]
            notes = brief.run_notes.model_copy(update={
                "assumptions_and_caveats": list(dict.fromkeys([
                    *brief.run_notes.assumptions_and_caveats,
                    *[f"Unresolved brief verification issue: {error}" for error in errors],
                ])),
            })
            return {"verification_errors": errors, "market_brief": brief.model_copy(update={"run_notes": notes})}
        return {"verification_errors": errors}

    return {"write_brief": write_brief, "verify_brief": verify_brief}
