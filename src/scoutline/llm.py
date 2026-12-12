"""Provider-light chat model construction and guarded structured calls."""

from __future__ import annotations

import random
import re
import threading
from collections.abc import Sequence
from dataclasses import dataclass
from time import monotonic, perf_counter, sleep
from typing import Any, Generic, Literal, TypeVar

from langchain_core.exceptions import ModelRateLimitError, OutputParserException
from langchain_core.messages import BaseMessage, HumanMessage
from langchain_google_genai import ChatGoogleGenerativeAI
from pydantic import BaseModel, ValidationError

from scoutline.config import Settings, load_settings

ModelRole = Literal["primary", "fallback"]
SchemaT = TypeVar("SchemaT", bound=BaseModel)


class _TokenBucket:
    """Process-wide request bucket so concurrent graph threads cannot burst."""

    def __init__(self, *, clock=monotonic, waiter=None) -> None:
        self._lock = threading.Lock()
        self._clock = clock
        self._waiter = waiter or threading.Event()
        self._tokens = 1.0
        self._updated = self._clock()

    def acquire(self, rpm: int) -> None:
        rate = max(1, rpm) / 60.0
        while True:
            with self._lock:
                now = self._clock()
                self._tokens = min(1.0, self._tokens + (now - self._updated) * rate)
                self._updated = now
                if self._tokens >= 1.0:
                    self._tokens -= 1.0
                    return
                delay = (1.0 - self._tokens) / rate
            self._waiter.wait(delay)


_LLM_BUCKET = _TokenBucket()


class StructuredCallError(RuntimeError):
    """Raised when all structured-output attempts fail validation or inference."""

    def __init__(self, message: str, telemetry: list[dict[str, Any]]):
        super().__init__(message)
        self.telemetry = telemetry


class ModelInvocationError(RuntimeError):
    """Provider invocation failure with already-redacted attempt telemetry."""

    def __init__(self, original: Exception, telemetry: list[dict[str, Any]]):
        super().__init__(str(original))
        self.original = original
        self.telemetry = telemetry


@dataclass(frozen=True)
class StructuredCallResult(Generic[SchemaT]):
    """Validated schema output together with per-attempt operational telemetry."""

    output: SchemaT
    telemetry: list[dict[str, Any]]


def model_name(settings: Settings | None = None, *, role: ModelRole = "primary") -> str:
    """Get the configured model name without accessing or exposing its secret."""
    configured = settings or load_settings()
    selected = configured.gemini_model if role == "primary" else configured.gemini_fallback_model
    if not selected:
        raise ValueError("GEMINI_FALLBACK_MODEL is required for the fallback model.")
    return selected


def _create_provider_llm(model: str, api_key: str, temperature: float) -> ChatGoogleGenerativeAI:
    """Provider-specific constructor; replace this adapter to change providers."""
    return ChatGoogleGenerativeAI(
        model=model,
        google_api_key=api_key,
        temperature=temperature,
        request_timeout=60,
        # Keep retries visible and quota-bounded in invoke_with_retry below.
        retries=0,
    )


def get_llm(
    role: ModelRole = "primary",
    *,
    temperature: float = 0.1,
    settings: Settings | None = None,
    api_key: str | None = None,
) -> ChatGoogleGenerativeAI:
    """Build the configured primary or fallback model at a low temperature."""
    if not 0 <= temperature <= 0.2:
        raise ValueError("temperature must be between 0 and 0.2 for Scoutline tasks.")
    configured = settings or load_settings()
    selected_key = api_key or configured.gemini_api_key
    if not selected_key:
        raise ValueError("GEMINI_API_KEY is required to run Scoutline language-model tasks.")
    return _create_provider_llm(model_name(configured, role=role), selected_key, temperature)


def build_model(model: str | None = None, *, settings: Settings | None = None):
    """Backward-compatible constructor for existing tool-calling graph nodes."""
    configured = settings or load_settings()
    if model is None:
        return get_llm("primary", settings=configured)
    if not configured.gemini_api_key:
        raise ValueError("GEMINI_API_KEY is required to run Scoutline language-model tasks.")
    return _create_provider_llm(model, configured.gemini_api_key, 0.1)


def _validated_output(schema: type[SchemaT], result: Any) -> SchemaT:
    """Normalize provider output through the requested Pydantic v2 model."""
    if isinstance(result, schema):
        return result
    if not isinstance(result, dict):
        raise TypeError(f"Expected an object for {schema.__name__}, got {type(result).__name__}.")
    return schema.model_validate(result)


