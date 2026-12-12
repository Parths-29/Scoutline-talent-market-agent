"""Typed LangGraph state and reducers used across the Scoutline workflow."""

from operator import add
from typing import Annotated, Any, TypedDict

from langchain_core.messages import AnyMessage
from langgraph.graph.message import add_messages

from scoutline.schemas import MarketBrief, MarketStats, RawJobPosting, SearchPlan


class TelemetryEntry(TypedDict, total=False):
    """Non-secret operational note for one node execution."""

    node: str
    elapsed_ms: float
    input_tokens: int
    output_tokens: int
    model: str
    attempt: int
    note: str
    error_class: str
    error_message: str
    retry_delay_ms: float
    malformed_response_prefix: str
    total_tokens: int


def merge_postings(
    existing: list[RawJobPosting] | None,
    incoming: list[RawJobPosting] | None,
) -> list[RawJobPosting]:
    """Merge postings by UID while preserving first-seen order.

    A reducer is required because parallel or repeated graph writes can deliver
    overlapping posting batches; retaining the first copy makes those updates
    idempotent and prevents duplicate evidence from entering later analysis.
    """
    merged: list[RawJobPosting] = []
    seen: set[str] = set()
    for posting in [*(existing or []), *(incoming or [])]:
        if posting.uid not in seen:
            merged.append(posting)
            seen.add(posting.uid)
    return merged


class ScoutState(TypedDict, total=False):
    """State shared by nodes; optional keys allow partial graph updates."""

    raw_request: str  # The original hiring request, retained for context and auditability.
    role: str  # The normalized role name used to build searches and label the brief.
    location: str  # The normalized city, region, or market requested by the user.
    country_code: str  # The ISO country code used to select the jobs market.
    seniority: str | None  # Requested experience level, or None when the user did not specify it.
    work_mode: str  # Requested remote, hybrid, on-site, any, or unknown arrangement.
    target_currency: str  # Currency requested for salary analysis and recommendations.
    target_currency_explicit: bool  # Whether the user explicitly selected the reporting currency.
    target_currency_from_store: bool  # Whether a configured preference Store supplied the currency.

    is_clear: bool  # Records whether the request can proceed without clarification.
    clarity_assessment: Any  # Structured assessment that explains ambiguity and normalized role/location.
    clarifying_questions: list[str]  # Questions already presented to resolve request ambiguity.
    clarification_answers: Annotated[list[str], add]  # Answers append across clarification rounds.
    questions_asked: Annotated[list[str], add]  # Every clarification prompt shown to the human, in order.
    clarification_rounds: int  # Number of times the graph has paused to clarify the request.

    search_plan: SearchPlan  # Current query plan, including title variants and search limits.
    plan_approved: bool  # Whether the human has approved the current search plan.
    plan_edited_by_user: bool  # Whether the human changed any search-plan fields.
    search_attempts: int  # Number of search passes already performed, including broadened passes.
    broadening_notes: Annotated[list[str], add]  # Search expansions appended as attempts broaden.
    searched_query_keys: Annotated[list[str], add]  # Title/location pairs attempted in each bounded search pass.
    search_pass_complete: bool  # Whether Python finished all required title variants for the current plan.
    source_api_calls: Annotated[int, add]  # Count of provider HTTP calls used across this run.
    adzuna_calls: Annotated[int, add]  # Count of Adzuna HTTP calls, including retry attempts.

    fetch_messages: Annotated[list[AnyMessage], add_messages]  # Conversation/tool history for the jobs-tool loop.
    fetch_tool_rounds: int  # Number of model/tool turns used to collect postings in this run.
    raw_postings: Annotated[list[RawJobPosting], merge_postings]  # All fetched postings, merged in stable unique order.
    unique_postings: list[RawJobPosting]  # Deduplicated postings that passed relevance filtering.
    duplicates_removed: int  # Number of fetched records removed as duplicates.
    irrelevant_removed: int  # Number of unique fetched records excluded as irrelevant.

    batch_extractions: Annotated[list[dict[str, Any]], add]  # Per-batch extracted skill evidence awaiting merge.
    market_stats: MarketStats  # Deterministically computed metrics and evidence for narrative generation.
    market_brief: MarketBrief  # Validated final brief, once narrative generation has completed.
    verification_errors: list[str]  # Evidence or schema issues found while validating the generated brief.
    repair_attempts: int  # Number of times the graph has tried to repair an invalid structured result.
    assumptions_and_caveats: list[str]  # Important assumptions disclosed in the final run notes.
    broadening_steps_taken: list[str]  # Search broadening steps in plain language for the final brief.
    fetch_errors: Annotated[list[str], add]  # Jobs API errors collected across pages and retries.
    telemetry: Annotated[list[TelemetryEntry], add]  # Per-node elapsed-time and token-use notes for the run.
    run_error: str  # Safe user-facing failure message persisted when a background graph run raises.
    deterministic_fallbacks: Annotated[list[str], add]  # Nodes that used local deterministic logic after LLM outages.
