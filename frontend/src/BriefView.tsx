import { AnimatePresence, motion } from "framer-motion";
import {
  BriefcaseBusiness,
  CircleDollarSign,
  Download,
  Megaphone,
  Sparkles,
} from "lucide-react";
import { lazy, Suspense, useCallback, useEffect, useMemo, useRef, useState } from "react";
import CountUp from "./components/CountUp";
import EvidenceDrawer from "./components/EvidenceDrawer";
import GlareCard from "./components/GlareCard";
import { normalizeBriefPayload } from "./lib/api";
import type { BriefPayload, Insight, NormalizedBriefPayload, SkillStat } from "./types/api";

const SkillWheel = lazy(() => import("./components/SkillWheel"));

interface BriefViewProps {
  payload: BriefPayload;
  onNewSearch: () => void;
}

const categoryIcons = {
  demand: BriefcaseBusiness,
  compensation: CircleDollarSign,
  skills: Sparkles,
  ad_strategy: Megaphone,
};

const confidenceExplanations = {
  High: "Strong coverage across many relevant postings.",
  Medium: "Useful signal, with some limits in coverage or consistency.",
  Low: "Directional signal from a smaller or less complete evidence set.",
};

function percent(value: number) {
  return `${new Intl.NumberFormat(undefined, { maximumFractionDigits: 1 }).format(value)}%`;
}

function compactMoney(value: number, currency: string) {
  if (currency.toUpperCase() === "INR") {
    const lakhs = value / 100_000;
    return `${new Intl.NumberFormat("en-IN", { maximumFractionDigits: 1 }).format(lakhs)} LPA`;
  }
  const formatted = new Intl.NumberFormat(undefined, {
    style: "currency",
    currency: currency || "USD",
    notation: "compact",
    maximumFractionDigits: 1,
  }).format(value);
  return formatted.replace(/K\b/g, "k");
}

function standardMoney(value: number | null, currency: string) {
  if (value === null) return "Not available";
  return new Intl.NumberFormat(undefined, {
    style: "currency",
    currency: currency || "USD",
    maximumFractionDigits: 0,
  }).format(value);
}

function humanDate(value: string) {
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "recently";
  const day = new Intl.DateTimeFormat(undefined, { day: "numeric", month: "short", year: "numeric" }).format(date);
  const minutes = (Date.now() - date.getTime()) / 60_000;
  return minutes < 60 ? "just now" : day;
}

function downloadFile(filename: string, content: string, type: string) {
  const url = URL.createObjectURL(new Blob([content], { type }));
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = filename;
  anchor.click();
  window.setTimeout(() => URL.revokeObjectURL(url), 1000);
}

function markdownFor(payload: NormalizedBriefPayload) {
  const { brief, stats } = payload;
  const recommendations = brief.recommendations;
  const salary = recommendations.recommended_salary_band;
  const lines = [
    `# ${brief.role} — ${brief.location}`,
    "",
    `*${stats.demand.total_relevant} postings analysed · generated ${humanDate(brief.generated_at)}*`,
    "",
    "## Summary",
    brief.summary,
    "",
    "## Hiring outlook",
    `**${brief.hiring_outlook.rating}.** ${brief.hiring_outlook.reason}`,
    "",
    "## Insights",
    ...brief.insights.flatMap((insight) => [
      `- **${insight.confidence} confidence · ${insight.supporting_posting_count} postings · ${insight.category.replace("_", " ")}:** ${insight.finding}${insight.caveat ? ` _${insight.caveat}_` : ""}`,
    ]),
    "",
    "## Recommendations",
    `- **Suggested title:** ${recommendations.suggested_job_title}`,
    `- **Salary band:** ${salary.minimum === null || salary.maximum === null ? "Not available (insufficient disclosed salary evidence)" : `${standardMoney(salary.minimum, salary.currency)}–${standardMoney(salary.maximum, salary.currency)} per ${salary.period}`}`,
    `- **Lead skills:** ${recommendations.top_skills_to_lead_jd.join(", ")}`,
    `- **Ad strategy:** ${recommendations.ad_strategy_tip}`,
    "",
    "## Run notes",
    `- Fetched ${brief.run_notes.raw_postings_fetched}; analysed ${brief.run_notes.unique_relevant_postings_analyzed}.`,
    `- Removed ${brief.run_notes.duplicates_removed} duplicates and ${brief.run_notes.irrelevant_removed} irrelevant postings.`,
    `- Questions: ${brief.run_notes.questions_asked.length ? brief.run_notes.questions_asked.join("; ") : "None"}`,
    `- Answers: ${brief.run_notes.answers_received.length ? brief.run_notes.answers_received.join("; ") : "None"}`,
    `- Assumptions: ${brief.run_notes.assumptions_and_caveats.join("; ") || "None recorded"}`,
    `- Search plan edited: ${brief.run_notes.plan_edited_by_user ? "Yes" : "No"} · Model: ${brief.run_notes.llm_model_used} · Fallback model: ${brief.run_notes.fallback_used ? "Yes" : "No"}`,
    "",
    "Job data provided by Adzuna",
    "",
  ];
  return lines.join("\n");
}

