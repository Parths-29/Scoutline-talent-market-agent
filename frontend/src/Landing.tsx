import { AnimatePresence, motion, useMotionTemplate } from "framer-motion";
import {
  ArrowUpRight,
  Check,
  CircleDollarSign,
  FileText,
  ShieldCheck,
  UserRound,
} from "lucide-react";
import { lazy, Suspense, useEffect, useMemo, useRef, useState } from "react";
import type { CSSProperties, FormEvent, KeyboardEvent, ReactNode } from "react";
import EvidenceDrawer from "./components/EvidenceDrawer";
import useCardTilt from "./components/useCardTilt";
import { analystMock } from "./mock";
import { normalizeBriefPayload } from "./types";
import type { SkillStat } from "./types";

const SkillWheel = lazy(() => import("./components/SkillWheel"));

interface LandingProps {
  onStart: (request: string) => void;
  mockEnabled: boolean;
}

function Reveal({ children, className = "" }: { children: ReactNode; className?: string }) {
  const ref = useRef<HTMLDivElement>(null);
  const [visible, setVisible] = useState(false);

  useEffect(() => {
    const element = ref.current;
    if (!element || !("IntersectionObserver" in window)) {
      setVisible(true);
      return;
    }
    const observer = new IntersectionObserver(([entry]) => {
      if (entry.isIntersecting) {
        setVisible(true);
        observer.disconnect();
      }
    }, { threshold: 0.12 });
    observer.observe(element);
    return () => observer.disconnect();
  }, []);

  return <div ref={ref} className={`reveal ${visible ? "is-visible" : ""} ${className}`}>{children}</div>;
}

function Eyebrow({ children }: { children: ReactNode }) {
  return <p className="eyebrow">{children}</p>;
}

function RequestForm({ onStart, inputId }: { onStart: (request: string) => void; inputId: string }) {
  const [request, setRequest] = useState("");
  const [currency, setCurrency] = useState("INR");
  const [seniority, setSeniority] = useState("Any");
  const [workMode, setWorkMode] = useState("Any");
  const [optionsOpen, setOptionsOpen] = useState(false);

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const trimmed = request.trim();
    if (!trimmed) return;
    const extras = [
      seniority !== "Any" ? `${seniority} seniority` : "",
      workMode !== "Any" ? `${workMode} work` : "",
      `currency ${currency}`,
    ].filter(Boolean);
    onStart([trimmed, ...extras].join(", "));
  }

  function handleKeyDown(event: KeyboardEvent<HTMLTextAreaElement>) {
    if (event.key === "Enter" && !event.shiftKey) {
      event.preventDefault();
      event.currentTarget.form?.requestSubmit();
    }
  }

  return (
    <form className="landing-request-form" onSubmit={submit}>
      <label className="sr-only" htmlFor={inputId}>Role and location</label>
      <textarea
        id={inputId}
        rows={2}
        placeholder="e.g. Data Analyst, Bangalore"
        value={request}
        onChange={(event) => setRequest(event.target.value)}
        onKeyDown={handleKeyDown}
      />
      <div className="landing-form-actions">
        <button type="button" className="landing-options" aria-expanded={optionsOpen} onClick={() => setOptionsOpen((open) => !open)}>
          Options <span aria-hidden="true">{optionsOpen ? "−" : "+"}</span>
        </button>
        <button type="submit" className="landing-submit" disabled={!request.trim()}>
          Scout this market <ArrowUpRight size={17} aria-hidden="true" />
        </button>
      </div>
      <AnimatePresence initial={false}>
        {optionsOpen && (
          <motion.div className="landing-options-grid" initial={{ height: 0, opacity: 0 }} animate={{ height: "auto", opacity: 1 }} exit={{ height: 0, opacity: 0 }}>
            <label>Currency<select value={currency} onChange={(event) => setCurrency(event.target.value)}><option>USD</option><option>INR</option><option>GBP</option><option>EUR</option><option>CAD</option></select></label>
            <label>Seniority<select value={seniority} onChange={(event) => setSeniority(event.target.value)}><option>Any</option><option>Entry</option><option>Mid</option><option>Senior</option><option>Lead</option></select></label>
            <label>Work arrangement<select value={workMode} onChange={(event) => setWorkMode(event.target.value)}><option>Any</option><option>On-site</option><option>Remote</option><option>Hybrid</option></select></label>
          </motion.div>
        )}
      </AnimatePresence>
    </form>
  );
}

