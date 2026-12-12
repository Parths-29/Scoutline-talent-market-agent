# Live shakedown report

**Run date:** 2026-12-12. Live data and model runs are saved under the gitignored `data/live_runs/` folder. The smoke script used one page per query; the intended 10-result cap applied to the first run. A fresh process used for Texas recovery loaded the normal 50-result setting, so that page returned 50 postings.

## What ran

| Request | Live result | Post-fix deterministic replay |
| --- | --- | --- |
| Data Analyst, Bangalore | Two Adzuna pages of 10 each; 20 raw postings. The clear request skipped clarification. The plan was approved, then widened twice. The old deduper reported 4 removed and the relevance filter removed 3, leaving 13. No salary fields were present; all 20 had `created`. | The corrected deduper removes 3 exact duplicates; 3 irrelevant titles remain filtered, leaving 14 relevant postings. This is still a thin sample and confidence should remain Low after two broadenings. |
| Engineer, Texas | The clarity judge asked “Which engineering field should I research?” and “Do you mean the U.S. state of Texas, or a different location named Texas?” The supplied answer resolved to Software Engineer, Austin, US. The plan pause was approved. Adzuna returned one page of 50. | The old deduper collapsed 15 records and produced a 35-posting brief. With the corrected deduper, all 50 titles are distinct and relevant; none are duplicates or irrelevant. A new statistics and brief pass is needed before using this result. |

Fifty results per page worked in the Texas run, and the saved probe fixtures contain 50-result India and US pages. This confirms that 50 works; this shakedown did not request more than 50, so it does not establish Adzuna’s hard maximum. The live Bangalore run deliberately requested 10 per page.

The Bangalore plan's final location is India because it took both configured broadening steps. Its title variants were Data Analyst, Business Intelligence Analyst, Data Analytics Specialist, and Data Analyst jobs. The approved Texas plan targeted Austin, used Software Engineer/Software Developer/Full Stack Engineer variants, and excluded unrelated engineering disciplines. The smoke harness supplied the same compound answer to both Texas questions, so the saved answers list contains it twice; the latest script now splits the follow-up across the two questions. The Texas answer included “mid-level,” but that seniority was missing from the approved plan. This is fixed in the planner now; see the fixes below.

## Adzuna and salary observations

The live Bangalore search had **0/20 postings with salary values (0%)**; none were predicted because none were present. The live US page had salaries on **50/50 raw postings (100%)**: 44 predicted and 6 employer-disclosed. On the corrected 50-posting US set, deterministic salary stats are 6 disclosed and 44 predicted, with a USD annualized median of **$169,000**, p25 **$138,750**, and p75 **$197,000**. Those annual values depend on the period heuristic below, not an Adzuna period field.

All 20 India and all 50 US raw postings included `created`. For the US salaries, the source period was `unknown` on all 50 records. The normalizer inferred an annual basis from amount magnitude for 48, and found an explicit annual cue in 2 descriptions. Adzuna omitted currency on these salary records, so the normalizer inferred USD from the US country code. India had no salary in the live run, so the INR examples below come from the saved earlier 50-result India probe fixture, where 6 postings had salary fields. Its six values were non-predicted and had unknown source periods.

Ten salary examples for visual review (six saved INR probe rows and four seeded samples from the live US run):

| Market | Posting title | Raw min–max | Predicted? | Normalized annual | Detected basis |
| --- | --- | ---: | :---: | ---: | --- |
| India fixture | Sr. Data Analyst | INR 1,200,000–2,000,000 | No | INR 1,600,000 | Magnitude heuristic |
| India fixture | Senior Data Analyst | INR 1,100,000–1,800,000 | No | INR 1,450,000 | Magnitude heuristic |
| India fixture | Clinical Data Analyst | INR 700,000–1,500,000 | No | INR 1,100,000 | Magnitude heuristic |
| India fixture | Senior Clinical Data Analyst | INR 700,000–1,500,000 | No | INR 1,100,000 | Magnitude heuristic |
| India fixture | Business Analyst Data Analyst | INR 600,000–600,000 | No | INR 600,000 | Magnitude heuristic |
| India fixture | Data Operation Analyst | INR 1,900,000–2,000,000 | No | INR 1,950,000 | Magnitude heuristic |
| US live | Senior Software Engineer, AI Platform | USD 202,331–202,331 | Yes | USD 202,331 | Magnitude heuristic |
| US live | Principal Software Engineer, Infrastructure Platform | USD 222,582–222,582 | Yes | USD 222,582 | Magnitude heuristic |
| US live | Principal Software Engineer, Vector Search | USD 126,200–126,200 | Yes | USD 126,200 | Magnitude heuristic |
| US live | Software Engineer | USD 109,428–116,209 | No | USD 112,819 | Magnitude heuristic |

