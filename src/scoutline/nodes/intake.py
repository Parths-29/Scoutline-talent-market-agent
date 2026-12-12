"""Request initialization and human clarification nodes."""

from __future__ import annotations

import re
from time import perf_counter
from typing import Any

from langgraph.store.base import BaseStore
from langgraph.types import interrupt

from scoutline.config import Settings
from scoutline.llm import StructuredCallError, structured_call
from scoutline.prompts.clarity_judge import clarity_messages
from scoutline.schemas import ClarityAssessment

_CURRENCY_BY_COUNTRY = {
    "AU": "AUD", "CA": "CAD", "DE": "EUR", "FR": "EUR", "GB": "GBP",
    "IN": "INR", "JP": "JPY", "SG": "SGD", "US": "USD",
}
_COUNTRY_HINTS = {
    "bangalore": ("Bengaluru", "IN"), "bengaluru": ("Bengaluru", "IN"),
    "austin": ("Austin, Texas", "US"), "texas": ("Texas", "US"),
    "london": ("London", "GB"), "toronto": ("Toronto", "CA"),
    "sydney": ("Sydney", "AU"), "singapore": ("Singapore", "SG"),
}


def _split_request(raw_request: str, role: str | None, location: str | None) -> tuple[str, str]:
    """Use explicit fields first, then common comma or 'in <place>' phrasing."""
    if role and location:
        return role.strip(), location.strip()
    if "," in raw_request:
        left, right = raw_request.split(",", 1)
        return (role or left).strip(), (location or right).strip()
    match = re.match(r"\s*(.+?)\s+(?:in|near|around)\s+(.+?)\s*", raw_request, re.IGNORECASE)
    if match:
        return (role or match.group(1)).strip(), (location or match.group(2)).strip()
    return (role or raw_request).strip(), (location or "").strip()


def _country_for(location: str, country_code: str | None) -> tuple[str, str]:
    """Normalize known city labels and infer country when the request names one."""
    if country_code:
        return location, country_code.upper()
    folded = location.casefold()
    for hint, (normalized, code) in _COUNTRY_HINTS.items():
        if hint in folded:
            return normalized, code
    if "united states" in folded or "usa" in folded or folded in {"us", "u.s."}:
        return location, "US"
    if "india" in folded:
        return location, "IN"
    if "united kingdom" in folded or "uk" == folded:
        return location, "GB"
    if "canada" in folded:
        return location, "CA"
    return location, "US"


def _default_currency(country_code: str) -> str:
    """Return the configured country default, falling back to USD."""
    return _CURRENCY_BY_COUNTRY.get(country_code.upper(), "USD")


