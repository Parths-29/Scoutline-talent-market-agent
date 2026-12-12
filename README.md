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

Gemini API keys from the same Google project share that project's quota. If quota is a problem, the recommended fix is to enable billing for that project and set a budget alert in Google Cloud. Scoutline does not rotate extra keys: using multiple keys to dodge provider limits can violate provider terms. `GEMINI_EXTRA_API_KEYS` is disabled and unsupported; keep it unset. Treat any key pasted into chat as exposed and revoke it.

LLM safety controls: `LLM_MAX_RPM` defaults to 15 model requests/minute and uses one process-wide token bucket; `MAX_PARALLEL_BATCHES` defaults to 2 and is passed as LangGraph's `max_concurrency`; `LLM_SKILL_EXTRACTION` is `auto` (default), `on`, or `off`. Auto mode skips long-tail LLM extraction when dictionary matching covers at least 70% of postings in a batch. Batch size is capped at 60.

The checkpoint database is stored at `data/checkpoints.db` by default. The application creates the directory and database when the graph is first initialized.

## Run from the command line

```powershell
python -m scoutline.cli "Data Analyst, Bangalore"
```

The CLI pauses for clarifying answers when needed, presents the proposed search plan for approval, and prints progress by node. It writes `<thread-id>.json` and `<thread-id>.md` under `outputs/` by default. Use `--thread-id` to resume an existing run, `--auto-approve-plan` for non-interactive sample runs, or `--json-out PATH` and `--md-out PATH` to set output files. Before generating live sample artifacts, run `python scripts/preflight.py` and require `Gemini primary call` to pass; do not use degraded runs as samples.

## Running scripts

Scripts in `scripts/` resolve the project `src/` directory and `.env` from their
own file location, so they can be launched from another working directory.
For development, install the project once with `python -m pip install -e .`;
then run a script with `python C:\path\to\scoutline\scripts\preflight.py`.
Most scripts need the project dependencies installed; live checks may also use
the credentials configured in the project `.env`.

## Run the web app

Build the frontend, then start FastAPI from the repository root. FastAPI serves the built single-page app at `/` and the API from the same origin:

```powershell
cd frontend
npm ci
npm run build
cd ..
uvicorn scoutline.app:app --reload
```

Open <http://localhost:8000/>. Rebuild the frontend after changing its source. For an offline UI walkthrough, set `DEMO_REPLAY=true` before starting FastAPI; replay mode uses saved Bangalore data, makes no live provider calls, and is labelled as a replay in the UI. Do not present replay data as a live market sample.

When a model or service is temporarily unavailable, Scoutline can continue in degraded mode with deterministic calculations and a clearly labelled narrative fallback; the market numbers remain based on the saved search results. If a run ends in a retryable error, use **Retry** in the UI to resume from its saved checkpoint. For live sample generation, use only a healthy run after the primary-model preflight passes.

## HTTP API

Start the backend:

```powershell
uvicorn scoutline.app:app --reload
```

The API executes the graph in a worker thread and uses the same durable SQLite checkpoint factory as the CLI. Resume a paused run with the same thread ID. The frontend uses the `/api` contract; older `/runs` routes remain available as a compatibility layer for legacy clients.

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


## Product screenshots

These screenshots use real backend runs. They show Scoutline's core workflow: clarify the request, get approval for a bounded plan, then inspect computed market signals and the postings behind them.

### Start with a market question

![Scoutline landing page with example searches and an evidence-backed sample brief](docs/screenshots/01-landing.png)

The landing page explains the product in plain language and offers concrete starting examples.

### Keep people in control of the search

![Clarification pause for the Engineer, Texas search](docs/screenshots/02-clarification-pause.png)

Scoutline pauses to resolve ambiguity before it searches, and makes clear that the run can safely wait for an answer.

![Search plan awaiting approval](docs/screenshots/03-plan-approval.png)

The proposed titles, location, exclusions, and search limits are visible for review before any postings are fetched.

![Live run progress while postings are analyzed](docs/screenshots/04-running-progress.png)

The progress view names the active work and reports elapsed time and collected postings during longer analysis steps.

### Read the brief and follow its evidence

![Market brief overview with hiring outlook and headline metrics](docs/screenshots/05-brief-overview.png)

The overview pairs a readable narrative with a hiring outlook and the key counts used to describe the market.

![Skills in demand and disclosed salary range](docs/screenshots/06-brief-skills-and-salary.png)

Skills and employer-disclosed pay are shown alongside coverage context, so readers can distinguish observed salary data from modeled estimates.

![Evidence drawer with source posting summaries](docs/screenshots/07-evidence-drawer.png)

Open the evidence drawer from a market signal to inspect the source posting summaries behind it.

![Mobile layout of the completed market brief](docs/screenshots/08-mobile-brief.png)

The brief remains readable on a phone, including its summary and hiring outlook.

Scoutline stands out by combining human approval checkpoints, deterministic market calculations, explicit data-coverage caveats, and inspectable posting evidence in one workflow.

## Optional: accounts and MongoDB

Accounts, quotas, run history, and MongoDB graph checkpoints are optional. With
the defaults (AUTH_MODE=off and CHECKPOINT_BACKEND=sqlite), Scoutline keeps
its current no-login, SQLite-backed behavior. MongoDB and Argon2 packages are
installed only when the matching extras are selected:

~~~powershell
python -m pip install -e ".[auth]"
# Also install the optional MongoDB LangGraph checkpointer:
python -m pip install -e ".[auth,mongo-checkpointer]"
~~~

The Python integration is langgraph-checkpoint-mongodb==0.5.1, imported as
langgraph.checkpoint.mongodb.MongoDBSaver; the Mongo integration is pinned to
langchain-mongodb==0.8.0 to preserve the project's Pydantic 2.12 pin.

