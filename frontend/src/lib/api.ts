import type {
  ApiEvidencePosting,
  ApiRunResponse,
  BriefPayload,
  EvidencePosting,
  MarketStats,
  NormalizedBriefPayload,
  RunSnapshot,
  SearchPlan,
  SearchPlanDraft,
  StartRunInput,
  UiProgressItem,
} from "../types/api";

const apiBase = (import.meta.env.VITE_API_BASE_URL ?? "").replace(/\/+$/, "");

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(`${apiBase}${path}`, {
    ...init,
    headers: { "Content-Type": "application/json", ...init?.headers },
  });
  if (!response.ok) {
    let detail = `Request failed (${response.status})`;
    try {
      const body = await response.json() as { detail?: unknown; message?: unknown };
      const text = typeof body.detail === "string" ? body.detail
        : typeof body.message === "string" ? body.message : "";
      if (text) detail = text;
    } catch {
      // Keep the status message when a proxy returns a non-JSON error page.
    }
    throw new Error(detail);
  }
  return response.json() as Promise<T>;
}

function apiPlan(plan: SearchPlanDraft): SearchPlan {
  return {
    ...plan,
    seniority: plan.seniority === "Any" ? null : plan.seniority,
  };
}

export function parseStartRequest(value: string): StartRunInput {
  const currency = value.match(/\bcurrency\s+([A-Z]{3})/i)?.[1]?.toUpperCase();
  const seniority = value.match(/\b(entry(?:-level)?|mid(?:-level)?|senior|lead)\s+seniority/i)?.[1] ?? null;
  const requestedWorkMode = value.match(/\b(remote|hybrid|on-site)\s+work/i)?.[1]?.toLowerCase();
  const workMode = requestedWorkMode === "remote" || requestedWorkMode === "hybrid" || requestedWorkMode === "on-site"
    ? requestedWorkMode
    : "unknown";
  const request = value
    .replace(/,\s*(?:currency\s+[A-Z]{3}|(?:entry(?:-level)?|mid(?:-level)?|senior|lead)\s+seniority|(?:remote|hybrid|on-site)\s+work)/gi, "")
    .trim();
  return { request, currency, seniority, work_mode: workMode };
}

export function startRun(input: StartRunInput): Promise<ApiRunResponse> {
  return request<ApiRunResponse>("/api/runs", { method: "POST", body: JSON.stringify(input) });
}

export function getRun(threadId: string): Promise<ApiRunResponse> {
  return request<ApiRunResponse>(`/api/runs/${encodeURIComponent(threadId)}`);
}

export function resumeRun(
  threadId: string,
  value: string[] | "approve" | SearchPlanDraft,
): Promise<{ status: "running"; thread_id?: string }> {
  const answer = typeof value === "object" && !Array.isArray(value) ? apiPlan(value) : value;
  return request(`/api/runs/${encodeURIComponent(threadId)}/resume`, {
    method: "POST",
    body: JSON.stringify({ value: answer }),
  });
}

export function retryRun(threadId: string): Promise<{ thread_id: string; status: "running" }> {
  return request(`/api/runs/${encodeURIComponent(threadId)}/retry`, { method: "POST" });
}

function mapEvidence(item: ApiEvidencePosting): EvidencePosting {
  return {
    uid: item.uid,
    title: item.title,
    company: item.company,
    location_display: item.location_display ?? item.location ?? "Location not provided",
    created: item.created ?? item.posted ?? null,
    redirect_url: item.redirect_url ?? item.url ?? "#",
    description_snippet: item.description_snippet ?? item.snippet ?? "No description snippet is available.",
    salary_text: item.salary_text ?? null,
  };
}

export function getEvidence(threadId: string, uid: string, signal?: AbortSignal): Promise<EvidencePosting> {
  return request<ApiEvidencePosting>(
    `/api/evidence/${encodeURIComponent(threadId)}/${encodeURIComponent(uid)}`,
    { signal },
  ).then(mapEvidence);
}

export function getDownloadUrl(threadId: string | undefined, format: "json" | "md"): string | null {
  if (!threadId) return null;
  return `${apiBase}/api/runs/${encodeURIComponent(threadId)}/download.${format}`;
}

