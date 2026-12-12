"""Structured-call retry and telemetry tests without provider network calls."""

from dataclasses import replace

from scoutline import llm
from scoutline.config import load_settings
from scoutline.schemas import ClarityAssessment


def _settings():
    """Supply stable, non-secret settings for mocked model calls."""
    return replace(
        load_settings(env_file=None),
        gemini_api_key="test-key",
        gemini_model="primary-test",
        gemini_fallback_model="fallback-test",
    )


class _FakeModel:
    def __init__(self, outputs):
        self.outputs = outputs
        self.prompts = []

    def with_structured_output(self, schema):
        return self

    def invoke(self, messages):
        self.prompts.append(messages)
        output = self.outputs.pop(0)
        if isinstance(output, Exception):
            raise output
        return output


def test_structured_call_retries_primary_with_validation_error(monkeypatch) -> None:
    primary = _FakeModel([
        {"is_clear": True},
        {"is_clear": True, "normalized_role": "Data Analyst", "normalized_location": "Bangalore", "country_code": "IN", "questions": [], "reason": "Specific role and location."},
    ])

    def get_model(role, **kwargs):
        assert role == "primary"
        return primary

    monkeypatch.setattr(llm, "get_llm", get_model)
    result = llm.structured_call(ClarityAssessment, [{"role": "user", "content": "test"}], node_name="clarity", settings=_settings())

    assert result.output.normalized_role == "Data Analyst"
    assert len(result.telemetry) == 2
    assert [entry["attempt"] for entry in result.telemetry] == [1, 2]
    assert result.telemetry[-1]["model"] == "primary-test"
    assert "did not validate" in primary.prompts[-1][-1].content


def test_structured_call_falls_back_after_primary_retry_fails(monkeypatch) -> None:
    primary = _FakeModel([{}, {}])
    fallback = _FakeModel([{
        "is_clear": False, "normalized_role": "Engineer", "normalized_location": "Texas", "country_code": "US",
        "questions": ["Which engineering field?"], "reason": "Role family is ambiguous.",
    }])

    def get_model(role, **kwargs):
        return primary if role == "primary" else fallback

    monkeypatch.setattr(llm, "get_llm", get_model)
    result = llm.structured_call(ClarityAssessment, [], node_name="clarity", settings=_settings())

    assert result.output.is_clear is False
    assert [entry["model"] for entry in result.telemetry] == ["primary-test", "primary-test", "fallback-test"]
    assert [entry["attempt"] for entry in result.telemetry] == [1, 2, 3]
