"""Structured-call retry and telemetry tests without provider network calls."""

from dataclasses import replace

from langchain_core.messages import AIMessage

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
        llm_max_rpm=6000,
    )


class _FakeModel:
    def __init__(self, outputs):
        self.outputs = outputs
        self.prompts = []

    def with_structured_output(self, schema, **_kwargs):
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


def test_structured_call_preserves_usage_and_malformed_response_telemetry(monkeypatch) -> None:
    class RawModel(_FakeModel):
        def invoke(self, messages):
            self.prompts.append(messages)
            raw = AIMessage(content="not json", usage_metadata={"input_tokens": 12, "output_tokens": 3, "total_tokens": 15})
            return {"raw": raw, "parsed": None, "parsing_error": ValueError("bad json")}

    primary = RawModel([None, None])
    fallback = _FakeModel([{
        "is_clear": True, "normalized_role": "Data Analyst", "normalized_location": "Bengaluru",
        "country_code": "IN", "questions": [], "reason": "Specific role and location.",
    }])
    monkeypatch.setattr(llm, "get_llm", lambda role, **kwargs: primary if role == "primary" else fallback)

    result = llm.structured_call(ClarityAssessment, [], node_name="clarity", settings=_settings())

    assert result.telemetry[0]["model"] == "primary-test"
    assert result.telemetry[-1]["model"] == "fallback-test"
    assert result.telemetry[0]["malformed_response_prefix"] == "not json"
    assert result.telemetry[0]["input_tokens"] == 12
    assert result.telemetry[0]["output_tokens"] == 3
    assert result.telemetry[0]["total_tokens"] == 15


def test_valid_structured_response_does_not_get_labeled_malformed(monkeypatch) -> None:
    output = {
        "is_clear": True, "normalized_role": "Data Analyst", "normalized_location": "Bengaluru",
        "country_code": "IN", "questions": [], "reason": "Specific role and location.",
    }

    class ValidModel(_FakeModel):
        def invoke(self, messages):
            self.prompts.append(messages)
            return {"raw": AIMessage(content='{"valid": true}'), "parsed": output, "parsing_error": None}

    model = ValidModel([])
    monkeypatch.setattr(llm, "get_llm", lambda *_args, **_kwargs: model)

    result = llm.structured_call(ClarityAssessment, [], node_name="clarity", settings=_settings())

    assert result.output.normalized_role == "Data Analyst"
    assert "malformed_response_prefix" not in result.telemetry[0]


def test_tool_model_retries_transient_429_once_with_jitter(monkeypatch) -> None:
    class GoogleRateLimitError(Exception):
        pass

    class FakeRunnable:
        def __init__(self):
            self.calls = 0

        def invoke(self, _prompt):
            self.calls += 1
            if self.calls == 1:
                raise GoogleRateLimitError("temporary rate limit")
            return AIMessage(content="done", usage_metadata={"input_tokens": 5, "output_tokens": 2, "total_tokens": 7})

    delays = []
    monkeypatch.setattr(llm, "sleep", delays.append)
    monkeypatch.setattr(llm.random, "uniform", lambda *_args: 0.2)
    runnable = FakeRunnable()
    response, telemetry = llm.invoke_with_fallback(
        runnable, None, [], node_name="fetch_agent", settings=_settings(),
    )

    assert response.content == "done"
    assert runnable.calls == 2
    assert delays == [0.7]
    assert telemetry[0]["error_class"] == "GoogleRateLimitError"
    assert telemetry[0]["retry_delay_ms"] == 700.0
    assert telemetry[1]["input_tokens"] == 5
    assert telemetry[1]["output_tokens"] == 2


def test_tool_model_retries_transient_503_before_fallback(monkeypatch) -> None:
    class ProviderUnavailable(Exception):
        status_code = 503

    class FakeRunnable:
        def __init__(self):
            self.calls = 0

        def invoke(self, _prompt):
            self.calls += 1
            if self.calls == 1:
                raise ProviderUnavailable("temporarily unavailable")
            return "ok"

    monkeypatch.setattr(llm, "sleep", lambda _delay: None)
    monkeypatch.setattr(llm.random, "uniform", lambda *_args: 0.1)
    runnable = FakeRunnable()
    response, telemetry = llm.invoke_with_fallback(
        runnable, None, [], node_name="fetch_agent", settings=_settings(),
    )

    assert response == "ok"
    assert runnable.calls == 2
    assert telemetry[0]["error_class"] == "ProviderUnavailable"
    assert telemetry[0]["note"] == "retrying transient provider response"
    assert telemetry[0]["retry_delay_ms"] == 600.0


def test_tool_model_respects_retry_after_hint(monkeypatch) -> None:
    class GoogleRateLimitError(Exception):
        pass

    class FakeRunnable:
        def __init__(self):
            self.calls = 0

        def invoke(self, _prompt):
            self.calls += 1
            if self.calls == 1:
                raise GoogleRateLimitError("429 resource exhausted; retryDelay: 2.5s")
            return AIMessage(content="ok")

    delays = []
    monkeypatch.setattr(llm, "sleep", delays.append)
    response, telemetry = llm.invoke_with_fallback(
        FakeRunnable(), None, [], node_name="fetch_agent", settings=_settings(),
    )
    assert response.content == "ok"
    assert delays == [2.5]
    assert telemetry[0]["retry_delay_ms"] == 2500.0
    assert telemetry[0]["note"] == "retrying after provider Retry-After"


def test_invalid_primary_model_fails_fast_without_fallback(monkeypatch) -> None:
    class FakeRunnable:
        def with_structured_output(self, *_args, **_kwargs):
            return self

        def invoke(self, _prompt):
            raise RuntimeError("models/no-such-model not found (404)")

    roles = []
    def get_model(role, **_kwargs):
        roles.append(role)
        return FakeRunnable()

    monkeypatch.setattr(llm, "get_llm", get_model)
    try:
        llm.structured_call(ClarityAssessment, [], node_name="clarity", settings=_settings())
    except llm.StructuredCallError as exc:
        assert "invalid or unavailable" in str(exc)
    else:
        raise AssertionError("invalid model should fail")
    assert roles == ["primary"]


def test_shared_token_bucket_paces_parallel_callers(monkeypatch) -> None:
    import threading

    clock = [100.0]
    clock_lock = threading.Lock()

    class FakeWaiter:
        def wait(self, delay):
            with clock_lock:
                clock[0] += delay
            return True

    bucket = llm._TokenBucket(clock=lambda: clock[0], waiter=FakeWaiter())

    threads = [threading.Thread(target=bucket.acquire, args=(60,)) for _ in range(4)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=2)
    assert all(not thread.is_alive() for thread in threads)
    # A capacity-one bucket admits the first caller and spaces the next three.
    assert clock[0] >= 103.0
