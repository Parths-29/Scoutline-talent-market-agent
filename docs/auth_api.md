# Optional accounts API

Authentication is disabled by default. Set `AUTH_MODE=guest` to allow
email-and-password accounts plus guest sessions, or `AUTH_MODE=required` to
require an account. Email addresses are not verified. State-changing browser
requests must use JSON and include an `Origin` whose host matches `Host`.

The browser keeps an opaque session token in an HttpOnly, SameSite=Lax,
path `/` cookie. `Secure` follows `COOKIE_SECURE`; enable it behind HTTPS. The
server stores only a SHA-256 digest of the token and never returns the token.

## Sign up

~~~http
POST /api/auth/signup
Content-Type: application/json
Origin: http://localhost:8000

{"email":"person@example.com","password":"long-enough-password"}
~~~

Response (201 Created; also sets the session cookie):

~~~json
{"user":{"id":"mongo-user-id","email":"person@example.com"}}
~~~

Emails are trimmed, validated, and normalized to lowercase. Passwords must be
8–128 characters. An existing email returns 409 with
`{"code":"email_already_registered","message":"An account with this email already exists. Sign in instead."}`.
Signup is limited by `SIGNUPS_PER_IP_PER_DAY` (default 5); a 429 includes
`Retry-After`.

## Sign in, guest, current session, and logout

`POST /api/auth/login` accepts the same email and password fields. Success
returns `{"user":{"id":"mongo-user-id","email":"person@example.com"}}`
and sets the session cookie. Unknown email and wrong password return the same
401 response, after an Argon2id check in either case:

~~~json
{"code":"invalid_credentials","message":"Email or password is wrong"}
~~~

Five login failures from one IP or for one normalized email within 15 minutes
cause a short lockout. The 429 response includes `Retry-After`.

`POST /api/auth/guest` accepts `{}` and creates a guest cookie only in
`AUTH_MODE=guest`:

~~~json
{"user":null,"guest_id":"opaque-guest-id"}
~~~

`GET /api/auth/me` returns the current user (or null), mode, and quota:

~~~json
{"user":{"id":"mongo-user-id","email":"person@example.com"},"mode":"required","quota":{"used":1,"limit":10,"resets_at":"2026-12-13T00:00:00+00:00"}}
~~~

`POST /api/auth/logout` accepts `{}`, deletes the server-side session, and
expires the browser cookie.

## Run history and protected routes

`GET /api/me/runs` returns up to the current owner's 20 most recent runs:

~~~json
{"runs":[{"thread_id":"run-id","request":"Data Analyst, Bangalore","created_at":"2026-12-12T12:00:00Z","status":"done","role":"Data Analyst","location":"Bengaluru","outlook":"Competitive","confidence_tags":["Low","Medium"],"relevant_postings_count":42,"summary":"..."}]}
~~~

When accounts are enabled, starting a live run requires a valid user session
(or guest session in guest mode). Status, resume, retry, evidence, downloads,
and history are private to the owner. A different owner receives 404 so the
API does not reveal whether another owner's run exists.

`POST /api/runs` reserves daily quota atomically. Defaults are two runs per
guest per UTC day, ten per user, and sixty across the service. Quota exhaustion
returns 429 with a `quota_exceeded` code, limit, reset time, and explanation.
`RUNS_ENABLED=false` disables new run starts with 503; existing runs remain
inspectable and resumable.

## Error codes

| Status | Code | Meaning |
| --- | --- | --- |
| 401 | auth_required | No valid session, or a guest used required-user mode |
| 401 | invalid_credentials | Email/password pair is invalid |
| 403 | csrf_rejected | JSON content type or same-host Origin is missing/invalid |
| 409 | email_already_registered | The email already has an account |
| 429 | signup_rate_limited | Per-IP daily signup limit reached |
| 429 | login_rate_limited | Login-failure lockout is active |
| 429 | auth_rate_limited | General auth endpoint rate limit reached |
| 429 | quota_exceeded | Owner or global daily run limit reached |
| 503 | runs_disabled | The operator disabled new runs |
| 404 | — | Run/evidence is missing or belongs to another owner |

Auth request and login-failure counters are in-process. For multi-worker
deployments, use a shared rate limiter at the edge before scaling horizontally.
