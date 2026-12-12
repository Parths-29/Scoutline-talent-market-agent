"""Job-board adapters, bounded routing, and the state-writing search tool."""

from __future__ import annotations

import html
import os
import random
import re
import time
from dataclasses import dataclass, field
from typing import Annotated, Any, Protocol

import httpx
from dotenv import load_dotenv
from langchain_core.messages import ToolMessage
from langchain_core.tools import InjectedToolCallId, tool
from langgraph.prebuilt import InjectedState
from langgraph.types import Command
from pydantic import BaseModel, Field

from scoutline.schemas import RawJobPosting


class JobSourceError(RuntimeError):
    """Raised when a job-board request cannot produce a usable page."""


class JobBoardProvider(Protocol):
    """Common interface implemented by supported job-board providers."""

    name: str

    def search(
        self,
        query: str,
        location: str,
        country_code: str,
        page: int,
        results_per_page: int,
        max_age_days: int,
    ) -> list[RawJobPosting]:
        """Return normalized postings for exactly one result page."""
        ...


def strip_snippet(value: str) -> str:
    """Remove Adzuna emphasis markers and HTML while retaining readable text."""
    without_highlights = re.sub(r"\*\*(.*?)\*\*", r"\1", value)
    without_tags = re.sub(r"<[^>]+>", " ", without_highlights)
    return re.sub(r"\s+", " ", html.unescape(without_tags)).strip()


def _as_optional_float(value: Any) -> float | None:
    """Convert source salary values while treating blanks and malformed values as absent."""
    if value is None or value == "":
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _as_bool(value: Any) -> bool:
    """Parse Adzuna's boolean flag, which is commonly encoded as 0 or 1."""
    if isinstance(value, str):
        return value.strip().lower() in {"1", "true", "yes"}
    return bool(value)


def parse_adzuna_record(record: dict[str, Any], country_code: str) -> RawJobPosting:
    """Map an Adzuna result into the app's provider-neutral posting schema."""
    location = record.get("location") or {}
    area = location.get("area") or []
    company = record.get("company") or {}
    category = record.get("category") or {}
    country = country_code.lower()
    minimum = _as_optional_float(record.get("salary_min"))
    maximum = _as_optional_float(record.get("salary_max"))
    salary_present = minimum is not None or maximum is not None
    return RawJobPosting(
        source="adzuna",
        source_id=str(record.get("id", "")),
        title=str(record.get("title") or "Untitled posting"),
        company=str(company.get("display_name") or "Unknown employer"),
        location_display=str(location.get("display_name") or "Unknown location"),
        city=str(area[-1]) if area else None,
        country_code=country.upper(),
        description_snippet=strip_snippet(str(record.get("description") or "")),
        redirect_url=str(record.get("redirect_url") or ""),
        created=record.get("created"),
        contract_time=record.get("contract_time"),
        contract_type=record.get("contract_type"),
        salary_min=minimum,
        salary_max=maximum,
        salary_currency=record.get("salary_currency") or None,
        # The search response has no salary-period field, so keep the unit
        # unknown until a later normalization step applies a documented rule.
        salary_period="unknown" if salary_present else None,
        salary_is_predicted=_as_bool(record.get("salary_is_predicted", False)),
        category=category.get("label") or category.get("tag"),
    )