The results look plausible as annual US salaries and INR lakh-per-year ranges, but the source does not identify the period; these are assumptions to validate against provider documentation or employers. The actual live India sample offers no way to check INR normalization. Full seeded samples, raw salary fields, and period labels are in each run’s `stats.json`.

## Dedupe, relevance, and skills

The Texas live run’s original removal audit included these ten records, all labelled `near_duplicate` because descriptions had high token overlap:

| Removed title | Old reason |
| --- | --- |
| Confluent - Staff Software Engineer - Infrastructure | Same employer and boilerplate description similarity |
| Architect Software Engineer | Same employer and boilerplate description similarity |
| Principal Software Engineer - Vector Search | Same employer and boilerplate description similarity |
| Senior Software Engineer - Performance Tuning | Same employer and boilerplate description similarity |
| Principal Software Engineer - Performance Tuning | Same employer and boilerplate description similarity |
| Senior Software Engineer - Vector Search | Same employer and boilerplate description similarity |
| Java Software Engineer | Same employer and boilerplate description similarity |
| Senior Software Engineer – Java & API Security | Same employer and boilerplate description similarity |
| Senior Software Engineer - Query Engine, Database Internals | Same employer and boilerplate description similarity |
| Senior Software Engineer - IAM - Control Plane - Platform | Same employer and boilerplate description similarity |

These are visibly distinct openings. For example, Vector Search, Search Infra, Storage Engine, and Performance Tuning roles at Elastic were being collapsed together. The fix now requires the normalized employer, title, and city to match before description similarity can mark a near duplicate. Replaying the same US raw records removes **0** and leaves **50** relevant postings. The Bangalore replay removes 3 exact duplicates rather than the old 4. The relevance filter removed 3 Bangalore titles (two Product Owner roles and one Contact Center Ops manager); these do not match Data Analyst. It removed 0 US roles. No Engineering Manager title appeared in the returned US sample, and I did not find good software engineer roles dropped by relevance filtering.

Pre-fix top skills from the India 13-posting brief were Business Intelligence (4), Data Modeling (2), Sales (2), SQL (2), then Automation, Credit Risk, Data Analysis, Data Mining, DAX, Documentation, ERP, Master Data Management, PL/SQL, Power BI, and Power Query (1 each). The pre-fix US 35-posting analysis ranked C++ (6), Python (5), C (4), Communication (4), Linux (4), Java (3), then 4G LTE, 5G NR, Collaboration, dbt, Elasticsearch, Fivetran, Google Cloud Platform, Machine Learning, and Organization (2 each). The US list must be recomputed for all 50 after the dedupe fix.

I found no R, Go, or Excel false positives in the top 15. The four C matches in the returned raw records occur in explicit C/C++ contexts, including `Software Engineer(C,C++)`; no bare “C” word match was observed. The `excel` substrings inspected were inside “excellent,” and word boundaries prevented a Microsoft Excel match. “Sales” is broader: it appears in analyst/business context and is worth reviewing as a domain label, but the sample did not show an obvious count inflation from ordinary prose.

## Brief, grounding, and failure behavior

The reusable numeric checker reports **0 ungrounded numeric tokens** for each saved Markdown brief when compared by value with its `stats.json`. That check does not establish that a number is used for the right meaning. The live Bangalore brief rendered `INR 0–0 per annual` despite having no salary observations; the current verifier now flags that as an unsupported salary band. Salary bounds are now optional and the renderer says “Not available” when percentiles do not exist.

The old Texas brief says 35 relevant postings and recommends USD 135,000–188,000. After the dedupe correction, that brief is stale: the same records yield 50 relevant postings and a corrected salary band of USD 138,750–197,000. Its verifier also found one confidence mismatch (“Insight 3 confidence is Medium” where the rule requires Low). Primary Gemini quota was exhausted, and the fallback repair request hit a 504 deadline. The original repair error stopped the graph; a fix now retains the already generated first draft, records the repair failure, and lets verification attach unresolved issues as caveats. The saved Texas brief is therefore a diagnostic artifact, not a client-ready deliverable.

| Failure probe | Result |
| --- | --- |
| Deliberately invalid Adzuna credentials | A live one-result request returned `Adzuna rejected the search with HTTP 401`; no credentials appeared in the error. A mock 401 regression test also passes. |
| HTTP 429 / source unavailable | The mocked 429-then-200 test succeeds on its second attempt. The 503 exhaustion test confirms three attempts then a safe `JobSourceError`. |
| Malformed structured LLM output | Existing fake-model tests exercise primary retry and fallback; these pass without live provider calls. |
| SQLite pause/restart | A fake graph pauses for clarification, closes its SQLite connection, opens a new saver/graph, reads the pending interrupt, resumes with `Command(resume=...)` on the same thread, and finishes. This simulates a fresh process via a reopened connection; it does not SIGKILL a real OS process while paused. The live Texas run also survived a process exit in its SQLite thread and was read from a separate Python process. |

