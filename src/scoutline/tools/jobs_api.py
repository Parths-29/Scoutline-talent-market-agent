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

from scoutline.schemas import RawJobPosting, SearchPlan


class JobSourceError(RuntimeError):
    """Raised when a job-board request cannot produce a usable page."""


class ApiCallBudget:
    """Thread-local-to-a-run counter that stops before issuing an over-budget request."""

    def __init__(self, limit: int) -> None:
        self.limit = max(0, limit)
        self.used = 0
        self.adzuna_used = 0

    def consume(self, provider: str = "") -> None:
        """Count one outgoing provider request or fail before network I/O."""
        if self.used >= self.limit:
            raise JobSourceError(f"Provider call limit reached ({self.limit}); remaining searches were skipped.")
        self.used += 1
        if provider.casefold() == "adzuna":
            self.adzuna_used += 1


def normalize_adzuna_location(location: str, country_code: str) -> str:
    """Normalize common spelling aliases while preserving specific city/region scope."""
    cleaned = " ".join(location.strip().split())
    key = cleaned.casefold().replace(" ", "")
    country = country_code.upper()
    aliases = {
        ("IN", "bangalore"): "Bengaluru",
        ("IN", "bengaluru"): "Bengaluru",
        ("IN", "bangalore,karnataka"): "Bengaluru, Karnataka",
        ("IN", "bengaluru,karnataka"): "Bengaluru, Karnataka",
        ("IN", "bangalore,india"): "Bengaluru, Karnataka",
        ("IN", "bengaluru,india"): "Bengaluru, Karnataka",
        ("US", "austin"): "Austin, Texas",
    }
    return aliases.get((country, key), cleaned)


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
        self.last_call_count = 0

    def search(
        self,
        query: str,
        location: str,
        country_code: str,
        page: int,
        results_per_page: int,
        max_age_days: int | None,
        *,
        call_budget: ApiCallBudget | None = None,
    ) -> list[RawJobPosting]:
        """Fetch and normalize one Adzuna result page."""
        if not self.app_id or not self.app_key:
            raise JobSourceError("Adzuna credentials are missing; set ADZUNA_APP_ID and ADZUNA_APP_KEY.")
        url = f"{self.API_ROOT}/{country_code.lower()}/search/{page}"
        location = normalize_adzuna_location(location, country_code)
        params = {
            "app_id": self.app_id,
            "app_key": self.app_key,
            "what": query,
            "where": location,
            "results_per_page": min(max(1, results_per_page), 50),
            "content-type": "application/json",
        }
        if max_age_days is not None:
            params["max_days_old"] = max(1, max_age_days)
        last_problem = "unknown response"
        self.last_call_count = 0
        for attempt in range(self.max_attempts):
            try:
                if call_budget is not None:
                    call_budget.consume("adzuna")
                self.last_call_count += 1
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
    adzuna_calls: int = 0
    provider_calls: int = 0
    total_count: int | None = None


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
        max_age_days: int | None,
        *,
        call_budget: ApiCallBudget | None = None,
    ) -> PageFetchResult:
        """Try Adzuna, then an eligible fallback, recording which provider served the page."""
        errors: list[str] = []
        providers = [self.adzuna]
        if self.jooble is not None and country_code.lower() == "us":
            providers.append(self.jooble)
        total_provider_calls = 0
        total_adzuna_calls = 0
        for provider in providers:
            before = call_budget.used if call_budget else 0
            before_adzuna = call_budget.adzuna_used if call_budget else 0
            try:
                if isinstance(provider, AdzunaAdapter):
                    postings = provider.search(
                        query, location, country_code, page, results_per_page, max_age_days,
                        call_budget=call_budget,
                    )
                else:
                    if call_budget is not None:
                        call_budget.consume(provider.name)
                    postings = provider.search(query, location, country_code, page, results_per_page, max_age_days or 365)
            except JobSourceError as exc:
                used = (call_budget.used - before) if call_budget else 1
                adzuna_used = (call_budget.adzuna_used - before_adzuna) if call_budget else (
                    getattr(provider, "last_call_count", 0) if provider is self.adzuna else 0
                )
                total_provider_calls += used
                total_adzuna_calls += adzuna_used
                errors.append(f"{provider.name}: {exc}")
                if "call limit reached" in str(exc).casefold():
                    return PageFetchResult(
                        page=page, error="; ".join(errors), adzuna_calls=total_adzuna_calls,
                        provider_calls=total_provider_calls,
                    )
                continue
            used = (call_budget.used - before) if call_budget else 1
            adzuna_used = (call_budget.adzuna_used - before_adzuna) if call_budget else (
                getattr(provider, "last_call_count", 0) if provider is self.adzuna else 0
            )
            total_provider_calls += used
            total_adzuna_calls += adzuna_used
            if postings:
                return PageFetchResult(
                    page=page, postings=postings, provider=provider.name, error="; ".join(errors) or None,
                    adzuna_calls=total_adzuna_calls, provider_calls=total_provider_calls,
                )
            errors.append(f"{provider.name}: returned zero results")
        if errors and all("returned zero results" not in error for error in errors):
            raise JobSourceError("No job source could serve the page: " + "; ".join(errors))
        return PageFetchResult(
            page=page, error="; ".join(errors) or "No eligible provider returned results.",
            adzuna_calls=total_adzuna_calls, provider_calls=total_provider_calls,
        )

    def search_pages(
        self,
        query: str,
        location: str,
        country_code: str,
        pages: int,
        results_per_page: int,
        max_age_days: int | None,
        *,
        remaining_cap: int = 300,
        call_budget: ApiCallBudget | None = None,
    ) -> list[PageFetchResult]:
        """Fetch pages in order and keep earlier results if a later page fails."""
        outcomes: list[PageFetchResult] = []
        remaining = max(0, remaining_cap)
        for page in range(1, max(0, pages) + 1):
            if remaining <= 0:
                outcomes.append(PageFetchResult(page=page, error="Run posting limit reached; remaining pages were skipped."))
                break
            try:
                result = self.search_page(
                    query, location, country_code, page, min(results_per_page, remaining), max_age_days,
                    call_budget=call_budget,
                )
            except JobSourceError as exc:
                outcomes.append(PageFetchResult(page=page, error=str(exc)))
                if not any(item.postings for item in outcomes):
                    raise
                break
            outcomes.append(result)
            remaining -= len(result.postings)
            if not result.postings:
                break
        return outcomes