class AdzunaAdapter:
    """Synchronous Adzuna search client with bounded transient-error retries."""

    name = "adzuna"
    API_ROOT = "https://api.adzuna.com/v1/api/jobs"

    def __init__(
        self,
        app_id: str | None = None,
        app_key: str | None = None,
        *,
        client: httpx.Client | None = None,
        timeout_seconds: float = 15.0,
        max_attempts: int = 3,
        sleep: Any = time.sleep,
        jitter: Any = random.uniform,
    ) -> None:
        """Load credentials without ever placing them in logs or error text."""
        if app_id is None or app_key is None:
            load_dotenv(override=False)
        self.app_id = app_id if app_id is not None else os.getenv("ADZUNA_APP_ID", "")
        self.app_key = app_key if app_key is not None else os.getenv("ADZUNA_APP_KEY", "")
        self.client = client or httpx.Client(timeout=httpx.Timeout(timeout_seconds))
        self.max_attempts = max(1, min(max_attempts, 3))
        self._sleep = sleep
        self._jitter = jitter

    def search(
        self,
        query: str,
        location: str,
        country_code: str,
        page: int,
        results_per_page: int,
        max_age_days: int,
    ) -> list[RawJobPosting]:
        """Fetch and normalize one Adzuna result page."""
        if not self.app_id or not self.app_key:
            raise JobSourceError("Adzuna credentials are missing; set ADZUNA_APP_ID and ADZUNA_APP_KEY.")
        url = f"{self.API_ROOT}/{country_code.lower()}/search/{page}"
        params = {
            "app_id": self.app_id,
            "app_key": self.app_key,
            "what": query,
            "where": location,
            "results_per_page": min(max(1, results_per_page), 50),
            "max_days_old": max(1, max_age_days),
            "content-type": "application/json",
        }
        last_problem = "unknown response"
        for attempt in range(self.max_attempts):
            try:
                response = self.client.get(url, params=params)
            except httpx.RequestError as exc:
                last_problem = f"network error ({type(exc).__name__})"
                retryable = True
            else:
                if response.status_code == 429 or response.status_code >= 500:
                    last_problem = f"HTTP {response.status_code}"
                    retryable = True
                elif response.is_error:
                    raise JobSourceError(f"Adzuna rejected the search with HTTP {response.status_code}.")
                else:
                    try:
                        payload = response.json()
                    except ValueError as exc:
                        raise JobSourceError("Adzuna returned invalid JSON.") from exc
                    records = payload.get("results") if isinstance(payload, dict) else None
                    if not isinstance(records, list):
                        raise JobSourceError("Adzuna response did not contain a results list.")
                    return [parse_adzuna_record(record, country_code) for record in records if isinstance(record, dict)]
            if not retryable or attempt + 1 >= self.max_attempts:
                break
            self._sleep((2**attempt) * 0.5 + self._jitter(0.0, 0.25))
        raise JobSourceError(f"Adzuna search failed after {self.max_attempts} attempts: {last_problem}.")


class JoobleAdapter:
    """Small US-only Jooble fallback adapter; no key means it is not constructed."""

    name = "jooble"
    API_ROOT = "https://jooble.org/api/"

    def __init__(self, api_key: str, *, client: httpx.Client | None = None, timeout_seconds: float = 15.0) -> None:
        self.api_key = api_key
        self.client = client or httpx.Client(timeout=httpx.Timeout(timeout_seconds))

    def search(
        self,
        query: str,
        location: str,
        country_code: str,
        page: int,
        results_per_page: int,
        max_age_days: int,
    ) -> list[RawJobPosting]:
        """Fetch one US page from Jooble when fallback is enabled."""
        if country_code.lower() != "us":
            raise JobSourceError("Jooble fallback is only enabled for US searches.")
        try:
            response = self.client.post(
                f"{self.API_ROOT}{self.api_key}",
                json={
                    "keywords": query,
                    "location": location,
                    "page": page,
                    "ResultOnPage": results_per_page,
                },
            )
        except httpx.RequestError as exc:
            raise JobSourceError(f"Jooble network error ({type(exc).__name__}).") from exc
        if response.is_error:
            raise JobSourceError(f"Jooble search failed with HTTP {response.status_code}.")
        try:
            payload = response.json()
        except ValueError as exc:
            raise JobSourceError("Jooble returned invalid JSON.") from exc
        records = payload.get("jobs") or payload.get("results") or []
        postings: list[RawJobPosting] = []
        for record in records[:results_per_page]:
            source_id = record.get("id") or record.get("link")
            if not source_id:
                continue
            postings.append(
                RawJobPosting(
                    source="jooble",
                    source_id=str(source_id),
                    title=str(record.get("title") or "Untitled posting"),
                    company=str(record.get("company") or "Unknown employer"),
                    location_display=str(record.get("location") or location),
                    country_code="US",
                    description_snippet=strip_snippet(str(record.get("snippet") or record.get("description") or "")),
                    redirect_url=str(record.get("link") or ""),
                    created=record.get("updated"),
                    contract_time=record.get("type"),
                    salary_is_predicted=False,
                )
            )
        return postings


@dataclass
class PageFetchResult:
    """Postings and provider/error notes returned by one page attempt."""

    page: int
    postings: list[RawJobPosting] = field(default_factory=list)
    provider: str | None = None
    error: str | None = None


