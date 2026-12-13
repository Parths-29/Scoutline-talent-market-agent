# Deployment preparation (not deployed)

Scoutline is not deployed by this repository change. The Docker image builds
the Vite frontend, installs the Python package and optional account/Mongo
dependencies, and starts Uvicorn serving both the UI at `/` and the API.
`/health` is configured as the container and Render health check.

## Render setup

1. Create a Render Web Service from the repository and select the Docker
   runtime. The included `render.yaml` names environment variables only; it
   contains no credentials or values.
2. Create a MongoDB Atlas Free cluster and a dedicated database user for this
   app. Grant only the required database access and use a unique, strong
   password. Set the cluster's required network access before connecting.
3. In Render, open the service's outbound IP ranges and add the smallest
   practical ranges to the Atlas project IP access list. Render uses shared
   regional outbound ranges by default; they are not a single dedicated IP for
   each service. If the ranges are too broad for the chosen plan, consider a
   paid dedicated outbound IP. If the host offers no practical static range,
   `0.0.0.0/0` is a broad fallback that allows connection attempts from any
   IPv4 address. It removes the IP restriction as a boundary, so use a strong
   unique database credential with least privilege and retain MongoDB TLS (Atlas
   enforces TLS). Prefer a narrow allowlist whenever possible.
4. Set exactly these required application variables in the Render dashboard:

   | Variable | Set to |
   | --- | --- |
   | `ENV` | `production` |
   | `AUTH_MODE` | `guest` |
   | `SESSION_SECRET` | A newly generated production value, at least 32 bytes; never reuse a development secret |
   | `COOKIE_SECURE` | `true` |
   | `MONGODB_URI` | Atlas connection string, entered only in the dashboard secret field |
   | `MONGODB_DB` | The application database name |
   | `CHECKPOINT_BACKEND` | `mongo` |
   | `GEMINI_API_KEY` | The key from the intended Google project |
   | `GEMINI_MODEL` | The selected primary model name |
   | `GEMINI_FALLBACK_MODEL` | The selected fallback model name |
   | `ADZUNA_APP_ID` | Adzuna application ID |
   | `ADZUNA_APP_KEY` | Adzuna application key |

5. Set conservative quotas and rate controls for the service. The current
   defaults below are a starting point, not a capacity guarantee:

   | Variable | Default |
   | --- | --- |
   | `SIGNUPS_PER_IP_PER_DAY` | `5` |
   | `GUEST_RUNS_PER_DAY` | `2` |
   | `USER_RUNS_PER_DAY` | `10` |
   | `GLOBAL_RUNS_PER_DAY` | `60` |
   | `RUNS_ENABLED` | `true` |
   | `API_RUNS_PER_HOUR` | `5` |
   | `API_MAX_CONCURRENT_RUNS` | `2` |
   | `MAX_PARALLEL_BATCHES` | `2` |
   | `LLM_MAX_RPM` | `15` |
   | `SESSION_TTL_DAYS` | `14` |

6. Deploy only after `scripts/preflight.py` passes the primary-model check.
   After deployment, keep an external uptime monitor or permitted scheduler
   pinging `https://<service>/health` about every 10 minutes if you want to
   reduce free-tier idle sleep. This is a keep-warm convenience, not an uptime
   guarantee. Render's free web services spin down after 15 minutes without
   inbound traffic and can take about a minute to wake.
7. Treat the local filesystem as temporary on Render free services. SQLite
   checkpoints and other local writes disappear on restart, redeploy, or sleep;
   this configuration uses Mongo for sessions and graph checkpoints. Free
   services also have limited resources and are not intended for production;
   use a paid service if reliable latency or persistent local storage is needed.

## Post-deploy checklist

- Confirm `/health` returns 200 and the built UI loads at `/`.
- Confirm signup creates a session, password login works, and `COOKIE_SECURE`
  is present on HTTPS responses.
- Start a run, answer clarification, approve the plan, and verify the brief and
  evidence drawer. Do not treat a run with fallback/degraded flags as a healthy
  sample.
- Restart the service while a run is paused and confirm Mongo restores the
  same thread before resuming it.
- Confirm owner isolation, history, quota responses, logout, and the run kill
  switch.
- Review Render logs, Atlas access-list entries, and provider quota dashboards;
  logs must not contain credentials or session tokens.

## Alternatives

GitHub Pages can host the static frontend but not this FastAPI backend. Vercel
can host frontend/API workloads, but Scoutline's long-running graph and
checkpointed pauses would need a separate persistent Python service. The
included single Docker service maps directly to Render's web-service model.

Current platform references: [Render free-service limitations](https://render.com/docs/free),
[Render outbound IP ranges](https://render.com/docs/outbound-ip-addresses),
[Atlas IP access lists](https://www.mongodb.com/docs/atlas/security/add-ip-address-to-list/),
and [Atlas network security/TLS](https://www.mongodb.com/docs/atlas/architecture/current/network-security/).
