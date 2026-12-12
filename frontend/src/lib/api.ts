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
import { analystMock, engineerMock } from "../mock";

const mockEnabled = import.meta.env.VITE_USE_MOCK === "true";
const configuredMockAuthMode = import.meta.env.VITE_AUTH_MODE;
const mockAuthMode = configuredMockAuthMode === "guest" || configuredMockAuthMode === "required"
  ? configuredMockAuthMode
  : "off";
const MOCK_USER_KEY = "scoutline:mock-auth-user";
const MOCK_CHALLENGE_KEY = "scoutline:mock-auth-challenge";
const MOCK_USAGE_PREFIX = "scoutline:mock-auth-usage:";

export type AuthMode = "off" | "guest" | "required";

export interface AuthUser {
  id: string;
  email: string | null;
  guest: boolean;
}

export interface AuthQuota {
  used: number;
  limit: number;
  resets_at: string;
}

export interface AuthMe {
  user: AuthUser | null;
  mode: AuthMode;
  quota: AuthQuota;
}

export interface AuthHistoryRun {
  thread_id: string;
  request: string;
  created_at: string;
  status: string;
  summary: {
    role: string;
    location: string;
    outlook: string;
    relevant_postings: number;
    confidence: string;
  };
}

export class ApiError extends Error {
  readonly status: number;
  readonly code?: string;
  readonly limit?: number;
  readonly resetsAt?: string;

  constructor(
    message: string,
    status: number,
    details: { code?: string; limit?: number; resetsAt?: string } = {},
  ) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.code = details.code;
    this.limit = details.limit;
    this.resetsAt = details.resetsAt;
  }
}

interface ApiErrorBody {
  detail?: unknown;
  message?: unknown;
  code?: unknown;
  limit?: unknown;
  resets_at?: unknown;
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null;
}

function errorFromBody(body: unknown, status: number): ApiError {
  const root = isRecord(body) ? body as ApiErrorBody : {};
  const detail = isRecord(root.detail) ? root.detail : {};
  const code = typeof detail.code === "string" ? detail.code
    : typeof root.code === "string" ? root.code : undefined;
  const message = typeof root.detail === "string" ? root.detail
    : typeof detail.message === "string" ? detail.message
      : typeof root.message === "string" ? root.message
        : code === "invalid_credentials" ? "Email or password is incorrect."
          : code === "email_already_registered" ? "That email is already registered. Log in instead."
            : code === "invalid_code" ? "That code is invalid. Check it and try again."
              : code === "challenge_expired" || code === "invalid_challenge" ? "That code has expired. Request a new one."
                : code === "attempts_exhausted" ? "Too many attempts. Request a new code and try again."
                  : code === "resend_cooldown" ? "Please wait before requesting another code."
                    : code === "resend_limit" ? "You’ve reached the code resend limit. Try again later."
                      : code === "email_delivery_failed" ? "We couldn’t send your email. Please try again shortly."
                        : code === "runs_disabled" ? "Scoutline is paused for now. Please try again later."
                          : code === "auth_required" ? "Sign in to keep scouting."
                            : code === "quota_exceeded" ? "You’ve reached today’s scouting limit."
                                : code === "auth_rate_limited" ? "Too many attempts. Please wait a moment and try again."
                              : `Request failed (${status})`;
  const limit = typeof detail.limit === "number" ? detail.limit
    : typeof root.limit === "number" ? root.limit : undefined;
  const resetsAt = typeof detail.resets_at === "string" ? detail.resets_at
    : typeof root.resets_at === "string" ? root.resets_at : undefined;
  return new ApiError(message, status, { code, limit, resetsAt });
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  let response: Response;
  try {
    response = await fetch(path, {
      ...init,
      credentials: init?.credentials ?? "include",
      headers: { "Content-Type": "application/json", ...init?.headers },
    });
  } catch (error) {
    if (error instanceof TypeError) {
      throw new ApiError("We couldn’t reach Scoutline. Check your connection and try again.", 0);
    }
    throw error;
  }
  if (!response.ok) {
    let body: unknown;
    try {
      body = await response.json() as unknown;
    } catch {
      body = undefined;
    }
    throw errorFromBody(body, response.status);
  }
  return response.json() as Promise<T>;
}

function mockDelay(milliseconds = 220): Promise<void> {
  return new Promise((resolve) => window.setTimeout(resolve, milliseconds));
}

