# Live shakedown: fetch coverage and Gemini fallback

Run date: 2026-12-12. Real Adzuna and Gemini credentials were loaded from the local `.env`; no credential values were printed or committed. Detailed outputs are under the gitignored `data/live_runs/` folders. The Adzuna matrix output is in the gitignored `data/adzuna_matrix_diag.txt`.

## Findings

The original 15-record runs were caused by the tool contract, not a shortage of Adzuna results. The approved plan had three title variants, while the model called `search_jobs` once per title with `pages=1`; the tool treated that argument as the page limit. Those runs also used five results per page and one page per query. This produced 15 raw postings, with 9 relevant for Data Analyst in Bangalore and 14 for Software Engineer in Austin.

Adzuna returned up to 50 records per page in both markets. Its 30-day match count was 212 for “data analyst” in Bangalore and 1,052 for “software engineer” in Austin, Texas. Bangalore’s result count is smaller than Austin’s, but it is not limited to 15 jobs. Page size, one-page tool calls, and the short run configuration caused the undercoverage.

## Adzuna location and date probe

The probe made 72 requests: 24 location and age combinations, up to three pages each. Every successful page returned 50 records except Bangalore’s final 7-day page, which was empty after 79 records had been collected. The page limit prevented measuring the complete 30-, 60-, and unfiltered result sets.

| Location | Country | 7 days | 30 days | 60 days | No date filter |
|---|---|---:|---:|---:|---:|
| Bangalore | India | 79 | 212 | 293 | 635 |
| Bengaluru | India | 79 | 212 | 293 | 635 |
| Bangalore, Karnataka | India | 79 | 212 | 293 | 635 |
| Karnataka | India | 80 | 214 | 295 | 642 |
| Austin, Texas | US | 377 | 1,052 | 1,569 | 2,468 |
| Texas | US | 1,527 | 4,057 | 6,013 | 9,145 |

The Adzuna results-per-page setting of 50 worked; the adapter now clamps requests to 50. For the 7-day Bangalore queries, page sizes were `50, 29, 0`; for Karnataka they were `50, 30, 0`. All other matrix runs filled all three probed pages. “Bangalore” and “Bengaluru” returned the same total; the adapter now normalizes the alias to Bengaluru and preserves the user’s original wording in run notes. The second broadening step widens Bangalore to Karnataka, not all of India.

The live matrix script prints each query, location, country, page, date window, redacted URL parameters, HTTP status, Adzuna total, page size, and stop reason. It never writes raw job records. See [diagnose_fetch.py](../scripts/diagnose_fetch.py).

## Before and after

| Request | Before: raw / relevant; calls; wall time | After: raw / unique / relevant; calls; wall time | Brief outcome |
|---|---|---|---|
| Data Analyst, Bangalore | 15 / 9; 3; not recorded | 114 / 111 / 87; 6; 46.81 s | Completed; deterministic evidence/confidence correction replayed against the saved real checkpoint |
| Engineer, Texas → Software Engineer, Austin area, USD, mid-level | 15 / 14; 3; not recorded | 149 / 142 / 134; 3; 53.38 s | Clarification and plan approval completed; statistics computed; brief writing failed after Gemini fallback 503 retries |

Both current plans used three related title variants, a 30-day window, target 100, and up to three pages per title. Python fanned out the first page for every approved title before checking the target. Bangalore needed six page requests because overlapping title searches left fewer than 100 unique raw postings after page one. Austin exceeded the target after one page per variant. Neither run broadened: the minimum relevant-posting threshold is 15 and both results were well above it. The unit test confirms 14 relevant postings trigger broadening and 15 do not; the thin-data graph tests confirm the second step actually searches Karnataka and expands the title query.