class SearchJobsArgs(BaseModel):
    """Arguments visible to the model for bounded job searches."""

    query: str = Field(description="Job title or concise role keyword phrase.")
    location: str = Field(description="City, region, or country-level location to search.")
    country_code: str = Field(description="ISO 3166-1 alpha-2 country code, such as in or us.")
    pages: int = Field(default=1, ge=1, le=5, description="Advisory only; Python uses the approved plan's page limit.")
    max_age_days: int = Field(default=30, ge=1, le=365, description="Maximum age of a posting in days.")


def build_search_jobs_tool(
    router: JobSourceRouter | None = None,
    *,
    results_per_page: int = 50,
    max_total_raw_postings: int = 300,
    max_pages_per_query: int = 5,
    max_source_calls: int = 40,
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
        search_plan: Annotated[SearchPlan | None, InjectedState("search_plan")] = None,
        search_attempts: Annotated[int, InjectedState("search_attempts")] = 0,
        searched_query_keys: Annotated[list[str] | None, InjectedState("searched_query_keys")] = None,
        source_api_calls: Annotated[int, InjectedState("source_api_calls")] = 0,
    ) -> Command:
        """Search job boards for recent role postings.

        The model decides when to search. Python then searches every approved title
        variant, pages deterministically up to the approved/configured limit, and
        stores full records in state. Only a compact count and sample-title summary
        is returned to the model; raw posting JSON never enters its context.
        """
        started = time.perf_counter()
        raw_postings = raw_postings or []
        plan = search_plan
        planned_queries = plan.title_variants if plan else [query]
        planned_location = plan.location if plan else location
        planned_country = plan.country_code if plan else country_code
        planned_age = plan.max_age_days if plan else max_age_days
        page_limit = min(max_pages_per_query, plan.pages_per_query if plan else pages)
        location_variants = getattr(plan, "location_variants", []) if plan else []
        locations = list(dict.fromkeys([planned_location, *location_variants]))
        completed_keys = set(searched_query_keys or [])
        pass_prefix = f"{search_attempts}:"
        todo = [
            (variant, normalize_adzuna_location(place, planned_country))
            for place in locations for variant in planned_queries
            if f"{pass_prefix}{variant.casefold()}|{normalize_adzuna_location(place, planned_country).casefold()}" not in completed_keys
        ]
        available = max(0, max_total_raw_postings - len(raw_postings))
        budget = ApiCallBudget(max_source_calls - source_api_calls)
        outcomes: list[PageFetchResult] = []
        errors: list[str] = []
        postings: list[RawJobPosting] = []
        known_uids = {posting.uid for posting in raw_postings}
        exhausted: set[tuple[str, str]] = set()
        stop_reason = "target postings reached"
        # Always issue page one for every approved query/location pair; later
        # rounds stop once the target is met, a page is empty, or a cap is hit.
        for page in range(1, page_limit + 1):
            for variant, place in todo:
                combo = (variant, place)
                if combo in exhausted:
                    continue
                if available <= 0:
                    stop_reason = "raw-posting cap reached"
                    break
                if budget.used >= budget.limit:
                    stop_reason = "provider call cap reached"
                    break
                try:
                    outcome = router.search_page(
                        variant, place, planned_country, page,
                        min(results_per_page, available), planned_age, call_budget=budget,
                    )
                except JobSourceError as exc:
                    errors.append(str(exc))
                    exhausted.add(combo)
                    continue
                outcomes.append(outcome)
                if outcome.error:
                    errors.append(outcome.error)
                if not outcome.postings:
                    exhausted.add(combo)
                    continue
                for posting in outcome.postings:
                    if posting.uid not in known_uids and len(postings) < available:
                        postings.append(posting)
                        known_uids.add(posting.uid)
                available = max_total_raw_postings - len(raw_postings) - len(postings)
            # Page one is fanned out across all planned variants before testing
            # the target, so a large first query cannot starve the other titles.
            total_unique_raw = len(known_uids)
            if stop_reason in {"raw-posting cap reached", "provider call cap reached"}:
                break
            if total_unique_raw >= (plan.target_postings if plan else 50):
                stop_reason = "target postings reached"
                break
            if page >= page_limit:
                stop_reason = "approved/configured page limit reached"
                break
            if len(exhausted) == len(todo):
                stop_reason = "all queries returned empty pages"
                break
        if stop_reason in {"raw-posting cap reached", "provider call cap reached"}:
            errors.append(f"{stop_reason}; remaining approved searches were skipped.")
        completed = [f"{pass_prefix}{variant.casefold()}|{place.casefold()}" for variant, place in todo]
        errors = list(dict.fromkeys(errors))
        providers = list(dict.fromkeys(outcome.provider for outcome in outcomes if outcome.provider))
        titles = list(dict.fromkeys(posting.title for posting in postings))[:4]
        adzuna_calls = budget.adzuna_used
        summary = (
            f"Fetched {len(postings)} new postings across {len(outcomes)} page calls. "
            f"Adzuna calls: {adzuna_calls}; "
            f"providers: {', '.join(providers) or 'none'}. "
            f"Sample titles: {', '.join(titles) or 'none'}. "
            f"Paging stopped because {stop_reason}. "
            f"Errors: {'; '.join(errors) if errors else 'none'}."
        )
        return Command(
            update={
                "raw_postings": postings,
                "fetch_errors": errors,
                "searched_query_keys": completed,
                "search_pass_complete": True,
                "source_api_calls": budget.used,
                "adzuna_calls": adzuna_calls,
                "telemetry": [{
                    "node": "search_jobs",
                    "elapsed_ms": round((time.perf_counter() - started) * 1000, 1),
                    "note": f"adzuna_calls={adzuna_calls}; provider_calls={budget.used}; stop={stop_reason}",
                }],
                "fetch_messages": [ToolMessage(content=summary, tool_call_id=tool_call_id)],
            }
        )

    return search_jobs


search_jobs = build_search_jobs_tool()