def _record_attempt(
    telemetry: list[dict[str, Any]],
    node_name: str,
    role: ModelRole,
    attempt: int,
    started: float,
    settings: Settings,
    note: str = "",
    *,
    error: Exception | None = None,
    retry_delay_ms: float | None = None,
    raw_message: Any = None,
) -> None:
    """Record model, latency, token usage, and bounded/redacted diagnostics."""
    original_message = raw_message
    usage = getattr(original_message, "usage_metadata", None) or {}
    raw_content = getattr(original_message, "content", original_message)
    if isinstance(raw_content, list):
        raw_content = " ".join(str(item.get("text", "")) if isinstance(item, dict) else str(item) for item in raw_content)
    raw_prefix = str(raw_content)[:300] if raw_content is not None else None
    for secret in (settings.gemini_api_key, *settings.gemini_extra_api_keys, settings.adzuna_app_id, settings.adzuna_app_key, settings.jooble_api_key, settings.langsmith_api_key):
        if secret and raw_prefix:
            raw_prefix = raw_prefix.replace(secret, "[REDACTED]")
    safe_error = None
    if error is not None:
        safe_error = " ".join(str(error).split())
        for secret in (settings.gemini_api_key, *settings.gemini_extra_api_keys, settings.adzuna_app_id, settings.adzuna_app_key, settings.jooble_api_key, settings.langsmith_api_key):
            if secret:
                safe_error = safe_error.replace(secret, "[REDACTED]")
        safe_error = safe_error[:300]
    input_tokens = int(usage.get("input_tokens", 0))
    output_tokens = int(usage.get("output_tokens", 0))
    entry: dict[str, Any] = {
        "node": node_name,
        "model": model_name(settings, role=role) if role == "primary" or settings.gemini_fallback_model else "(not configured)",
        "attempt": attempt,
        "elapsed_ms": round((perf_counter() - started) * 1000, 1),
        "note": note,
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
        "total_tokens": int(usage.get("total_tokens", input_tokens + output_tokens)),
    }
    if error is not None:
        entry.update({"error_class": type(error).__name__, "error_message": safe_error})
    if retry_delay_ms is not None:
        entry["retry_delay_ms"] = round(retry_delay_ms, 1)
    if raw_prefix is not None and note == "malformed structured output":
        entry["malformed_response_prefix"] = raw_prefix
    telemetry.append(entry)


def _is_rate_limit(error: Exception) -> bool:
    """Recognize LangChain's provider-neutral 429 exception hierarchy."""
    return isinstance(error, ModelRateLimitError) or type(error).__name__ == "GoogleRateLimitError"


def _is_daily_quota(error: Exception) -> bool:
    """Recognize exhausted quota (daily or otherwise), which another same-project model may share."""
    message = str(error).casefold()
    return any(marker in message for marker in (
        "requests per day", "rpd", "per_day", "requestsperday", "quota exhausted",
        "quota has been exceeded", "quota exceeded", "resource_exhausted", "check quota",
    ))


def _is_safety_block(error: Exception) -> bool:
    """Identify policy blocks so telemetry distinguishes them from service outages."""
    message = str(error).casefold()
    return any(marker in message for marker in ("safety", "blocked by policy", "prohibited content"))


def _is_invalid_model(error: Exception) -> bool:
    message = str(error).casefold()
    return any(token in message for token in ("model not found", "invalid model", "unknown model", "models/")) and any(
        marker in message for marker in ("not found", "invalid", "does not exist", "404")
    )


def _is_server_error(error: Exception) -> bool:
    """Recognize retryable 5xx provider responses without retrying hard failures."""
    status = getattr(error, "status_code", None) or getattr(error, "code", None)
    if isinstance(status, int) and 500 <= status <= 599:
        return True
    message = str(error)
    return any(f"{code}" in message for code in range(500, 600)) and any(
        marker in message.casefold() for marker in ("unavailable", "internal", "server error", "5xx")
    )


