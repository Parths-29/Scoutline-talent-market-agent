"""Run two bounded live graph checks and save private, gitignored artifacts.

This deliberately uses the CLI runner so it exercises the same SQLite
checkpoint, human interrupt, resume, rendering, and output path as a terminal
run. Results live under data/live_runs and must never be committed.
"""

from __future__ import annotations

import builtins
import contextlib
import io
import json
import random
import sys
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from unittest.mock import patch

from dotenv import load_dotenv

# Allow direct execution from a source checkout without requiring an editable install.
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT))
load_dotenv(ROOT / ".env", override=False)

from scoutline.analytics.dedupe import deduplicate_postings
from scoutline.analytics.relevance import filter_relevant
from scoutline.analytics.salary_norm import normalize_salary
from scoutline.analytics.verifier import verify_brief
from scoutline.cli import run_interactive
from scoutline.config import load_settings
from scoutline.graph import build_graph
from scoutline.render import render_json, render_markdown
from scoutline.schemas import RawJobPosting
from scripts.check_brief_numbers import ungrounded_numbers

RUNS = ROOT / "data" / "live_runs"
CLARIFICATION_ANSWER = "Software engineer, Austin area, USD, mid-level"


def _safe_snapshot(thread_id: str) -> dict[str, Any]:
    """Read persisted state using the same configured SQLite checkpoint DB."""
    settings = load_settings(env_file=ROOT / ".env")
    graph = build_graph(settings=settings)
    snapshot = graph.get_state({"configurable": {"thread_id": thread_id}})
    return {**snapshot.values, "__next__": list(snapshot.next)}


def _redact_secrets(text: str) -> str:
    """Remove configured credentials from any provider error or transcript."""
    settings = load_settings(env_file=ROOT / ".env")
    for secret in (settings.gemini_api_key, settings.adzuna_app_id, settings.adzuna_app_key, settings.jooble_api_key):
        if secret:
            text = text.replace(secret, "[REDACTED]")
    return text


def _posting(value: Any) -> RawJobPosting:
    """Accept either Pydantic state objects or serialized checkpoint mappings."""
    return value if isinstance(value, RawJobPosting) else RawJobPosting.model_validate(value)


def _salary_samples(raw: list[RawJobPosting], currency: str) -> list[dict[str, Any]]:
    """Sample salary-bearing records first, then add no-pay examples to reach ten."""
    rng = random.Random(20261212)
    with_salary = [p for p in raw if p.salary_min is not None or p.salary_max is not None]
    without_salary = [p for p in raw if p not in with_salary]
    chosen = rng.sample(with_salary, min(10, len(with_salary)))
    chosen.extend(rng.sample(without_salary, min(10 - len(chosen), len(without_salary))))
    samples = []
    for posting in chosen:
        normalized = normalize_salary(posting, currency)
        samples.append({
            "uid": posting.uid,
            "title": posting.title,
            "country_code": posting.country_code,
            "salary_min_raw": posting.salary_min,
            "salary_max_raw": posting.salary_max,
            "salary_currency_raw": posting.salary_currency,
            "salary_period_raw": posting.salary_period,
            "salary_is_predicted": posting.salary_is_predicted,
            "created": posting.created.isoformat() if posting.created else None,
            "normalized_annual": normalized.annual_amount if normalized else None,
            "normalized_currency": normalized.currency if normalized else None,
            "detected_period_basis": normalized.period_source if normalized else "unusable / not disclosed",
        })
    return samples


def _pause_events(inputs: list[dict[str, str]]) -> list[dict[str, str]]:
    """Label the human pauses by the prompt the CLI presented."""
    return [
        {
            "type": "plan_approval" if item["prompt"].casefold().startswith("approve, edit, or reject") else "clarification",
            **item,
        }
        for item in inputs
    ]