class JobSourceRouter:
    """Try providers in priority order and preserve successful pages on later errors."""

    def __init__(self, adzuna: JobBoardProvider | None = None, jooble: JobBoardProvider | None = None) -> None:
        self.adzuna = adzuna or AdzunaAdapter()
        self.jooble = jooble

    def search_page(
        self,
        query: str,
        location: str,
        country_code: str,
        page: int,
        results_per_page: int,
        max_age_days: int,
    ) -> PageFetchResult:
        """Try Adzuna, then an eligible fallback, recording which provider served the page."""
        errors: list[str] = []
        providers = [self.adzuna]
        if self.jooble is not None and country_code.lower() == "us":
            providers.append(self.jooble)
        for provider in providers:
            try:
                postings = provider.search(query, location, country_code, page, results_per_page, max_age_days)
            except JobSourceError as exc:
                errors.append(f"{provider.name}: {exc}")
                continue
            if postings:
                return PageFetchResult(page=page, postings=postings, provider=provider.name, error="; ".join(errors) or None)
            errors.append(f"{provider.name}: returned zero results")
        if errors and all("returned zero results" not in error for error in errors):
            raise JobSourceError("No job source could serve the page: " + "; ".join(errors))
        return PageFetchResult(page=page, error="; ".join(errors) or "No eligible provider returned results.")

    def search_pages(
        self,
        query: str,
        location: str,
        country_code: str,
        pages: int,
        results_per_page: int,
        max_age_days: int,
        *,
        remaining_cap: int = 300,
    ) -> list[PageFetchResult]:
        """Fetch pages in order and keep earlier results if a later page fails."""
        outcomes: list[PageFetchResult] = []
        remaining = max(0, remaining_cap)
        for page in range(1, max(0, pages) + 1):
            if remaining <= 0:
                outcomes.append(PageFetchResult(page=page, error="Run posting limit reached; remaining pages were skipped."))
                break
            try:
                result = self.search_page(query, location, country_code, page, min(results_per_page, remaining), max_age_days)
            except JobSourceError as exc:
                outcomes.append(PageFetchResult(page=page, error=str(exc)))
                if not any(item.postings for item in outcomes):
                    raise
                break
            outcomes.append(result)
            remaining -= len(result.postings)
            if result.error and not result.postings and any(item.postings for item in outcomes):
                break
        return outcomes


class SearchJobsArgs(BaseModel):
    """Arguments visible to the model for bounded job searches."""

    query: str = Field(description="Job title or concise role keyword phrase.")
    location: str = Field(description="City, region, or country-level location to search.")
    country_code: str = Field(description="ISO 3166-1 alpha-2 country code, such as in or us.")
    pages: int = Field(default=1, ge=1, le=5, description="Number of result pages to request (maximum 5).")
    max_age_days: int = Field(default=30, ge=1, le=365, description="Maximum age of a posting in days.")


def build_search_jobs_tool(
    router: JobSourceRouter | None = None,
    *,
    results_per_page: int = 50,
    max_total_raw_postings: int = 300,
    max_pages_per_query: int = 5,
):
    """Create the model-callable tool with an injectable router for testing."""
    if router is None:
        adzuna = AdzunaAdapter()
        jooble_key = os.getenv("JOOBLE_API_KEY", "").strip()
        jooble = JoobleAdapter(jooble_key) if jooble_key else None
        router = JobSourceRouter(adzuna=adzuna, jooble=jooble)

    @tool(args_schema=SearchJobsArgs)
    def search_jobs(
        query: str,
        location: str,
        country_code: str,
        pages: int = 1,
        max_age_days: int = 30,
        tool_call_id: Annotated[str, InjectedToolCallId] = "",
        raw_postings: Annotated[list[RawJobPosting] | None, InjectedState("raw_postings")] = None,
    ) -> Command:
        """Search job boards for recent role postings.

        Returns a brief count, provider list, sample titles, and any fetch errors.
        Full posting records are stored in graph state and are not sent in this text.
        """
        raw_postings = raw_postings or []
        available = max(0, max_total_raw_postings - len(raw_postings))
        try:
            outcomes = router.search_pages(
                query,
                location,
                country_code,
            min(pages, max_pages_per_query),
                results_per_page,
                max_age_days,
                remaining_cap=available,
            )
        except JobSourceError as exc:
            # Preserve a concise source failure in state instead of making the tool loop lose it.
            outcomes = []
            errors = [str(exc)]
        else:
            errors = [outcome.error for outcome in outcomes if outcome.error]
        postings = [posting for outcome in outcomes for posting in outcome.postings]
        providers = list(dict.fromkeys(outcome.provider for outcome in outcomes if outcome.provider))
        titles = list(dict.fromkeys(posting.title for posting in postings))[:4]
        page_providers = ", ".join(
            f"{outcome.page}: {outcome.provider or 'none'}" for outcome in outcomes
        ) or "none"
        summary = (
            f"Fetched {len(postings)} postings. Providers: {', '.join(providers) or 'none'}. "
            f"Page providers: {page_providers}. "
            f"Sample titles: {', '.join(titles) or 'none'}. "
            f"Errors: {'; '.join(errors) if errors else 'none'}."
        )
        return Command(
            update={
                "raw_postings": postings,
                "fetch_errors": errors,
                "fetch_messages": [ToolMessage(content=summary, tool_call_id=tool_call_id)],
            }
        )

    return search_jobs


search_jobs = build_search_jobs_tool()
