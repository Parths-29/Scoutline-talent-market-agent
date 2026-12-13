import { useCallback, useEffect, useState } from "react";
import {
  getRun,
  mapRunResponse,
  parseStartRequest,
  resumeRun as resumeApiRun,
  retryRun as retryApiRun,
  startRun as startApiRun,
} from "./api";
import { analystMock, engineerMock } from "./mock";
import { normalizeBriefPayload } from "./api";
import type { BriefPayload, RunSnapshot, RunStage, SearchPlanDraft } from "./types/api";

export type { RunSnapshot, SearchPlanDraft } from "./types/api";

const STORAGE_KEY = "scoutline:active-run";
const stages: RunStage[] = ["start", "running", "paused-clarify", "paused-plan", "done", "error"];
const analystSearchUpdates = [
  "Fetched 124 postings from Adzuna.",
  "Removed 19 duplicate postings.",
  "Filtered 9 postings outside the role and location.",
  "Analysing batch 3 of 5.",
  "Computed salary, demand, employer, and skill statistics.",
  "Writing evidence-backed recommendations.",
  "Verifying insight evidence against fetched postings.",
];
const engineerSearchUpdates = [
  "Fetched 73 postings from Adzuna.",
  "Broadening search: widening location to capture nearby matches.",
  "Removed 8 duplicates and filtered 5 irrelevant postings.",
  "Analysing batch 3 of 5.",
  "Computed salary, demand, employer, and skill statistics.",
  "Writing evidence-backed recommendations.",
  "Verifying insight evidence against fetched postings.",
];

function makeThreadId() {
  return typeof crypto !== "undefined" && "randomUUID" in crypto
    ? crypto.randomUUID()
    : `run-${Date.now().toString(36)}`;
}

function initialSnapshot(): RunSnapshot {
  try {
    const stored = sessionStorage.getItem(STORAGE_KEY);
    if (stored) {
      const parsed = JSON.parse(stored) as RunSnapshot;
      if (stages.includes(parsed.stage) && typeof parsed.threadId === "string") {
        return { ...parsed, progress: parsed.progress ?? [], retryable: parsed.retryable ?? false, replay: parsed.replay ?? false };
      }
    }
  } catch {
    sessionStorage.removeItem(STORAGE_KEY);
  }
  const hashThread = new URLSearchParams(window.location.hash.slice(1)).get("thread");
  return {
    stage: "start",
    phase: "intake",
    request: "",
    threadId: hashThread ?? "",
    activity: "",
    searchProgress: 0,
    progress: [],
    questions: [],
    answers: [],
    plan: null,
    originalPlan: null,
    planEdited: false,
    payload: null,
    error: null,
    retryable: false,
    replay: false,
    useEngineerMock: false,
    liveMode: false,
  };
}

function buildPlan(request: string, engineer: boolean): SearchPlanDraft {
  const location = engineer ? "Texas, United States" : "Bengaluru, India";
  const seniority = request.match(/\b(entry|mid|senior|lead)\b/i)?.[1] ?? "Any";
  const requestedWorkMode = request.match(/\b(remote|hybrid|on-site)\b/i)?.[1]?.toLowerCase();
  return {
    title_variants: engineer
      ? ["Data Engineer", "Analytics Engineer", "Big Data Engineer"]
      : ["Data Analyst", "Business Data Analyst", "Reporting Analyst"],
    location,
    country_code: engineer ? "US" : "IN",
    exclude_terms: ["Internship", "Director"],
    seniority: seniority === "Any" ? "Any" : `${seniority[0].toUpperCase()}${seniority.slice(1).toLowerCase()}`,
    work_mode: requestedWorkMode === "on-site" || requestedWorkMode === "remote" || requestedWorkMode === "hybrid"
      ? requestedWorkMode
      : "any",
    max_age_days: 30,
    target_postings: engineer ? 60 : 100,
    pages_per_query: 2,
    rationale: "Search adjacent titles across the requested market, then filter to relevant, recent postings.",
  };
}