def _analyze_run(name: str, request: str) -> Path:
    """Execute the CLI workflow, auto-answering only the requested smoke case."""
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    output_dir = RUNS / f"{stamp}_{name}"
    output_dir.mkdir(parents=True, exist_ok=True)
    thread_id = f"live-smoke-{stamp}-{name}"
    json_path = output_dir / "brief.json"
    md_path = output_dir / "brief.md"
    transcript = io.StringIO()
    pause_inputs: list[dict[str, str]] = []
    clarification_index = 0

    def answer(prompt: str = "") -> str:
        nonlocal clarification_index
        if prompt.startswith("Approve, edit, or reject?"):
            response = "a"
        elif prompt.startswith("What role and location"):
            response = request
        else:
            if prompt.startswith("\n"):
                clarification_index += 1
            if name == "engineer_texas":
                response = CLARIFICATION_ANSWER if clarification_index == 1 else "Austin area, USD, mid-level"
            else:
                response = "a"
        pause_inputs.append({"prompt": prompt.strip(), "response": response})
        return response

    started = time.perf_counter()
    failure_note = None
    try:
        with (
            patch.object(builtins, "input", side_effect=answer),
            contextlib.redirect_stdout(transcript),
        ):
            run_interactive(
                request,
                thread_id=thread_id,
                json_out=json_path,
                md_out=md_path,
            )
    except Exception as exc:  # noqa: BLE001 - keep diagnostic artifacts for failed live runs.
        failure_note = _redact_secrets(f"{type(exc).__name__}: {exc}")
    wall_seconds = round(time.perf_counter() - started, 2)
    text = transcript.getvalue()
    state = _safe_snapshot(thread_id)
    if state.get("market_brief") is None or state.get("market_stats") is None:
        telemetry = state.get("telemetry", [])
        models = list(dict.fromkeys(row.get("model") for row in telemetry if row.get("model")))
        analytics = state.get("market_stats")
        raw = [_posting(p) for p in state.get("raw_postings", [])]
        unique = [_posting(p) for p in state.get("unique_postings", [])]
        deduped, duplicate_count, duplicate_log = deduplicate_postings(raw)
        plan = state.get("search_plan")
        _, _, relevance_log = filter_relevant(deduped, plan) if plan else ([], 0, [])
        raw_with_salary = [p for p in raw if p.salary_min is not None or p.salary_max is not None]
        predicted = [p for p in raw_with_salary if p.salary_is_predicted]
        salary_samples = _salary_samples(raw, state.get("target_currency", "USD"))
        removal_examples = [
            *[{"kind": "duplicate", **row} for row in duplicate_log],
            *[{"kind": "irrelevant", **row} for row in relevance_log],
        ][:10]
        partial = {
            "request": request,
            "thread_id": thread_id,
            "wall_seconds": wall_seconds,
            "pause_events": _pause_events(pause_inputs),
            "clarifying_questions_asked": state.get("questions_asked", []),
            "answers_received": state.get("clarification_answers", []),
            "search_plan": state.get("search_plan").model_dump(mode="json") if state.get("search_plan") else None,
            "raw_count": len(raw),
            "unique_count": len(deduped),
            "relevant_count": len(unique),
            "unique_relevant_count": len(unique),
            "duplicates_removed": duplicate_count,
            "irrelevant_removed": state.get("irrelevant_removed", 0),
            "salary_coverage": {
                "raw_postings_with_salary": len(raw_with_salary),
                "coverage_pct_of_raw": round(100 * len(raw_with_salary) / len(raw), 1) if raw else 0,
                "predicted_count": len(predicted),
                "predicted_pct_of_salaried": round(100 * len(predicted) / len(raw_with_salary), 1) if raw_with_salary else 0,
                "created_present": sum(posting.created is not None for posting in raw),
                "created_missing": sum(posting.created is None for posting in raw),
                "periods_reported": sorted({posting.salary_period or "not supplied" for posting in raw if posting.salary_min is not None or posting.salary_max is not None}),
            },
            "salary_samples": salary_samples,
            "removal_examples": removal_examples,
            "top_skills": [row.model_dump(mode="json") for row in analytics.skills[:15]] if analytics else [],
            "relevance_sanity": [
                {"title": posting.title, "kept": posting in unique}
                for posting in raw if "engineer" in posting.title.casefold() and "manager" in posting.title.casefold()
            ],
            "broadening_steps": state.get("broadening_steps_taken", []),
            "batch_count": len(state.get("batch_extractions", [])),
            "models_used": models,
            "token_usage": {
                "input": sum(int(row.get("input_tokens", 0)) for row in telemetry),
                "output": sum(int(row.get("output_tokens", 0)) for row in telemetry),
                "total": sum(int(row.get("total_tokens", 0)) for row in telemetry),
            },
            "fallback_nodes": list(dict.fromkeys(row.get("node") for row in telemetry if row.get("model") == load_settings(env_file=ROOT / ".env").gemini_fallback_model and load_settings(env_file=ROOT / ".env").gemini_fallback_model)),
            "adzuna_calls": state.get("adzuna_calls", 0),
            "source_api_calls": state.get("source_api_calls", 0),
            "telemetry": telemetry,
            "market_stats": analytics.model_dump(mode="json") if analytics else None,
            "fetch_errors": state.get("fetch_errors", []),
            "next_nodes": state.get("__next__", []),
            "failure": failure_note or "The graph ended without a validated brief or statistics.",
        }
        (output_dir / "brief.json").write_text(json.dumps({"status": "failed", **partial}, indent=2), encoding="utf-8")
        (output_dir / "brief.md").write_text(f"# Smoke run incomplete\n\n{partial['failure']}\n", encoding="utf-8")
        (output_dir / "stats.json").write_text(json.dumps({"market_stats": partial["market_stats"], "diagnostics": partial}, indent=2), encoding="utf-8")
        (output_dir / "log.txt").write_text(_redact_secrets(json.dumps(partial, indent=2) + "\n\n--- CLI transcript ---\n" + text), encoding="utf-8")
        print(f"{name} did not produce a brief: {partial['failure']}\nArtifacts: {output_dir}")
        return output_dir

    brief = state["market_brief"]
    stats = state["market_stats"]
    raw = [_posting(p) for p in state.get("raw_postings", [])]
    relevant = [_posting(p) for p in state.get("unique_postings", [])]
    raw_with_salary = [p for p in raw if p.salary_min is not None or p.salary_max is not None]
    predicted = [p for p in raw_with_salary if p.salary_is_predicted]
    salary_samples = _salary_samples(raw, state.get("target_currency", "USD"))

    deduped, duplicate_count, duplicate_log = deduplicate_postings(raw)
    _, _, relevance_log = filter_relevant(deduped, state["search_plan"])
    removal_examples = [
        *[{"kind": "duplicate", **row} for row in duplicate_log],
        *[{"kind": "irrelevant", **row} for row in relevance_log],
    ][:10]
    batch_rows = state.get("batch_extractions", [])
    batch_models = list(dict.fromkeys(
        row.get("model") for row in state.get("telemetry", []) if row.get("model")
    ))
    telemetry = state.get("telemetry", [])
    nodes = []
    for row in telemetry:
        if row.get("node") and row["node"] not in nodes:
            nodes.append(row["node"])

    summary = {
        "request": request,
        "thread_id": thread_id,
        "wall_seconds": wall_seconds,
        "failure": failure_note,
        "pause_events": _pause_events(pause_inputs),
        "clarifying_questions_asked": brief.run_notes.questions_asked,
        "answers_received": brief.run_notes.answers_received,
        "search_plan": state["search_plan"].model_dump(mode="json"),
        "raw_count": len(raw),
        "unique_count": len(raw) - duplicate_count,
        "relevant_count": len(relevant),
        "unique_relevant_count": len(relevant),
        "duplicates_removed": duplicate_count,
        "irrelevant_removed": brief.run_notes.irrelevant_removed,
        "broadening_steps": brief.run_notes.broadening_steps_taken,
        "batch_count": len(batch_rows),
        "batch_statuses": [{"batch_id": row.get("batch_id"), "status": row.get("status"), "error": row.get("error")} for row in batch_rows],
        "models_used": batch_models,
        "token_usage": {
            "input": sum(int(row.get("input_tokens", 0)) for row in telemetry),
            "output": sum(int(row.get("output_tokens", 0)) for row in telemetry),
            "total": sum(int(row.get("total_tokens", 0)) for row in telemetry),
            "available": any(row.get("input_tokens") or row.get("output_tokens") for row in telemetry),
            "scope": "all LLM calls that reported LangChain usage_metadata; provider API usage can be unavailable for failed calls",
        },
        "fallback_used": brief.run_notes.fallback_used,
        "fallback_nodes": brief.run_notes.fallback_nodes,
        "adzuna_calls": brief.run_notes.adzuna_calls,
        "source_api_calls": brief.run_notes.source_api_calls,
        "node_timings": telemetry,
        "node_names_visited": nodes,
        "provider_errors": state.get("fetch_errors", []),
        "verification_errors": verify_brief(brief, stats, {posting.uid for posting in relevant}),
        "salary_coverage": {
            "raw_postings_with_salary": len(raw_with_salary),
            "coverage_pct_of_raw": round(100 * len(raw_with_salary) / len(raw), 1) if raw else 0,
            "predicted_count": len(predicted),
            "predicted_pct_of_salaried": round(100 * len(predicted) / len(raw_with_salary), 1) if raw_with_salary else 0,
            "created_present": sum(posting.created is not None for posting in raw),
            "created_missing": sum(posting.created is None for posting in raw),
            "periods_reported": sorted({posting.salary_period or "not supplied" for posting in raw if posting.salary_min is not None or posting.salary_max is not None}),
        },
        "salary_samples": salary_samples,
        "removal_examples": removal_examples,
        "top_skills": [skill.model_dump(mode="json") for skill in stats.skills[:15]],
        "relevance_sanity": [
            {"title": posting.title, "kept": posting in relevant}
            for posting in raw if "engineer" in posting.title.casefold() and "manager" in posting.title.casefold()
        ],
    }
    brief_json = render_json(brief)
    brief_markdown = render_markdown(brief, stats)
    (output_dir / "brief.json").write_text(brief_json, encoding="utf-8")
    (output_dir / "brief.md").write_text(brief_markdown, encoding="utf-8")
    summary["ungrounded_numbers"] = ungrounded_numbers(brief_markdown, {
        "market_stats": stats.model_dump(mode="json"), "diagnostics": summary,
    })
    (output_dir / "stats.json").write_text(
        json.dumps({"market_stats": stats.model_dump(mode="json"), "diagnostics": summary}, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
    log_text = (
        f"Smoke run: {name}\nWall seconds: {wall_seconds}\n"
        f"Failure: {failure_note or 'none'}\n"
        f"Nodes visited: {', '.join(nodes)}\n"
        f"Pauses and answers: {json.dumps(summary['pause_events'], ensure_ascii=False)}\n"
        f"Models: {', '.join(batch_models) or 'not captured'}\n"
        f"Token usage: {json.dumps(summary['token_usage'])}\n"
        f"Search plan: {json.dumps(summary['search_plan'], ensure_ascii=False)}\n"
        f"Counts: raw={len(raw)}, unique/relevant={len(relevant)}, duplicate={duplicate_count}, irrelevant={brief.run_notes.irrelevant_removed}, batches={len(batch_rows)}\n"
        f"Broadening: {json.dumps(brief.run_notes.broadening_steps_taken, ensure_ascii=False)}\n"
        "\n--- CLI transcript ---\n" + text
    )
    (output_dir / "log.txt").write_text(_redact_secrets(log_text), encoding="utf-8")
    print(log_text.split("--- CLI transcript ---", 1)[0])
    print(f"Artifacts: {output_dir}")
    return output_dir


def main() -> None:
    """Run both small live requests and emit their artifact directories."""
    if not load_settings(env_file=ROOT / ".env").gemini_api_key or not load_settings(env_file=ROOT / ".env").adzuna_app_key:
        raise SystemExit("GEMINI_API_KEY and ADZUNA_APP_KEY must be configured in .env.")
    _analyze_run("data_analyst_bangalore", "Data Analyst, Bangalore")
    _analyze_run("engineer_texas", "Engineer, Texas")


if __name__ == "__main__":
    main()
