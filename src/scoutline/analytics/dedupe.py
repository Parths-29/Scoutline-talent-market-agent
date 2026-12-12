"""Deterministic posting normalization, duplicate removal, and relevance filtering."""

from __future__ import annotations

import math
import re
from collections import defaultdict
from datetime import UTC
from typing import Any

from rapidfuzz import fuzz

from scoutline.schemas import RawJobPosting

_SUFFIXES = re.compile(
    r"\s*(?:[-–—]\s*remote|\(\s*contract\s*\)|[-–—]\s*contract)\s*$", re.IGNORECASE
)
_PUNCTUATION = re.compile(r"[^\w\s]", re.UNICODE)
_COMPANY_SUFFIXES = {
    "co",
    "company",
    "corp",
    "corporation",
    "inc",
    "incorporated",
    "llc",
    "ltd",
    "limited",
    "plc",
}


def clean_text(value: str | None) -> str:
    """Lowercase, remove known trailing work-type labels and normalize punctuation."""
    text = (value or "").casefold().strip()
    while True:
        cleaned = _SUFFIXES.sub("", text).strip()
        if cleaned == text:
            break
        text = cleaned
    text = _PUNCTUATION.sub(" ", text.replace("_", " "))
    return " ".join(text.split())


def normalize_company(value: str | None) -> str:
    """Normalize an employer name and remove common legal suffixes."""
    tokens = clean_text(value).split()
    while tokens and tokens[-1] in _COMPANY_SUFFIXES:
        tokens.pop()
    return " ".join(tokens)


def _completeness(posting: RawJobPosting) -> tuple[int, int, float]:
    """Score the information present; ties prefer earlier posting dates."""
    fields = (
        posting.title,
        posting.company,
        posting.location_display,
        posting.city,
        posting.description_snippet,
        posting.redirect_url,
        posting.created,
        posting.contract_time,
        posting.contract_type,
        posting.salary_min,
        posting.salary_max,
        posting.category,
    )
    present = sum(value is not None and str(value).strip() != "" for value in fields)
    snippet_size = min(len(posting.description_snippet), 500)
    if posting.created is None:
        earlier_score = -math.inf
    else:
        created = posting.created
        if created.tzinfo is None:
            created = created.replace(tzinfo=UTC)
        earlier_score = -created.timestamp()
    return present, snippet_size, earlier_score


def _merge_ids(keeper: RawJobPosting, collapsed: list[RawJobPosting]) -> list[str]:
    """Combine prior audit IDs and newly collapsed IDs without repetition."""
    merged: list[str] = []
    candidates = [*keeper.merged_duplicate_ids]
    for item in collapsed:
        candidates.extend([item.uid, *item.merged_duplicate_ids])
    for uid in candidates:
        if uid != keeper.uid and uid not in merged:
            merged.append(uid)
    return merged


def _exact_match_reason(left: RawJobPosting, right: RawJobPosting) -> str:
    """Name the exact key that directly joins a pair of postings."""
    if left.uid == right.uid:
        return "uid"
    if left.redirect_url.strip() and left.redirect_url.strip() == right.redirect_url.strip():
        return "url"
    if (
        normalize_company(left.company)
        and normalize_company(left.company) == normalize_company(right.company)
        and clean_text(left.title) == clean_text(right.title)
        and clean_text(left.city) == clean_text(right.city)
    ):
        return "company_title_city"
    return "exact_match"


def _collapse(
    keeper: RawJobPosting,
    collapsed: list[RawJobPosting],
    *,
    reason: str,
) -> tuple[RawJobPosting, list[dict[str, str]]]:
    """Choose the most complete representative and attach duplicate evidence."""
    candidates = [keeper, *collapsed]
    best = max(candidates, key=_completeness)
    other_records = [posting for posting in candidates if posting is not best]
    merged_ids = _merge_ids(best, other_records)
    updated = best.model_copy(update={"merged_duplicate_ids": merged_ids})
    log = [
        {
            "removed_uid": item.uid,
            "kept_uid": updated.uid,
            "reason": reason,
            "title": item.title,
        }
        for item in other_records
    ]
    return updated, log


