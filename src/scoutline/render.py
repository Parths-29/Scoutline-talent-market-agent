"""JSON and readable Markdown renderers for validated market briefs."""

from __future__ import annotations

import json

from scoutline.schemas import MarketBrief


def render_json(brief: MarketBrief) -> str:
    """Serialize a brief as stable, indented JSON."""
    return json.dumps(brief.model_dump(mode="json"), ensure_ascii=False, indent=2)


def render_markdown(brief: MarketBrief) -> str:
    """Render a compact client-facing brief with evidence and data caveats."""
    salary = brief.recommendations.recommended_salary_band
    lines = [
        f"# Talent market brief: {brief.role}",
        f"**Location:** {brief.location}  ",
        f"**Generated:** {brief.generated_at:%Y-%m-%d %H:%M UTC}",
        "",
        "## Summary",
        brief.summary,
        "",
        "## Market insights",
    ]
    for insight in brief.insights:
        evidence = ", ".join(f"`{uid}`" for uid in insight.evidence_ids) or "No posting IDs"
        lines.extend([
            f"### {insight.category.replace('_', ' ').title()} · {insight.confidence} confidence",
            insight.finding,
            f"Evidence: {insight.supporting_posting_count} postings ({evidence}).",
        ])
        if insight.caveat:
            lines.append(f"Caveat: {insight.caveat}")
        lines.append("")
    lines.extend([
        "## Recommendations",
        f"- **Suggested job title:** {brief.recommendations.suggested_job_title}",
        f"- **Salary band:** {salary.currency} {salary.minimum:,.0f}–{salary.maximum:,.0f} per {salary.period} — {salary.rationale}",
        f"- **Lead skills:** {', '.join(brief.recommendations.top_skills_to_lead_jd)}",
        f"- **Advertising strategy:** {brief.recommendations.ad_strategy_tip}",
        "",
        "## Hiring outlook",
        f"**{brief.hiring_outlook.rating}.** {brief.hiring_outlook.reason}",
        "",
        "## Run notes",
        f"- Questions asked: {'; '.join(brief.run_notes.questions_asked) or 'None'}",
        f"- Answers received: {'; '.join(brief.run_notes.answers_received) or 'None'}",
        f"- Raw postings fetched: {brief.run_notes.raw_postings_fetched}",
        f"- Unique relevant postings analysed: {brief.run_notes.unique_relevant_postings_analyzed}",
        f"- Duplicates removed: {brief.run_notes.duplicates_removed}; irrelevant removed: {brief.run_notes.irrelevant_removed}",
        f"- Search broadening: {'; '.join(brief.run_notes.broadening_steps_taken) or 'None'}",
        f"- Assumptions and caveats: {'; '.join(brief.run_notes.assumptions_and_caveats) or 'None'}",
        "",
        "*Jobs by Adzuna.*",
    ])
    return "\n".join(lines)
