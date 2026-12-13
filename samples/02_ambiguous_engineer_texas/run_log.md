# Run log — Engineer, Texas

Generated with the fallback Gemini model because the primary model was unavailable (HTTP 504).

The preflight on 2026-12-13 reported `gemini-3.8-flash` as `504 DEADLINE_EXCEEDED`; `gemini-3.5-flash-lite` passed the fallback call. `scripts/generate_samples.py` is not present in this checkout, so the existing `scripts/live_smoke.py` workflow ran this real Adzuna search. To avoid repeating the primary timeout at every graph call, the run process selected the configured fallback model directly (`GEMINI_MODEL=gemini-3.5-flash-lite`, fallback unset for this process). The model name in telemetry is `gemini-3.5-flash-lite`; the run-level `fallback_used` flag therefore reflects the process selection path, not a primary-to-fallback transition.

- Request: Engineer, Texas. Clarification and plan approval were completed through the real CLI graph pauses.
- Source run: `data/live_runs/20261213T161750Z_engineer_texas/`.
- Scripted answers: “Software engineer, Austin area, USD, mid-level”; then “Austin area, USD, mid-level”; the proposed plan was approved.
- Elapsed: 39.61 seconds. 149 raw postings; 82 unique relevant postings; 10 duplicates and 57 irrelevant postings removed; no broadening.
- Salary: 24 disclosed among 82 relevant (29.27%); annual USD statistics.
- Model calls: 17; 28,725 input and 7,353 output tokens (provider-reported usage).
- Verification: 0 verifier errors and 0 ungrounded numbers.