function InsightCard({
  insight,
  onEvidence,
}: {
  insight: Insight;
  onEvidence: (title: string, ids: string[], trigger: HTMLElement | SVGPathElement) => void;
}) {
  const Icon = categoryIcons[insight.category];
  return (
    <article className="insight-card">
      <div className={`insight-icon insight-${insight.category}`} aria-hidden="true"><Icon size={18} /></div>
      <div className="insight-body">
        <div className="insight-topline">
          <span className="insight-category">{insight.category.replace("_", " ")}</span>
          <span className={`badge badge-${insight.confidence.toLowerCase()}`}>{insight.confidence}</span>
        </div>
        <p className="insight-finding">{insight.finding}</p>
        {insight.caveat && <p className="insight-caveat">{insight.caveat}</p>}
        <details className="confidence-details">
          <summary>About this confidence rating</summary>
          <p>{confidenceExplanations[insight.confidence]}</p>
        </details>
        <div className="insight-footer">
          <span className="mono">Based on {insight.supporting_posting_count} postings</span>
          <button
            type="button"
            className="text-button"
            onClick={(event) => onEvidence(
              `${insight.category.replace("_", " ")} insight · ${insight.supporting_posting_count} postings`,
              insight.evidence_ids,
              event.currentTarget,
            )}
          >
            View evidence <span aria-hidden="true">→</span>
          </button>
        </div>
      </div>
    </article>
  );
}

