"""Dictionary-based skill extraction and per-posting deterministic counts."""

from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Iterable
from collections.abc import Set as AbstractSet

from scoutline.analytics.taxonomy import SKILL_ALIASES
from scoutline.schemas import RawJobPosting, SkillStat

SHORT_SKILL_PATTERNS: dict[str, tuple[str, ...]] = {
    # Single-letter languages are intentionally context-bound. Bare C, R, or
    # Go would match ordinary prose far too often; this rule misses bare resume
    # bullets, which is preferable to inflating counts with false positives.
    "C": (r"\bC\s+(?:programming|language)\b", r"\bC\s*/\s*C\+\+(?!\w)"),
    "R": (r"\bR\s+(?:programming|language)\b", r"\bRStudio\b"),
    "Go": (r"\bGo\s+(?:programming|language|programs?|developer|development)\b",),
}


def _normalized_alias(alias: str) -> str:
    """Normalize alias text into a stable reverse-map key."""
    value = re.sub(r"[^a-z0-9+#.]+", " ", alias.casefold())
    return " ".join(value.split())


def _build_alias_map() -> dict[str, str]:
    """Create a deterministic normalized alias-to-canonical lookup."""
    alias_map: dict[str, str] = {}
    for canonical, aliases in SKILL_ALIASES.items():
        for alias in (canonical, *aliases):
            key = _normalized_alias(alias)
            alias_map.setdefault(key, canonical)
    # LLM suggestions are explicit labels, so the ambiguous short names map to
    # their intended languages here even though text scanning requires context.
    for short_name in SHORT_SKILL_PATTERNS:
        alias_map[short_name.casefold()] = short_name
    return alias_map


ALIAS_TO_CANONICAL = _build_alias_map()


def _alias_pattern(alias: str) -> re.Pattern[str]:
    """Compile a Unicode-aware whole-phrase pattern with flexible whitespace."""
    escaped = re.escape(alias.strip())
    escaped = re.sub(r"\\\s+", r"\\s+", escaped)
    return re.compile(rf"(?<!\w){escaped}(?!\w)", re.IGNORECASE | re.UNICODE)


def _skill_patterns() -> list[tuple[str, re.Pattern[str]]]:
    """Precompile all normal aliases and the special short-language patterns."""
    patterns: list[tuple[str, re.Pattern[str]]] = []
    for canonical, aliases in SKILL_ALIASES.items():
        if canonical in SHORT_SKILL_PATTERNS:
            continue
        for alias in dict.fromkeys((canonical, *aliases)):
            patterns.append((canonical, _alias_pattern(alias)))
    for canonical, regexes in SHORT_SKILL_PATTERNS.items():
        patterns.extend(
            (canonical, re.compile(regex, re.IGNORECASE | re.UNICODE)) for regex in regexes
        )
    return patterns


SKILL_PATTERNS = _skill_patterns()


def extract_dictionary_skills(posting: RawJobPosting) -> set[str]:
    """Find canonical taxonomy skills in one title and description snippet."""
    searchable_text = f"{posting.title}\n{posting.description_snippet}"
    return {canonical for canonical, pattern in SKILL_PATTERNS if pattern.search(searchable_text)}


def normalize_skill_name(skill: str) -> str | None:
    """Resolve a known spelling alias, preserving unknown long-tail skill labels."""
    value = " ".join(skill.strip().split())
    if not value:
        return None
    canonical = ALIAS_TO_CANONICAL.get(_normalized_alias(value))
    if canonical:
        return canonical
    return value[0].upper() + value[1:]


def merge_llm_skills(posting_skills: Iterable[str], llm_skills: Iterable[str]) -> set[str]:
    """Merge dictionary and extracted skills after applying the shared alias map."""
    merged: set[str] = set()
    for skill in (*posting_skills, *llm_skills):
        normalized = normalize_skill_name(skill)
        if normalized:
            merged.add(normalized)
    return merged


def count_skills(
    postings_with_skills: Iterable[tuple[RawJobPosting, AbstractSet[str]]],
) -> list[SkillStat]:
    """Count each canonical skill once per posting and retain posting evidence."""
    rows = list(postings_with_skills)
    denominator = len(rows)
    evidence: dict[str, list[str]] = defaultdict(list)
    for posting, skills in rows:
        for skill in set(skills):
            canonical = normalize_skill_name(skill)
            if canonical and posting.uid not in evidence[canonical]:
                evidence[canonical].append(posting.uid)
    stats = [
        SkillStat(
            skill=skill,
            count=len(posting_ids),
            share_pct=(len(posting_ids) / denominator * 100.0) if denominator else 0.0,
            posting_ids=posting_ids,
        )
        for skill, posting_ids in evidence.items()
    ]
    return sorted(stats, key=lambda stat: (-stat.count, stat.skill.casefold()))


__all__ = [
    "ALIAS_TO_CANONICAL",
    "SHORT_SKILL_PATTERNS",
    "count_skills",
    "extract_dictionary_skills",
    "merge_llm_skills",
    "normalize_skill_name",
]