def _invoke_with_retry(
    runnable: Any,
    prompt: Sequence[BaseMessage | dict[str, Any]],
    *,
    node_name: str,
    role: ModelRole,
    settings: Settings,
    telemetry: list[dict[str, Any]],
    first_attempt: int,
) -> Any:
    """Pace calls, respect provider retry hints, then use jittered retry."""
    for retry_index in range(2):
        started = perf_counter()
        try:
            _LLM_BUCKET.acquire(settings.llm_max_rpm)
            raw = runnable.invoke(prompt)
        except Exception as exc:
            is_transient = (_is_rate_limit(exc) and not _is_daily_quota(exc)) or _is_server_error(exc)
            if retry_index == 0 and is_transient:
                retry_hint = re.search(
                    r"retry(?:[- ]after|delay)\s*[\"']?\s*[:=]\s*[\"']?([0-9.]+)\s*s?",
                    str(exc), re.IGNORECASE,
                )
                delay = float(retry_hint.group(1)) if retry_hint else 0.5 + random.uniform(0.0, 0.5)
                _record_attempt(
                    telemetry, node_name, role, first_attempt + retry_index, started, settings,
                    ("retrying after provider Retry-After" if retry_hint else "retrying transient provider response"),
                    error=exc, retry_delay_ms=delay * 1000,
                )
                sleep(delay)
                continue
            _record_attempt(
                telemetry, node_name, role, first_attempt + retry_index, started, settings,
                "quota exhausted; another model on the same project may share this limit" if _is_daily_quota(exc)
                else "safety block; response will not be retried on this model" if _is_safety_block(exc)
                else "provider invocation failed", error=exc,
            )
            raise ModelInvocationError(exc, telemetry) from exc
        _record_attempt(
            telemetry, node_name, role, first_attempt + retry_index, started, settings,
            "response received", raw_message=raw.get("raw", raw) if isinstance(raw, dict) else raw,
        )
        return raw
    raise AssertionError("unreachable retry state")


def invoke_with_fallback(
    primary: Any,
    fallback: Any | None,
    prompt: Sequence[BaseMessage | dict[str, Any]],
    *,
    node_name: str,
    settings: Settings,
    alternate_fallbacks: Sequence[Any] = (),
) -> tuple[Any, list[dict[str, Any]]]:
    """Invoke a tool-capable model with visible 429 retry and fallback telemetry."""
    telemetry: list[dict[str, Any]] = []
    try:
        response = _invoke_with_retry(
            primary, prompt, node_name=node_name, role="primary", settings=settings,
            telemetry=telemetry, first_attempt=1,
        )
        return response, telemetry
    except ModelInvocationError:
        if fallback is None:
            raise
    fallbacks = ([fallback] if fallback is not None else []) + list(alternate_fallbacks)
    fallback_error: ModelInvocationError | None = None
    for candidate in fallbacks:
        try:
            response = _invoke_with_retry(
                candidate, prompt, node_name=node_name, role="fallback", settings=settings,
                telemetry=telemetry, first_attempt=len(telemetry) + 1,
            )
            return response, telemetry
        except ModelInvocationError as exc:
            fallback_error = exc
            if _is_invalid_model(exc.original):
                raise
    if fallback_error is not None:
        raise ModelInvocationError(fallback_error.original, telemetry) from fallback_error.original
    raise ModelInvocationError(ValueError("No fallback Gemini model is configured."), telemetry)