| Variable | Default | Purpose |
| --- | --- | --- |
| AUTH_MODE | off | off, guest (accounts and guests), or required (accounts only) |
| ENV | development | development or production; production rejects unsafe auth configuration |
| MONGODB_URI | empty | MongoDB Atlas or local connection URI; needed only for selected Mongo features |
| MONGODB_DB | scoutline | Database for accounts, sessions, OTPs, usage, runs, and checkpoints |
| CHECKPOINT_BACKEND | sqlite | sqlite or optional mongo LangGraph saver |
| SESSION_SECRET | empty | At least 32 bytes when auth is enabled; random secret used for OTP HMAC digests |
| SESSION_TTL_DAYS | 14 | Session lifetime |
| COOKIE_SECURE | false | Add the Secure cookie attribute; set true for production HTTPS |
| EMAIL_BACKEND | console | console (development only), brevo, resend, or smtp |
| EMAIL_FROM | empty | Verified sender for a real email provider |
| BREVO_API_KEY / RESEND_API_KEY | empty | Provider credential for the selected HTTP email backend |
| SMTP_HOST, SMTP_PORT | empty / 587 | SMTP server and port |
| SMTP_USERNAME, SMTP_PASSWORD | empty | Optional SMTP authentication |
| SMTP_STARTTLS | true | Upgrade SMTP to TLS before authentication/sending |
| OTP_TTL_MINUTES | 10 | One-time code expiry |
| OTP_MAX_ATTEMPTS | 5 | Maximum verification attempts per code |
| GUEST_RUNS_PER_DAY | 2 | Guest run limit, reset at UTC midnight |
| USER_RUNS_PER_DAY | 10 | Verified-user run limit, reset at UTC midnight |
| GLOBAL_RUNS_PER_DAY | 60 | Service-wide daily run limit |
| RUNS_ENABLED | true | Kill switch; false makes new POST /api/runs requests return 503 |

POST /api/auth/signup and /login send a one-time code. In development,
EMAIL_BACKEND=console writes only the code to the server log; it is refused
when ENV=production and auth is enabled. Brevo and Resend use their HTTPS
transactional email APIs. SMTP uses STARTTLS by default. See
[docs/auth_api.md](docs/auth_api.md) for request/response examples, CSRF rules,
error codes, quota behavior, and the verified-address enumeration trade-off.

### Atlas setup

1. Create a MongoDB Atlas Free (formerly M0) cluster in a nearby region.
2. Create a database user with a long, unique password; use only the Scoutline
   database and do not reuse an Atlas account password.
3. Add a network access rule. Atlas requires TLS and applies its IP access
   list to database connections. Render web services use shared outbound IP
   ranges that vary by region rather than one free static outbound address;
   check the service's current outbound ranges and allowlist those ranges when
   practical. If that is not workable, 0.0.0.0/0 is a broad temporary
   workaround that allows connection attempts from any IPv4 address. It is not
   a production security boundary. Use a strong database password, least
   privilege, TLS, and a paid dedicated/static egress route where available.
4. Put the URI in an untracked .env for local use or the deployment's secret
   environment settings. Never put the URI or password in source, logs, or a
   committed file.

Atlas calls these shared tiers Free clusters in its current docs; they were
formerly called M0. Atlas enforces TLS for database connections. Render
publishes regional outbound IP ranges and dedicated outbound IP options. See
[Atlas Free cluster limits](https://www.mongodb.com/docs/atlas/reference/free-shared-limitations/),
[Atlas network security](https://www.mongodb.com/docs/atlas/architecture/current/network-security/),
and [Render outbound IP addresses](https://render.com/docs/outbound-ip-addresses).

### Run accounts locally

Set MONGODB_URI, SESSION_SECRET, and the chosen auth mode in .env. Generate a
strong session secret in PowerShell without echoing it:

~~~powershell
$env:SESSION_SECRET = [Convert]::ToBase64String([Security.Cryptography.RandomNumberGenerator]::GetBytes(32))
$env:AUTH_MODE = "guest"
$env:ENV = "development"
$env:EMAIL_BACKEND = "console"
uvicorn scoutline.app:app --reload
~~~

For persistent graph pauses across restarts, also set
CHECKPOINT_BACKEND=mongo and install .[auth,mongo-checkpointer]. The default
SQLite path remains useful for reviewers who do not configure MongoDB. The
interactive python scripts/auth_smoke.py check reads local .env, prompts for
a test email/password and the console code, runs a real search, and checks that
it appears in the owner's history. It contacts the configured model and job
providers and writes account/run/checkpoint data to the configured database;
run it only when you intend to create that live data.

### Production checklist

- Set ENV=production, AUTH_MODE=required (or deliberately guest), and a
  generated SESSION_SECRET of at least 32 bytes.
- Set COOKIE_SECURE=true behind HTTPS.
- Select EMAIL_BACKEND=brevo, resend, or smtp, configure EMAIL_FROM, and store
  provider credentials in deployment secrets. Production refuses console
  email.
- Configure MONGODB_URI and MONGODB_DB, use a least-privilege database user,
  and restrict Atlas network access to deployment outbound ranges where
  possible.
- Keep CHECKPOINT_BACKEND=sqlite unless a durable shared database is
  configured; use mongo to retain paused graph state across redeploys.
- Set conservative guest, user, and global quotas; monitor the daily Gemini
  budget and keep RUNS_ENABLED available as an operator kill switch.
- Test sign-up, expiry, resend limits, ownership isolation, and a paused-run
  restart/resume in the target deployment before public launch.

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
python -m pip install pytest ruff mongomock==4.3.0
pytest -q
ruff check src/scoutline tests
```

Saved Adzuna probe responses used by the parser tests are in `tests/fixtures/`.
