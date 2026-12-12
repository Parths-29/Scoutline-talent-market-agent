"""Interactive command-line entry point for a complete Scoutline run."""

from __future__ import annotations

import argparse
import uuid
from pathlib import Path

from langgraph.types import Command

from scoutline.config import load_settings
from scoutline.graph import build_graph
from scoutline.render import render_json, render_markdown


def _first_interrupt(result):
    """Return the first interrupt payload from a graph result, if present."""
    interrupts = result.get("__interrupt__", ())
    return interrupts[0].value if interrupts else None


def run_interactive(request: str, *, output_dir: Path = Path("outputs")) -> None:
    """Run a thread, answering each clarification or plan approval pause in place."""
    settings = load_settings()
    graph = build_graph(settings=settings)
    thread_id = str(uuid.uuid4())
    config = {"configurable": {"thread_id": thread_id}}
    state = {
        "raw_request": request,
        "target_currency": "USD",
        "work_mode": "unknown",
        "clarification_answers": [],
        "clarification_rounds": 0,
        "fetch_messages": [],
        "raw_postings": [],
        "fetch_errors": [],
        "telemetry": [],
        "batch_extractions": [],
        "broadening_notes": [],
        "assumptions_and_caveats": [],
        "broadening_steps_taken": [],
        "search_attempts": 0,
        "fetch_tool_rounds": 0,
        "repair_attempts": 0,
        "plan_edited_by_user": False,
    }
    result = graph.invoke(state, config=config)
    while (pause := _first_interrupt(result)) is not None:
        if pause.get("kind") == "clarification":
            print("\nA few details will make the search more precise:")
            answer = [input(f"{question}\n> ").strip() for question in pause.get("questions", [])]
            resume_value = answer
        elif pause.get("kind") == "search_plan":
            print("\nProposed search plan:")
            print(render_plan(pause.get("plan", {})))
            resume_value = input("Approve this search plan? [y/N] ").strip().lower() in {"y", "yes"}
        else:
            raise RuntimeError(f"Unknown graph pause: {pause}")
        result = graph.invoke(Command(resume=resume_value), config=config)

    brief = result.get("market_brief")
    if brief is None:
        print("Run finished without a brief. Check that the search plan was approved.")
        return
    output_dir.mkdir(parents=True, exist_ok=True)
    (output_dir / f"{thread_id}.json").write_text(render_json(brief), encoding="utf-8")
    market_stats = result.get("market_stats")
    (output_dir / f"{thread_id}.md").write_text(render_markdown(brief, market_stats), encoding="utf-8")
    print(f"\n{render_markdown(brief, market_stats)}")
    print(f"\nSaved JSON and Markdown to {output_dir.resolve()}")


def render_plan(plan: dict) -> str:
    """Format the plan shown at the human approval gate."""
    variants = ", ".join(plan.get("title_variants", []))
    return (
        f"Role queries: {variants}\nLocation: {plan.get('location')} ({plan.get('country_code')})\n"
        f"Posting age: {plan.get('max_age_days')} days; target: {plan.get('target_postings')} postings; "
        f"pages per query: {plan.get('pages_per_query')}\nReason: {plan.get('rationale')}"
    )


def main() -> None:
    """Parse arguments and start a human-in-the-loop research run."""
    parser = argparse.ArgumentParser(description="Create an evidence-backed talent market brief.")
    parser.add_argument("request", nargs="?", help="Hiring request, such as 'Data analyst in Bangalore'")
    parser.add_argument("--output-dir", type=Path, default=Path("outputs"))
    args = parser.parse_args()
    request = args.request or input("What role and location are you hiring for? ").strip()
    if not request:
        parser.error("a hiring request is required")
    run_interactive(request, output_dir=args.output_dir)


if __name__ == "__main__":
    main()