def structured_call(
    schema: type[SchemaT],
    messages: Sequence[BaseMessage | dict[str, Any]],
    *,
    node_name: str,
    settings: Settings | None = None,
    temperature: float = 0.1,
) -> StructuredCallResult[SchemaT]:
    """Return validated output, retrying malformed primary output once then falling back.

    Telemetry is returned with the model output so the caller can append it to
    the graph's telemetry reducer. Network/provider failures skip the malformed-
    output retry and proceed directly to the configured fallback.
    """
    configured = settings or load_settings()
    attempts: list[dict[str, Any]] = []
    retry_errors = (ValidationError, OutputParserException, ValueError, TypeError)
    primary_error: Exception | None = None

    def invoke(role: ModelRole, prompt: Sequence[BaseMessage | dict[str, Any]], attempt: int, api_key: str | None = None) -> SchemaT:
        runnable = get_llm(role, temperature=temperature, settings=configured, api_key=api_key).with_structured_output(
            schema, include_raw=True,
        )
        result = _invoke_with_retry(
            runnable, prompt, node_name=node_name, role=role, settings=configured,
            telemetry=attempts, first_attempt=attempt,
        )
        if isinstance(result, dict) and {"raw", "parsed"}.issubset(result):
            raw_message = result.get("raw")
            parse_error = result.get("parsing_error")
            if parse_error is not None:
                if attempts:
                    attempts[-1]["note"] = "malformed structured output"
                    attempts[-1]["error_class"] = type(parse_error).__name__
                    attempts[-1]["error_message"] = " ".join(str(parse_error).split())[:300]
                    attempts[-1]["malformed_response_prefix"] = str(getattr(raw_message, "content", raw_message))[:300]
                    for secret in (configured.gemini_api_key, *configured.gemini_extra_api_keys, configured.adzuna_app_id, configured.adzuna_app_key, configured.jooble_api_key, configured.langsmith_api_key):
                        if secret:
                            attempts[-1]["error_message"] = attempts[-1]["error_message"].replace(secret, "[REDACTED]")
                            attempts[-1]["malformed_response_prefix"] = attempts[-1]["malformed_response_prefix"].replace(secret, "[REDACTED]")
                raise ValueError(f"Malformed {schema.__name__} output: {type(parse_error).__name__}") from parse_error
            result = result.get("parsed")
        try:
            parsed = _validated_output(schema, result)
        except (ValidationError, OutputParserException, TypeError, ValueError) as exc:
            if attempts:
                attempts[-1]["note"] = "malformed structured output"
                attempts[-1]["error_class"] = type(exc).__name__
                attempts[-1]["error_message"] = " ".join(str(exc).split())[:300]
                attempts[-1]["malformed_response_prefix"] = str(getattr(result, "content", result))[:300]
                for secret in (configured.gemini_api_key, *configured.gemini_extra_api_keys, configured.adzuna_app_id, configured.adzuna_app_key, configured.jooble_api_key, configured.langsmith_api_key):
                    if secret:
                        attempts[-1]["error_message"] = attempts[-1]["error_message"].replace(secret, "[REDACTED]")
                        attempts[-1]["malformed_response_prefix"] = attempts[-1]["malformed_response_prefix"].replace(secret, "[REDACTED]")
            raise
        if attempts:
            attempts[-1]["note"] = "validated"
        return parsed

    original_messages = list(messages)
    try:
        return StructuredCallResult(invoke("primary", original_messages, 1), attempts)
    except retry_errors as exc:
        primary_error = exc
        retry_messages = [
            *original_messages,
            HumanMessage(content=(
                f"Your previous output did not validate as {schema.__name__}: {exc}. "
                "Correct the response to match the required schema exactly."
            )),
        ]
        try:
            return StructuredCallResult(invoke("primary", retry_messages, 2), attempts)
        except Exception as retry_error:  # noqa: BLE001 - a retry failure is deliberately handed to fallback.
            primary_error = retry_error
    except Exception as call_error:
        primary_error = call_error
        if _is_invalid_model(call_error):
            raise StructuredCallError(
                f"Configured primary model '{model_name(configured)}' is invalid or unavailable; correct GEMINI_MODEL.",
                attempts,
            ) from call_error

    fallback_error: Exception | None = None
    # Additional demo keys are supplied locally through GEMINI_EXTRA_API_KEYS.
    # They are never included in model names, telemetry, or error messages.
    key_pool = [configured.gemini_api_key, *configured.gemini_extra_api_keys]
    for key_index, api_key in enumerate(key_pool):
        if not api_key:
            continue
        try:
            fallback_output = invoke("fallback", original_messages, len(attempts) + 1, api_key=api_key)
            if key_index:
                attempts[-1]["note"] = "validated using alternate configured API key"
            return StructuredCallResult(fallback_output, attempts)
        except Exception as exc:
            fallback_error = exc
            if _is_invalid_model(exc):
                raise StructuredCallError(
                    f"Configured fallback model '{model_name(configured, role='fallback')}' is invalid or unavailable; correct GEMINI_FALLBACK_MODEL.",
                    attempts,
                ) from exc
    if fallback_error is not None:
        primary_model = model_name(configured, role="primary")
        fallback_model = configured.gemini_fallback_model or "(not configured)"
        raise StructuredCallError(
            f"Structured output for {node_name} failed after {len(attempts)} attempt(s) "
            f"using {primary_model} and {fallback_model} (primary error: {type(primary_error).__name__}). "
            "Check the prompt/schema or model configuration.",
            attempts,
        ) from fallback_error
    raise StructuredCallError("No Gemini API key is configured for the fallback model.", attempts)


def structured_model(schema: type, *, settings: Settings | None = None):
    """Compatibility helper for existing graph nodes using LangChain fallbacks."""
    configured = settings or load_settings()
    primary = get_llm("primary", settings=configured).with_structured_output(schema)
    if not configured.gemini_fallback_model:
        return primary
    fallback = get_llm("fallback", settings=configured).with_structured_output(schema)
    return primary.with_fallbacks([fallback])