function ExampleChips({ onStart, dark = false }: { onStart: (request: string) => void; dark?: boolean }) {
  return (
    <div className={`example-chips ${dark ? "on-dark" : ""}`} aria-label="Example requests">
      <button type="button" onClick={() => onStart("Data Analyst, Bangalore, currency INR")}>Data Analyst, Bangalore</button>
      <button type="button" onClick={() => onStart("Engineer, Texas, currency USD")}>Engineer, Texas</button>
    </div>
  );
}

function HowMock({ step }: { step: number }) {
  if (step === 0) {
    return (
      <div className="mini-screen composer-screen">
        <div className="mini-screen-top"><span className="screen-label">NEW MARKET REQUEST</span><span className="screen-step mono">01 / INTAKE</span></div>
        <label className="mini-field-label" htmlFor="sample-role">Role and location</label>
        <textarea id="sample-role" className="mini-request-input" readOnly value="Data Analyst, Bangalore" />
        <div className="mini-examples"><span>Data Analyst, Bangalore</span><span>Engineer, Texas</span></div>
        <div className="mini-screen-rule" />
        <div className="mini-form-options"><span>Currency <b>INR</b></span><span>Seniority <b>Any</b></span><span>Work mode <b>Remote or on-site</b></span></div>
        <div className="mini-compose-footer"><span>Nothing starts until you approve the search plan.</span><span className="mini-approve">Review search plan <ArrowUpRight size={15} /></span></div>
      </div>
    );
  }
  if (step === 1) {
    return (
      <div className="mini-screen">
        <div className="mini-screen-top"><span className="screen-label">A QUICK CLARIFICATION</span><span className="you-decide"><UserRound size={13} /> You decide</span></div>
        <h3>Engineer, Texas</h3>
        <div className="mini-question"><span>01</span><div><b>Which kind of engineer?</b><div className="mini-chips"><i>Software</i><i>Civil</i><i>Mechanical</i></div></div></div>
        <div className="mini-question"><span>02</span><div><b>Texas: the whole state or a city?</b><div className="mini-chips"><i>Austin area <Check size={12} /></i><i>Whole state</i></div></div></div>
        <p className="mini-footnote">Your run waits here until you answer.</p>
      </div>
    );
  }
  if (step === 2) {
    return (
      <div className="mini-screen">
        <div className="mini-screen-top"><span className="screen-label">SEARCH PLAN</span><span className="you-decide"><UserRound size={13} /> You decide</span></div>
        <h3>Review the search before it starts.</h3>
        <p className="mini-field-label">TITLE VARIANTS</p>
        <div className="mini-chips"><i>Software Engineer</i><i>Application Engineer</i><i>Backend Engineer</i></div>
        <p className="mini-field-label">EXCLUDE</p>
        <div className="mini-chips"><i>Internship <b>×</b></i><i>Director <b>×</b></i></div>
        <div className="mini-plan-meta"><span>Last 30 days</span><span>Target 100 postings</span></div>
        <button type="button" className="mini-approve">Approve and search <ArrowUpRight size={15} /></button>
      </div>
    );
  }
  if (step === 3) {
    const metrics = [
      ["Fetched", "142", "Raw Adzuna postings"],
      ["Duplicates removed", "19", "Repeated listings"],
      ["Off-topic dropped", "31", "Outside role or market"],
      ["Analysed", "92", "Unique relevant postings"],
    ];
    return (
      <div className="mini-screen">
        <div className="mini-screen-top"><span className="screen-label">POSTINGS · CLEANUP</span><span className="screen-complete"><span /> In progress</span></div>
        <h3>Turning listings into a clean market sample.</h3>
        <div className="mini-progress-list">{metrics.map(([label, count, note]) => <div key={label}><span><b>{label}</b><small>{note}</small></span><strong>{count}</strong></div>)}</div>
        <div className="mini-conversion"><span>Pay units</span><ArrowUpRight size={13} /><b>Converted to one currency and period</b></div>
      </div>
    );
  }
  return (
    <div className="mini-screen brief-screen">
      <div className="mini-screen-top"><span className="screen-label">TALENT MARKET BRIEF</span><span className="outlook-pill">Favourable</span></div>
      <div className="mini-kpis"><div><small>Relevant</small><b>96</b></div><div><small>Median pay</small><b>12.5 LPA</b></div><div><small>Recent</small><b>69.8%</b></div></div>
      <div className="mini-insight"><span className="confidence-badge medium">Medium</span><p>Disclosed annual compensation clusters around the market median.</p></div>
      <div className="mini-skill-bars"><span>SKILLS IN DEMAND</span>{[["SQL", 76], ["Python", 64], ["Tableau", 52]].map(([label, width]) => <div key={label}><b>{label}</b><i><em style={{ width: `${width}%` }} /></i></div>)}</div>
      <button type="button" className="mini-evidence-link">View evidence <ArrowUpRight size={13} /></button>
    </div>
  );
}

