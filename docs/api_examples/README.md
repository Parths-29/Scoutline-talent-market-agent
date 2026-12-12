# Live API examples

Captured from the local FastAPI server on 2026-12-12 using the configured Gemini and Adzuna credentials. Secrets are not included. Each example used one page per title and five results per page.

- `20261212_143418/data_analyst_start.json` and `data_analyst_before_approval.json` show the start and plan-approval pause for **Data Analyst, Bangalore**. The run completed with 15 fetched postings and 9 relevant postings. Its clarity check correctly skipped clarification.
- `20261212_143418/engineer_start.json`, `engineer_clarification_pause.json`, and `engineer_plan_pause.json` show the start, clarification pause, and plan pause for **Engineer, Texas**. The model asked which engineering field and whether Texas meant the US state. After the requested Austin/software/mid-level answer, the approved plan targeted Austin, Texas.
- `*_final.json` contains each completed response; the small `*_resume.json` files record the API acknowledgements for human answers and approvals.

The engineer run completed with 15 fetched postings and 14 relevant postings. Both runs used fallback Gemini at least once. The response `progress` list reflects the persisted graph checkpoint, so it can be retrieved after restarting the API process.