def build_intake_nodes(settings: Settings, store: BaseStore | None = None) -> dict[str, Any]:
    """Create initialization and clarity nodes; store support stays optional."""

    def intake_request(state: dict[str, Any]) -> dict[str, Any]:
        """Normalize supplied fields and initialize all per-run accumulators."""
        started = perf_counter()
        raw_request = str(state.get("raw_request", "")).strip()
        role, location = _split_request(raw_request, state.get("role"), state.get("location"))
        location, country_code = _country_for(location, state.get("country_code"))
        preferred_currency = None
        explicit_currency = bool(state.get("target_currency"))
        if store is not None and not explicit_currency:
            item = store.get(("preferences",), "preferred_currency")
            if item and isinstance(item.value, dict):
                preferred_currency = item.value.get("currency")
        currency = state.get("target_currency") or preferred_currency or _default_currency(country_code)
        return {
            "raw_request": raw_request,
            "role": role,
            "location": location,
            "country_code": country_code,
            "seniority": state.get("seniority"),
            "work_mode": state.get("work_mode", "unknown"),
            "target_currency": str(currency).upper(),
            "target_currency_explicit": explicit_currency,
            "target_currency_from_store": bool(preferred_currency),
            "is_clear": False,
            "clarifying_questions": [],
            "questions_asked": [],
            "clarification_answers": [],
            "clarification_rounds": 0,
            "plan_approved": False,
            "plan_edited_by_user": False,
            "search_attempts": 0,
            "searched_query_keys": [],
            "search_pass_complete": False,
            "source_api_calls": 0,
            "adzuna_calls": 0,
            "fetch_tool_rounds": 0,
            "fetch_messages": [],
            "raw_postings": [],
            "unique_postings": [],
            "duplicates_removed": 0,
            "irrelevant_removed": 0,
            "batch_extractions": [],
            "repair_attempts": 0,
            "verification_errors": [],
            "fetch_errors": [],
            "assumptions_and_caveats": [],
            "broadening_notes": [],
            "broadening_steps_taken": [],
            "telemetry": [{"node": "intake_request", "elapsed_ms": round((perf_counter() - started) * 1000, 1)}],
        }

    def assess_clarity(state: dict[str, Any]) -> dict[str, Any]:
        """Run the clarity judge and append only its state outputs."""
        telemetry = []
        try:
            outcome = structured_call(
                ClarityAssessment,
                clarity_messages(state.get("raw_request", ""), state.get("clarification_answers", []), state.get("clarification_rounds", 0)),
                node_name="assess_clarity", settings=settings, temperature=0,
            )
            result = outcome.output
            telemetry = outcome.telemetry
        except StructuredCallError as exc:
            role, location = state.get("role", ""), state.get("location", "")
            region_only = location.casefold() in {"texas", "california", "united states", "usa", "india", "europe"}
            vague_role = role.casefold().strip() in {"engineer", "developer", "analyst", "designer"}
            questions = []
            if vague_role:
                questions.append(f"Which kind of {role.lower()} do you need (for example, software, civil, or mechanical)?")
            if region_only:
                questions.append(f"Which city or subregion in {location} should the search cover?")
            rounds = state.get("clarification_rounds", 0)
            if rounds >= 2:
                questions = []
            result = ClarityAssessment(
                is_clear=not questions, normalized_role=role, normalized_location=location,
                country_code=state.get("country_code", "US"), questions=questions[:3],
                reason=("After two clarification rounds, the request is kept as stated because the model service was unavailable."
                        if rounds >= 2 else "Deterministic ambiguity fallback used because the model service was unavailable."),
            )
            telemetry = [*exc.telemetry, {"node": "assess_clarity", "note": "deterministic ambiguity fallback"}]
        currency = state.get("target_currency")
        if not state.get("target_currency_explicit") and not state.get("target_currency_from_store"):
            currency = _default_currency(result.country_code)
        return {
            "clarity_assessment": result,
            "is_clear": result.is_clear,
            "role": result.normalized_role,
            "location": result.normalized_location,
            "country_code": result.country_code.upper(),
            "target_currency": currency,
            "clarifying_questions": result.questions,
            "questions_asked": result.questions,
            "telemetry": telemetry,
            **({"deterministic_fallbacks": ["assess_clarity"]}
               if result.reason.startswith(("Deterministic ambiguity", "After two clarification")) else {}),
            **({"assumptions_and_caveats": [*state.get("assumptions_and_caveats", []),
                "After two clarification rounds without a specific answer, role and location were retained as stated."]}
               if state.get("clarification_rounds", 0) >= 2 and result.reason.startswith("After two") else {}),
        }

    def clarify_with_user(state: dict[str, Any]) -> dict[str, Any]:
        """Pause first; resumed nodes restart here, so there are no earlier effects."""
        answers = interrupt({"type": "clarification", "questions": state.get("clarifying_questions", [])})
        if isinstance(answers, dict):
            answers = answers.get("answers", answers.get("answer", []))
        normalized_answers = answers if isinstance(answers, list) else [str(answers)]
        return {
            "clarification_answers": [str(answer) for answer in normalized_answers],
            "clarification_rounds": state.get("clarification_rounds", 0) + 1,
        }

    return {
        "intake_request": intake_request,
        "assess_clarity": assess_clarity,
        "clarify_with_user": clarify_with_user,
    }
