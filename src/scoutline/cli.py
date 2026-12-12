"""Checkpoint-aware terminal runner for Scoutline research threads."""

from __future__ import annotations

import argparse
import json
import uuid
from pathlib import Path
from typing import Any

from langgraph.types import Command

from scoutline.config import load_settings
from scoutline.graph import build_graph
from scoutline.render import render_json, render_markdown


def _pending_interrupt(snapshot) -> dict[str, Any] | None:
    """Find one unresolved interrupt from a persisted graph snapshot."""
    for task in snapshot.tasks:
        if task.interrupts:
            return task.interrupts[0].value
    return None


def _stream(graph, payload, config) -> None:
    """Stream node updates so a terminal user can see research progress."""
    for chunk in graph.stream(payload, config=config, stream_mode="updates"):
        for node_name in chunk:
            if node_name != "__interrupt__":
                print(f"✓ {node_name}")


def _prompt_for_interrupt(payload: dict[str, Any], *, auto_approve_plan: bool) -> Any:
    """Collect a clarification answer or plan decision from stdin."""
    if payload.get("type") == "clarification":
        answers = []
        for question in payload.get("questions", []):
            answers.append(input(f"\n{question}\n> ").strip())
        return answers
    if payload.get("type") == "search_plan":
        if auto_approve_plan:
            print("Auto-approving the proposed search plan.")
            return True
        print("\nProposed search plan:")
        print(json.dumps(payload.get("plan", {}), indent=2, ensure_ascii=False))
        choice = input("Approve, edit, or reject? [a/e/r] ").strip().casefold()
        if choice in {"a", "approve", "yes", "y"}:
            return True
        if choice in {"e", "edit"}:
            print("Paste the full edited plan JSON, then press Enter:")
            try:
                edited = json.loads(input("> "))
            except json.JSONDecodeError:
                edited = {}
            return {"approved": True, "plan": edited}
        return False
    raise RuntimeError(f"Unsupported graph interrupt type: {payload.get('type')}")


def _write_outputs(state: dict[str, Any], thread_id: str, json_out: Path | None, md_out: Path | None) -> None:
    """Render and save final artifacts, choosing an output folder by default."""
    brief = state.get("market_brief")
    stats = state.get("market_stats")
    if brief is None or stats is None:
        print("\nThe run ended without a market brief.")
        for caveat in state.get("assumptions_and_caveats", []):
            print(f"- {caveat}")
        return
    default_dir = Path("outputs")
    json_path = json_out or (default_dir / f"{thread_id}.json")
    markdown_path = md_out or (default_dir / f"{thread_id}.md")
    json_path.parent.mkdir(parents=True, exist_ok=True)
    markdown_path.parent.mkdir(parents=True, exist_ok=True)
    json_path.write_text(render_json(brief), encoding="utf-8")
    markdown_path.write_text(render_markdown(brief, stats), encoding="utf-8")
    print(f"\n{render_markdown(brief, stats)}")
    print(f"\nSaved JSON: {json_path.resolve()}")
    print(f"Saved Markdown: {markdown_path.resolve()}")


def run_interactive(
    request: str,
    *,
    thread_id: str | None = None,
    auto_approve_plan: bool = False,
    json_out: Path | None = None,
    md_out: Path | None = None,
) -> None:
    """Run or resume a persistent thread, always reusing its checkpoint ID."""
    settings = load_settings()
    graph = build_graph(settings=settings)
    thread_id = thread_id or str(uuid.uuid4())
    config = {"configurable": {"thread_id": thread_id}, "max_concurrency": settings.max_parallel_batches}
    snapshot = graph.get_state(config)
    pending = _pending_interrupt(snapshot)

    if snapshot.values:
        print(f"Resuming existing thread {thread_id}.")
        payload = Command(resume=_prompt_for_interrupt(pending, auto_approve_plan=auto_approve_plan)) if pending else None
        if payload is not None:
            _stream(graph, payload, config)
    else:
        _stream(graph, {"raw_request": request}, config)

    while (snapshot := graph.get_state(config)) and (pending := _pending_interrupt(snapshot)) is not None:
        response = _prompt_for_interrupt(pending, auto_approve_plan=auto_approve_plan)
        _stream(graph, Command(resume=response), config)
    final_snapshot = graph.get_state(config)
    print(f"\nThread ID: {thread_id}")
    _write_outputs(final_snapshot.values, thread_id, json_out, md_out)


def main() -> None:
    """Parse CLI flags and launch a checkpoint-aware run."""
    parser = argparse.ArgumentParser(description="Create an evidence-backed talent market brief.")
    parser.add_argument("request", nargs="?", help="Hiring request, such as 'Data Analyst, Bangalore'")
    parser.add_argument("--thread-id", help="Resume this existing checkpointed thread ID.")
    parser.add_argument("--auto-approve-plan", action="store_true", help="Approve the plan for sample generation.")
    parser.add_argument("--json-out", type=Path, help="Write the JSON brief to this file.")
    parser.add_argument("--md-out", type=Path, help="Write the Markdown brief to this file.")
    args = parser.parse_args()
    request = args.request or input("What role and location are you hiring for? ").strip()
    if not request and not args.thread_id:
        parser.error("a hiring request is required for a new thread")
    run_interactive(
        request,
        thread_id=args.thread_id,
        auto_approve_plan=args.auto_approve_plan,
        json_out=args.json_out,
        md_out=args.md_out,
    )


if __name__ == "__main__":
    main()