export default function BriefView({ payload, onNewSearch }: BriefViewProps) {
  const headingRef = useRef<HTMLHeadingElement>(null);
  const normalized = useMemo(() => normalizeBriefPayload(payload), [payload]);
  const { brief, stats } = normalized;
  const { demand, salary } = stats;
  const [drawer, setDrawer] = useState<{ title: string; ids: string[] } | null>(null);
  const triggerRef = useRef<HTMLElement | SVGPathElement | null>(null);
  const wasOpen = useRef(false);
  const analyzed = demand.total_relevant;
  const salaryConfidence = brief.insights.find((item) => item.category === "compensation")?.confidence;
  const disclosed = Math.min(salary.disclosed_count, analyzed);
  const predicted = Math.min(salary.predicted_count, Math.max(0, analyzed - disclosed));
  const missing = Math.max(0, analyzed - disclosed - predicted);
  const payTotal = Math.max(analyzed, 1);
  const recent30 = analyzed ? demand.pct_last_30d : 0;
  const last7 = Math.min(demand.posted_last_7d, demand.posted_last_30d);
  const last30 = Math.max(0, demand.posted_last_30d - last7);
  const older = Math.max(0, analyzed - demand.posted_last_30d);
  const maxRecency = Math.max(last7, last30, older, 1);
  const salaryRangeAvailable = salary.disclosed_count >= 4
    && salary.p25 !== null && salary.median !== null && salary.p75 !== null;
  const medianPosition = salaryRangeAvailable
    ? Math.max(0, Math.min(100, ((salary.median! - salary.p25!) / Math.max(salary.p75! - salary.p25!, 1)) * 100))
    : 50;
  const skills = useMemo(() => stats.skills.slice(0, 15), [stats.skills]);
  const employerList = useMemo(() => demand.top_employers.slice(0, 8), [demand.top_employers]);
  const recommendationSalary = brief.recommendations.recommended_salary_band;
  const formattedGeneratedAt = humanDate(brief.generated_at);
  const directional = analyzed > 0 && (analyzed <= 3 || brief.insights.every((item) => item.confidence === "Low"));

  useEffect(() => { headingRef.current?.focus(); }, []);

  const showEvidence = useCallback((title: string, ids: string[], trigger: HTMLElement | SVGPathElement) => {
    triggerRef.current = trigger;
    setDrawer({ title, ids });
  }, []);
  const closeEvidence = useCallback(() => setDrawer(null), []);

  useEffect(() => {
    if (wasOpen.current && !drawer) triggerRef.current?.focus();
    wasOpen.current = Boolean(drawer);
  }, [drawer]);

  const showSkillEvidence = useCallback((skill: SkillStat, trigger: HTMLElement | SVGPathElement) => {
    showEvidence(`Postings mentioning ${skill.skill} · ${skill.count}`, skill.posting_ids, trigger);
  }, [showEvidence]);

  const saveJson = () => downloadFile(
    `${brief.role.toLowerCase().replace(/[^a-z0-9]+/g, "-")}-market-brief.json`,
    JSON.stringify(brief, null, 2),
    "application/json",
  );
  const saveMarkdown = () => downloadFile(
    `${brief.role.toLowerCase().replace(/[^a-z0-9]+/g, "-")}-market-brief.md`,
    normalized.markdown ?? markdownFor(normalized),
    "text/markdown;charset=utf-8",
  );
  const downloadJsonUrl = normalized.download_json_url;
  const downloadMarkdownUrl = normalized.download_markdown_url;

  return (
    <motion.main className="brief-page" initial={{ opacity: 0, y: 8 }} animate={{ opacity: 1, y: 0 }} transition={{ duration: 0.3 }}>
      <header className="brief-header">
        <div>
          <p className="eyebrow">Talent market brief</p>
          <h1 ref={headingRef} tabIndex={-1}><bdi dir="auto">{brief.role}</bdi><span className="heading-divider"> / </span><bdi dir="auto">{brief.location}</bdi></h1>
          <p className="brief-meta mono">{analyzed} postings analysed <span>·</span> generated {formattedGeneratedAt}</p>
        </div>
        <div className="header-actions">
          {downloadJsonUrl
            ? <a className="button button-outline" href={downloadJsonUrl}><Download size={15} /> Download JSON</a>
            : <button type="button" className="button button-outline" onClick={saveJson}><Download size={15} /> Download JSON</button>}
          {downloadMarkdownUrl
            ? <a className="button button-outline" href={downloadMarkdownUrl}><Download size={15} /> Download Markdown</a>
            : <button type="button" className="button button-outline" onClick={saveMarkdown}><Download size={15} /> Download Markdown</button>}
          <button type="button" className="button button-primary" onClick={onNewSearch}>New search</button>
        </div>
      </header>

      {(normalized.replay || brief.run_notes.llm_unavailable || brief.llm_unavailable || brief.run_notes.fallback_used || brief.run_notes.broadening_steps_taken.length > 0) && (
        <div className="api-notices" aria-label="Run notices">
          {normalized.replay && <p role="status">Replay of a saved run, not a live search</p>}
          {(brief.run_notes.llm_unavailable || brief.llm_unavailable) && <p role="status">Narrative written without the AI model. All numbers are unchanged.</p>}
          {brief.run_notes.fallback_used && <p role="status">The backup AI model helped complete this run.</p>}
          {brief.run_notes.broadening_steps_taken.length > 0 && <p role="status">The search was broadened to gather enough relevant postings.</p>}
        </div>
      )}

      {analyzed === 0 && (
        <div className="data-notice" role="status">
          <strong>No postings to analyse.</strong> The run completed without relevant job listings, so market estimates and recommendations are unavailable.
        </div>
      )}
      {directional && (
        <div className="data-notice directional-notice" role="status">
          <strong>Directional only.</strong> This brief is based on very limited or low-confidence evidence; validate the market signals before acting on them.
        </div>
      )}

      <section className="summary-outlook" aria-labelledby="summary-heading">
        <div className="summary-copy">
          <p className="eyebrow" id="summary-heading">At a glance</p>
          <p>{brief.summary}</p>
        </div>
        <article className={`outlook-card outlook-${brief.hiring_outlook.rating.toLowerCase().replaceAll(" ", "-")}`}>
          <div className="outlook-title"><span>Hiring outlook</span><span className="outlook-mark" aria-hidden="true" /></div>
          <h2>{brief.hiring_outlook.rating}</h2>
          <div className="outlook-scale" role="img" aria-label={`Outlook: ${brief.hiring_outlook.rating}`}>
            {(["Favourable", "Competitive", "Hard to fill"] as const).map((rating) => (
              <span key={rating} className={rating === brief.hiring_outlook.rating ? "current" : ""} />
            ))}
          </div>
          <p>{brief.hiring_outlook.reason}</p>
        </article>
      </section>

      <section aria-label="Market indicators" className="kpi-grid">
        <GlareCard label="Relevant postings" value={<CountUp value={analyzed} format={(value) => new Intl.NumberFormat().format(value)} />} detail="Unique, relevant postings analysed" />
        <GlareCard
          label="Median salary"
          value={salary.median === null ? "Not available" : <CountUp value={salary.median} format={(value) => compactMoney(value, salary.currency)} />}
          detail={`${salary.currency} · per year`}
          confidence={salaryConfidence}
        />
        <GlareCard label="Pay disclosed" value={<CountUp value={salary.disclosed_share_pct} format={percent} />} detail={`${salary.disclosed_count} postings list employer pay`} confidence={salaryConfidence} />
        <GlareCard label="Posted in last 30 days" value={<CountUp value={recent30} format={percent} />} detail={`${demand.posted_last_30d} recent postings`} />
      </section>

      <section className="content-section skills-section" aria-labelledby="skills-heading">
        <div className="section-heading">
          <div><p className="eyebrow">What employers ask for</p><h2 id="skills-heading">Skills in demand</h2></div>
          <span className="section-count mono">Top {skills.length} · unique postings</span>
        </div>
        <div className="navy-panel skills-panel">
          {skills.length
            ? <Suspense fallback={<div className="chart-skeleton" role="status" aria-label="Loading skills chart">
                <span className="chart-skeleton-wheel" />
                <span className="chart-skeleton-bars"><i /><i /><i /><i /><i /><i /></span>
              </div>}>
                <SkillWheel skills={skills} onEvidence={showSkillEvidence} />
              </Suspense>
            : <p className="panel-empty">No skill data was available for this run.</p>}
        </div>
        <p className="caption">Each skill counted once per posting. Descriptions are partial snippets, so deeper skills may be undercounted.</p>
      </section>

      <section className="content-section" aria-labelledby="salary-heading">
        <div className="section-heading">
          <div><p className="eyebrow">Compensation signals</p><h2 id="salary-heading">Salary range</h2></div>
          <span className="section-count mono">{salary.currency} · annual</span>
        </div>
        <div className="salary-panel">
          {salary.used_predicted_fallback && (
            <p className="notice notice-amber"><span aria-hidden="true">●</span> Based on modelled estimates, directional only</p>
          )}
          {salaryRangeAvailable ? (
            <div className="range-chart" aria-label={`Disclosed annual salary range: ${compactMoney(salary.p25!, salary.currency)} to ${compactMoney(salary.p75!, salary.currency)}, median ${compactMoney(salary.median!, salary.currency)}`}>
              <div className="range-labels"><span>p25 <strong>{compactMoney(salary.p25!, salary.currency)}</strong></span><span>Median <strong>{compactMoney(salary.median!, salary.currency)}</strong></span><span>p75 <strong>{compactMoney(salary.p75!, salary.currency)}</strong></span></div>
              <div className="range-track"><span className="range-span" /><span className="range-median" style={{ left: `${medianPosition}%` }} /></div>
              <div className="range-foot mono"><span>Disclosed salary range</span><span>{salary.disclosed_count} postings</span></div>
            </div>
          ) : (
            <div className="range-empty">
              <CircleDollarSign size={20} />
              <p>Not enough disclosed pay to draw a range</p>
              <span>{salary.disclosed_count} disclosed {salary.disclosed_count === 1 ? "salary" : "salaries"} · four or more are needed for a stable comparison.</span>
            </div>
          )}
          <div className="pay-mix">
            <div className="pay-mix-heading"><h3>Pay information across postings</h3><span className="mono">{analyzed} total</span></div>
            <div className="pay-stack" role="img" aria-label={`${disclosed} disclosed, ${predicted} modelled estimates, ${missing} with no pay listed`}>
              <span className="pay-disclosed" style={{ width: `${(disclosed / payTotal) * 100}%` }} />
              <span className="pay-predicted" style={{ width: `${(predicted / payTotal) * 100}%` }} />
              <span className="pay-missing" style={{ width: `${(missing / payTotal) * 100}%` }} />
            </div>
            <div className="pay-legend">
              <span><i className="pay-disclosed" /> Disclosed <b>{disclosed}</b></span>
              <span><i className="pay-predicted" /> Modelled estimate <b>{predicted}</b></span>
              <span><i className="pay-missing" /> No pay listed <b>{missing}</b></span>
            </div>
          </div>
          {salary.outliers_flagged.length > 0 && <p className="outlier-note">{salary.outliers_flagged.length} salary {salary.outliers_flagged.length === 1 ? "outlier was" : "outliers were"} flagged and excluded from the range.</p>}
        </div>
      </section>

      <section className="content-section demand-layout" aria-labelledby="demand-heading">
        <div className="section-heading demand-title">
          <div><p className="eyebrow">Market activity</p><h2 id="demand-heading">Demand &amp; employers</h2></div>
        </div>
        <article className="demand-card recency-card">
          <h3>Posting recency</h3>
          <p className="muted">Relevant postings by age</p>
          <div className="recency-chart" role="img" aria-label={`${last7} in the last seven days, ${last30} in days 8 to 30, ${older} older than 30 days`}>
            {[
              { label: "Last 7 days", value: last7, className: "recency-seven" },
              { label: "8–30 days", value: last30, className: "recency-thirty" },
              { label: "Older", value: older, className: "recency-older" },
            ].map((item) => (
              <div className="recency-row" key={item.label}>
                <span>{item.label}</span>
                <div className="recency-track"><span className={item.className} style={{ width: `${(item.value / maxRecency) * 100}%` }} /></div>
                <b className="mono">{item.value}</b>
              </div>
            ))}
          </div>
        </article>
        <article className="demand-card employer-card">
          <h3>Most active employers</h3>
          <p className="muted">Select a row to inspect its postings</p>
          <ol className="employer-list">
            {employerList.map((employer, index) => {
              const maxCount = employerList[0]?.count || 1;
              return (
                <li key={`${employer.name}-${index}`}>
                  <button type="button" onClick={(event) => showEvidence(
                    `${employer.name} · ${employer.count} postings`,
                    employer.posting_ids,
                    event.currentTarget,
                  )}>
                    <span className="employer-rank">{String(index + 1).padStart(2, "0")}</span>
                    <span className="employer-name">{employer.name}<i style={{ width: `${(employer.count / maxCount) * 100}%` }} /></span>
                    <b className="mono">{employer.count}</b>
                  </button>
                </li>
              );
            })}
            {!employerList.length && <li className="empty-row">No employer counts available.</li>}
          </ol>
        </article>
        {demand.agency_share_pct !== null && demand.direct_employer_share_pct !== null && (
          <div className="agency-note">
            <div><span className="agency-dot agency-direct" />Direct employer <b>{percent(demand.direct_employer_share_pct)}</b></div>
            <div><span className="agency-dot agency-agency" />Agency <b>{percent(demand.agency_share_pct)}</b></div>
            <span className="caption">Agency vs direct employer · heuristic classification</span>
          </div>
        )}
      </section>

      <section className="content-section" aria-labelledby="insights-heading">
        <div className="section-heading">
          <div><p className="eyebrow">Evidence-led observations</p><h2 id="insights-heading">What stands out</h2></div>
          <span className="section-count mono">{brief.insights.length} insights</span>
        </div>
        <div className="insights-list">
          {brief.insights.map((insight, index) => (
            <InsightCard key={`${insight.category}-${index}`} insight={insight} onEvidence={showEvidence} />
          ))}
        </div>
      </section>

      <section className="content-section" aria-labelledby="recommendations-heading">
        <div className="navy-panel recommendations-panel">
          <div className="section-heading inverse-heading">
            <div><p className="eyebrow">Putting the signal to work</p><h2 id="recommendations-heading">Hiring recommendations</h2></div>
          </div>
          <div className="recommendation-grid">
            <div><span className="recommendation-label">Suggested title</span><h3>{brief.recommendations.suggested_job_title}</h3></div>
            <div><span className="recommendation-label">Recommended salary band</span><h3>{recommendationSalary.minimum === null || recommendationSalary.maximum === null ? "Not available" : <>{compactMoney(recommendationSalary.minimum, recommendationSalary.currency)} <span className="range-dash">—</span> {compactMoney(recommendationSalary.maximum, recommendationSalary.currency)}</>}</h3><p className="recommendation-detail">{recommendationSalary.rationale}</p></div>
            <div><span className="recommendation-label">Lead skills in the job description</span><div className="skill-pills">{brief.recommendations.top_skills_to_lead_jd.map((skill) => <span key={skill}>{skill}</span>)}</div></div>
            <div><span className="recommendation-label">Ad strategy</span><p className="ad-tip">{brief.recommendations.ad_strategy_tip}</p></div>
          </div>
        </div>
      </section>

      <section className="content-section run-notes-section">
        <details className="run-notes">
          <summary>
            <span><span className="eyebrow">Transparent by design</span><strong>Run notes &amp; assumptions</strong></span>
            <span className="run-notes-toggle">Show notes</span>
          </summary>
          <div className="run-notes-content">
            <div className="notes-grid">
              <div><h3>Clarification</h3><p><b>Questions</b>{brief.run_notes.questions_asked.length ? brief.run_notes.questions_asked.join(" · ") : "None asked"}</p><p><b>Answers</b>{brief.run_notes.answers_received.length ? brief.run_notes.answers_received.join(" · ") : "None provided"}</p></div>
              <div><h3>Collection</h3><p><b>Fetched</b>{brief.run_notes.raw_postings_fetched} postings</p><p><b>Analysed</b>{brief.run_notes.unique_relevant_postings_analyzed} relevant postings</p><p><b>Duplicates / irrelevant removed</b>{brief.run_notes.duplicates_removed} / {brief.run_notes.irrelevant_removed}</p></div>
              <div><h3>Search &amp; assumptions</h3><p><b>Plan edited</b>{brief.run_notes.plan_edited_by_user ? "Yes" : "No"}</p><p><b>Broadening</b>{brief.run_notes.broadening_steps_taken.join(" · ") || "None"}</p><p><b>Assumptions</b>{brief.run_notes.assumptions_and_caveats.join(" · ") || "None recorded"}</p></div>
              <div><h3>Model</h3><p><b>Used</b>{brief.run_notes.llm_model_used || "Not recorded"}</p><p><b>Fallback model</b>{brief.run_notes.fallback_used ? "Yes" : "No"}</p><p><b>Salary notes</b>{salary.notes.join(" · ") || "None recorded"}</p></div>
            </div>
          </div>
        </details>
      </section>

      <footer className="brief-footer">
        <span>Job data provided by <strong>Adzuna</strong></span>
        <span className="footer-motto">Python computes every number. The model only explains them.</span>
      </footer>

      <AnimatePresence>
        {drawer && (
          <motion.div
            key="evidence-drawer"
            initial={{ opacity: 0 }}
            animate={{ opacity: 1 }}
            exit={{ opacity: 0 }}
            transition={{ duration: 0.18 }}
          >
            <EvidenceDrawer
              open
              title={drawer.title}
              ids={drawer.ids}
              evidence={normalized.evidence}
              threadId={normalized.thread_id}
              onClose={closeEvidence}
            />
          </motion.div>
        )}
      </AnimatePresence>
      <span className="sr-only" aria-live="polite">{drawer ? `Evidence drawer opened: ${drawer.title}` : ""}</span>
    </motion.main>
  );
}
