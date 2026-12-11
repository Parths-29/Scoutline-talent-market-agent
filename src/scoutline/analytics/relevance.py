"""Deterministic title relevance and exclusion filtering."""

from __future__ import annotations

import math
import re

from scoutline.analytics.dedupe import clean_text
from scoutline.schemas import RawJobPosting, SearchPlan

_STOP_WORDS = {"a", "an", "and", "for", "in", "of", "the", "to", "with"}
_WORD = re.compile(r"[a-z0-9]+")


def _meaningful_tokens(value: str) -> set[str]:
    """Return normalized title tokens after removing common filler words."""
    return {token for token in _WORD.findall(clean_text(value)) if token not in _STOP_WORDS}


def _contains_phrase(haystack: str, phrase: str) -> bool:
    """Check a normalized phrase as whole consecutive words."""
    words = clean_text(haystack).split()
    target = clean_text(phrase).split()
    if not target:
        return False
    return any(
        words[index : index + len(target)] == target
        for index in range(len(words) - len(target) + 1)
    )


def filter_relevant(
    postings: list[RawJobPosting],
    plan: SearchPlan,
) -> tuple[list[RawJobPosting], int, list[dict[str, str]]]:
    """Keep titles that overlap a majority of a variant's meaningful tokens.

    A one-token variant requires that token; longer variants require at least
    half their tokens. Exclusion phrases are checked in titles so incidental
    mentions in a description do not remove an otherwise relevant role.
    The removal log contains at most the first 20 removed titles.
    """
    variants = [_meaningful_tokens(variant) for variant in plan.title_variants]
    variants = [tokens for tokens in variants if tokens]
    exclude_terms = [term for term in plan.exclude_terms if clean_text(term)]
    kept: list[RawJobPosting] = []
    removal_log: list[dict[str, str]] = []
    removed_count = 0

    for posting in postings:
        excluded = next(
            (term for term in exclude_terms if _contains_phrase(posting.title, term)), None
        )
        title_tokens = _meaningful_tokens(posting.title)
        relevant = any(
            len(title_tokens & variant) >= max(1, math.ceil(len(variant) * 0.5))
            for variant in variants
        )
        if excluded is not None:
            reason = f"excluded term: {excluded}"
        elif not relevant:
            reason = "title did not share enough meaningful role tokens"
        else:
            kept.append(posting)
            continue

        removed_count += 1
        if len(removal_log) < 20:
            removal_log.append({"uid": posting.uid, "title": posting.title, "reason": reason})

    return kept, removed_count, removal_log


__all__ = ["filter_relevant"]