function readMockUser(): AuthUser | null {
  const stored = sessionStorage.getItem(MOCK_USER_KEY);
  if (!stored) return null;
  const parsed: unknown = JSON.parse(stored);
  if (!isRecord(parsed) || typeof parsed.id !== "string") {
    sessionStorage.removeItem(MOCK_USER_KEY);
    return null;
  }
  return {
    id: parsed.id,
    email: typeof parsed.email === "string" ? parsed.email : null,
    guest: parsed.guest === true,
  };
}

function mockResetTime(): string {
  const reset = new Date();
  reset.setUTCHours(24, 0, 0, 0);
  return reset.toISOString();
}

function mockUsageKey(user: AuthUser | null): string {
  return `${MOCK_USAGE_PREFIX}${user && !user.guest ? user.id : "guest"}`;
}

function readMockUsage(user: AuthUser | null): number {
  const value = Number(sessionStorage.getItem(mockUsageKey(user)) ?? "0");
  return Number.isFinite(value) && value >= 0 ? value : 0;
}

function mockQuota(user: AuthUser | null, mode: AuthMode): AuthQuota {
  const limit = user && !user.guest ? 10 : mode === "guest" ? 2 : 0;
  return { used: readMockUsage(user), limit, resets_at: mockResetTime() };
}

function storeMockChallenge(challenge: { id: string; email: string; attempts: number; resentAt: number }): void {
  sessionStorage.setItem(MOCK_CHALLENGE_KEY, JSON.stringify(challenge));
}

function readMockChallenge(): { id: string; email: string; attempts: number; resentAt: number } | null {
  const stored = sessionStorage.getItem(MOCK_CHALLENGE_KEY);
  if (!stored) return null;
  const parsed: unknown = JSON.parse(stored);
  if (
    !isRecord(parsed)
    || typeof parsed.id !== "string"
    || typeof parsed.email !== "string"
    || typeof parsed.attempts !== "number"
    || typeof parsed.resentAt !== "number"
  ) {
    sessionStorage.removeItem(MOCK_CHALLENGE_KEY);
    return null;
  }
  return { id: parsed.id, email: parsed.email, attempts: parsed.attempts, resentAt: parsed.resentAt };
}

function mockChallenge(email: string): { challenge_id: string } {
  const id = `mock-challenge-${Date.now().toString(36)}`;
  storeMockChallenge({ id, email, attempts: 0, resentAt: Date.now() });
  return { challenge_id: id };
}

function mapAuthUser(value: unknown): AuthUser {
  if (!isRecord(value) || typeof value.id !== "string") {
    throw new ApiError("The authentication response did not include a valid user.", 502);
  }
  return {
    id: value.id,
    email: typeof value.email === "string" ? value.email : null,
    guest: value.guest === true,
  };
}

export async function getAuthMe(): Promise<AuthMe> {
  if (mockEnabled) {
    await mockDelay();
    const user = mockAuthMode === "off" ? null : readMockUser();
    return { user, mode: mockAuthMode, quota: mockQuota(user, mockAuthMode) };
  }
  const response = await request<Record<string, unknown>>("/api/auth/me");
  const mode = response.mode;
  if (mode !== "off" && mode !== "guest" && mode !== "required") {
    throw new ApiError("The authentication status response had an unsupported mode.", 502);
  }
  const user = response.user == null ? null : mapAuthUser(response.user);
  const quotaValue = isRecord(response.quota) ? response.quota : null;
  if (
    !quotaValue
    || typeof quotaValue.used !== "number"
    || typeof quotaValue.limit !== "number"
    || typeof quotaValue.resets_at !== "string"
  ) {
    throw new ApiError("The authentication status response did not include a valid quota.", 502);
  }
  return {
    user,
    mode,
    quota: { used: quotaValue.used, limit: quotaValue.limit, resets_at: quotaValue.resets_at },
  };
}

export async function signUp(email: string, password: string): Promise<{ challenge_id: string }> {
  if (mockEnabled) {
    await mockDelay();
    if (email.trim().toLowerCase() === "taken@example.com") {
      throw new ApiError("That email is already registered.", 409, { code: "email_taken" });
    }
    return mockChallenge(email.trim());
  }
  const response = await request<Record<string, unknown>>("/api/auth/signup", {
    method: "POST",
    body: JSON.stringify({ email, password }),
  });
  const challengeId = response.challenge_id ?? response.challengeId;
  if (typeof challengeId !== "string") throw new ApiError("The signup response did not include a challenge.", 502);
  return { challenge_id: challengeId };
}

