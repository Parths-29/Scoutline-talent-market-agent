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
    auth_mode: str
    environment: str
    mongodb_uri: str
    mongodb_db: str
    checkpoint_backend: str
    session_secret: str
    session_ttl_days: int
    cookie_secure: bool
    email_backend: str
    email_from: str
    brevo_api_key: str
    resend_api_key: str
    smtp_host: str
    smtp_port: int
    smtp_username: str
    smtp_password: str
    smtp_starttls: bool
    otp_ttl_minutes: int
    otp_max_attempts: int
    guest_runs_per_day: int
    user_runs_per_day: int
    global_runs_per_day: int
    runs_enabled: bool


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


def _choice(name: str, default: str, choices: set[str]) -> str:
    value = os.getenv(name, default).strip().lower()
    if value not in choices:
        raise ValueError(f"{name} must be one of: {', '.join(sorted(choices))}")
    return value


def _bool(name: str, default: bool) -> bool:
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return default
    value = raw.strip().lower()
    if value in {"1", "true", "yes", "on"}:
        return True
    if value in {"0", "false", "no", "off"}:
        return False
    raise ValueError(f"{name} must be true or false")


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
        auth_mode=_choice("AUTH_MODE", "off", {"off", "guest", "required"}),
        environment=_choice("ENV", "development", {"development", "production"}),
        mongodb_uri=os.getenv("MONGODB_URI", "").strip(),
        mongodb_db=os.getenv("MONGODB_DB", "scoutline").strip() or "scoutline",
        checkpoint_backend=_choice("CHECKPOINT_BACKEND", "sqlite", {"sqlite", "mongo"}),
        session_secret=os.getenv("SESSION_SECRET", ""),
        session_ttl_days=_positive_int("SESSION_TTL_DAYS", 14),
        cookie_secure=_bool("COOKIE_SECURE", False),
        email_backend=_choice("EMAIL_BACKEND", "console", {"console", "brevo", "resend", "smtp"}),
        email_from=os.getenv("EMAIL_FROM", ""),
        brevo_api_key=os.getenv("BREVO_API_KEY", ""),
        resend_api_key=os.getenv("RESEND_API_KEY", ""),
        smtp_host=os.getenv("SMTP_HOST", ""),
        smtp_port=_positive_int("SMTP_PORT", 587),
        smtp_username=os.getenv("SMTP_USERNAME", ""),
        smtp_password=os.getenv("SMTP_PASSWORD", ""),
        smtp_starttls=_bool("SMTP_STARTTLS", True),
        otp_ttl_minutes=_positive_int("OTP_TTL_MINUTES", 10),
        otp_max_attempts=_positive_int("OTP_MAX_ATTEMPTS", 5),
        guest_runs_per_day=_positive_int("GUEST_RUNS_PER_DAY", 2),
        user_runs_per_day=_positive_int("USER_RUNS_PER_DAY", 10),
        global_runs_per_day=_positive_int("GLOBAL_RUNS_PER_DAY", 60),
        runs_enabled=_bool("RUNS_ENABLED", True),
    )