const howSteps = [
  { title: "You describe the role.", detail: "Share the job title, location, and the limits that matter." },
  { title: "Scoutline asks only what it needs.", detail: "If role or market is ambiguous, it pauses and asks a focused question." },
  { title: "You approve the search plan.", detail: "Review and edit the titles, exclusions, location, and search limits." },
  { title: "It gathers and cleans real postings.", detail: "Duplicates and off-topic listings are removed; pay is normalised." },
  { title: "You get a brief with evidence.", detail: "Every insight links back to the postings behind it." },
];

function HowSection() {
  const [active, setActive] = useState(0);
  const stepsRef = useRef<HTMLOListElement>(null);
  const progress = `${((active + 1) / howSteps.length) * 100}%`;

  useEffect(() => {
    const root = stepsRef.current;
    if (!root || !("IntersectionObserver" in window)) return;
    const elements = Array.from(root.querySelectorAll<HTMLElement>("[data-how-step]"));
    const observer = new IntersectionObserver((entries) => {
      const current = entries.filter((entry) => entry.isIntersecting).sort((a, b) => b.intersectionRatio - a.intersectionRatio)[0];
      if (current) setActive(Number((current.target as HTMLElement).dataset.howStep));
    }, { rootMargin: "-30% 0px -45%", threshold: [0.2, 0.5] });
    elements.forEach((element) => observer.observe(element));
    return () => observer.disconnect();
  }, []);

  return (
    <section className="landing-section how-section" id="how" aria-labelledby="how-heading">
      <div className="landing-container">
        <Reveal className="section-intro"><Eyebrow>How it works</Eyebrow><h2 id="how-heading">You stay with the search, not outside it.</h2><p>Five clear steps. Two places where we wait for you.</p></Reveal>
        <div className="how-layout">
          <ol className="how-timeline" ref={stepsRef} style={{ "--step-progress": progress } as React.CSSProperties}>
            {howSteps.map((step, index) => (
              <li key={step.title} data-how-step={index} className={active === index ? "is-active" : ""}>
                <span className="how-number mono">0{index + 1}</span>
                <div className="how-copy">
                  {(index === 1 || index === 2) && <span className="you-decide"><UserRound size={13} /> You decide</span>}
                  <button type="button" onClick={() => {
                    setActive(index);
                    document.querySelector(`[data-how-step="${index}"]`)?.scrollIntoView({ behavior: "smooth", block: "center" });
                  }}>{step.title}</button>
                  <p>{step.detail}</p>
                </div>
                <div className="how-mobile-window"><HowMock step={index} /></div>
              </li>
            ))}
          </ol>
          <div className="how-sticky-window" aria-live="polite">
            <AnimatePresence mode="wait">
              <motion.div key={active} className="how-window-content" initial={{ opacity: 0, y: 8 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0, y: -8 }} transition={{ duration: 0.2 }}>
                <HowMock step={active} />
              </motion.div>
            </AnimatePresence>
          </div>
        </div>
      </div>
    </section>
  );
}

