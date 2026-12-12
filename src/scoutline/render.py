"""JSON and evidence-rich Markdown renderers for validated market briefs."""

from __future__ import annotations

import json

from scoutline.schemas import MarketBrief, MarketStats, PostingEvidence


def render_json(brief: MarketBrief) -> str:
    """Serialize a brief as stable, indented JSON."""
    return json.dumps(brief.model_dump(mode="json"), ensure_ascii=False, indent=2)


def render_markdown(brief: MarketBrief, stats: MarketStats) -> str:
    """Render the client brief and a source-linked evidence appendix."""
    salary = brief.recommendations.recommended_salary_band
    salary_range = (
        f"{salary.currency} {salary.minimum:,.0f}–{salary.maximum:,.0f} per {salary.period}"
        if salary.minimum is not None and salary.maximum is not None
        else "Not available (insufficient salary evidence)"
    )
    evidence_lookup = {item.posting_id: item for item in stats.evidence_postings}
    confidence_badges = {"High": "🟢 High", "Medium": "🟡 Medium", "Low": "🔴 Low"}
    lines = [
        f"# Talent market brief: {brief.role}",
        f"**Location:** {brief.location}  ",
        f"**Generated:** {brief.generated_at:%Y-%m-%d %H:%M UTC}",
        "",
        "## Summary",
        brief.summary,
        "",
        "## Insights",
    ]
    for index, insight in enumerate(brief.insights, start=1):
        lines.extend([
            f"### {index}. {insight.category.replace('_', ' ').title()} · {confidence_badges[insight.confidence]} confidence",
            f"{insight.finding}  ",
            f"**Supporting postings:** {insight.supporting_posting_count}",
        ])
        if insight.evidence_ids:
            lines.append("**Evidence IDs:** " + ", ".join(f"`{uid}`" for uid in insight.evidence_ids))
        if insight.caveat:
            lines.append(f"**Caveat:** {insight.caveat}")
        lines.append("")

    lines.extend([
        "## Recommendations",
        f"- **Suggested title:** {brief.recommendations.suggested_job_title}",
        f"- **Salary band:** {salary_range}",
        f"- **Salary rationale:** {salary.rationale}",
        f"- **Skills to lead the job description:** {', '.join(brief.recommendations.top_skills_to_lead_jd)}",
        f"- **Ad strategy:** {brief.recommendations.ad_strategy_tip}",
        "",
        "## Hiring outlook",
        f"**{brief.hiring_outlook.rating}.** {brief.hiring_outlook.reason}",
        "",
        "## Run notes",
        f"- Questions asked: {'; '.join(brief.run_notes.questions_asked) or 'None'}",
        f"- Answers received: {'; '.join(brief.run_notes.answers_received) or 'None'}",
        f"- Raw postings fetched: {brief.run_notes.raw_postings_fetched}",
        f"- Unique relevant postings analysed: {brief.run_notes.unique_relevant_postings_analyzed}",
        f"- Duplicates removed: {brief.run_notes.duplicates_removed}",
        f"- Irrelevant postings removed: {brief.run_notes.irrelevant_removed}",
        f"- Broadening steps: {'; '.join(brief.run_notes.broadening_steps_taken) or 'None'}",
        f"- Assumptions and caveats: {'; '.join(brief.run_notes.assumptions_and_caveats) or 'None'}",
        f"- Search plan edited by user: {'Yes' if brief.run_notes.plan_edited_by_user else 'No'}",
        f"- LLM model: {brief.run_notes.llm_model_used}",
        f"- Fallback model used: {'Yes' if brief.run_notes.fallback_used else 'No'}",
        "",
        "## Evidence appendix",
    ])
    for index, insight in enumerate(brief.insights, start=1):
        lines.append(f"### Insight {index}: {insight.category.replace('_', ' ').title()}")
        matching = [evidence_lookup[uid] for uid in insight.evidence_ids if uid in evidence_lookup]
        if not matching:
            lines.append("No posting details are available for this insight's evidence IDs.")
        for posting in matching:
            lines.append(_evidence_line(posting))
        lines.append("")
    lines.extend(["Job data provided by Adzuna.", ""])
    return "\n".join(lines)


def _evidence_line(posting: PostingEvidence) -> str:
    """Format one supporting posting without rendering source descriptions."""
    title = posting.title or "Untitled posting"
    company = posting.company or "Unknown employer"
    if posting.url:
        return f"- [{title}]({posting.url}) — {company} (`{posting.posting_id}`)"
    return f"- {title} — {company} (`{posting.posting_id}`; URL unavailable)"