All run artifacts are under `data/live_runs/`, which is gitignored. The observed maximum page count was 50. The app cap kept the Bangalore smoke small; Texas recovery used the regular 50-result setting and fetched one page. The India run took **253.79 seconds**, mostly Gemini waits: clarity about 28.6s, planning 13.9s, five fetch-agent turns about 114.8s, skill extraction about 40.6s, and brief writing about 50.1s. Its fetch-agent responses report 6,689 tokens (6,163 input, 526 output); structured-call token usage is not exposed by current telemetry, so that is not the total. Texas had no trustworthy end-to-end wall timer because the run failed at quota and was resumed manually; its fetch-agent response metadata totals 1,238 tokens only. No billing/cost totals are available from this run.

For a cheaper/faster next run, keep one page per query and test a lighter model as primary; the observed primary calls took 14–50 seconds, while several fallback calls completed in 2–8 seconds. Reduce title variants to the minimum 2 before lowering the batch size: the India run had one batch, so smaller batches would not address its dominant waits. Re-run the Texas plan and brief after the dedupe fix, because confidence and compensation numbers changed.

## Fixes made

Each defect received its own commit and regression test:

- `136644b` — remove Gemini-incompatible `parallel_tool_calls` from tool binding.
- `719e391`, `e1e304f`, `104438b` — give Gemini a user message, keep it last in the turn, and preserve the user turn before function calls in history.
- `0c98ca8` — represent missing salary bounds as null, render “Not available,” and verify that unsupported pay bands are rejected.
- `ce39112` — use the configured Gemini fallback for fetch-agent errors; if both fail, keep existing postings and record a safe error.
- `6f2f29a` — retain a valid first brief when its one repair call fails, then attach unresolved checks as caveats.
- `6bdeb0a` — explicitly allowlist Scoutline Pydantic state models in SQLite serialization; the restart test no longer emits unregistered-type warnings.
- `1007f16` — require title/city identity before near-dedupe so boilerplate does not erase distinct openings.
- `6c996a4` — pass clarification answers to planning and preserve explicitly stated seniority.

The smoke script and grounding checker are in `scripts/live_smoke.py` and `scripts/check_brief_numbers.py`. A bad-key test, SQLite restart test, salary-band tests, fetch-node fake-model tests, and live diagnostic checker test were added. Data artifacts remain local and ignored.

## Still weak and judgement calls

1. **Salary-period inference:** Unknown source periods are often annualized by magnitude. This appears plausible for these amounts but is an assumption. Recommendation: keep it labelled and validate hourly/monthly edge cases before presenting narrow salary ranges.
2. **Confidence thresholds:** The 40-posting High threshold and broadening penalty are product choices, not facts. Recommendation: retain conservative Low confidence for the 14-posting broadened India sample; review thresholds with the assessment rubric rather than changing them to improve labels.
3. **Near-dedupe tradeoff:** The revised rule is intentionally conservative; it may leave true reposts with slightly different titles. Recommendation: require same title/city and keep source URL/UID matching as the stronger duplicate evidence.
4. **Employer classification:** The agency/direct split uses explicit labels plus heuristics; it is not verified. Recommendation: describe it as indicative or omit it when weakly supported.
5. **LLM runtime and quotas:** Tool-call and structured-output requests are slow, tokens are only partially captured, and the primary free-tier quota was exhausted during this shakedown. Recommendation: use fewer variants, a tested lighter primary model, and record usage metadata for every structured call.

## Five interviewer probes

1. **Why did the first near-dedupe logic lose real postings?** It compared same-employer descriptions with token-set similarity; templated text outweighed distinct job titles. I now require matching normalized employer, title, and city before comparing snippets.
2. **How do you report salary when Adzuna omits the period?** Keep raw values and the unknown period, infer annual only through documented cues or magnitude rules, and disclose the assumption. The INR live sample had no salaries, so it cannot validate INR from that run.
3. **Why did the Texas brief not become client-ready?** Primary quota was exceeded, fallback handled the first draft but timed out during its repair, and the verifier still found a confidence mismatch. The corrected dedupe also invalidated the earlier counts, so the report marks it provisional.
4. **What does the restart test prove?** The SQLite checkpoint preserves the paused state and interrupt across a new saver/graph connection; the resumed run uses the same thread ID and `Command(resume=...)`.
5. **How would you lower latency without weakening evidence?** Use a lighter model after benchmarking, limit each plan to two strong variants and one page for a smoke run, and retain deterministic filtering and validation. The batch was already a single batch, so reducing batch size is not the first optimization.
