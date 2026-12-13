# Scoutline: a human-in-the-loop talent market scout

Scoutline helps a customer success manager explain a customer's hiring market with more than a raw job count. It turns a role and location into a reviewed search plan, deterministic market statistics, and a brief with an evidence trail. It is a decision aid, not a forecast or a Joveo integration.

## Architecture

The backend is a LangGraph `StateGraph` with typed `ScoutState`. FastAPI starts graph runs and resumes them through the same `thread_id`. The React/Vite frontend displays progress, pauses, briefs, and evidence. SQLite is the no-setup default; MongoDB is optional for accounts and restart-safe shared checkpoints.

The model assesses clarity, proposes a plan, extracts skills, and writes narrative. It does not control pagination or market arithmetic. After plan approval, Python pages the approved searches within limits, deduplicates source IDs, filters relevance, and decides whether to broaden. Analysis workers extract skill evidence. Python computes demand, recency, salary distributions, confidence, and evidence IDs. A verifier checks citations, counts, confidence, salary bounds, and numeric claims before JSON and Markdown are returned.

## Human checkpoints

An unclear request pauses for specific answers. A second interrupt presents the plan before postings are fetched; a person can approve it or make a validated edit. Both pauses persist and resume on the same graph thread. The API can also retry an eligible failure from its checkpoint, avoiding a repeated search when the saved work is sufficient.

## Failure modes and fixes

Early Data Analyst, Bangalore runs showed only 15 postings. The cause was the tool contract: the plan had three title variants, but the model called the tool once per title with `pages=1`; the adapter also requested five rows per page. Adzuna could return 50 per page. Python now pages approved variants within explicit caps. The fresh Bangalore shakedown analyzed 87 relevant postings in 68.77 seconds; the fresh Engineer, Texas run analyzed 96 in 74.51 seconds. Counts and timings vary by live results.

The primary Gemini project later exhausted its daily request quota. A fallback recovered in some runs, but a saved Texas run failed while writing after fallback service errors. Resuming the checkpoint completed the brief without fetching postings again. A separate deterministic outage path can build a clearly labelled brief from saved statistics without changing the numbers. In this submission pass the primary preflight returned HTTP 503 `UNAVAILABLE`, so I did not create fresh healthy sample folders.

An early narrative invented a percentage and overstated distinct supporting postings. The postprocessor now counts distinct valid citations and recalculates confidence deterministically; the verifier and number checker compare the result with evidence and saved statistics. In the earlier telemetry, seven Bangalore and eleven Texas skill-extraction attempts were provider calls, including retries and fallback requests. The graph actually scheduled three and four batches. Separating provider attempts from graph work made the performance report accurate.

Salary data is also incomplete: postings often omit pay or its period. Predicted salaries are not mixed with employer-disclosed values. The UI leaves the numerical band empty when too few usable disclosed values support quartiles, and explains sparse coverage or inferred units. The outlook label is a documented heuristic, not a validated prediction.

## Next steps

I would label search relevance with human reviewers, measure precision and coverage across markets, and improve salary-period provenance before treating the output as operational advice. I would also test provider limits on the intended deployment tier. The goal is to keep human approval, deterministic calculations, and inspectable evidence as the project grows.
