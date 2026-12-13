"""Try the clarity prompt on one vague and one clear request using local keys."""

from __future__ import annotations

import json
import sys
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
load_dotenv(ROOT / ".env", override=False)

from scoutline.config import load_settings
from scoutline.llm import structured_call
from scoutline.prompts.clarity_judge import clarity_messages
from scoutline.schemas import ClarityAssessment


def main() -> None:
    """Call the configured primary model and print only assessments and telemetry."""
    settings = load_settings(env_file=ROOT / ".env")
    for request in ("Engineer, Texas", "Data Analyst, Bangalore"):
        outcome = structured_call(
            ClarityAssessment,
            clarity_messages(request),
            node_name="clarity_judge_demo",
            settings=settings,
            temperature=0,
        )
        print(f"\nRequest: {request}")
        print(outcome.output.model_dump_json(indent=2))
        print("Telemetry:", json.dumps(outcome.telemetry, indent=2))


if __name__ == "__main__":
    main()
