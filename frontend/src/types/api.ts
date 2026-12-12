export type Confidence = "High" | "Medium" | "Low";
export type Category = "demand" | "compensation" | "skills" | "ad_strategy";
export type OutlookRating = "Favourable" | "Competitive" | "Hard to fill";
export type WorkMode = "remote" | "hybrid" | "on-site" | "any" | "unknown";

export interface Insight {
  category: Category;
  finding: string;
  confidence: Confidence;
  supporting_posting_count: number;
  evidence_ids: string[];
  caveat: string | null;
}

export interface SalaryBand {
  minimum: number | null;
  maximum: number | null;
  currency: string;
  period: string;
  rationale: string;
}

export interface MarketBrief {
  role: string;
  location: string;
  summary: string;
  insights: Insight[];
  recommendations: {
    suggested_job_title: string;
    recommended_salary_band: SalaryBand;
    top_skills_to_lead_jd: string[];
    ad_strategy_tip: string;
  };
  hiring_outlook: { rating: OutlookRating; reason: string };
  run_notes: RunNotes;
  llm_unavailable?: boolean;
  generated_at: string;
}

export interface RunNotes {
  questions_asked: string[];
  answers_received: string[];
  raw_postings_fetched: number;
  unique_relevant_postings_analyzed: number;
  duplicates_removed: number;
  irrelevant_removed: number;
  broadening_steps_taken: string[];
  assumptions_and_caveats: string[];
  plan_edited_by_user: boolean;
  llm_model_used: string;
  fallback_used: boolean;
  adzuna_calls?: number;
  source_api_calls?: number;
  fallback_nodes?: string[];
  input_tokens?: number;
  output_tokens?: number;
  total_tokens?: number;
  llm_unavailable?: boolean;
  deterministic_fallbacks?: string[];
}

export interface SkillStat {
  skill: string;
  count: number;
  share_pct: number;
  posting_ids: string[];
}

export interface EmployerCount {
  name: string;
  count: number;
  posting_ids: string[];
}

export interface MarketStats {
  demand: {
    total_relevant: number;
    posted_last_7d: number;
    posted_last_30d: number;
    pct_last_30d: number;
    top_employers: EmployerCount[];
    agency_share_pct: number | null;
    direct_employer_share_pct: number | null;
    evidence_by_metric: Record<string, string[]>;
  };
  salary: {
    disclosed_count: number;
    predicted_count: number;
    total_with_any_salary: number;
    disclosed_share_pct: number;
    no_salary_share_pct: number;
    currency: string;
    period: string;
    median: number | null;
    p25: number | null;
    p75: number | null;
    supporting_ids: string[];
    outliers_flagged: string[];
    used_predicted_fallback: boolean;
    notes: string[];
    evidence_by_metric: Record<string, string[]>;
  };
  skills: SkillStat[];
  data_quality_notes: string[];
  fx_rates_used: { timestamp: string | null; label: string | null };
  evidence_postings: { posting_id: string; title: string; company: string; url: string }[];
}

// Posting detail returned inside the done response's evidence map after mapping.
export interface EvidencePosting {
  uid: string;
  title: string;
  company: string;
  location_display: string;
  created: string | null;
  redirect_url: string;
  description_snippet: string;
  salary_text?: string | null;
}

export interface SearchPlan {
  title_variants: string[];
  location: string;
  country_code: string;
  exclude_terms: string[];
  seniority: string | null;
  work_mode: WorkMode;
  max_age_days: number;
  target_postings: number;
  pages_per_query: number;
  rationale: string;
}

export interface ApiProgressItem {
  node: string;
  status: "pending" | "running" | "done" | "failed";
  detail?: string;
}

export type ApiSearchPlan = Pick<SearchPlan, "title_variants" | "location" | "country_code"> &
  Partial<Omit<SearchPlan, "title_variants" | "location" | "country_code">>;

export interface ApiEvidencePosting {
  uid: string;
  title: string;
  company: string;
  location?: string;
  location_display?: string;
  url?: string;
  redirect_url?: string;
  snippet?: string;
  description_snippet?: string;
  posted?: string | null;
  created?: string | null;
  salary_text?: string | null;
}

export interface ApiRunResponse {
  thread_id?: string;
  status: "running" | "paused" | "done" | "error";
  progress?: ApiProgressItem[];
  interrupt?:
    | { type: "clarification"; questions: string[] }
    | { type: "plan_approval"; plan: ApiSearchPlan };
  brief?: MarketBrief;
  stats?: MarketStats;
  evidence?: Record<string, ApiEvidencePosting>;
  markdown?: string;
  replay?: boolean;
  download_json_url?: string;
  download_markdown_url?: string;
  error?: string;
  message?: string;
  retryable?: boolean;
}

export interface StartRunInput {
  request: string;
  currency?: string;
  seniority?: string | null;
  work_mode?: WorkMode;
}

export type RunStage = "start" | "running" | "paused-clarify" | "paused-plan" | "done" | "error";
export type RunPhase = "intake" | "after-clarify" | "search";
export type UiProgressStatus = ApiProgressItem["status"] | "needs-you";

export interface SearchPlanDraft extends SearchPlan {
  seniority: string;
}

export interface UiProgressItem {
  node: string;
  status: UiProgressStatus;
  detail?: string;
}

export interface NormalizedBriefPayload {
  brief: MarketBrief;
  stats: MarketStats;
  evidence?: Record<string, EvidencePosting>;
  thread_id?: string;
  markdown?: string;
  replay?: boolean;
  download_json_url?: string;
  download_markdown_url?: string;
}

export type BriefPayload = NormalizedBriefPayload | {
  market_brief: MarketBrief;
  market_stats: MarketStats;
  evidence?: Record<string, EvidencePosting>;
  thread_id?: string;
  markdown?: string;
  replay?: boolean;
  download_json_url?: string;
  download_markdown_url?: string;
};

export interface RunSnapshot {
  stage: RunStage;
  phase: RunPhase;
  request: string;
  threadId: string;
  activity: string;
  searchProgress: number;
  progress: UiProgressItem[];
  questions: string[];
  answers: string[];
  plan: SearchPlanDraft | null;
  originalPlan: SearchPlanDraft | null;
  planEdited: boolean;
  payload: BriefPayload | null;
  error: string | null;
  retryable: boolean;
  replay: boolean;
  useEngineerMock: boolean;
  liveMode: boolean;
}