export async function logIn(email: string, password: string): Promise<{ challenge_id: string }> {
  if (mockEnabled) {
    await mockDelay();
    if (password === "wrong" || password === "wrong123") {
      throw new ApiError("Email or password is wrong", 401, { code: "invalid_credentials" });
    }
    return mockChallenge(email.trim());
  }
  const response = await request<Record<string, unknown>>("/api/auth/login", {
    method: "POST",
    body: JSON.stringify({ email, password }),
  });
  const challengeId = response.challenge_id ?? response.challengeId;
  if (typeof challengeId !== "string") throw new ApiError("The login response did not include a challenge.", 502);
  return { challenge_id: challengeId };
}

export async function verifyAuthCode(challengeId: string, code: string): Promise<AuthUser> {
  if (mockEnabled) {
    await mockDelay(280);
    const challenge = readMockChallenge();
    if (!challenge || challenge.id !== challengeId) {
      throw new ApiError("This verification has expired. Start again to request a new code.", 400);
    }
    if (code !== "123456") {
      challenge.attempts += 1;
      storeMockChallenge(challenge);
      if (challenge.attempts >= 5) throw new ApiError("Too many attempts. Please start again.", 429);
      throw new ApiError("That code did not match. Try again.", 401, { code: "invalid_code" });
    }
    const user: AuthUser = {
      id: `mock-user-${challenge.email.toLowerCase()}`,
      email: challenge.email,
      guest: false,
    };
    sessionStorage.setItem(MOCK_USER_KEY, JSON.stringify(user));
    sessionStorage.removeItem(MOCK_CHALLENGE_KEY);
    return user;
  }
  const response = await request<Record<string, unknown>>("/api/auth/verify", {
    method: "POST",
    body: JSON.stringify({ challenge_id: challengeId, code }),
  });
  return mapAuthUser(response.user);
}

export async function resendAuthCode(challengeId: string): Promise<{ ok: true }> {
  if (mockEnabled) {
    await mockDelay(150);
    const challenge = readMockChallenge();
    if (!challenge || challenge.id !== challengeId) {
      throw new ApiError("This verification has expired. Start again to request a new code.", 400);
    }
    if (Date.now() - challenge.resentAt < 700) {
      throw new ApiError("Please wait a moment before requesting another code.", 429, { code: "resend_cooldown" });
    }
    challenge.resentAt = Date.now();
    storeMockChallenge(challenge);
    return { ok: true };
  }
  const response = await request<Record<string, unknown>>("/api/auth/resend", {
    method: "POST",
    body: JSON.stringify({ challenge_id: challengeId }),
  });
  if (response.ok === true || response.sent === "true") return { ok: true };
  throw new ApiError("The code resend request did not complete.", 502);
}

export async function continueAsGuest(): Promise<AuthUser> {
  if (mockEnabled) {
    await mockDelay();
    const user: AuthUser = { id: "mock-guest", email: null, guest: true };
    sessionStorage.setItem(MOCK_USER_KEY, JSON.stringify(user));
    return user;
  }
  const response = await request<Record<string, unknown>>("/api/auth/guest", { method: "POST" });
  if (response.user == null && typeof response.guest_id === "string") {
    return { id: response.guest_id, email: null, guest: true };
  }
  return mapAuthUser(response.user);
}

export async function setMockPreviewUser(): Promise<AuthUser> {
  if (!mockEnabled) throw new ApiError("Mock preview users are only available in mock mode.", 400);
  await mockDelay(120);
  const user: AuthUser = { id: "mock-preview-user", email: "scoutline@example.com", guest: false };
  sessionStorage.setItem(MOCK_USER_KEY, JSON.stringify(user));
  return user;
}

export async function logOut(): Promise<void> {
  if (mockEnabled) {
    await mockDelay();
    sessionStorage.removeItem(MOCK_USER_KEY);
    sessionStorage.removeItem(MOCK_CHALLENGE_KEY);
    return;
  }
  await request("/api/auth/logout", { method: "POST" });
}

