# Run log — Data Analyst, Bangalore

Generated with the fallback Gemini model because the primary model was unavailable (HTTP 504).

The preflight on 2026-12-13 reported `gemini-3.8-flash` as `504 DEADLINE_EXCEEDED`; `gemini-3.5-flash-lite` passed the fallback call. `scripts/generate_samples.py` is not present in this checkout, so the existing `scripts/live_smoke.py` workflow ran this real Adzuna search. To avoid repeating the primary timeout at every graph call, the run process selected the configured fallback model directly (`GEMINI_MODEL=gemini-3.5-flash-lite`, fallback unset for this process). The model name in telemetry is `gemini-3.5-flash-lite`; the run-level `fallback_used` flag therefore reflects the process selection path, not a primary-to-fallback transition.

- Request: Data Analyst, Bangalore; no clarification needed; plan approved by the scripted `a` response.
- Source run: `data/live_runs/20261213T161711Z_data_analyst_bangalore/`.
- Elapsed: 38.45 seconds. 113 raw postings; 84 unique relevant postings; 4 duplicates and 25 irrelevant postings removed; no broadening.
- Salary: 6 disclosed among 84 relevant (7.14%). Only 6 disclosed salaries support the annual INR quartiles; treat compensation as thin evidence.
- Model calls: 16; 24,827 input and 6,825 output tokens (provider-reported usage).
- Verification: 0 verifier errors and 0 ungrounded numbers.
