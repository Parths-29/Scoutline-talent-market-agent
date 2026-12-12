"""Provider-light chat model construction and guarded structured calls."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from time import perf_counter
from typing import Any, Generic, Literal, TypeVar

from langchain_core.exceptions import OutputParserException
from langchain_core.messages import BaseMessage, HumanMessage
from langchain_google_genai import ChatGoogleGenerativeAI
from pydantic import BaseModel, ValidationError

from scoutline.config import Settings, load_settings

ModelRole = Literal["primary", "fallback"]
SchemaT = TypeVar("SchemaT", bound=BaseModel)


class StructuredCallError(RuntimeError):
    """Raised when all structured-output attempts fail validation or inference."""

    def __init__(self, message: str, telemetry: list[dict[str, Any]]):
        super().__init__(message)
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
        retries=2,
    )


def get_llm(
    role: ModelRole = "primary",
    *,
    temperature: float = 0.1,
    settings: Settings | None = None,
) -> ChatGoogleGenerativeAI:
    """Build the configured primary or fallback model at a low temperature."""
    if not 0 <= temperature <= 0.2:
        raise ValueError("temperature must be between 0 and 0.2 for Scoutline tasks.")
    configured = settings or load_settings()
    if not configured.gemini_api_key:
        raise ValueError("GEMINI_API_KEY is required to run Scoutline language-model tasks.")
    return _create_provider_llm(model_name(configured, role=role), configured.gemini_api_key, temperature)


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
) -> None:
    """Record model identity, attempt order, latency, and a safe outcome note."""
    telemetry.append({
        "node": node_name,
        "model": model_name(settings, role=role) if role == "primary" or settings.gemini_fallback_model else "(not configured)",
        "attempt": attempt,
        "elapsed_ms": round((perf_counter() - started) * 1000, 1),
        "note": note,
    })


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

    def invoke(role: ModelRole, prompt: Sequence[BaseMessage | dict[str, Any]], attempt: int) -> SchemaT:
        started = perf_counter()
        try:
            raw = get_llm(role, temperature=temperature, settings=configured).with_structured_output(schema).invoke(prompt)
            parsed = _validated_output(schema, raw)
        except Exception as exc:
            _record_attempt(attempts, node_name, role, attempt, started, configured, f"failed: {type(exc).__name__}")
            raise
        _record_attempt(attempts, node_name, role, attempt, started, configured, "validated")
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
    except Exception as call_error:  # noqa: BLE001 - provider errors deliberately proceed to fallback.
        primary_error = call_error

    try:
        fallback_output = invoke("fallback", original_messages, len(attempts) + 1)
        return StructuredCallResult(fallback_output, attempts)
    except Exception as fallback_error:  # Convert provider/parser details into one safe, actionable error.
        primary_model = model_name(configured, role="primary")
        fallback_model = configured.gemini_fallback_model or "(not configured)"
        raise StructuredCallError(
            f"Structured output for {node_name} failed after {len(attempts)} attempt(s) "
            f"using {primary_model} and {fallback_model} (primary error: {type(primary_error).__name__}). "
            "Check the prompt/schema or model configuration.",
            attempts,
        ) from fallback_error


def structured_model(schema: type, *, settings: Settings | None = None):
    """Compatibility helper for existing graph nodes using LangChain fallbacks."""
    configured = settings or load_settings()
    primary = get_llm("primary", settings=configured).with_structured_output(schema)
    if not configured.gemini_fallback_model:
        return primary
    fallback = get_llm("fallback", settings=configured).with_structured_output(schema)
    return primary.with_fallbacks([fallback])
