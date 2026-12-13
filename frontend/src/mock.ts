import type { BriefPayload, EvidencePosting, SkillStat } from "./types";

const analystSkills: SkillStat[] = [
  ["SQL", 71], ["Python", 64], ["Tableau", 52], ["Excel", 49],
  ["Power BI", 41], ["Statistics", 38], ["Data visualization", 34],
  ["Communication", 29], ["R", 25], ["A/B testing", 22],
  ["ETL", 18], ["Looker", 16], ["Forecasting", 13], [" dbt", 11], ["BigQuery", 9],
].map(([skill, count]) => ({
  skill: String(skill).trim(),
  count: Number(count),
  share_pct: Math.round((Number(count) / 96) * 1000) / 10,
  posting_ids: Array.from({ length: Number(count) }, (_, index) => `adzuna:in-${String(index + 1).padStart(3, "0")}`),
}));

const engineerSkills: SkillStat[] = [
  ["Python", 44], ["SQL", 39], ["AWS", 35], ["Spark", 31],
  ["Machine learning", 28], ["Docker", 24], ["Kubernetes", 21],
  ["Airflow", 18], ["Terraform", 16], ["Databricks", 14],
  ["Kafka", 12], ["Git", 11], ["dbt", 9], ["Snowflake", 8], ["Java", 7],
].map(([skill, count]) => ({
  skill: String(skill),
  count: Number(count),
  share_pct: Math.round((Number(count) / 60) * 1000) / 10,
  posting_ids: Array.from({ length: Number(count) }, (_, index) => `adzuna:us-${String(index + 1).padStart(3, "0")}`),
}));

function makeEvidence(ids: string[], role: string, location: string): Record<string, EvidencePosting> {
  return Object.fromEntries(ids.map((uid, index) => [
    uid,
    {
      uid,
      title: `${role}${index % 4 === 0 ? " II" : ""}`,
      company: ["Northstar Labs", "Meridian Group", "Juniper Systems", "Atlas Works"][index % 4],
      location_display: location,
      created: new Date(Date.now() - (index % 45) * 86_400_000).toISOString(),
      redirect_url: `https://www.adzuna.com/details/${encodeURIComponent(uid)}`,
      description_snippet: `The ${role} will work with cross-functional partners to build reliable, measurable solutions. Experience with ${index % 2 === 0 ? "SQL and data analysis" : "modern reporting tools"} is valued.`,
    },
  ]));
}