The first run’s live LLM draft had a skills insight with 23 “supporting postings” but only 20 distinct cited IDs, and it labeled those 20 records High confidence. The deterministic postprocessor now sets the count from distinct valid citations and recalculates confidence. For the Bangalore brief, the resulting labels are Demand High (87 cited postings), Skills Medium (20), Compensation Medium (7 disclosed salaries), and Ad Strategy Medium (23 cited postings). I replayed that deterministic postprocessing on the saved real checkpoint without another model call; the verifier and numeric-grounding checker both returned zero issues. This is an offline replay of the postprocessor, not a second end-to-end Gemini run.

The old API examples do not record wall time, so no before/after timing comparison is available. Their 15-record totals and page-size settings are recorded in [the API example notes](api_examples/README.md).

## Live run details

### Data Analyst, Bangalore

- Clarity check skipped clarification; the only pause was plan approval. No clarification questions or answers were recorded.
- Approved titles: `Data Analyst`, `Business Intelligence Analyst`, `Data Analytics Specialist`; Adzuna location `Bengaluru`, country `IN`; age 30 days; target 100; maximum three pages per title.
- The graph collected 114 raw records, removed 3 duplicates, and filtered out 24 irrelevant records, leaving 87 relevant postings. No broadening was needed. Three skill batches completed.
- All 114 records had `created`; seven had salary values. All seven were employer-disclosed and none were predicted. Raw salary coverage was 6.1%; disclosed salary coverage among relevant postings was 8.05%. The seven annualized INR values had no source currency or period field: currency was inferred from India, and period came from the documented magnitude heuristic. Median was INR 1,450,000; p25 INR 1,100,000; p75 INR 1,650,000. The salary sample is small and deserves candidate validation.
- Top skills: Business Intelligence 12, Data Analysis 11, Research 8, SQL 7, Data Engineering 6, Organization 6, Sales 6, Data Modeling 3, Databricks 3, Leadership 3, Microsoft Azure 3, PySpark 3, Python 3, Artificial Intelligence 2, Business Analysis 2.
- No `R` or `Go` appeared in the top 15. The five `C` mentions in the Austin result were valid C/C++ references in wireless-software postings, not matches inside ordinary words. “Organization” is broad and could be reviewed as a skill category; it is not a substring match.
- Live elapsed time was 46.81 seconds. Telemetry recorded 62,556 tokens (51,456 input and 11,100 output). It captured 18 model attempts: eight primary attempts and ten fallback attempts. The primary returned 429 quota errors; fallback recovered after two transient 503 responses in batch analysis.
- The saved ten-row salary sample uses salary-bearing postings first, then three no-salary examples. The rendered Markdown was checked after deterministic normalization: verifier errors 0; ungrounded numbers 0.

### Engineer, Texas → Austin

- Clarity paused with two specific questions: which engineering discipline, and whether Texas meant the US state or a city. Answers were “Software engineer, Austin area, USD, mid-level” and “Austin area, USD, mid-level.” The normalized, approved plan searched `Software Engineer`, `Software Developer`, and `Application Engineer` in Austin, Texas, US, for 30 days.
- The run collected 149 raw postings, removed 7 duplicates and 8 irrelevant records, and analyzed 134 relevant postings in four batches. No broadening was needed. All 149 records had `created`.
- All 149 raw postings contained a salary value: 34 were disclosed and 115 predicted. Among the 134 relevant postings, 31 were disclosed and 103 predicted (23.13% disclosed share). Salary period was absent from the raw salary fields; normalization relied mostly on the documented magnitude heuristic, with two explicit hourly cues and three explicit annual cues. Stats reported USD median $143,750, p25 $112,354.63, p75 $169,050, and one flagged outlier. The 31 disclosed records clear the configured High-confidence compensation sample threshold, but no final brief was produced, so these are statistics rather than an approved narrative recommendation.
- Top skills: Elasticsearch 12, C++ 8, Communication 7, Linux 7, Organization 7, Collaboration 6, Java 6, Python 6, C 5, .NET 3, Accounting 3, C# 3, Customer Support 3, Machine Learning 3, Networking 3. All five `C` records explicitly mention C/C++ in software-engineering contexts. No `Go`, `R`, or `Excel` appeared in the top 15. Organization is a generic soft skill and should be reviewed before featuring it.
- Relevance sanity check found three manager/director software-engineering titles; all were dropped by the plan’s `manager`/`director` exclusions. No Engineering Manager was kept in the Software Engineer sample.
- The run took 53.38 seconds and reported 19,130 tokens (14,405 input and 4,725 output) across 19 model attempts. Brief writing failed after the primary quota failure and two fallback 503 attempts. The graph checkpoint remains at `write_brief`; verifier and Markdown number-grounding are not applicable because there is no completed brief.

