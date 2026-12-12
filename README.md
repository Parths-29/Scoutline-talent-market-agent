# Scoutline

Scoutline is a human-in-the-loop talent market research assistant. It clarifies a hiring request, proposes a bounded search plan, collects job postings, computes market metrics in Python, and produces an evidence-backed brief in JSON and Markdown.

## Setup

Use Python 3.11 or later. Install the project and its pinned runtime dependencies:

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -e .
Copy-Item .env.example .env
```

Fill in `GEMINI_API_KEY`, `ADZUNA_APP_ID`, and `ADZUNA_APP_KEY` in `.env`. `JOOBLE_API_KEY` is optional and enables a US fallback when Adzuna fails or returns no results. Keep `.env` local; it is ignored by Git. The default Gemini model is `gemini-3.8-flash`; `GEMINI_MODEL` and `GEMINI_FALLBACK_MODEL` can override model choices.

For provider outages, add separately issued Gemini keys to the local comma-separated `GEMINI_EXTRA_API_KEYS`. Scoutline only tries these with the configured fallback model after the primary and regular fallback attempts fail; keys are never written to logs. Multiple keys from the same Google project share that project's quotas, so key rotation does not guarantee additional capacity. Keys pasted into chat should be treated as exposed: revoke them and create replacements before using this feature.

LLM safety controls: `LLM_MAX_RPM` defaults to 15 model requests/minute and uses one process-wide token bucket; `MAX_PARALLEL_BATCHES` defaults to 2 and is passed as LangGraph's `max_concurrency`; `LLM_SKILL_EXTRACTION` is `auto` (default), `on`, or `off`. Auto mode skips long-tail LLM extraction when dictionary matching covers at least 70% of postings in a batch. Batch size is capped at 60.

The checkpoint database is stored at `data/checkpoints.db` by default. The application creates the directory and database when the graph is first initialized.

## Run from the command line

```powershell
python -m scoutline.cli "Data Analyst, Bangalore"
```

The CLI pauses for clarifying answers when needed, presents the proposed search plan for approval, and prints progress by node. It writes `<thread-id>.json` and `<thread-id>.md` under `outputs/` by default. Use `--thread-id` to resume an existing run, `--auto-approve-plan` for sample generation, or `--json-out PATH` and `--md-out PATH` to set output files.

## HTTP API

Start the backend:

```powershell
uvicorn scoutline.app:app --reload
```

The API executes the graph in a worker thread and uses the same durable SQLite checkpoint factory as the CLI. Resume a paused run with the same thread ID. The frontend contract is under `/api`; older `/runs` routes remain as a compatibility layer for the current Copilot UI.

| Endpoint | Purpose |
| --- | --- |
| `GET /health` | Liveness and configured-service booleans, without exposing keys |
| `GET /health?deep=true` | Rate-limited (15 minutes) live Gemini, Adzuna, and SQLite checks |
| `POST /api/runs` | Start a background run; accepts `request`, optional `currency`, `seniority`, `work_mode` |
| `GET /api/runs/{thread_id}` | Check status, fixed progress, pause payload, and completed brief/statistics/evidence |
| `POST /api/runs/{thread_id}/resume` | Resume the pending clarification or plan approval on the same thread |
| `POST /api/runs/{thread_id}/retry` | Retry an errored run from its latest saved graph checkpoint |
| `POST /api/replay` | Start an explicitly labelled saved sample with two demo pauses; no live services are called (set `DEMO_REPLAY=true`) |
| `GET /api/evidence/{thread_id}/{posting_uid}` | Fetch one referenced posting summary |
| `GET /api/runs/{thread_id}/download.json` | Download the validated MarketBrief JSON |
| `GET /api/runs/{thread_id}/download.md` | Download the rendered Markdown brief |

Example clarification and plan-approval flow (poll `GET` until it is paused or done):

```powershell
$run = Invoke-RestMethod -Method Post http://localhost:8000/api/runs -ContentType 'application/json' -Body '{"request":"Engineer, Texas"}'
$id = $run.thread_id
Invoke-RestMethod http://localhost:8000/api/runs/$id
Invoke-RestMethod -Method Post http://localhost:8000/api/runs/$id/resume -ContentType 'application/json' -Body '{"value":["Software engineer, Austin area, USD, mid-level"]}'
Invoke-RestMethod http://localhost:8000/api/runs/$id
Invoke-RestMethod -Method Post http://localhost:8000/api/runs/$id/resume -ContentType 'application/json' -Body '{"value":"approve"}'
Invoke-RestMethod http://localhost:8000/api/runs/$id
```

`POST /api/runs` is limited by `API_RUNS_PER_HOUR` (default 5 per client IP); `API_MAX_CONCURRENT_RUNS` (default 2) caps active graph runs. Set `API_DEV_CORS=true` to allow the Vite dev origin `http://localhost:5173`. If `frontend/dist` exists it is served with an SPA fallback; without it the root responds with a small JSON message and the API remains available.

The older `/runs` and `/evidence` paths accept the previous Copilot UI contract while the UI migrates to `/api`.

## Workflow and data handling

- LangGraph controls clarification and search-plan approval pauses, tool calls, limited broadening retries, analysis, brief drafting, and verification.
- Adzuna is the primary source. An optional Jooble adapter is used only for US searches. The jobs tool returns a short summary to the model and stores full records in checkpointed state. A run is capped at 300 raw postings.
- Duplicate removal, relevance filtering, salary normalization, demand, recency, skill counts, employer counts, and confidence thresholds are deterministic Python operations. Employer type is explicitly treated as a keyword-based estimate.
- Salary predictions are not combined with employer-disclosed pay for primary salary statistics. Sparse salary coverage is reported as a limitation.
- Skill extraction is sent in batches of at most 200 postings. The LLM receives bounded titles and snippets for extraction; narrative generation receives computed statistics and posting evidence IDs.
- Every market insight is checked for valid posting IDs and confidence thresholds. The salary recommendation is checked against observed quartiles when those values exist.
- If both narrative models are unavailable, the graph generates a deterministic, evidence-cited brief and marks `run_notes.llm_unavailable`; clarity and planning also have deterministic outage fallbacks.
- Markdown briefs include the required `Jobs by Adzuna` attribution.

## Development checks

Install the test and lint tools if needed, then run:

```powershell
python -m pip install pytest ruff
pytest -q
ruff check src/scoutline tests
```

Saved Adzuna probe responses used by the parser tests are in `tests/fixtures/`.
