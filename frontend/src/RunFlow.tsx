import { AnimatePresence, motion } from "framer-motion";
import {
  Check,
  Circle,
  ClipboardCheck,
  LoaderCircle,
  UserRound,
  X,
} from "lucide-react";
import { useEffect, useRef, useState } from "react";
import type { FormEvent } from "react";
import Landing from "./Landing";
import { getStepStatuses } from "./useRun";
import type { RunSnapshot, SearchPlanDraft } from "./useRun";

interface RunFlowProps {
  run: RunSnapshot;
  mockEnabled: boolean;
  onStart: (request: string) => void;
  onClarify: (answers: string[]) => void;
  onSkipClarify: () => void;
  onUpdatePlan: (plan: SearchPlanDraft) => void;
  onApprove: (plan?: SearchPlanDraft) => void;
  onCancel: () => void;
  onRetry: () => void;
}

function StartView({ onStart, mockEnabled }: Pick<RunFlowProps, "onStart" | "mockEnabled">) {
  return <Landing onStart={onStart} mockEnabled={mockEnabled} />;
}

function Stepper({ run }: { run: RunSnapshot }) {
  const steps = getStepStatuses(run);
  return (
    <ol className="run-stepper" aria-label="Search progress">
      {steps.map(({ label, status, detail }, index) => {
        const human = label === "Clarity check" || label === "Your approval" || index === 1 || index === 3;
        return (
          <li className={`step step-${status} ${human ? "step-human" : ""}`} key={label} aria-current={status === "running" || status === "needs-you" ? "step" : undefined}>
            <span className="step-icon">
              {human ? <UserRound size={15} /> : status === "done" || status === "skipped" ? <Check size={15} /> : status === "running" ? <LoaderCircle size={15} /> : status === "failed" ? <X size={15} /> : <Circle size={10} />}
            </span>
            <span className="step-copy"><span className="step-name">{label}</span>{detail && <span className="step-detail">{detail}</span>}</span>
            <span className="sr-only">{status === "needs-you" ? "Waiting for your input" : status}</span>
          </li>
        );
      })}
    </ol>
  );
}

function RunningView({ run, onCancel }: Pick<RunFlowProps, "run" | "onCancel">) {
  const headingRef = useRef<HTMLHeadingElement>(null);
  const [elapsed, setElapsed] = useState(0);
  useEffect(() => { headingRef.current?.focus(); }, []);
  useEffect(() => {
    const started = Date.now();
    const timer = window.setInterval(() => setElapsed(Math.floor((Date.now() - started) / 1000)), 1000);
    return () => window.clearInterval(timer);
  }, [run.threadId]);
  const activeStep = run.progress.find((step) => step.status === "running");
  return (
    <motion.main className="flow-page" initial={{ opacity: 0, y: 8 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0 }}>
      <p className="eyebrow">Your market scout</p>
      <h1 ref={headingRef} tabIndex={-1} className="flow-title">Following the evidence.</h1>
      <p className="flow-request">“{run.request}”</p>
      <div className="flow-panel">
        <Stepper run={run} />
        <div className="progress-details" aria-live="polite">
          <span className="progress-indicator"><i /></span>
          <p>{run.activity || "Preparing the research workflow."}</p>
          <span className="progress-elapsed">{elapsed < 20 ? "Checking the market" : `Still working · ${Math.floor(elapsed / 60)}:${String(elapsed % 60).padStart(2, "0")} elapsed`}</span>
          {activeStep?.detail && <span className="inline-notice">{activeStep.detail}</span>}
        </div>
      </div>
      <button type="button" className="button button-outline" onClick={onCancel}>Cancel / start over</button>
    </motion.main>
  );
}