export async function checkMockRunQuota(): Promise<void> {
  if (!mockEnabled || mockAuthMode === "off") return;
  await mockDelay(120);
  const user = readMockUser();
  if (mockAuthMode === "required" && (!user || user.guest)) {
    throw new ApiError("Sign in to keep scouting.", 401, { code: "auth_required" });
  }
  const isGuest = !user || user.guest;
  const limit = isGuest ? 2 : 10;
  const used = readMockUsage(user);
  if (used >= limit) {
    throw new ApiError("You've used today's guest runs.", 429, {
      code: "quota_exceeded",
      limit,
      resetsAt: mockResetTime(),
    });
  }
  sessionStorage.setItem(mockUsageKey(user), String(used + 1));
}

export async function getAuthHistory(): Promise<AuthHistoryRun[]> {
  if (mockEnabled) {
    await mockDelay();
    const today = Date.now();
    return [
      {
        thread_id: "mock-run-1",
        request: "Data Analyst, Bangalore",
        created_at: new Date(today - 1000 * 60 * 45).toISOString(),
        status: "done",
        summary: { role: "Data Analyst", location: "Bengaluru, India", outlook: "Favourable", relevant_postings: 96, confidence: "High" },
      },
      {
        thread_id: "mock-run-2",
        request: "Engineer, Texas",
        created_at: new Date(today - 1000 * 60 * 60 * 4).toISOString(),
        status: "done",
        summary: { role: "Data Engineer", location: "Texas, United States", outlook: "Competitive", relevant_postings: 73, confidence: "Medium" },
      },
      {
        thread_id: "mock-run-3",
        request: "Product Designer, Toronto",
        created_at: new Date(today - 1000 * 60 * 60 * 27).toISOString(),
        status: "done",
        summary: { role: "Product Designer", location: "Toronto, Canada", outlook: "Hard to fill", relevant_postings: 31, confidence: "Low" },
      },
    ];
  }
  const response = await request<unknown>("/api/me/runs");
  const items = Array.isArray(response)
    ? response
    : isRecord(response) && Array.isArray(response.runs)
      ? response.runs
      : null;
  if (!items) throw new ApiError("The run history response was not a list.", 502);
  return items.map((item): AuthHistoryRun => {
    if (!isRecord(item)) {
      throw new ApiError("A run history item was incomplete.", 502);
    }
    const summary = isRecord(item.summary) ? item.summary : item;
    const relevantPostings = summary.relevant_postings ?? summary.relevant_postings_count;
    const confidence = summary.confidence
      ?? (Array.isArray(summary.confidence_tags) ? summary.confidence_tags.join(", ") : undefined);
    if (
      typeof item.thread_id !== "string"
      || typeof item.request !== "string"
      || typeof item.created_at !== "string"
      || typeof item.status !== "string"
      || typeof summary.role !== "string"
      || typeof summary.location !== "string"
      || typeof summary.outlook !== "string"
      || typeof relevantPostings !== "number"
      || typeof confidence !== "string"
    ) {
      throw new ApiError("A run history item did not match the supported response shape.", 502);
    }
    return {
      thread_id: item.thread_id,
      request: item.request,
      created_at: item.created_at,
      status: item.status,
      summary: {
        role: summary.role,
        location: summary.location,
        outlook: summary.outlook,
        relevant_postings: relevantPostings,
        confidence,
      },
    };
  });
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
  return `/api/runs/${encodeURIComponent(threadId)}/download.${format}`;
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

export async function getAuthHistoryBrief(threadId: string): Promise<NormalizedBriefPayload> {
  if (mockEnabled) {
    await mockDelay(160);
    const sample = threadId === "mock-run-2" ? engineerMock
      : threadId === "mock-run-1" || threadId === "mock-run-3" ? analystMock
        : null;
    if (!sample) throw new ApiError("That sample brief is not available.", 404);
    return { ...normalizeBriefPayload(sample), thread_id: threadId };
  }

  let response: ApiRunResponse;
  try {
    response = await getRun(threadId);
  } catch (error) {
    if (error instanceof ApiError && error.status === 404) {
      throw new ApiError("That saved brief could not be found.", 404);
    }
    throw error;
  }
  const current: RunSnapshot = {
    stage: "start",
    phase: "intake",
    request: "",
    threadId,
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
    liveMode: true,
  };
  const mapped = mapRunResponse(current, response);
  if (mapped.stage !== "done" || !mapped.payload) {
    throw new ApiError("This run does not have a finished brief to open.", 409);
  }
  return normalizeBriefPayload(mapped.payload);
}