The ten salary samples for each run, removal examples, top skills, telemetry, and stats are in their run’s `stats.json`. The full raw postings remain only in the ignored SQLite checkpoint; none are committed.

## Gemini fallback and quota findings

The configured model names, `gemini-3.8-flash` and `gemini-3.5-flash-lite`, exist in Google’s current [model catalog](https://ai.google.dev/gemini-api/docs/models). The live primary errors were `GoogleRateLimitError` / HTTP 429 quota exhaustion, not invalid model names, malformed JSON, or schema validation. Gemini 3.5 Flash-Lite returned HTTP 503 `UNAVAILABLE` during some calls; one jittered retry let the Bangalore run finish but Austin’s final fallback still failed. No malformed structured response was observed.

Telemetry now records node, model, attempt, latency, token usage when supplied, redacted error class/message, retry delay, and malformed-response prefix only when output is malformed. Run notes include fallback nodes and total input/output tokens. Network failures and retries do not expose credentials.

Google documents RPM, input TPM, and RPD as project-scoped limits and says RPD resets at midnight Pacific. The exact active limits vary by model, billing tier, and project, are not guaranteed, and are shown in the [AI Studio rate-limit dashboard](https://aistudio.google.com/rate-limit?timeRange=last-28-days); they cannot be read from an API key in `.env`. The live 429 confirms the configured project had exhausted a quota, but the error available to this run does not identify whether the active limit was RPM, TPM, or RPD. I therefore cannot give a numeric free-tier limit for these particular keys. See Google’s [rate-limit documentation](https://ai.google.dev/gemini-api/docs/rate-limits).

Both runs stayed below the 90-second target. A full sample run still makes several LLM attempts, especially one extraction call per skill batch; the Bangalore run used roughly 62.6k tokens. The safe call reduction already implemented is to let the model authorize one fetch-tool call while Python fans out across all approved title variants and pages, rather than asking the model to choose each page. I left batch size and clarification/planning separation unchanged because larger batch outputs risk truncation and merging those prompts weakens the human clarification/approval boundaries. Check the project dashboard before another full demo; the current quota error means a second run may fail even with the new retries.

## Changes committed

- `86592a9` — deterministic paging across approved variants, location normalization, query/page and API-call caps, and Bangalore-to-Karnataka broadening.
- `f28db06` — redacted LLM attempt telemetry, token accounting, and fallback nodes in run notes.
- `a0b9367` — jittered retry for transient provider 5xx responses before fallback.
- `3b43ebb` — deterministic evidence-count/confidence correction and grounded no-salary percentage.
- `a55ed2e` — only malformed outputs receive a malformed-response prefix.
- `b5f3ff8` — confidence/citation verifier and grounded-citation count handling in the numeric checker.

Validation after these fixes: `python -m ruff check .` passed; `python -m pytest -q` passed (81 tests). Live artifact JSON and SQLite checkpoint data are gitignored.

## Remaining weak points and judgement calls

1. The active Gemini quota is exhausted for the primary model, while the fallback had intermittent 503 capacity errors. Check AI Studio’s active project limits before the next sample run.
2. Seven disclosed INR salaries are enough for the configured Medium compensation label, but they are thin evidence for a production pay recommendation; validate with candidates.
3. Adzuna omits salary currency and period in these records. Currency is inferred from country and annualization uses a documented magnitude heuristic; unusual contracts could be misclassified.
4. Employer/agency classification remains heuristic. This run’s direct-employer share should not be treated as independently verified.
5. “Organization” and similar generic soft skills may be less useful than technical lead skills. Review them before turning the brief into a job description.
6. The Austin run has complete fetch and stats evidence but no final narrative because both models were unavailable at brief-writing time.

For genuinely thin future searches, the documented ladder broadens related titles first, then location to Karnataka or a US region/state and age to 60 days. Jooble is not configured; it remains a possible US fallback after a key is supplied.

## Interview questions

1. **Why did the first runs collect only 15 postings?** The tool obeyed `pages=1` from each of three model tool calls and returned five rows per request; Adzuna could return 50 per page.
2. **How did you avoid letting an LLM control pagination?** The approved plan supplies title variants and limits; a single tool call fans out deterministic page requests until the target, empty page, or run cap.
3. **How do you protect against duplicate or repeated writes?** State merges raw records by source-qualified UID, preserving first-seen ordering; this makes parallel and repeated updates idempotent.
4. **Why does Gemini fallback still appear in the run?** The primary project quota produced 429s. The fallback remains the safety net; it recovered for Bangalore after transient 503s but was unavailable through Austin brief writing.
5. **How do you keep the final brief evidence-backed?** Code sets support counts from distinct valid citation IDs, recalculates confidence from deterministic thresholds, and the verifier plus numeric-grounding script check claims before rendering.

## LLM outage behaviour (2026-12-12)

### Load and limits

| Run | Clarity | Planner | Fetch agent | Skill batches | Brief writer | Total calls | Input / output tokens |
|---|---:|---:|---:|---:|---:|---:|---:|
| Bangalore, saved live checkpoint | 2 (297 / 73) | 2 (336 / 94) | 2 (435 / 45) | 7 (11,701 / 4,253) | 5 (38,687 / 6,635) | 18 | 51,456 / 11,100 |
| Texas, original plus successful checkpoint retry | 4 (614 / 146) | 2 (358 / 97) | 2 (438 / 46) | 11 (12,995 / 4,436) | 3 (37,316 / 4,175) | 22 | 51,721 / 8,900 |

Parentheses are approximate input/output tokens from provider usage metadata; failed attempts often report zero tokens, so actual billed tokens may be higher. These totals include fallback attempts. There was no separate brief repair call. Texas initially failed at `write_brief`; resuming the same persisted thread with `graph.stream(None, same_config)` completed the brief on the fallback model. The retry added one successful 41,491-token brief attempt and did not re-fetch postings. Its verified output is in `data/live_runs/20261212T104240Z_texas_checkpoint_retry/`; the telemetry export and per-node usage table are in `data/live_runs/20261212T104423Z_texas_checkpoint_retry/`. Both folders are gitignored. A later export-only run confirmed the checkpoint was complete and made no model calls.

The saved Texas analysis fan-out had four `Send` batches, so it could schedule four batch nodes together before pacing. The new `max_concurrency` config is supported by the installed `langchain_core.runnables.config.RunnableConfig` and is set to 2 by default through `MAX_PARALLEL_BATCHES`; it limits concurrent graph calls. The process-wide LLM token bucket defaults to `LLM_MAX_RPM=15`. It prevents bursts across threads in one server process, but it is not distributed across multiple server workers or machines.

Stored primary errors identify HTTP 429 quota exhaustion, but do not say whether the consumed limit was RPM, input TPM, or RPD. Stored fallback HTTP 503 `UNAVAILABLE` errors identify transient service overload. The telemetry does not expose the Google project billing tier, key tier, or active numeric limits; inspect the AI Studio project rate-limit dashboard. Model names were `gemini-3.8-flash` and `gemini-3.5-flash-lite`.

### Degraded behaviour and demo controls

- A failed brief draft now produces a deterministic MarketBrief from MarketStats, uses only observed counts and evidence IDs, marks `llm_unavailable=true`, and passes the normal evidence and number checks. Its outlook rule is explicit in `deterministic_brief`: fewer than 15 relevant postings means Hard to fill; otherwise low 30-day activity (<20%) or top-employer concentration (>=35%) means Competitive; remaining markets are Favourable. These are transparent demo heuristics, not validated hiring forecasts.
- Clarity and planning have deterministic fallbacks after structured calls fail. Skill extraction can be `auto|on|off`; auto skips the LLM per batch when dictionary coverage is at least 70%, and extraction failures retain dictionary evidence.
- `GEMINI_EXTRA_API_KEYS` supports a local comma-separated key pool for fallback-model calls. Keys are not stored in source. If the keys belong to the same Google project, they share the same quota and will not restore capacity. The three key strings pasted into chat were not copied into files; treat posted credentials as exposed and revoke/replace them before use.
- `POST /api/runs/{thread_id}/retry` resumes an errored run from its last checkpoint. `scripts/retry_saved_run.py` exercised the saved Texas thread: it resumed at brief writing, kept all 134 relevant postings, and completed. No Adzuna refetch occurred. This proves a successful checkpoint retry with today's available quota, not successful degraded-mode live API execution.
- `scripts/preflight.py` checks credentials without printing them, pings both configured models and Adzuna markets, and checks SQLite write access. `GET /health?deep=true` repeats cheap provider checks at most once every 15 minutes. For offline demos, `DEMO_REPLAY=true` enables `/api/replay`, which is visibly marked `replay: true` and walks through two sample pauses before serving a saved finished Bangalore brief.

### Verification and remaining live checks

The resumed Texas brief passed `verify_brief` with zero issues and `scripts/check_brief_numbers.py` reported zero ungrounded numbers. It used the same saved Texas statistics and fetched evidence; its generated Markdown is in the checkpoint-retry artifact folder. Automated fakes cover quota retry hints, invalid model names, deterministic fallbacks, skill failure, retry continuation, and replay pauses. The full suite and lint are listed in the final task report.

I did not run a new full fetch for Texas with an intentionally invalid live model or `LLM_MAX_RPM=1`: the invalid-model and pacing paths are covered without spending provider quota, and the successful saved-checkpoint retry was the cheaper live check. This leaves live end-to-end failure under a deliberately wrong model as an unperformed demo scenario.

## Final backend verification (2026-12-12)

The earlier paragraph above records the pre-verification state. This section supersedes its two unperformed checks. Runs used the local `.env`; no key values were included in output. The primary `gemini-3.8-flash` hit the Google free-tier per-model daily request limit (reported limit 20); `gemini-3.5-flash-lite` remained available and handled the run. No alternate key was tried.

### Efficiency diagnosis and change

The saved `7` Bangalore and `11` Texas skill counts were provider attempts, including primary quota rejections, transient 503 retries, and fallback requests. They were not 7/11 distinct `Send` workers, title variants, pages, or broadening rounds. The actual saved fan-outs were 3 batches for Bangalore and 4 for Texas. Deduplication and relevance filtering run after fetch/broadening; `Send` is emitted once the final unique set reaches the threshold. The batch router now defensively de-duplicates by posting UID before both threshold checks and batching. Regression coverage proves a duplicate UID is scheduled once and the batch count is `ceil(unique postings / BATCH_SIZE)`.

Bangalore's 5 brief-writer attempts were two logical drafts: the initial draft and the single verifier repair. The saved result retained a confidence mismatch after that repair path failed. Texas's original 3 writer attempts were retries for one draft; the later checkpoint retry's successful draft was separately counted in the saved aggregate. The writer previously received the full `evidence_postings` ledger, including long URLs, even though metric evidence arrays already supplied the IDs it needed. The prompt now omits this duplicate ledger. Salary-band bounds, currency, period, and rationale come from deterministic salary statistics. The writer prompt also forbids generic unsupported percentages. A clean fresh Texas run and regression test both finish with one logical writer draft and zero verification issues.

`BATCH_SIZE` was 40 for these live runs. “Attempts” below count provider calls recorded in telemetry, including zero-token primary quota failures. Token counts are provider-reported input/output totals; failed attempts commonly report zero. The before runs are the saved artifacts from the earlier shakedown. After runs are fresh post-fix runs; posting counts vary with the live Adzuna result set.

| Request / node | Before attempts (input / output tokens) | After attempts (input / output tokens) |
| --- | ---: | ---: |
| **Data Analyst, Bangalore** — clarity | 2 (297 / 73) | 2 (297 / 49) |
| Planner | 2 (336 / 94) | 2 (336 / 97) |
| Fetch agent | 2 (435 / 45) | 2 (437 / 45) |
| Skill extraction | 7 (11,701 / 4,253), 3 batches | 4 (10,592 / 3,247), 3 batches; one batch used dictionary-only mode |
| Brief writer | 5 (38,687 / 6,635), 2 drafts | 2 (13,567 / 3,158), 1 draft |
| **Total** | **18 (51,456 / 11,100)** | **12 (25,229 / 6,596)** |
| **Engineer, Texas** — clarity | 4 (614 / 146) | 4 (604 / 159) |
| Planner | 2 (358 / 97) | 2 (348 / 169) |
| Fetch agent | 2 (438 / 46) | 2 (442 / 46) |
| Skill extraction | 11 (12,995 / 4,436), 4 batches | 6 (13,274 / 4,635), 3 batches |
| Brief writer | 3 (37,316 / 4,175), 1 draft plus checkpoint retry | 2 (18,380 / 3,210), 1 draft |
| **Total** | **22 (51,721 / 8,900)** | **16 (33,048 / 8,219)** |

Fresh Bangalore analyzed 87 unique relevant postings in 68.77 seconds with no verifier errors. Fresh Texas analyzed 96 in 74.51 seconds with no verifier errors; the scripted clarification answer and plan approval were used. Every node fell back from the primary quota rejection to the configured fallback. Neither fresh run used deterministic outage output. Artifacts are in `data/live_runs/20261212T114204Z_data_analyst_bangalore_efficiency_recheck/` and `data/live_runs/20261212T114423Z_engineer_texas_final_backend/`.

### Live failure paths and preflight

- A fresh Texas run with process-only `LLM_MAX_RPM=1` completed with 108 relevant postings in **1,026.87 seconds (17m 07s)**. It used 18 recorded attempts and 66,402 reported tokens (57,385 input / 9,017 output). The shared limiter paced primary quota rejections and fallback calls alike. That run preceded the final salary-rationale wording fix and retained one verifier warning; the subsequent normal-rate Texas run above passed verification with no repair.
- With process-only `GEMINI_MODEL=not-a-real-gemini-model-codex-check`, the structured call failed fast with: `Configured primary model 'not-a-real-gemini-model-codex-check' is invalid or unavailable; correct GEMINI_MODEL.` The environment override was confined to that process. Its redacted result is in `data/live_runs/20261212T112115Z_wrong_model/result.json`.
- `scripts/preflight.py` completed with `PYTHONPATH=src`. It reported: primary key configured; fallback model configured; primary call failed with HTTP 429 free-tier daily quota exhaustion; fallback call passed in 1.15s; Adzuna India and US passed with one result each; both SQLite paths were writable. The script printed no secrets. Exit status was 1 because the primary model check failed.

The fresh live artifacts are gitignored. For future quota issues, enable billing on the single Google project and set a budget alert. Same-project keys share quota; Scoutline has removed extra-key rotation rather than using key changes to work around limits.