function ClarifyView({ run, onClarify, onSkipClarify }: Pick<RunFlowProps, "run" | "onClarify" | "onSkipClarify">) {
  const headingRef = useRef<HTMLHeadingElement>(null);
  const [answers, setAnswers] = useState<string[]>(run.questions.map(() => ""));

  useEffect(() => {
    setAnswers(run.questions.map(() => ""));
    headingRef.current?.focus();
  }, [run.questions]);

  function quickReplies(question: string) {
    const choices = question.match(/\(([^)]+)\)/)?.[1];
    return choices ? choices.split(/\s*\/\s*|\s+or\s+/i).map((choice) => choice.trim()).filter(Boolean) : [];
  }

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (answers.length === run.questions.length && answers.every((answer) => answer.trim())) {
      onClarify(answers.map((answer) => answer.trim()));
    }
  }

  return (
    <motion.main className="flow-page pause-page" initial={{ opacity: 0, x: 16 }} animate={{ opacity: 1, x: 0 }} exit={{ opacity: 0, x: -12 }}>
      <div className="pause-panel">
        <div className="pause-symbol"><UserRound size={18} /></div>
        <p className="eyebrow">A human check-in · your run is checkpointed</p>
        <h1 ref={headingRef} tabIndex={-1}>A quick question before I search</h1>
        <p className="pause-intro">A little context can help make the results more useful. You can leave this open and come back; your run is safely paused.</p>
        <form onSubmit={submit}>
          {run.questions.map((question, index) => (
            <div className="clarify-question" key={`${index}-${question}`}>
              <label htmlFor={`answer-${index}`}>{question}</label>
              {quickReplies(question).length > 0 && (
                <div className="reply-chips">
                  {quickReplies(question).map((choice) => (
                    <button type="button" key={choice} onClick={() => setAnswers((current) => current.map((answer, answerIndex) => answerIndex === index ? choice : answer))}>{choice}</button>
                  ))}
                </div>
              )}
              <input
                id={`answer-${index}`}
                value={answers[index] ?? ""}
                onChange={(event) => setAnswers((current) => current.map((answer, answerIndex) => answerIndex === index ? event.target.value : answer))}
                placeholder="Your answer"
                required
              />
            </div>
          ))}
          <div className="pause-actions">
            <button type="submit" className="button button-primary" disabled={answers.length !== run.questions.length || answers.some((answer) => !answer.trim())}>Continue with answers <span aria-hidden="true">→</span></button>
            <button type="button" className="text-button" onClick={onSkipClarify}>Skip, use your best guess</button>
          </div>
        </form>
      </div>
      <Stepper run={run} />
    </motion.main>
  );
}

function PlanView({
  run,
  onUpdatePlan,
  onApprove,
}: Pick<RunFlowProps, "run" | "onUpdatePlan" | "onApprove">) {
  const headingRef = useRef<HTMLHeadingElement>(null);
  const [titleInput, setTitleInput] = useState("");
  const [excludeInput, setExcludeInput] = useState("");
  const plan = run.plan;
  const valid = Boolean(plan && plan.title_variants.length >= 2 && plan.title_variants.length <= 4 && plan.location.trim());

  useEffect(() => { headingRef.current?.focus(); }, []);
  if (!plan) return null;

  function change<K extends keyof SearchPlanDraft>(key: K, value: SearchPlanDraft[K]) {
    if (!plan) return;
    onUpdatePlan(Object.assign({}, plan, { [key]: value }));
  }

  function addChip(key: "title_variants" | "exclude_terms", value: string) {
    if (!plan) return false;
    const cleaned = value.trim();
    const list = plan[key];
    if (!cleaned || list.some((item) => item.toLowerCase() === cleaned.toLowerCase())) return false;
    if (key === "title_variants" && list.length >= 4) return false;
    change(key, [...list, cleaned]);
    return true;
  }

  return (
    <motion.main className="flow-page plan-page" initial={{ opacity: 0, y: 12 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0 }}>
      <div className="plan-intro">
        <div className="pause-symbol"><ClipboardCheck size={18} /></div>
        <p className="eyebrow">Your approval · nothing is fetched until you say so</p>
        <h1 ref={headingRef} tabIndex={-1}>A search plan, shaped around your request.</h1>
        <p>Review the terms below. You can make edits now; we’ll wait for your approval before searching.</p>
      </div>
      <div className="plan-card">
        <div className="plan-field full-field">
          <label>Title variants <span>{plan.title_variants.length} / 4 · at least two</span></label>
          <div className="editable-chips">
            {plan.title_variants.map((title) => (
              <span className="editable-chip" key={title}>{title}<button type="button" aria-label={`Remove ${title}`} disabled={plan.title_variants.length <= 2} onClick={() => change("title_variants", plan.title_variants.filter((item) => item !== title))}>×</button></span>
            ))}
            <input
              aria-label="Add a title variant"
              placeholder="Add a title and press Enter"
              value={titleInput}
              onChange={(event) => setTitleInput(event.target.value)}
              onKeyDown={(event) => {
                if (event.key === "Enter") {
                  event.preventDefault();
                  if (addChip("title_variants", titleInput)) setTitleInput("");
                }
              }}
            />
          </div>
        </div>
        <div className="plan-field">
          <label htmlFor="plan-location">Location</label>
          <input id="plan-location" value={plan.location} onChange={(event) => change("location", event.target.value)} />
        </div>
        <div className="plan-field">
          <label htmlFor="plan-country">Country code</label>
          <input id="plan-country" maxLength={2} value={plan.country_code} onChange={(event) => change("country_code", event.target.value.toUpperCase())} />
        </div>
        <div className="plan-field">
          <label htmlFor="plan-seniority">Seniority</label>
          <select id="plan-seniority" value={plan.seniority} onChange={(event) => change("seniority", event.target.value)}>
            <option value="Any">Any</option><option value="entry-level">Entry level</option><option value="mid-level">Mid level</option><option value="senior">Senior</option><option value="lead">Lead</option>
          </select>
        </div>
        <div className="plan-field">
          <label htmlFor="plan-workmode">Work arrangement</label>
          <select id="plan-workmode" value={plan.work_mode} onChange={(event) => change("work_mode", event.target.value as SearchPlanDraft["work_mode"])}>
            <option value="unknown">Not specified</option><option value="any">Any</option><option value="on-site">On-site</option><option value="remote">Remote</option><option value="hybrid">Hybrid</option>
          </select>
        </div>
        <div className="plan-field range-field">
          <label htmlFor="plan-age">Posting age <span>{plan.max_age_days} days</span></label>
          <input id="plan-age" type="range" min="7" max="90" step="1" value={plan.max_age_days} onChange={(event) => change("max_age_days", Number(event.target.value))} />
        </div>
        <div className="plan-field">
          <label htmlFor="plan-target">Target postings</label>
          <input id="plan-target" type="number" min="1" max="500" value={plan.target_postings} onChange={(event) => change("target_postings", Number(event.target.value))} />
        </div>
        <div className="plan-field full-field">
          <label>Exclusion terms</label>
          <div className="editable-chips">
            {plan.exclude_terms.map((term) => (
              <span className="editable-chip" key={term}>{term}<button type="button" aria-label={`Remove exclusion ${term}`} onClick={() => change("exclude_terms", plan.exclude_terms.filter((item) => item !== term))}>×</button></span>
            ))}
            <input
              aria-label="Add exclusion term"
              placeholder="Add a term and press Enter"
              value={excludeInput}
              onChange={(event) => setExcludeInput(event.target.value)}
              onKeyDown={(event) => {
                if (event.key === "Enter") {
                  event.preventDefault();
                  if (addChip("exclude_terms", excludeInput)) setExcludeInput("");
                }
              }}
            />
          </div>
        </div>
        <p className="plan-rationale">“{plan.rationale}”</p>
        <p className="plan-validation" aria-live="polite">{plan.title_variants.length < 2 ? "Add at least two title variants." : plan.title_variants.length > 4 ? "Use no more than four title variants." : !plan.location.trim() ? "Enter a location to continue." : ""}</p>
        <div className="plan-actions">
          <button type="button" className="button button-outline" disabled={!valid} onClick={() => onApprove()}>Approve and search <span aria-hidden="true">→</span></button>
          <button type="button" className="button button-primary" disabled={!valid || !run.planEdited} onClick={() => onApprove(plan)}>Approve with my edits <span aria-hidden="true">→</span></button>
        </div>
      </div>
      <Stepper run={run} />
    </motion.main>
  );
}

