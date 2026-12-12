"""Deterministic checks for model fallback and token summaries in RunNotes."""

from dataclasses import replace

from scoutline.config import load_settings
from scoutline.nodes.brief import _model_audit


def test_model_audit_reports_fallback_nodes_and_token_totals() -> None:
    settings = replace(
        load_settings(env_file=None),
        gemini_model="primary-test",
        gemini_fallback_model="fallback-test",
    )

    audit = _model_audit([
        {"node": "assess_clarity", "model": "primary-test", "input_tokens": 10, "output_tokens": 2, "total_tokens": 12},
        {"node": "analyze_batch:batch-001", "model": "fallback-test", "input_tokens": 20, "output_tokens": 4, "total_tokens": 24},
    ], settings)

    assert audit == {
        "models": ["primary-test", "fallback-test"],
        "fallback_nodes": ["analyze_batch:batch-001"],
        "input_tokens": 30,
        "output_tokens": 6,
        "total_tokens": 36,
        "fallback_used": True,
    }