def deduplicate_postings(
    postings: list[RawJobPosting],
    *,
    near_duplicate_threshold: int = 85,
) -> tuple[list[RawJobPosting], int, list[dict[str, str]]]:
    """Remove exact and near duplicates while retaining an audit trail.

    Pass one groups by source UID, source redirect URL, or normalized
    company/title/city. Pass two compares same-employer title plus a short
    description prefix. For a collision, the most complete record wins and
    earlier creation time breaks ties.
    """
    if not 0 <= near_duplicate_threshold <= 100:
        raise ValueError("near_duplicate_threshold must be between 0 and 100")

    parent = list(range(len(postings)))

    def find(index: int) -> int:
        while parent[index] != index:
            parent[index] = parent[parent[index]]
            index = parent[index]
        return index

    def union(left: int, right: int) -> None:
        left_root, right_root = find(left), find(right)
        if left_root != right_root:
            parent[right_root] = left_root

    seen: dict[tuple[Any, ...], int] = {}
    for index, posting in enumerate(postings):
        keys: list[tuple[Any, ...]] = [("uid", posting.uid)]
        if posting.redirect_url.strip():
            keys.append(("url", posting.redirect_url.strip()))
        company = normalize_company(posting.company)
        title = clean_text(posting.title)
        city = clean_text(posting.city)
        if company and title and city:
            keys.append(("company_title_city", company, title, city))
        for key in keys:
            if key in seen:
                other = seen[key]
                union(other, index)
            else:
                seen[key] = index

    groups: dict[int, list[int]] = defaultdict(list)
    for index in range(len(postings)):
        groups[find(index)].append(index)

    exact_clusters: list[tuple[int, RawJobPosting]] = []
    removal_log: list[dict[str, str]] = []
    for indices in sorted(groups.values(), key=min):
        records = [postings[index] for index in indices]
        keeper = max(records, key=_completeness)
        collapsed = [record for record in records if record is not keeper]
        if collapsed:
            keeper, cluster_log = _collapse(keeper, collapsed, reason="exact_match")
            for item, removed_record in zip(cluster_log, collapsed, strict=True):
                item["reason"] = _exact_match_reason(keeper, removed_record)
            removal_log.extend(cluster_log)
        exact_clusters.append((min(indices), keeper))

    exact_clusters.sort(key=lambda row: row[0])
    near_clusters: list[dict[str, Any]] = []
    for first_index, candidate in exact_clusters:
        company = normalize_company(candidate.company)
        title = clean_text(candidate.title)
        city = clean_text(candidate.city or candidate.location_display)
        searchable_text = clean_text(f"{candidate.title} {candidate.description_snippet[:200]}")
        match: dict[str, Any] | None = None
        if company and company not in {"unknown", "unknown employer"}:
            for cluster in near_clusters:
                if (
                    cluster["company"] != company
                    or cluster["title"] != title
                    or cluster["city"] != city
                ):
                    continue
                score = fuzz.token_set_ratio(searchable_text, cluster["searchable_text"])
                if score >= near_duplicate_threshold:
                    match = cluster
                    break
        if match is None:
            near_clusters.append(
                {
                    "first_index": first_index,
                    "company": company,
                    "title": title,
                    "city": city,
                    "posting": candidate,
                    "searchable_text": searchable_text,
                }
            )
            continue

        keeper, cluster_log = _collapse(match["posting"], [candidate], reason="near_duplicate")
        match["posting"] = keeper
        match["searchable_text"] = clean_text(f"{keeper.title} {keeper.description_snippet[:200]}")
        removal_log.extend(cluster_log)

    near_clusters.sort(key=lambda row: row["first_index"])
    unique = [cluster["posting"] for cluster in near_clusters]
    return unique, len(postings) - len(unique), removal_log


__all__ = ["clean_text", "deduplicate_postings", "normalize_company"]
