# Optional accounts API

Authentication is disabled by default. Set AUTH_MODE=guest to allow email
accounts plus guest sessions, or AUTH_MODE=required to require verified user
accounts. Requests that change state must be JSON and include an Origin whose
host (including a non-default port) matches the request Host.

The examples use http://localhost:8000. The browser keeps the opaque session
token in an HttpOnly, SameSite=Lax, path / cookie. Secure follows
COOKIE_SECURE; use true behind HTTPS. The API never returns the raw token.

## Sign up and verify

~~~http
POST /api/auth/signup
Content-Type: application/json
Origin: http://localhost:8000

{"email":"person@example.com","password":"long-enough-password"}
~~~

Response (202 Accepted):

~~~json
{"challenge_id":"opaque-challenge-id"}
~~~

The email address is normalized to lowercase. Password length is 8–128
characters. A six-digit code expires after OTP_TTL_MINUTES (10 by default),
can be tried OTP_MAX_ATTEMPTS times (5 by default), and can be resent up to
three times with a 30-second cooldown.

~~~http
POST /api/auth/verify
Content-Type: application/json
Origin: http://localhost:8000

{"challenge_id":"opaque-challenge-id","code":"123456"}
~~~

Response (200 OK; also sets the session cookie):

~~~json
{"user":{"id":"mongo-user-id","email":"person@example.com","verified":true}}
~~~

Signup marks the account verified only after a valid code. Resending uses
POST /api/auth/resend with {"challenge_id":"opaque-challenge-id"} and returns
{"sent":"true"}. Codes are stored only as HMAC digests bound to the session
secret, challenge, purpose, and email.

## Sign in, guest, and current session

POST /api/auth/login accepts the same email and password fields and returns a
challenge ID. A valid code sent for the login challenge establishes the same
kind of session as signup verification. Unknown email and incorrect password
return the same 401 response:

~~~json
{"code":"invalid_credentials","message":"Email or password is incorrect."}
~~~

POST /api/auth/guest accepts {} and creates a guest cookie only in
AUTH_MODE=guest:

~~~json
{"user":null,"guest_id":"opaque-guest-id"}
~~~

GET /api/auth/me returns the current user or null, the configured mode, and
quota information:

~~~json
{"user":{"id":"mongo-user-id","email":"person@example.com","verified":true},"mode":"required","quota":{"used":1,"limit":10,"resets_at":"2026-12-13T00:00:00+00:00"}}
~~~

POST /api/auth/logout accepts {} and deletes the current server-side session.
It also expires the browser cookie.

## Run history and protected run routes

GET /api/me/runs returns up to the current owner's 20 most recent indexed runs:

~~~json
{"runs":[{"thread_id":"run-id","request":"Data Analyst, Bangalore","created_at":"2026-12-12T12:00:00Z","status":"done","role":"Data Analyst","location":"Bengaluru","outlook":"Competitive","confidence_tags":["Low","Medium"],"relevant_postings_count":42,"summary":"..."}]}
~~~

When accounts are enabled, starting a live run requires a user session (or a
guest session in guest mode). Run status, resume, retry, evidence, and both
download routes are private to the owner. A different owner receives 404 so
the API does not reveal whether another owner's run exists.

POST /api/runs reserves one daily quota unit before starting. Defaults are two
runs per guest per UTC day, ten per verified user, and sixty across the
service. Quota exhaustion returns:

~~~json
{"code":"quota_exceeded","limit":10,"resets_at":"2026-12-13T00:00:00+00:00","message":"The daily research-run limit has been reached. Try again after the UTC reset."}
~~~

Set RUNS_ENABLED=false to disable new run starts; the API responds with 503
and a runs_disabled code. Existing run inspection and resume remain available.

## Error codes

| Status | Code | Meaning |
| --- | --- | --- |
| 401 | auth_required | No valid session, or a guest tried to use required-user mode |
| 401 | invalid_credentials | Email/password pair is invalid |
| 403 | csrf_rejected | JSON content type or same-host Origin is missing/invalid |
| 409 | email_already_registered | The email is already verified; sign in instead |
| 429 | quota_exceeded | Owner or global daily run limit reached |
| 429 | auth_rate_limited | Authentication endpoint rate limit reached |
| 429 | resend_cooldown / resend_limit | Code resend is too soon or exhausted |
| 502 | email_delivery_failed | The configured email backend did not accept the message |
| 503 | runs_disabled | The operator disabled new runs |
| 404 | — | Run/evidence is missing or belongs to another owner |

Signup deliberately returns 409 for an already verified address. This supports
a clear user-facing error but reveals that the address has an account; use
generic signup messaging if hiding account existence is a stronger product
requirement. Login does not have this trade-off and uses a dummy Argon2id hash
for unknown email addresses.

Auth endpoints are rate limited in-process by both IP and normalized email.
For multi-worker deployments, place a shared rate limiter at the edge before
scaling horizontally.
