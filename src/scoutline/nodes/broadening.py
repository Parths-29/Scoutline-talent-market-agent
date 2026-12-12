"""Deterministic search-plan broadening used after thin result sets."""

from __future__ import annotations

from time import perf_counter
from typing import Any

from scoutline.schemas import SearchPlan

_COUNTRY_NAMES = {"AU": "Australia", "CA": "Canada", "GB": "United Kingdom", "IN": "India", "SG": "Singapore", "US": "United States"}
_CITY_REGIONS = {
    ("IN", "bangalore"): "Karnataka, India",
    ("IN", "bengaluru"): "Karnataka, India",
    ("IN", "bangalore, karnataka"): "Karnataka, India",
    ("IN", "bengaluru, karnataka"): "Karnataka, India",
    ("IN", "bangalore, india"): "Karnataka, India",
    ("IN", "bengaluru, india"): "Karnataka, India",
    ("US", "austin"): "Texas, United States",
    ("US", "seattle"): "Washington, United States",
    ("US", "san francisco"): "California, United States",
    ("US", "new york"): "New York, United States",
    ("GB", "london"): "United Kingdom",
    ("CA", "toronto"): "Ontario, Canada",
    ("AU", "sydney"): "New South Wales, Australia",
}


def broaden_search_plan(plan: SearchPlan, step: int, role: str = "") -> tuple[SearchPlan, str]:
    """Apply one documented expansion step while preserving the role family."""
    if step == 1:
        seniority_words = {"junior", "entry", "mid", "senior", "lead", "principal", "staff"}
        variants = []
        for title in plan.title_variants:
            cleaned = " ".join(word for word in title.split() if word.casefold() not in seniority_words)
            cleaned = cleaned or title
            if cleaned.casefold() not in {item.casefold() for item in variants}:
                variants.append(cleaned)
        base = " ".join(word for word in (role or plan.title_variants[0]).split() if word.casefold() not in seniority_words)
        for candidate in (base, f"{base} jobs"):
            if candidate and candidate.casefold() not in {item.casefold() for item in variants}:
                if len(variants) >= 4:
                    variants[-1] = candidate
                else:
                    variants.append(candidate)
        variants = list(dict.fromkeys(variants))[:4]
        note = "Step 1: removed seniority restrictions, changed work mode to any, and added same-family title variants."
        return plan.model_copy(update={
            "title_variants": variants,
            "seniority": None,
            "work_mode": "any",
        }), note

    if step == 2:
        location = _CITY_REGIONS.get((plan.country_code.upper(), plan.location.casefold()))
        if location is None:
            location = _COUNTRY_NAMES.get(plan.country_code.upper(), plan.location)
        age = min(365, max(plan.max_age_days + 30, plan.max_age_days * 2))
        note = f"Step 2: widened location from {plan.location} to {location} and extended the date range to {age} days."
        return plan.model_copy(update={"location": location, "max_age_days": age}), note

    raise ValueError("Only two deterministic search broadening steps are supported.")


def build_broadening_node() -> Any:
    """Create a node that updates the plan and run counters without an LLM call."""

    def broaden_plan(state: dict[str, Any]) -> dict[str, Any]:
        started = perf_counter()
        step = state.get("search_attempts", 0) + 1
        plan, note = broaden_search_plan(state["search_plan"], step, state.get("role", ""))
        return {
            "search_plan": plan,
            "search_attempts": step,
            "search_pass_complete": False,
            "broadening_notes": [note],
            "broadening_steps_taken": [*state.get("broadening_steps_taken", []), note],
            "telemetry": [{"node": "broaden_plan", "elapsed_ms": round((perf_counter() - started) * 1000, 1), "note": note}],
        }

    return broaden_plan
