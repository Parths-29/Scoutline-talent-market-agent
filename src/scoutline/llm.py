"""Gemini model construction and structured-output helpers."""

from __future__ import annotations

from langchain_google_genai import ChatGoogleGenerativeAI

from scoutline.config import Settings, load_settings


def build_model(model_name: str | None = None, *, settings: Settings | None = None):
    """Build a deterministic Gemini chat model without exposing its API key."""
    configured = settings or load_settings()
    if not configured.gemini_api_key:
        raise ValueError("GEMINI_API_KEY is required to run the Scoutline graph.")
    return ChatGoogleGenerativeAI(
        model=model_name or configured.gemini_model,
        google_api_key=configured.gemini_api_key,
        temperature=0,
        max_retries=2,
    )


def structured_model(schema: type, *, settings: Settings | None = None):
    """Return a schema-constrained model, with an optional fallback model."""
    configured = settings or load_settings()
    primary = build_model(settings=configured).with_structured_output(schema)
    if not configured.gemini_fallback_model:
        return primary
    fallback = build_model(configured.gemini_fallback_model, settings=configured).with_structured_output(schema)
    return primary.with_fallbacks([fallback])


def model_name(settings: Settings | None = None) -> str:
    """Return the configured model label for run notes."""
    return (settings or load_settings()).gemini_model