function mockResult(run: RunSnapshot): BriefPayload {
  const base = run.useEngineerMock ? engineerMock : analystMock;
  const payload = structuredClone(normalizeBriefPayload(base));
  payload.thread_id = run.threadId;
  if (run.plan) {
    payload.brief.role = run.plan.title_variants[0] ?? payload.brief.role;
    payload.brief.location = run.plan.location;
  }
  payload.brief.generated_at = new Date().toISOString();
  payload.brief.run_notes.questions_asked = run.questions;
  payload.brief.run_notes.answers_received = run.answers;
  payload.brief.run_notes.plan_edited_by_user = run.planEdited;
  payload.brief.run_notes.assumptions_and_caveats = [
    ...payload.brief.run_notes.assumptions_and_caveats,
    ...(run.planEdited && run.plan
      ? [`Approved search plan: ${run.plan.title_variants.join(", ")} · ${run.plan.location} · ${run.plan.target_postings} target postings.`]
      : []),
    `Mock request: ${run.request}`,
  ];
  return payload;
}

export function useRun(mockEnabled: boolean) {
  const [run, setRun] = useState<RunSnapshot>(initialSnapshot);

  useEffect(() => {
    sessionStorage.setItem(STORAGE_KEY, JSON.stringify(run));
    if (run.threadId) {
      window.history.replaceState({}, "", `${window.location.pathname}${window.location.search}#thread=${encodeURIComponent(run.threadId)}`);
    } else if (window.location.hash === "#auth" || window.location.hash === "#fonts") {
      window.history.replaceState({}, "", `${window.location.pathname}${window.location.search}${window.location.hash}`);
    } else {
      window.history.replaceState({}, "", `${window.location.pathname}${window.location.search}`);
    }
  }, [run]);

  useEffect(() => {
    if (run.stage !== "running") return;
    if (run.liveMode) {
      if (!run.threadId) return;
      let cancelled = false;
      let timer = 0;
      async function poll() {
        try {
          const response = await getRun(run.threadId);
          if (cancelled) return;
          setRun((current) => mapRunResponse(current, response));
          if (response.status === "running") timer = window.setTimeout(poll, 1000);
        } catch (error) {
          if (!cancelled) {
            setRun((current) => ({
              ...current,
              stage: "error",
              error: error instanceof Error ? error.message : "Could not read the research run.",
              retryable: true,
            }));
          }
        }
      }
      timer = window.setTimeout(poll, 1000);
      return () => {
        cancelled = true;
        window.clearTimeout(timer);
      };
    }
    if (run.phase === "intake") {
      const timer = window.setTimeout(() => {
        setRun((current) => ({
          ...current,
          stage: current.useEngineerMock ? "paused-clarify" : "paused-plan",
          activity: current.useEngineerMock
            ? "A quick clarification will help narrow this search."
            : "Request is clear. Preparing the search plan for your review.",
        }));
      }, 750);
      return () => window.clearTimeout(timer);
    }
    if (run.phase === "after-clarify") {
      const timer = window.setTimeout(() => setRun((current) => ({
        ...current,
        stage: "paused-plan",
        activity: "Clarification captured. Review the search plan before postings are fetched.",
      })), 650);
      return () => window.clearTimeout(timer);
    }

    const updates = run.useEngineerMock ? engineerSearchUpdates : analystSearchUpdates;
    const pending = updates.slice(run.searchProgress);
    const timers = pending.map((_, offset) => window.setTimeout(() => {
      const progressIndex = run.searchProgress + offset;
      setRun((current) => {
        const currentUpdates = current.useEngineerMock ? engineerSearchUpdates : analystSearchUpdates;
        const next = { ...current, searchProgress: progressIndex + 1, activity: currentUpdates[progressIndex] };
        if (progressIndex === currentUpdates.length - 1) {
          if (/mock error/i.test(current.request)) {
            return { ...next, stage: "error", error: "The mock jobs service returned an unavailable response. Your request is safe to retry." };
          }
          return { ...next, stage: "done", payload: mockResult(next) };
        }
        return next;
      });
    }, (offset + 1) * 550));
    return () => timers.forEach(window.clearTimeout);
  }, [run.stage, run.phase, run.searchProgress, run.useEngineerMock, run.request, run.liveMode, run.threadId]);

  const start = useCallback(async (request: string): Promise<void> => {
    if (!mockEnabled) {
      const input = parseStartRequest(request);
      setRun({
        stage: "running",
        phase: "intake",
        request: input.request,
        threadId: "",
        activity: "Starting the research workflow.",
        searchProgress: 0,
        progress: [],
        questions: [],
        answers: [],
        plan: null,
        originalPlan: null,
        planEdited: false,
        payload: null,
        error: null,
        retryable: false,
        replay: false,
        useEngineerMock: false,
        liveMode: true,
      });
      try {
        const response = await startApiRun(input);
        setRun((current) => mapRunResponse(current, response));
      } catch (error: unknown) {
        setRun((current) => ({
          ...current,
          stage: "error",
          error: error instanceof Error ? error.message : "Could not start the research run.",
          retryable: false,
        }));
        throw error;
      }
      return;
    }
    const engineer = /engineer|texas/i.test(request);
    const plan = buildPlan(request, engineer);
    setRun({
      stage: "running",
      phase: "intake",
      request,
      threadId: makeThreadId(),
      activity: "Reading the request and checking the role and location.",
      searchProgress: 0,
      progress: [],
      questions: engineer ? ["Any preference for industry or work arrangement (healthcare / finance / no preference)?"] : [],
      answers: [],
      plan,
      originalPlan: structuredClone(plan),
      planEdited: false,
      payload: null,
      error: null,
      retryable: false,
      replay: false,
      useEngineerMock: engineer,
      liveMode: false,
    });
  }, [mockEnabled]);

  const submitClarification = useCallback((answers: string[]) => {
    if (run.liveMode && run.threadId) {
      void resumeApiRun(run.threadId, answers).then(() => {
        setRun((current) => ({ ...current, stage: "running", phase: "after-clarify", answers, activity: "Continuing with your clarification." }));
      }).catch((error: unknown) => {
        setRun((current) => ({
          ...current,
          stage: "error",
          error: error instanceof Error ? error.message : "Could not resume after clarification.",
          retryable: false,
        }));
      });
      return;
    }
    setRun((current) => ({
      ...current,
      stage: "running",
      phase: "after-clarify",
      answers,
      activity: "Thanks. Updating the search plan with your answer.",
        progress: current.progress,
    }));
  }, [run.liveMode, run.threadId]);

  const skipClarification = useCallback(() => submitClarification(["No preference"]), [submitClarification]);

  const updatePlan = useCallback((plan: SearchPlanDraft) => {
    setRun((current) => ({
      ...current,
      plan,
      planEdited: JSON.stringify(plan) !== JSON.stringify(current.originalPlan),
    }));
  }, []);

  const approvePlan = useCallback((editedPlan?: SearchPlanDraft) => {
    const plan = editedPlan ?? run.plan;
    if (run.liveMode && run.threadId && plan) {
      const changed = JSON.stringify(plan) !== JSON.stringify(run.originalPlan);
      const value = editedPlan || run.planEdited ? plan : "approve";
      void resumeApiRun(run.threadId, value).then(() => {
        setRun((current) => ({
          ...current,
          plan,
          planEdited: changed,
          stage: "running",
          phase: "search",
          activity: "Search plan approved. Fetching postings.",
        }));
      }).catch((error: unknown) => {
        setRun((current) => ({
          ...current,
          stage: "error",
          error: error instanceof Error ? error.message : "Could not resume the approved search plan.",
          retryable: false,
        }));
      });
      return;
    }
    setRun((current) => {
      const selectedPlan = editedPlan ?? current.plan;
      if (!selectedPlan) return current;
      const changed = JSON.stringify(selectedPlan) !== JSON.stringify(current.originalPlan);
      return {
        ...current,
        plan: selectedPlan,
        planEdited: changed,
        stage: "running",
        phase: "search",
        searchProgress: 0,
        activity: "Plan approved. Fetching postings from Adzuna.",
      };
    });
  }, [run.liveMode, run.threadId, run.plan, run.originalPlan, run.planEdited]);

  const startOver = useCallback(() => {
    setRun({
      stage: "start",
      phase: "intake",
      request: "",
      threadId: "",
      activity: "",
      searchProgress: 0,
      progress: [],
      questions: [],
      answers: [],
      plan: null,
      originalPlan: null,
      planEdited: false,
      payload: null,
      error: null,
      retryable: false,
      replay: false,
      useEngineerMock: false,
      liveMode: false,
    });
  }, []);

  const retry = useCallback(() => {
    if (run.liveMode && run.threadId && run.retryable) {
      void retryApiRun(run.threadId).then(() => {
        setRun((current) => ({ ...current, stage: "running", error: null, retryable: false, activity: "Resuming from saved results." }));
      }).catch((error: unknown) => {
        setRun((current) => ({
          ...current,
          stage: "error",
          error: error instanceof Error ? error.message : "Could not retry the saved run.",
          retryable: false,
        }));
      });
      return;
    }
    const request = run.request;
    if (request && !run.liveMode) start(request);
  }, [run.liveMode, run.request, run.retryable, run.threadId, start]);

  return { run, start, submitClarification, skipClarification, updatePlan, approvePlan, startOver, retry };
}

