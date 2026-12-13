# Security notes

## Account email is not verified

Anyone can create an account using any syntactically valid email address. The
service does not send email, confirm mailbox ownership, or recover accounts by
email. A typo can therefore prevent the real mailbox owner from using that
address, and another person can register an address they do not control. Avoid
using the account email as proof of identity or as an authorization signal.

Signup limits restrict each IP address to `SIGNUPS_PER_IP_PER_DAY` accounts
per UTC day (default 5). Login failures are tracked by IP and normalized email;
five failures within 15 minutes trigger a short lockout with `Retry-After`.
General auth request limits also apply. These limits reduce automated signup
and password guessing, but they do not prove email ownership and the in-process
counters reset on restart and are not shared across multiple workers. Put a
shared rate limiter in front of a horizontally scaled deployment.

Signup returns a clear 409 when an address is already registered, so someone
can test whether an address has an account. This is the usability trade-off
for giving the owner a direct explanation; signup IP limits reduce bulk
probing but cannot prevent targeted checks. Login failures do not reveal
whether an email exists: unknown addresses and incorrect passwords share the
same response and password-hash work.

LLM usage remains bounded separately by atomic guest, user, and global daily
quotas (`GUEST_RUNS_PER_DAY`, `USER_RUNS_PER_DAY`, and
`GLOBAL_RUNS_PER_DAY`). `RUNS_ENABLED=false` blocks new research runs.

## Session and request protections

Passwords are hashed with Argon2id. Session tokens are opaque, returned only
as HttpOnly, SameSite=Lax cookies, and stored in MongoDB only as SHA-256
digests with a TTL index. Set `COOKIE_SECURE=true` behind HTTPS. Browser
state-changing requests require JSON and a same-host Origin. Run, evidence,
download, retry, resume, and history records are scoped to their owner. The
protected routes are `GET /api/runs/{thread_id}`,
`POST /api/runs/{thread_id}/resume`, `POST /api/runs/{thread_id}/retry`,
`GET /api/evidence/{thread_id}/{posting_uid}`,
`GET /api/runs/{thread_id}/download.json`,
`GET /api/runs/{thread_id}/download.md`, and `GET /api/me/runs`.

Keep MongoDB URI and session secret in the process environment or an untracked
`.env`; never add them to source, logs, screenshots, or committed files.
