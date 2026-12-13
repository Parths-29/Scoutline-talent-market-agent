"""Resume a failed checkpoint at its last uncommitted node, without refetching."""

from __future__ import annotations

import argparse
import json
import sys
from datetime import UTC, datetime
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT))
load_dotenv(ROOT / ".env", override=False)

from scoutline.config import load_settings
from scoutline.graph import build_graph
from scoutline.render import render_json, render_markdown


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("thread_id", help="Existing checkpoint thread ID")
    parser.add_argument("--output-root", type=Path, default=Path("data/live_runs"))
    args = parser.parse_args()
    settings = load_settings(env_file=ROOT / ".env")
    graph = build_graph(settings=settings)
    config = {"configurable": {"thread_id": args.thread_id}, "max_concurrency": settings.max_parallel_batches}
    before = graph.get_state(config)
    if not before or not before.values:
        parser.error("No checkpoint exists for that thread ID.")
    already_done = not before.next and before.values.get("market_brief") is not None
    if not before.next and not already_done:
        parser.error("The checkpoint has no pending graph node to retry.")
    if before.tasks and any(task.error for task in before.tasks):
        pass  # LangGraph resumes the failed task from its preceding successful checkpoint on None input.
    label = args.thread_id.replace("live-smoke-", "").replace("-", "_")[:60]
    output_dir = args.output_root / f"{datetime.now(UTC):%Y%m%dT%H%M%SZ}_{label}_checkpoint_retry"
    output_dir.mkdir(parents=True, exist_ok=True)
    log: list[str] = [f"thread_id={args.thread_id}", f"pending_nodes={list(before.next)}", "retry_input=None"]
    if already_done:
        log.append("checkpoint_already_complete=true; no model call made")
    else:
        try:
            for update in graph.stream(None, config=config, stream_mode="updates"):
                log.extend(f"node={name}" for name in update)
        except Exception as exc:  # noqa: BLE001 - preserve the checkpoint and write a bounded diagnostic.
            log.append(f"error_class={type(exc).__name__}")
            log.append("error=Model or graph call failed again; existing checkpoint data was retained.")
    after = graph.get_state(config)
    values = after.values
    telemetry = values.get("telemetry", [])
    (output_dir / "telemetry.json").write_text(json.dumps(telemetry, ensure_ascii=False, indent=2), encoding="utf-8")
    per_node: dict[str, dict[str, int]] = {}
    for entry in telemetry:
        if not entry.get("model"):
            continue
        node = entry.get("node", "unknown")
        row = per_node.setdefault(node, {"calls": 0, "input_tokens": 0, "output_tokens": 0})
        row["calls"] += 1
        row["input_tokens"] += int(entry.get("input_tokens", 0))
        row["output_tokens"] += int(entry.get("output_tokens", 0))
    (output_dir / "per_node_usage.json").write_text(json.dumps(per_node, ensure_ascii=False, indent=2), encoding="utf-8")
    brief, stats = values.get("market_brief"), values.get("market_stats")
    if brief and stats:
        (output_dir / "brief.json").write_text(render_json(brief), encoding="utf-8")
        (output_dir / "brief.md").write_text(render_markdown(brief, stats), encoding="utf-8")
        (output_dir / "stats.json").write_text(json.dumps({
            "market_stats": stats.model_dump(mode="json"),
            "run_notes": brief.run_notes.model_dump(mode="json"),
        }, ensure_ascii=False, indent=2), encoding="utf-8")
        log.append(f"status=brief_ready llm_unavailable={brief.run_notes.llm_unavailable}")
    else:
        log.append(f"status=incomplete pending_nodes={list(after.next)}")
        if values.get("market_stats"):
            (output_dir / "stats.json").write_text(json.dumps({
                "market_stats": values["market_stats"].model_dump(mode="json"),
                "run_notes": values.get("market_brief").run_notes.model_dump(mode="json") if values.get("market_brief") else {},
            }, ensure_ascii=False, indent=2), encoding="utf-8")
    (output_dir / "log.txt").write_text("\n".join(log) + "\n", encoding="utf-8")
    print(f"Retry artifacts saved to {output_dir.resolve()}")
    print(log[-1])
    return 0 if brief and stats else 1


if __name__ == "__main__":
    raise SystemExit(main())