export function getStepStatuses(run: RunSnapshot): Array<{ label: string; status: string; detail?: string }> {
  if (run.progress.length) {
    return run.progress.map(({ node: label, status, detail }) => ({ label, status, detail }));
  }
  const labels = [
    "Intake",
    "Clarity check",
    "Plan",
    "Your approval",
    "Fetch postings",
    "Clean and dedupe",
    "Analyse (parallel batches)",
    "Compute stats",
    "Write brief",
    "Verify",
  ];
  const statuses = labels.map(() => "pending");
  if (run.stage === "start") return labels.map((label) => ({ label, status: "pending" }));
  if (run.stage === "done") return labels.map((label) => ({ label, status: "done" }));
  statuses[0] = run.stage === "running" && run.phase === "intake" ? "running" : "done";
  if (!run.useEngineerMock) statuses[1] = run.stage === "running" && run.phase === "intake" ? "pending" : "skipped";
  else if (run.stage === "paused-clarify") statuses[1] = "needs-you";
  else if (run.stage === "running" && run.phase === "intake") statuses[1] = "pending";
  else statuses[1] = "done";

  if (run.stage === "running" && run.phase === "after-clarify") statuses[2] = "running";
  else if (run.stage === "paused-clarify" || run.stage === "running" && run.phase === "intake") statuses[2] = "pending";
  else statuses[2] = "done";

  if (run.stage === "paused-plan") statuses[3] = "needs-you";
  else if (run.stage === "paused-clarify" || run.stage === "running" && run.phase !== "search") statuses[3] = "pending";
  else statuses[3] = "done";

  const searchStart = 4;
  for (let index = 0; index < run.searchProgress; index += 1) statuses[searchStart + index] = "done";
  if (run.stage === "running" && run.phase === "search") {
    statuses[Math.min(searchStart + run.searchProgress, labels.length - 1)] = "running";
  }
  if (run.stage === "error") statuses[Math.min(searchStart + run.searchProgress, labels.length - 1)] = "failed";
  return labels.map((label, index) => ({ label, status: statuses[index], detail: undefined }));
}