function LandingContent({ onStart, mockEnabled }: LandingProps) {
  const payload = useMemo(() => normalizeBriefPayload(analystMock), []);
  const ledgerTilt = useCardTilt();
  const ledgerBackground = useMotionTemplate`${ledgerTilt.glare}, linear-gradient(180deg,var(--navy-900),var(--navy-950))`;
  const stats = payload.stats;
  const evidence = payload.evidence ?? {};
  const rows = stats.salary.supporting_ids.slice(0, 5).map((uid) => evidence[uid]).filter(Boolean);
  const [drawerSkill, setDrawerSkill] = useState<SkillStat | null>(null);
  const salary = stats.salary;
  const disclosed = Math.min(salary.disclosed_count, stats.demand.total_relevant);
  const predicted = Math.min(salary.predicted_count, stats.demand.total_relevant - disclosed);
  const missing = Math.max(0, stats.demand.total_relevant - disclosed - predicted);
  const total = Math.max(stats.demand.total_relevant, 1);
  const salaryMin = salary.p25 ?? salary.median ?? 0;
  const salaryMax = salary.p75 ?? salary.median ?? 0;
  const skills = stats.skills;

  return (
    <motion.main className="landing-page" initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0, y: -8 }}>
      <section className="landing-hero" aria-labelledby="landing-heading">
        <div className="landing-container hero-grid">
          <div className="hero-copy">
            <Eyebrow>A calmer way to understand a hiring market</Eyebrow>
            <h1 id="landing-heading">A hiring market scout that shows its <span className="receipts-accent">receipts<svg viewBox="0 0 180 12" aria-hidden="true"><path d="M4 8 C48 3, 118 12, 176 5" /></svg></span>.</h1>
            <p className="hero-subtitle">Tell us who you’re hiring and where. Scoutline reads real job postings and shows you the evidence behind every number.</p>
            <RequestForm onStart={onStart} inputId="hero-market-request" />
            <ExampleChips onStart={onStart} />
          </div>
          <motion.aside
            className="receipt-ledger"
            aria-label="Example evidence ledger"
            onMouseMove={ledgerTilt.onMouseMove}
            onMouseLeave={ledgerTilt.onMouseLeave}
            style={{
              ...ledgerTilt.style,
              backgroundImage: ledgerTilt.reducedMotion ? undefined : ledgerBackground,
            }}
          >
            <div className="ledger-heading"><span>EVIDENCE LEDGER</span><span className="ledger-check" aria-label="Evidence checked"><Check size={14} /></span></div>
            <div className="ledger-stat"><p>Median pay · annual</p><strong>{salary.median === null ? "Not available" : `${(salary.median / 100_000).toFixed(1)} LPA`}</strong><div className="ledger-range"><span className="ledger-track"><i style={{ left: "48%" }} /></span><div><span>{(salaryMin / 100_000).toFixed(1)} LPA</span><span>{(salaryMax / 100_000).toFixed(1)} LPA</span></div></div></div>
            <div className="ledger-connector">{rows.map((posting, index) => <article className="ledger-row" key={posting.uid} style={{ "--row-index": index } as CSSProperties}><span className="ledger-row-check"><Check size={12} /></span><div><strong>{posting.title}</strong><p><span>{posting.company}</span><i /><b>{posting.uid}</b></p></div></article>)}</div>
            <div className="ledger-bottom"><span className="confidence-badge medium">Medium</span><span className="mono">{salary.disclosed_count} disclosed postings</span><ArrowUpRight size={16} /></div>
          </motion.aside>
        </div>
      </section>

      <section className="principles-strip" aria-label="Scoutline principles">
        <div className="landing-container principles-grid">
          <div className="principle"><span><CircleDollarSign /></span><p>Python computes every number.</p></div>
          <div className="principle"><span><ShieldCheck /></span><p>The model only explains them.</p></div>
          <div className="principle"><span><UserRound /></span><p>You approve every search.</p></div>
        </div>
      </section>

      <HowSection />

      <section className="landing-section receipts-section" id="receipts" aria-labelledby="receipts-heading">
        <div className="landing-container">
          <Reveal className="section-intro"><Eyebrow>The receipts</Eyebrow><h2 id="receipts-heading">Every number has a way back to its source.</h2><p>Explore a real sample brief. Select a skill to inspect the postings behind it.</p></Reveal>
          <Reveal className="proof-window">
            <div className="proof-window-heading"><span className="screen-label">BENGALURU · DATA ANALYST</span><span className="outlook-pill">Favourable outlook</span></div>
            <div className="proof-layout">
              <div className="proof-skills"><div className="proof-column-title"><span>SKILLS MENTIONED IN POSTINGS</span><span className="mono">{stats.demand.total_relevant} postings</span></div><Suspense fallback={<div className="chart-skeleton"><span /></div>}><SkillWheel skills={skills} onEvidence={(skill) => setDrawerSkill(skill)} /></Suspense></div>
              <div className="proof-market">
                <div className="proof-salary"><p className="screen-label">DISCLOSED ANNUAL SALARY</p><strong>{(salaryMin / 100_000).toFixed(1)}–{(salaryMax / 100_000).toFixed(1)} <small>LPA</small></strong><div className="proof-range"><span /><i /></div><div className="proof-range-labels"><span>p25 {(salaryMin / 100_000).toFixed(1)}</span><span>Median {((salary.median ?? 0) / 100_000).toFixed(1)}</span><span>p75 {(salaryMax / 100_000).toFixed(1)}</span></div><p className="proof-pay-count">{salary.disclosed_count} employer-disclosed salaries</p></div>
                <div className="proof-receipts"><p className="screen-label">SOURCE POSTINGS</p>{rows.map((posting) => <div className="proof-row" key={posting.uid}><Check size={14} /><span><b>{posting.title}</b><small>{posting.company}</small></span><code>{posting.uid}</code><ArrowUpRight size={13} /></div>)}</div>
                <p className="proof-hint">Click a skill to see the postings.</p>
              </div>
            </div>
          </Reveal>
        </div>
      </section>

      <section className="landing-section bento-section" aria-labelledby="bento-heading">
        <div className="landing-container">
          <Reveal className="section-intro"><Eyebrow>What you get</Eyebrow><h2 id="bento-heading">A useful brief, not another dashboard.</h2></Reveal>
          <div className="brief-bento">
            <article className="bento-card summary-card"><span className="bento-label mono">01 · SUMMARY</span><h3>Market at a glance</h3><p>Bengaluru has an active market for data analysts, with SQL and Python appearing often across postings.</p><div className="summary-lines"><i /><i /><i /></div></article>
            <article className="bento-card insights-card"><span className="bento-label mono">02 · INSIGHTS</span><h3>Signals with confidence</h3><div className="insight-rule"><span className="confidence-badge high">High</span><p>Broad, consistent evidence</p></div><div className="insight-rule"><span className="confidence-badge medium">Medium</span><p>Useful signal with limits</p></div><div className="insight-rule"><span className="confidence-badge low">Low</span><p>Small or incomplete sample</p></div></article>
            <article className="bento-card recommendations-card"><span className="bento-label mono">03 · RECOMMENDATIONS</span><h3>Ready to shape the role</h3><div className="recommendation-mini"><b>Data Analyst</b><strong>10–16 LPA</strong><span>SQL · Python · Tableau</span></div></article>
            <article className="bento-card outlook-card"><span className="bento-label mono">04 · HIRING OUTLOOK</span><h3>One clear label</h3><div className="outlook-scale"><span className="selected">Favourable</span><span>Competitive</span><span>Hard to fill</span></div><p>One label, supported by a one-line reason.</p></article>
            <article className="bento-card notes-card"><span className="bento-label mono">05 · RUN NOTES</span><h3>What happened, recorded</h3><ul><li><span>Postings analysed</span><b>{stats.demand.total_relevant}</b></li><li><span>Employer pay disclosed</span><b>{salary.disclosed_count}</b></li><li><span>Duplicate records removed</span><b>{payload.brief.run_notes.duplicates_removed}</b></li></ul></article>
          </div>
        </div>
      </section>

      <section className="landing-section honest-section" aria-labelledby="honest-heading">
        <div className="landing-container honest-grid">
          <Reveal className="honest-copy"><Eyebrow>Honest by design</Eyebrow><h2 id="honest-heading">The limits matter as much as the numbers.</h2><p>Job-board data is useful, not complete. Scoutline names the gaps so you can judge what the brief can support.</p><ul className="honest-points"><li><FileText size={17} /><span>Job snippets are partial.</span></li><li><CircleDollarSign size={17} /><span>Many markets do not disclose pay.</span></li><li><ShieldCheck size={17} /><span>Modelled pay stays separate from real pay.</span></li></ul></Reveal>
          <Reveal className="confidence-panel"><h3>How confidence is decided</h3><div className="threshold-row"><div><span className="confidence-badge high">High</span><p>40+ postings and 15+ disclosed salaries</p></div><i><b style={{ width: "100%" }} /></i></div><div className="threshold-row"><div><span className="confidence-badge medium">Medium</span><p>15–39 postings or 5–14 disclosed salaries</p></div><i><b style={{ width: "66%" }} /></i></div><div className="threshold-row"><div><span className="confidence-badge low">Low</span><p>Under 15 postings or under 5 disclosed salaries</p></div><i><b style={{ width: "34%" }} /></i></div><div className="pay-mix-mini"><span className="screen-label">PAY DATA IN THIS SAMPLE</span><div className="pay-stack"><i style={{ width: `${(disclosed / total) * 100}%` }} /><i style={{ width: `${(predicted / total) * 100}%` }} /><i style={{ width: `${(missing / total) * 100}%` }} /></div><div><span><i className="disclosed-key" />Disclosed</span><span><i className="modelled-key" />Modelled estimate</span><span><i className="missing-key" />No pay listed</span></div></div></Reveal>
        </div>
      </section>

      <section className="landing-section final-cta" aria-labelledby="cta-heading">
        <div className="landing-container"><Reveal className="cta-window"><div><Eyebrow>Start with the role</Eyebrow><h2 id="cta-heading">Try it on a real role.</h2><p>We’ll help you turn the market into a brief you can inspect.</p></div><div className="cta-form"><RequestForm onStart={onStart} inputId="cta-market-request" /><ExampleChips onStart={onStart} dark /></div></Reveal></div>
      </section>

      <footer className="landing-footer"><div className="landing-container"><span>Job data provided by <strong>Adzuna</strong></span><nav aria-label="Footer"><a href="#how">How it works</a><a href="#receipts">The receipts</a><a href="#fonts">Font preview</a></nav>{mockEnabled && import.meta.env.DEV && <span className="mock-tag">Mock data</span>}</div></footer>
      <AnimatePresence>{drawerSkill && <EvidenceDrawer open title={`Postings mentioning ${drawerSkill.skill} · ${drawerSkill.count}`} ids={drawerSkill.posting_ids} evidence={evidence} threadId={payload.thread_id} onClose={() => setDrawerSkill(null)} />}</AnimatePresence>
    </motion.main>
  );
}

export default LandingContent;
