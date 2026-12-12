"""Parallel skill extraction and deterministic market-statistics nodes."""

from __future__ import annotations

from time import perf_counter
from typing import Any, TypedDict

from langchain_core.messages import HumanMessage, SystemMessage
from langgraph.errors import NodeError

from scoutline.analytics.metrics import compute_market_stats
from scoutline.analytics.skills import extract_dictionary_skills, merge_llm_skills
from scoutline.config import Settings
from scoutline.llm import structured_call
from scoutline.prompts.skill_extractor import SKILL_EXTRACTOR_PROMPT
from scoutline.schemas import BatchExtraction, RawJobPosting


class BatchInput(TypedDict):
    """Custom input packet sent to one parallel batch worker."""

    batch_id: str
    postings: list[RawJobPosting]


def build_analysis_nodes(settings: Settings) -> dict[str, Any]:
    """Create independent batch workers and the deterministic merge node."""

    def analyze_batch(state: BatchInput) -> dict[str, Any]:
        """Extract dictionary skills first, then explicit long-tail skills."""
        started = perf_counter()
        batch_id = state["batch_id"]
        postings = state["postings"]
        dictionary = {posting.uid: extract_dictionary_skills(posting) for posting in postings}
        compact = [
            {"id": posting.uid, "title": posting.title, "snippet": posting.description_snippet[:900]}
            for posting in postings
        ]
        outcome = structured_call(
            BatchExtraction,
            [SystemMessage(content=SKILL_EXTRACTOR_PROMPT), HumanMessage(content=str(compact))],
            node_name=f"analyze_batch:{batch_id}",
            settings=settings,
            temperature=0.1,
        )
        allowed = set(dictionary)
        extracted = {row.posting_id: row for row in outcome.output.postings if row.posting_id in allowed}
        results = []
        for posting in postings:
            llm_row = extracted.get(posting.uid)
            combined = merge_llm_skills(dictionary[posting.uid], llm_row.skills if llm_row else [])
            results.append({
                "posting_id": posting.uid,
                "skills": sorted(combined),
                "is_agency_post": llm_row.is_agency_post if llm_row else False,
            })
        return {
            "batch_extractions": [{"batch_id": batch_id, "status": "ok", "postings": results}],
            "telemetry": [*outcome.telemetry, {"node": f"analyze_batch:{batch_id}", "elapsed_ms": round((perf_counter() - started) * 1000, 1)}],
        }

    def analyze_batch_error(state: BatchInput, error: NodeError) -> dict[str, Any]:
        """Keep the failed batch's dictionary evidence and let sibling batches merge."""
        dictionary_rows = [
            {"posting_id": posting.uid, "skills": sorted(extract_dictionary_skills(posting)), "is_agency_post": None}
            for posting in state.get("postings", [])
        ]
        diagnostic = (
            f"Batch {state.get('batch_id', 'unknown')} exhausted node retries "
            f"({type(error.error).__name__}); deterministic skill matches were retained."
        )
        return {
            "batch_extractions": [{
                "batch_id": state.get("batch_id", "unknown"),
                "status": "error",
                "error": diagnostic,
                "postings": dictionary_rows,
            }],
            "telemetry": [
                *getattr(error.error, "telemetry", []),
                {"node": f"analyze_batch:{state.get('batch_id', 'unknown')}", "note": diagnostic},
            ],
        }

    def compute_stats(state: dict[str, Any]) -> dict[str, Any]:
        """Merge successful/fallback batch skills and calculate all metrics in Python."""
        started = perf_counter()
        skills_by_posting: dict[str, set[str]] = {}
        agency_by_posting: dict[str, bool] = {}
        batch_errors = []
        for batch in state.get("batch_extractions", []):
            if batch.get("status") == "error":
                batch_errors.append(batch.get("error", "A skill extraction batch failed."))
            for row in batch.get("postings", []):
                skills_by_posting.setdefault(row["posting_id"], set()).update(row.get("skills", []))
                agency = row.get("is_agency_post")
                agency_by_posting[row["posting_id"]] = None if agency is None else bool(agency)
        stats = compute_market_stats(
            state.get("unique_postings", []),
            state["search_plan"],
            state.get("target_currency", "USD"),
            skills_by_posting=skills_by_posting,
            agency_by_posting=agency_by_posting,
            broadening_steps_taken=len(state.get("broadening_steps_taken", [])),
        )
        if batch_errors:
            stats = stats.model_copy(update={
                "data_quality_notes": [*stats.data_quality_notes, *batch_errors],
            })
        return {
            "market_stats": stats,
            "telemetry": [{"node": "compute_stats", "elapsed_ms": round((perf_counter() - started) * 1000, 1)}],
        }

    return {
        "analyze_batch": analyze_batch,
        "analyze_batch_error": analyze_batch_error,
        "compute_stats": compute_stats,
    }