function ErrorView({ run, onRetry, onCancel }: Pick<RunFlowProps, "run" | "onRetry" | "onCancel">) {
  const headingRef = useRef<HTMLHeadingElement>(null);
  useEffect(() => { headingRef.current?.focus(); }, []);
  return (
    <motion.main className="flow-page error-page" initial={{ opacity: 0 }} animate={{ opacity: 1 }}>
      <div className="error-mark">!</div>
      <p className="eyebrow">The scout hit a snag</p>
      <h1 ref={headingRef} tabIndex={-1}>We couldn’t finish this search.</h1>
        <p>{run.retryable ? "The AI model is busy. Your search results are saved." : "Your request is still here. Start over with a new market or review the details below."}</p>
      <details className="error-details"><summary>Details</summary><p>{run.error}</p></details>
      <div className="error-actions">
        {run.retryable && <button type="button" className="button button-primary" onClick={onRetry}>Retry saved run</button>}
        <button type="button" className="button button-outline" onClick={onCancel}>Start over</button>
      </div>
    </motion.main>
  );
}

export default function RunFlow(props: RunFlowProps) {
  return (
    <div className="flow-shell">
      {props.run.replay && <p className="replay-notice" role="status">Replay of a saved run, not a live search</p>}
      <AnimatePresence mode="wait">
        {props.run.stage === "start" && <StartView key="start" onStart={props.onStart} mockEnabled={props.mockEnabled} />}
        {props.run.stage === "running" && <RunningView key="running" run={props.run} onCancel={props.onCancel} />}
        {props.run.stage === "paused-clarify" && <ClarifyView key="clarify" run={props.run} onClarify={props.onClarify} onSkipClarify={props.onSkipClarify} />}
        {props.run.stage === "paused-plan" && <PlanView key="plan" run={props.run} onUpdatePlan={props.onUpdatePlan} onApprove={props.onApprove} />}
        {props.run.stage === "error" && <ErrorView key="error" run={props.run} onRetry={props.onRetry} onCancel={props.onCancel} />}
      </AnimatePresence>
    </div>
  );
}
