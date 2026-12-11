# Scoutline project instructions

## Goal
Build Scoutline, a human-in-the-loop talent market research assistant for the Joveo AI Enablement Intern take-home assessment. It accepts role, location, optional seniority, work mode, and currency; clarifies ambiguity; gathers real Adzuna job postings; and produces an evidence-backed client-ready market brief.

## Non-negotiable assessment requirements
- Use a LangGraph `StateGraph` with a typed state schema whose fields are explainable.
- Pause for clarification with `interrupt()` and resume with `Command(resume=...)`; use a checkpointer and resume on the same `thread_id`.
- Route clear requests past the pause and unclear requests into it. Route insufficient posting counts through broader searches, with at most two retries, then continue and disclose the shortfall.
- Expose the jobs API as a LangChain `@tool` bound to the model so the model chooses when to call it.
- Build the brief with Pydantic structured output, then render both JSON and readable Markdown.
- Include a 2–3 sentence summary; insights with High/Medium/Low confidence and supporting posting counts; title, salary band, and lead skills recommendations; exactly one outlook label (Favourable, Competitive, Hard to fill) with a one-line reason; and run notes (questions, answers, postings analysed, assumptions).
- Analyse demand/volume (relevant postings, recency, top employers), compensation (median and middle 50%, disclosed-pay share, one currency and period), and skills (once per posting, merge spelling variants such as Postgres/PostgreSQL).
- Batch analysis above 200 postings and merge batch results.
- Handle large result sets, niche roles, vague requests/answers, missing or inconsistent salary units, API limits/timeouts/errors gracefully.

## Preferred extras, in priority order
1. Minimal web UI with clarification and search-plan approval/edit pauses.
2. LangGraph `Send` for parallel batch analysis.
3. Retry or fallback model for malformed LLM output.
4. Long-term LangGraph Store memory for preferred currency, only if time remains.

## Architecture principles
1. LangGraph owns control flow, state, routing, and human pauses.
2. Compute every number deterministically in plain Python: deduplication, relevance, salary normalisation, medians/quartiles, skill counts, recency buckets, and employer counts. The LLM never does arithmetic or counting.
3. Use the LLM only to judge ambiguity and draft questions, draft the search plan, extract long-tail skills from postings, and write narrative from precomputed statistics.
4. Maintain an evidence ledger: every statistic carries supporting posting IDs and URLs. Every final insight cites IDs that exist in the fetched set.
5. Keep the graph flat and dependencies minimal. No vector databases or multi-agent hierarchies.
6. Adzuna's `salary_is_predicted` postings must never be mixed with employer-disclosed primary compensation statistics.
7. Keep code simple and readable, with short docstrings and comments explaining why.

## Technology
- Python 3.11+, `pyproject.toml`; use uv or pip and document the choice.
- Dependencies: langgraph, langchain, langchain-google-genai, Pydantic v2, httpx, python-dotenv, rapidfuzz, FastAPI, uvicorn, langgraph-checkpoint-sqlite, pytest, ruff.
- Gemini via `ChatGoogleGenerativeAI`; model names from `GEMINI_MODEL` and `GEMINI_FALLBACK_MODEL`.
- Before implementation, verify currently installed package versions and consult current docs/package source for LangGraph interrupts, `Command`, `Send`, retry policies, and checkpointers. Never assume an API exists.
- Adzuna is the jobs source. Show “Jobs by Adzuna” attribution in the UI and Markdown briefs.

## Security and repository hygiene
- Never print or log API keys. Do not commit `.env`, `data/`, `*.db`, Python caches, `.venv`, test/lint caches, or root-level PDFs (including the confidential assessment PDF).
- `.env.example` lists empty variables: GEMINI_API_KEY, GEMINI_MODEL, GEMINI_FALLBACK_MODEL, ADZUNA_APP_ID, ADZUNA_APP_KEY, JOOBLE_API_KEY, CHECKPOINT_DB_PATH, STORE_DB_PATH, MAX_PAGES_PER_QUERY, RESULTS_PER_PAGE, BATCH_SIZE, MIN_UNIQUE_POSTINGS, MAX_BROADEN_RETRIES, LANGSMITH_TRACING, LANGSMITH_API_KEY. Comments may explain defaults.

## Intended repository layout
```text
scoutline/
  pyproject.toml README.md AGENTS.md .env.example .gitignore
  src/scoutline/{__init__.py,config.py,schemas.py,state.py,graph.py,llm.py,render.py,cli.py,app.py}
  src/scoutline/nodes/                 # one file per node group
  src/scoutline/tools/jobs_api.py
  src/scoutline/analytics/{dedupe.py,salary_norm.py,skills.py,metrics.py,verifier.py}
  src/scoutline/prompts/               # versioned prompt templates
  src/scoutline/static/                # single-file UI
  tests/ tests/fixtures/ samples/ docs/
```

## Working agreement
- Make small, meaningful, reviewable changes per task and suggest a commit message at task end.
- After each task, briefly explain what was built and why, then give three plausible interviewer questions.
- Flag instruction/library conflicts instead of guessing silently.
- Write tests for deterministic code as features are implemented.