export function normalizeBriefPayload(payload: BriefPayload): NormalizedBriefPayload {
  if ("brief" in payload) {
    return {
      ...payload,
      evidence: payload.evidence
        ? Object.fromEntries(Object.entries(payload.evidence).map(([uid, item]) => [uid, mapEvidence(item)]))
        : undefined,
      download_json_url: payload.download_json_url,
      download_markdown_url: payload.download_markdown_url,
    };
  }
  return {
    brief: payload.market_brief,
    stats: payload.market_stats,
    evidence: payload.evidence
      ? Object.fromEntries(Object.entries(payload.evidence).map(([uid, item]) => [uid, mapEvidence(item)]))
      : undefined,
    thread_id: payload.thread_id,
    markdown: payload.markdown,
    replay: payload.replay,
  };
}

function mappedProgress(response: ApiRunResponse, current: RunSnapshot): UiProgressItem[] {
  const progress = response.progress?.map((item) => ({ ...item })) ?? current.progress;
  if (response.status === "paused" && response.interrupt?.type === "clarification") {
    return progress.map((item) => item.node === "Clarity check" ? { ...item, status: "needs-you" } : item);
  }
  if (response.status === "paused" && response.interrupt?.type === "plan_approval") {
    return progress.map((item) => item.node === "Your approval" ? { ...item, status: "needs-you" } : item);
  }
  return progress;
}

export function mapRunResponse(current: RunSnapshot, response: ApiRunResponse): RunSnapshot {
  const progress = mappedProgress(response, current);
  const active = progress.find((item) => item.status === "running" || item.status === "needs-you");
  const latest = [...progress].reverse().find((item) => item.status === "done" && item.detail);
  const activity = active?.detail ?? (active ? `${active.node} is in progress.` : latest?.detail ?? current.activity);
  const base: RunSnapshot = {
    ...current,
    threadId: response.thread_id ?? current.threadId,
    progress,
    activity,
    replay: response.replay ?? current.replay,
    error: null,
    retryable: false,
  };

  if (response.status === "running") return { ...base, stage: "running" };

  if (response.status === "paused") {
    if (response.interrupt?.type === "clarification") {
      return { ...base, stage: "paused-clarify", phase: "intake", questions: response.interrupt.questions, answers: [] };
    }
    if (response.interrupt?.type === "plan_approval") {
      const incoming = response.interrupt.plan;
      const plan: SearchPlanDraft = {
        title_variants: incoming.title_variants,
        location: incoming.location,
        country_code: incoming.country_code,
        exclude_terms: incoming.exclude_terms ?? [],
        seniority: incoming.seniority ?? "Any",
        work_mode: incoming.work_mode ?? "unknown",
        max_age_days: incoming.max_age_days ?? 30,
        target_postings: incoming.target_postings ?? 50,
        pages_per_query: incoming.pages_per_query ?? 1,
        rationale: incoming.rationale ?? "Review the saved sample search plan before continuing.",
      };
      return {
        ...base,
        stage: "paused-plan",
        phase: "after-clarify",
        plan,
        originalPlan: current.originalPlan ?? structuredClone(plan),
      };
    }
    return { ...base, stage: "error", error: "The backend paused without a supported clarification or plan approval.", retryable: false };
  }

  if (response.status === "error") {
    return {
      ...base,
      stage: "error",
      error: response.error ?? response.message ?? "The research run failed.",
      retryable: response.retryable ?? false,
    };
  }

  if (!response.brief || !response.stats) {
    return { ...base, stage: "error", error: "The backend completed without returning a brief and market statistics.", retryable: false };
  }
  const evidence = Object.fromEntries(Object.entries(response.evidence ?? {}).map(([uid, item]) => [uid, mapEvidence(item)]));
  const payload: NormalizedBriefPayload = {
    brief: response.brief,
    stats: response.stats as MarketStats,
    evidence,
    thread_id: response.thread_id ?? current.threadId,
    markdown: response.markdown,
    replay: response.replay,
    download_json_url: getDownloadUrl(response.thread_id ?? current.threadId, "json") ?? undefined,
    download_markdown_url: getDownloadUrl(response.thread_id ?? current.threadId, "md") ?? undefined,
  };
  return { ...base, stage: "done", progress: progress.map((item) => ({ ...item, status: "done" })), payload };
}
