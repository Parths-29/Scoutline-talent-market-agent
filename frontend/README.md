# Scoutline frontend

The Vite + React app includes the mockable request, clarification, search-plan approval, progress, and final brief views. From this directory, install dependencies with `npm install`, run the workflow with `npm run dev:mock`, and validate with `npm run lint`, `npm run type-check`, and `npm run build`.

The `Data Analyst, Bangalore` example skips clarification; `Engineer, Texas` asks a question. The analyst sample includes a full disclosed-pay range and an explicit zero-agency split; the engineer sample exercises the modelled-salary notice and the fewer-than-four disclosed-salaries empty state. Both include High, Medium, and Low insights and long evidence lists for pagination.

The host can mount `BriefView` with a `BriefPayload`, set `window.__SCOUTLINE_BRIEF__` before startup, or send a `scoutline:brief` custom event with the payload in its `detail`. For a live backend workflow, run `npm install`, then `npm run build` from this directory before starting the backend with `uvicorn scoutline.app:app`. FastAPI serves the generated `dist/` app at `/`. During frontend development, use `npm run dev` and the Vite proxy to `http://127.0.0.1:8000`; set `VITE_API_BASE_URL` when the API is hosted elsewhere. The client uses `/api/runs` and `/api/evidence/{thread_id}/{posting_uid}`, including JSON and Markdown run downloads.