function makeBrief(isEngineer: boolean): BriefPayload {
  const role = isEngineer ? "Data Engineer" : "Data Analyst";
  const location = isEngineer ? "Texas, United States" : "Bengaluru, India";
  const total = isEngineer ? 60 : 96;
  const skills = isEngineer ? engineerSkills : analystSkills;
  const firstIds = Array.from({ length: total }, (_, index) =>
    `adzuna:${isEngineer ? "us" : "in"}-${String(index + 1).padStart(3, "0")}`,
  );
  const evidence = makeEvidence(firstIds, role, location);
  const salary = isEngineer
    ? {
        disclosed_count: 2,
        predicted_count: 11,
        total_with_any_salary: 13,
        disclosed_share_pct: 3.3,
        no_salary_share_pct: 78.4,
        currency: "USD",
        period: "annual",
        median: 136000,
        p25: null,
        p75: null,
        supporting_ids: firstIds.slice(0, 13),
        outliers_flagged: [firstIds[1]],
        used_predicted_fallback: true,
        notes: ["Only two employer-disclosed salaries were found; modelled estimates are shown for directional context."],
        evidence_by_metric: { disclosed: firstIds.slice(0, 2), predicted: firstIds.slice(2, 13), median: firstIds.slice(0, 2), p25: [], p75: [] },
      }
    : {
        disclosed_count: 28,
        predicted_count: 9,
        total_with_any_salary: 37,
        disclosed_share_pct: 29.2,
        no_salary_share_pct: 61.5,
        currency: "INR",
        period: "annual",
        median: 1_250_000,
        p25: 900_000,
        p75: 1_700_000,
        supporting_ids: firstIds.slice(0, 28),
        outliers_flagged: [firstIds[27]],
        used_predicted_fallback: false,
        notes: ["Annualized from source ranges where a consistent period was available."],
        evidence_by_metric: { disclosed: firstIds.slice(0, 28), predicted: firstIds.slice(28, 37), median: firstIds.slice(0, 28), p25: firstIds.slice(0, 28), p75: firstIds.slice(0, 28) },
      };
  const firstEmployerCount = isEngineer ? 12 : 17;
  const secondEmployerCount = isEngineer ? 9 : 13;
  const thirdEmployerCount = isEngineer ? 7 : 11;
  const fourthEmployerCount = isEngineer ? 5 : 8;

  return {
    thread_id: isEngineer ? "mock-thread-engineer-texas" : "mock-thread-analyst-bangalore",
    brief: {
      role,
      location,
      summary: isEngineer
        ? "The Texas market shows steady demand for data engineers with cloud and distributed-data experience. Public salary coverage is sparse, so the estimate is directional; a focused, well-scoped role will help differentiate the opportunity."
        : "Bengaluru has a broad, active market for data analysts, with SQL and Python appearing most often across postings. Employers frequently pair analysis with dashboarding, creating room to stand out through clear ownership of business outcomes.",
      insights: [
        {
          category: "demand",
          finding: isEngineer
            ? "Demand is distributed across several employers, with most sampled postings appearing in the last month."
            : "Hiring activity is current and spread across a diverse set of employers rather than concentrated in one company.",
          confidence: "High",
          supporting_posting_count: isEngineer ? 45 : 78,
          evidence_ids: firstIds.slice(0, isEngineer ? 45 : 78),
          caveat: null,
        },
        {
          category: "compensation",
          finding: isEngineer
            ? "Compensation benchmarks rely on modelled estimates because too few postings disclose salary."
            : "Disclosed annual compensation clusters around the market median, with a meaningful middle-range spread.",
          confidence: "Medium",
          supporting_posting_count: isEngineer ? 13 : 28,
          evidence_ids: firstIds.slice(0, isEngineer ? 13 : 28),
          caveat: isEngineer ? "Treat the estimate as directional until validated with local candidates." : "A number of employers omit salary from the listing.",
        },
        {
          category: "skills",
          finding: isEngineer
            ? "Python, SQL, and AWS form the most consistent baseline across data engineering roles."
            : "SQL is the clearest baseline requirement, while Python and BI tools frequently round out the role.",
          confidence: "Low",
          supporting_posting_count: isEngineer ? 44 : 71,
          evidence_ids: skills[0].posting_ids,
          caveat: "Descriptions are partial snippets, so some skills may be undercounted.",
        },
        {
          category: "ad_strategy",
          finding: "Lead with the problems the hire will solve, then separate essential tools from desirable experience.",
          confidence: "Medium",
          supporting_posting_count: isEngineer ? 31 : 52,
          evidence_ids: firstIds.slice(0, isEngineer ? 31 : 52),
          caveat: null,
        },
      ],
      recommendations: {
        suggested_job_title: role,
        recommended_salary_band: isEngineer
          ? {
              minimum: 115000,
              maximum: 155000,
              currency: "USD",
              period: "annual",
              rationale: "Directional range informed by available postings; validate with candidates before publishing.",
            }
          : {
              minimum: 1_000_000,
              maximum: 1_600_000,
              currency: "INR",
              period: "annual",
              rationale: "Anchored to the disclosed market middle range, with room for role scope and experience.",
            },
        top_skills_to_lead_jd: isEngineer
          ? ["Python", "SQL", "AWS", "Spark"]
          : ["SQL", "Python", "Tableau", "Business communication"],
        ad_strategy_tip: "Make the first paragraph concrete: name the decisions this role will influence and the partners they will work with.",
      },
      hiring_outlook: {
        rating: isEngineer ? "Competitive" : "Favourable",
        reason: isEngineer
          ? "Cloud and distributed-data experience is in demand, while public pay evidence remains limited."
          : "A broad local candidate market offers several adjacent profiles to target.",
      },
      run_notes: {
        questions_asked: isEngineer ? ["Should I focus on a particular industry or work arrangement?"] : [],
        answers_received: isEngineer ? ["No preference"] : [],
        raw_postings_fetched: isEngineer ? 73 : 124,
        unique_relevant_postings_analyzed: total,
        duplicates_removed: isEngineer ? 8 : 19,
        irrelevant_removed: isEngineer ? 5 : 9,
        broadening_steps_taken: isEngineer ? ["Expanded the radius across Texas after the first pass."] : [],
        assumptions_and_caveats: isEngineer
          ? ["Salary estimates are modelled, not employer-disclosed.", "Search covers Texas broadly; city-level conditions may vary."]
          : ["Employer names may include recruiting agencies.", "Descriptions are partial source excerpts."],
        plan_edited_by_user: isEngineer,
        llm_model_used: "gemini-2.5-flash",
        fallback_used: false,
        adzuna_calls: 0,
        source_api_calls: 0,
        fallback_nodes: [],
        input_tokens: 0,
        output_tokens: 0,
        total_tokens: 0,
        llm_unavailable: false,
        deterministic_fallbacks: [],
      },
      llm_unavailable: false,
      generated_at: new Date().toISOString(),
    },
    stats: {
      demand: {
        total_relevant: total,
        posted_last_7d: isEngineer ? 7 : 18,
        posted_last_30d: isEngineer ? 32 : 67,
        pct_last_30d: isEngineer ? 53.3 : 69.8,
        top_employers: [
          { name: "Northstar Labs", count: firstEmployerCount, posting_ids: firstIds.slice(0, firstEmployerCount) },
          { name: "Meridian Group", count: secondEmployerCount, posting_ids: firstIds.slice(firstEmployerCount, firstEmployerCount + secondEmployerCount) },
          { name: "Juniper Systems", count: thirdEmployerCount, posting_ids: firstIds.slice(firstEmployerCount + secondEmployerCount, firstEmployerCount + secondEmployerCount + thirdEmployerCount) },
          { name: "Atlas Works", count: fourthEmployerCount, posting_ids: firstIds.slice(firstEmployerCount + secondEmployerCount + thirdEmployerCount, firstEmployerCount + secondEmployerCount + thirdEmployerCount + fourthEmployerCount) },
          { name: "Cedar Analytics", count: 4, posting_ids: firstIds.slice(49, 53) },
          { name: "Brightline", count: 3, posting_ids: firstIds.slice(53, 56) },
          { name: "OpenField", count: 2, posting_ids: firstIds.slice(56, 58) },
          { name: "Daybreak", count: 2, posting_ids: firstIds.slice(58, 60) },
        ],
        agency_share_pct: isEngineer ? null : 0,
        direct_employer_share_pct: isEngineer ? null : 100,
        evidence_by_metric: {
          total_relevant: firstIds,
          posted_last_7d: firstIds.slice(0, isEngineer ? 7 : 18),
          posted_last_30d: firstIds.slice(0, isEngineer ? 32 : 67),
          pct_last_30d: firstIds.slice(0, isEngineer ? 32 : 67),
          agency_share_pct: [],
          direct_employer_share_pct: [],
        },
      },
      salary,
      skills,
      data_quality_notes: ["Job-board coverage is directional and may not represent every active vacancy."],
      fx_rates_used: { timestamp: null, label: "No currency conversion required." },
      evidence_postings: Object.values(evidence).map((item) => ({ posting_id: item.uid, title: item.title, company: item.company, url: item.redirect_url })),
    },
    evidence,
  };
}

export const analystMock = makeBrief(false);
export const engineerMock = makeBrief(true);
