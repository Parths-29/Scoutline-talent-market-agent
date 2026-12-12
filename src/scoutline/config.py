"""Environment-backed application settings for Scoutline."""

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv


@dataclass(frozen=True)
class Settings:
    """Typed runtime configuration; secrets are never printed or logged."""

    gemini_api_key: str
    gemini_model: str
    gemini_fallback_model: str
    adzuna_app_id: str
    adzuna_app_key: str
    jooble_api_key: str
    checkpoint_db_path: Path
    store_db_path: Path
    max_pages_per_query: int
    results_per_page: int
    max_job_source_calls: int
    batch_size: int
    min_unique_postings: int
    max_broaden_retries: int
    langsmith_tracing: bool
    langsmith_api_key: str
    llm_max_rpm: int
    max_parallel_batches: int
    llm_skill_extraction: str
    gemini_extra_api_keys: tuple[str, ...]


def _positive_int(name: str, default: int, *, allow_zero: bool = False) -> int:
    """Parse an integer setting and reject values outside its useful range."""
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return default
    try:
        value = int(raw)
    except ValueError as exc:
        raise ValueError(f"{name} must be an integer") from exc
    if value < (0 if allow_zero else 1):
        raise ValueError(f"{name} must be {'zero or greater' if allow_zero else 'positive'}")
    return value


def load_settings(env_file: str | Path | None = ".env") -> Settings:
    """Load settings from environment variables and an optional dotenv file."""
    if env_file is not None:
        load_dotenv(dotenv_path=env_file, override=False)
    return Settings(
        gemini_api_key=os.getenv("GEMINI_API_KEY", ""),
        gemini_model=os.getenv("GEMINI_MODEL", "gemini-3.8-flash"),
        gemini_fallback_model=os.getenv("GEMINI_FALLBACK_MODEL", ""),
        adzuna_app_id=os.getenv("ADZUNA_APP_ID", ""),
        adzuna_app_key=os.getenv("ADZUNA_APP_KEY", ""),
        jooble_api_key=os.getenv("JOOBLE_API_KEY", ""),
        checkpoint_db_path=Path(os.getenv("CHECKPOINT_DB_PATH", "data/checkpoints.db")),
        store_db_path=Path(os.getenv("STORE_DB_PATH", "data/store.db")),
        max_pages_per_query=_positive_int("MAX_PAGES_PER_QUERY", 3),
        results_per_page=_positive_int("RESULTS_PER_PAGE", 50),
        max_job_source_calls=_positive_int("MAX_JOB_SOURCE_CALLS", 40),
        batch_size=_positive_int("BATCH_SIZE", 50),
        min_unique_postings=_positive_int("MIN_UNIQUE_POSTINGS", 10),
        max_broaden_retries=_positive_int("MAX_BROADEN_RETRIES", 2, allow_zero=True),
        langsmith_tracing=os.getenv("LANGSMITH_TRACING", "false").strip().lower() in {"1", "true", "yes"},
        langsmith_api_key=os.getenv("LANGSMITH_API_KEY", ""),
        llm_max_rpm=_positive_int("LLM_MAX_RPM", 15),
        max_parallel_batches=_positive_int("MAX_PARALLEL_BATCHES", 2),
        llm_skill_extraction=os.getenv("LLM_SKILL_EXTRACTION", "auto").strip().lower(),
        gemini_extra_api_keys=tuple(key.strip() for key in os.getenv("GEMINI_EXTRA_API_KEYS", "").split(",") if key.strip()),
    )
