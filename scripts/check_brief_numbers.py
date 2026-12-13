"""Check numeric claims in a rendered brief against its saved stats JSON."""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
load_dotenv(ROOT / ".env", override=False)

_NUMBER = re.compile(
    r"(?<![\w:])[-+]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?%?(?![\w:])"
)


def _numbers(value: Any, key: str = "") -> set[float]:
    """Collect numeric values, evidence-list sizes, and numeric stats notes."""
    if isinstance(value, bool):
        return set()
    if isinstance(value, (int, float)):
        return {float(value), round(float(value), 2), float(round(value))}
    if isinstance(value, dict):
        found: set[float] = set()
        for child_key, item in value.items():
            if child_key in {"posted_last_7d"}:
                found.add(7.0)
            elif child_key in {"posted_last_30d", "pct_last_30d"}:
                found.add(30.0)
            found.update(_numbers(item, child_key))
        return found
    if isinstance(value, list):
        found = {float(len(value))}
        for item in value:
            found.update(_numbers(item, key))
        return found
    if isinstance(value, str) and key not in {
        "model", "models_used", "llm_model_used", "posting_id", "posting_ids",
        "uid", "redirect_url", "url", "title", "company", "name", "role",
        "location", "country_code", "currency", "period", "label",
    }:
        return {
            float(match.group().rstrip("%").replace(",", ""))
            for match in _NUMBER.finditer(value)
        }
    return set()


def ungrounded_numbers(markdown: str, stats: dict[str, Any]) -> list[dict[str, Any]]:
    """Return numeric text outside source IDs, dates, and numbered headings not in stats."""
    body = markdown.split("## Evidence appendix", 1)[0]
    body = "\n".join(
        line for line in body.splitlines()
        if not line.startswith(("**Generated:**", "- LLM model:", "- Fallback model used:"))
    )
    body = re.sub(r"^(### )\d+\. ", r"\1", body, flags=re.MULTILINE)
    supported = _numbers(stats)
    # A displayed support count is grounded when it equals that insight's
    # evidence-list length; the verifier separately checks those IDs against stats.
    evidence_counts: set[float] = set()
    for line in body.splitlines():
        if "**Evidence IDs:**" in line:
            evidence_counts.add(float(len(re.findall(r"adzuna:[\w.-]+", line))))
    findings = []
    for match in _NUMBER.finditer(body):
        token = match.group().rstrip("%")
        try:
            value = float(token.replace(",", ""))
        except ValueError:
            continue
        grounded = any(abs(value - known) < 1e-8 for known in supported)
        if "**Supporting postings:**" in body[body.rfind("\n", 0, match.start()) + 1:match.start()]:
            grounded = grounded or value in evidence_counts
        if not grounded:
            line_start = body.rfind("\n", 0, match.start()) + 1
            line_end = body.find("\n", match.end())
            if line_end < 0:
                line_end = len(body)
            findings.append({"number": match.group(), "line": body[line_start:line_end].strip()})
    return findings


def main() -> None:
    """Print the numeric claim audit for one brief and stats artifact."""
    parser = argparse.ArgumentParser()
    parser.add_argument("brief_md", type=Path)
    parser.add_argument("stats_json", type=Path)
    args = parser.parse_args()
    markdown = args.brief_md.read_text(encoding="utf-8")
    stats = json.loads(args.stats_json.read_text(encoding="utf-8"))
    findings = ungrounded_numbers(markdown, stats)
    print(json.dumps({"ungrounded_numbers": findings, "count": len(findings)}, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
