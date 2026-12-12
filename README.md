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

The interactive API uses a durable LangGraph thread ID for each run. Resume a paused run with the same ID. Responses include the pause payload, plan, statistics, brief, counts, fetch errors, and telemetry; raw posting records are kept inside graph state and are not returned.

### Start a run

`POST /runs`

```json
{
  "raw_request": "Hire a senior data analyst in Bangalore",
  "target_currency": "INR",
  "seniority": "senior",
  "work_mode": "hybrid"
}
```

The response includes a `thread_id` and `status`. If `status` is `paused`, inspect `interrupt.kind`:

- `clarification`: show the `questions` and resume with answers as a string or a list of strings.
- `search_plan`: show the proposed plan, then resume with `true` to approve, `false` to stop, or `{"approved": true, "plan": {...}}` to approve an edited plan.

### Resume a run

`POST /runs/{thread_id}/resume`

```json
{"value": true}
```

For clarification, `value` can be a string or list of strings. For plan approval, it can be a boolean or an object containing `approved` and an optional validated `plan` object.

### Read run status

`GET /runs/{thread_id}` returns the latest safe state projection. The `market_brief` is populated after the workflow finishes. `GET /health` is a liveness check.

## Workflow and data handling

- LangGraph controls clarification and search-plan approval pauses, tool calls, limited broadening retries, analysis, brief drafting, and verification.
- Adzuna is the primary source. An optional Jooble adapter is used only for US searches. The jobs tool returns a short summary to the model and stores full records in checkpointed state. A run is capped at 300 raw postings.
- Duplicate removal, relevance filtering, salary normalization, demand, recency, skill counts, employer counts, and confidence thresholds are deterministic Python operations. Employer type is explicitly treated as a keyword-based estimate.
- Salary predictions are not combined with employer-disclosed pay for primary salary statistics. Sparse salary coverage is reported as a limitation.
- Skill extraction is sent in batches of at most 200 postings. The LLM receives bounded titles and snippets for extraction; narrative generation receives computed statistics and posting evidence IDs.
- Every market insight is checked for valid posting IDs and confidence thresholds. The salary recommendation is checked against observed quartiles when those values exist.
- Markdown briefs include the required `Jobs by Adzuna` attribution.

## Development checks

Install the test and lint tools if needed, then run:

```powershell
python -m pip install pytest ruff
pytest -q
ruff check src/scoutline tests
```

Saved Adzuna probe responses used by the parser tests are in `tests/fixtures/`.
