# Operations

## Runtime Shape

Octonomy is a Django REST service backed by PostgreSQL. It does not require an external message
broker for v1. Transactional outbox rows are stored in PostgreSQL and dispatched by a management
command using the built-in logging transport or the optional webhook transport.

Octonomy requires **Python 3.12+** and runs on the **Django 5.2 LTS** line.

## Admin Console

Octonomy ships an optional, superuser-only admin console (themed with django-unfold) mounted at
`/admin/`. It is a thin operator interface over the domain services; **REST remains the primary
API**. It is intended for trusted development/operator use, not as a public surface.

### Enablement and access

- The console mounts only when `OCTONOMY_ADMIN_ENABLED` is true. That flag **defaults to
  `DJANGO_DEBUG`**, so it is on in local development and **off in production** unless explicitly
  enabled. When disabled, `/admin/` does not exist (a plain 404 at the URL resolver — not a branded
  login or denial page).
- Even when mounted, only **active superusers** may enter; ordinary `is_staff` accounts are denied
  the entire site. There is no default user or password — bootstrap with
  `python manage.py createsuperuser`.

### Enabling it in production

Enabling the admin with `DEBUG=false` is a supported but deliberate operator decision. The deploy
system check `octonomy.W001` surfaces on `python manage.py check --deploy` as a reminder; it is a
**warning, not an error**, and does not block the deploy. Before enabling it in production:

- **Serve over HTTPS.** The session and CSRF cookies default to `Secure` when `DEBUG=false`
  (`SESSION_COOKIE_SECURE` / `CSRF_COOKIE_SECURE`), so the admin login will not function over plain
  HTTP unless you deliberately override those flags.
- **Behind a TLS-terminating proxy**, Django sees the request as HTTP (`request.scheme == "http"`)
  even though the browser used HTTPS. Two consequences for the admin's session/CSRF surface (the REST
  API is token-based and unaffected): secure cookies are withheld, and CSRF rejects the browser's
  `https://` `Origin` — so a valid admin login or write returns `403`. If your proxy sets
  `X-Forwarded-Proto` (and strips any client-supplied value), set `OCTONOMY_TRUST_FORWARDED_PROTO=true`
  so Django honors the forwarded scheme. Leave it off if you cannot guarantee the header is
  proxy-controlled — trusting a spoofable scheme header downgrades HTTPS enforcement. If the browser's
  admin origin differs from the host Django sees (a proxy/CDN presenting a different host), set the
  `CSRF_TRUSTED_ORIGINS` environment variable (comma-separated, scheme-qualified, e.g.
  `https://admin.example.com`); the cleaner alternative is to have the proxy preserve the public
  `Host` header.
- **Use a strong superuser password.** The admin is the only password-authenticated surface (the REST
  API is token-only), and a superuser has platform-wide access. Django's standard password validators
  (length, common-password, numeric-only, attribute-similarity) are enforced on the admin user/password
  forms and on every `createsuperuser` path — the non-interactive bootstrap
  (`DJANGO_SUPERUSER_PASSWORD=… manage.py createsuperuser --noinput`, which stock Django skips) and the
  interactive prompt (whose stock "bypass password validation?" escape hatch is disabled here). A
  password that fails the policy aborts the command, so choose a strong, unique one.
- **Limit login attempts at the proxy.** Octonomy does not slow down or lock out repeated wrong
  passwords. The shipped `deploy/systemd/nginx-octonomy.conf` allows ten login attempts a minute per
  client address, after a burst of five, and then answers `429`. Hosts installed from an older copy
  of that file need to pick the change up. On Kubernetes and Docker Compose the proxy is yours: put
  the same kind of limit on `POST /admin/login/` there, or keep `/admin/` off the public address
  altogether.
- **Use non-default secrets.** `DJANGO_SECRET_KEY` and `SERVICE_TOKEN_PEPPER` must be set to
  non-default values when `DEBUG=false` (enforced at boot), and `ALLOWED_HOSTS` must list your real
  hosts and must not be `*`.
- **Apply migrations.** Run `python manage.py migrate` — the admin uses Django's built-in
  `admin`/`sessions`/`auth` tables (created by Django's own migrations; Octonomy adds no domain
  migration for the console).
- **Static assets are served by the app.** Octonomy bundles WhiteNoise, so everything in
  `STATIC_ROOT` — admin/unfold, the DRF browsable API, and the Swagger UI / Redoc bundles behind
  `/api/docs/` — is served by the application process itself, with no external web server, CDN
  or internet egress required. The container image runs `collectstatic` at build
  time, so Docker and Kubernetes need nothing further. On a venv install run `make collectstatic`
  (or `python manage.py collectstatic --noinput`) before starting the service, and again after
  every upgrade; `octonomy.W002` warns at boot if `STATIC_ROOT` is missing, empty or unreadable.
  Serving `STATIC_ROOT` from your own web server or a CDN remains supported as an optional
  override.
- **Restrict access** to trusted operators (e.g. network ACLs / VPN) as appropriate; the console is
  platform-wide superuser access, not tenant-scoped.

To disable it again, unset `OCTONOMY_ADMIN_ENABLED` (or set it to false) and redeploy.

## Health Checks

Unauthenticated health endpoints:

```text
GET /health/live
GET /health/ready
```

`/health/live` confirms the process is serving HTTP. `/health/ready` checks database connectivity
and should be used for readiness gates. It runs a query on every probe, so it answers
`503 {"status": "unavailable"}` on the first probe after the database becomes unreachable, and
`200` again once the database is back. Through 3.2.1 it could keep answering `200` for up to 60
seconds (`CONN_MAX_AGE`) after the database went away (#177).

## Logging And Correlation

Logs are structured JSON. Clients may send `X-Request-ID`, of which the first 100 characters are kept;
otherwise Octonomy generates a request id. Mutation APIs also carry `operation_id` through audit logs
and outbox events. Use these fields together when investigating a request:

- `request_id`
- `operation_id`
- `tenant_id`
- `application_id`
- `actor_id`
- `tag_id`
- `resource_type`
- `resource_id`

`actor_id` can be set by the caller. To see which token made a change, read `service_client_id` in the
audit row's `metadata` and look it up under Service clients in the admin console.

A `request_value_rejected` warning means a request carried a value the database could not hold, such as
a malformed id or a NUL byte, and got a `400`. It logs the error type and database code, never the value.

## Service Token Operations

Create a service token:

```bash
python manage.py create_service_token \
  --name svc-catalog \
  --tenant tenant_demo \
  --application commerce \
  --scope tags:read \
  --scope tags:write \
  --scope audit:read
```

The raw token is printed once. Store it in the calling service secret manager immediately. Octonomy
stores only a keyed hash and prefix.

Revoke a token by prefix:

```bash
python manage.py revoke_service_token --prefix <key-prefix>
```

Rotation pattern:

1. Create a new token with equivalent or narrower grants.
2. Deploy the caller with the new token.
3. Confirm successful traffic with the new prefix.
4. Revoke the old prefix.

Changing `SERVICE_TOKEN_PEPPER` invalidates existing tokens because token hashes can no longer be
verified. Rotate all service tokens when changing the pepper.

## Namespace Schema Migrations

The namespace S1 migrations use Django-native nullable columns, check constraints, conditional
unique constraints, and ordinary indexes so the SQLite and PostgreSQL migration gates stay aligned.
They intentionally do not use raw PostgreSQL DDL or `CREATE INDEX CONCURRENTLY`.
No data backfill is required for existing rows because `namespace_type = null` and
`namespace_id = null` is the global scope.

Verify row counts and scope-invariant violations after migration:

```bash
python manage.py verify_namespace_scope
```

The uniqueness constraint swap is atomic and non-concurrent, so it takes a table lock while it runs.
Size that lock window before deploying — see **Constraint-swap lock window (NS-6)** below. The down
migration is cleanly reversible only while no merchant-namespace rows exist; after merchant writes,
rollback should use the namespace feature flags rather than restoring the old global-only uniqueness
constraints.

### Constraint-swap lock window (NS-6)

Each affected app's swap migration runs in **one transaction** (Django's default), so its locks
accumulate and are all released together at commit. Per operation:

| Swap operation | Lock | Blocks | Cost |
| --- | --- | --- | --- |
| Drop old unique constraints | `ACCESS EXCLUSIVE` | reads + writes | instant (catalog only) |
| Add nullable namespace columns | `ACCESS EXCLUSIVE` | reads + writes | instant (no default, no rewrite) |
| Build plain indexes | `SHARE` | writes | full-table sort |
| Add check constraint | `ACCESS EXCLUSIVE` | reads + writes | full-table validate scan |
| Build partial-unique indexes | `SHARE` | writes | full-table sort |

The whole per-table transaction is a **read + write lock** window. The migration's *first* statement
drops the old unique constraint, taking `ACCESS EXCLUSIVE`; because that lock is held until commit,
every later operation runs under it too — the per-operation `SHARE` locks never actually open a read
window. So treat the entire per-table swap as blocking reads and writes, not just writes. Total time
is dominated by the index-build sorts, so it scales with row count and with
`maintenance_work_mem`/hardware, not with the number of constraints.

The three high-volume append tables carry the cost (op counts = full-table operations per table):

| Table | Full-table ops | Notes |
| --- | --- | --- |
| `tag_assignments` | 5 | heaviest: 2 plain + 2 partial-unique index builds + 1 check |
| `audit_logs` | 3 | 2 plain index builds + 1 check |
| `outbox_events` | 3 | 2 plain index builds + 1 check |

`tags`/`tag_aliases`/`vocabularies` (6 each) and `service_client_grants` (9) are metadata-sized and
not a concern.

**Measure it.** `estimate_namespace_swap_lock` reports row counts + on-disk sizes and, with
`--rehearse`, times the swap operations on a throwaway synthetic `tag_assignments`-shaped table
(all-global rows, matching the pre-swap state), then drops it. It uses a **permanent** throwaway
table with a unique name (not a `TEMPORARY` one — temp tables skip WAL and would understate real
index-build time), so a crashed run may leave a `_ns_swap_rehearsal_*` table to drop by hand. It is
PostgreSQL-only; run it on a restored clone, not production.

```bash
# 1. Capture current row counts + sizes (safe on a read replica).
python manage.py estimate_namespace_swap_lock

# 2. On a RESTORED PROD-SIZED CLONE, time the swap at real scale (pick N ≈ real tag_assignments rows).
python manage.py estimate_namespace_swap_lock --rehearse --rows 20000000
```

The rehearsal reproduces the real migration faithfully: it builds the pre-swap table shape (UUID PK,
the old plain unique constraint, no namespace columns) and runs all eight operations in one
transaction — drop the old constraint, add the two namespace columns, build the indexes, add the
check, build the partial-unique indexes — starting with the constraint drop, so the measured
`table_locked_seconds` is the real read+write **hold** window (lock-acquisition wait on a busy table
is extra — see _Lock acquisition and contention_ below). It also prints per-operation seconds and an
`assignments_swap` figure in seconds per 1M rows.
`audit_logs`/`outbox_events` are lighter at equal row count (no unique-index sort); treat the
`tag_assignments` figure as the upper bound.

**Measured anchor (record real prod numbers before deploy).** Local PostgreSQL 16 in Docker on WSL2,
default `maintenance_work_mem` (64MB) — a modest, IO-contended host, so treat these as a loose
upper-bound shape, not a prod prediction:

| `tag_assignments` rows | table-locked (reads + writes) |
| --- | --- |
| 200k | ~5s |
| 500k | ~27s |
| 1M | ~35s |
| _prod (fill in on clone)_ | _TBD_ |

Guidance: at ~1M assignment rows this untuned host holds a ~35s lock that blocks both reads and
writes. Real production with a larger `maintenance_work_mem` builds indexes faster, but row counts
are higher — so **rehearse on a clone at the real count** and, if the window is not acceptably brief,
raise `maintenance_work_mem` for the migration session and/or schedule an explicit maintenance
window. Re-run after the swap with `python manage.py verify_namespace_scope` to confirm zero
scope-invariant violations.

**Lock acquisition and contention.** `table_locked_seconds` is the time the swap *holds* the lock on
an idle clone; it is a floor, not the full interruption. In production the migration's
`ACCESS EXCLUSIVE` request must first wait for in-flight readers/writers to finish, and while it waits
every new query queues **behind** it (head-of-line blocking) — so the real service interruption is
acquisition-wait + hold-time and begins before the lock is even granted. A rehearsal on a quiet clone
cannot measure this. Budget for it: set a short `lock_timeout` (e.g. `SET lock_timeout = '3s'`) on the
migration session so a blocked swap fails fast and drains the queue instead of stalling behind a long
transaction; drain or kill long-running transactions first (check `pg_stat_activity`); retry during a
quiet window; and schedule the maintenance window with headroom above the measured hold time.

### Read-path query plan (`include_global=true`)

The v2 merchant read with `include_global=true` filters an OR over the nullable namespace columns
(`(namespace_type, namespace_id) = (…)` OR `namespace IS NULL`) with pagination and ordering. On small
datasets any plan is fast; on a large tenant the OR-over-nullable filter can degrade into a sequential
scan plus an external sort if the partial composite indexes are not used. Unit tests cannot catch this
(they run on tiny data), so verify it per deployment, not in CI:

```sql
EXPLAIN (ANALYZE, BUFFERS)
-- the query your busiest merchant issues, e.g. v2 tags list with include_global=true,
-- at realistic pagination + ordering
```

Run it against a prod-sized copy of your database and confirm the merchant branch and the global
branch each use an index (no unexpected seq scan or external sort). One thing to expect on the tags
list specifically: it orders by `name, slug, id` and no tags index begins with `name`, so the plan
carries a sort over the set the `GROUP BY` already had to materialise. A bounded top-N heapsort there
is normal; an external merge sort spilling to disk is the signal to add an index or raise `work_mem`. If it degrades, add the missing
per-branch index and re-check before enabling merchant reads at scale. This is an operator step for a
given deployment's data volume — there is nothing to change in the application to perform it.

## Namespace Rollout & Operations

The merchant/sub-tenant namespace layer is gated by five env-backed feature flags. They are Django
settings read from environment variables at startup, so **a flag change takes effect on
restart/redeploy — rollback latency equals deploy latency.** There is no runtime toggle.

### Feature flags

| Environment variable | Setting | Meaning | Default |
| --- | --- | --- | --- |
| `OCTONOMY_NAMESPACE_SCHEMA_ENABLED` | `NAMESPACE_SCHEMA_ENABLED` | S1 namespace columns/constraints are applied | `true` |
| `OCTONOMY_NAMESPACE_READ_ENABLED` | `NAMESPACE_READ_ENABLED` | namespace-aware reads are live | `true` |
| `OCTONOMY_NAMESPACE_AUTH_ENFORCED` | `NAMESPACE_AUTH_ENFORCED` | namespace is enforced against service-token grants | `true` |
| `OCTONOMY_NAMESPACE_V2_API_ENABLED` | `NAMESPACE_V2_API_ENABLED` | the namespaced `/api/v2` surface is served | `true` |
| `OCTONOMY_NAMESPACE_WRITE_ENABLED` | `NAMESPACE_WRITE_ENABLED` | namespaced rows may be persisted (kill switch) | `false` |

The read/auth machinery is always fail-closed; `SCHEMA`/`READ`/`AUTH` are rollout-phase assertions
the dependency check orders. `NAMESPACE_V2_API_ENABLED` is the only flag that gates the edge: when
off, a **namespaced** v2 request is refused with `503 namespace_api_disabled` while global v1/v2
traffic continues. `NAMESPACE_WRITE_ENABLED` is enforced on **every** write path — HTTP, management
commands, and the outbox dispatcher — not only HTTP routing. While it is off, the dispatcher claims,
publishes, and recovers **global** outbox rows only; namespaced events stay `pending` (never claimed
or mutated) until writes are re-enabled, so global delivery continues and no merchant event is lost —
the per-namespace lag metric surfaces the paused backlog.

### Dependency contract (enforced at boot)

A Django system check refuses to start on an invalid combination, so an unsafe configuration is
caught by `python manage.py check` in CI/deploy rather than in production. Rules (error ids in
parentheses):

- `READ` requires `SCHEMA` (E010); `AUTH` requires `READ` (E011).
- `WRITE` requires `SCHEMA` (E012) **and** `READ` (E013).
- `V2_API` requires `READ` (E014) **and** `AUTH` (E015).
- **(deploy check only)** `WRITE` requires the S1 constraint-swap migrations applied (E016), so the
  headline "two merchants, same slug" case cannot fail with duplicate-key errors. This check is
  deploy-tagged (`manage.py check --deploy`) so it never runs during `manage.py migrate`.

E013 is the safety rule: it makes **`WRITE` on with `READ` off unbootable** — the "v2 accepting
namespaced writes that nobody can read" configuration cannot start.

### Rollout sequence (enable)

Rehearse the full sequence in staging (below) before production. Enable one flag per deploy and
verify before the next:

1. **Expand + constraint swap** — apply the S1 migrations (`manage.py migrate`), then
   `OCTONOMY_NAMESPACE_SCHEMA_ENABLED=true`. Verify with `python manage.py verify_namespace_scope`.
2. **Read** — `OCTONOMY_NAMESPACE_READ_ENABLED=true`. Namespace-aware reads live; global reads
   unchanged.
3. **Auth** — `OCTONOMY_NAMESPACE_AUTH_ENFORCED=true`. Namespace enforced against restricted grants.
4. **v2** — `OCTONOMY_NAMESPACE_V2_API_ENABLED=true`. The namespaced v2 surface accepts merchant
   reads. **Dashboards/metrics must be live before this step** (see below).
5. **Write (last)** — `OCTONOMY_NAMESPACE_WRITE_ENABLED=true`, only after the deploy check (E016)
   confirms the constraint swap is applied. Merchant writes are now accepted.

### Rollback ladder (disable)

Rollback withdraws the namespace surface with **flags only** — no data is removed, no migration is
reversed, and `SCHEMA` plus the columns stay. Flags are read at boot, so a change takes effect on
redeploy (rollback latency = deploy latency). Once merchant writes are live, namespaced rows exist in
the tables; the ladder makes them *unreachable*, never global.

**Pick the entry point by incident — you rarely need the whole ladder:**

- **Isolation/leak or security incident** → set **both** `OCTONOMY_NAMESPACE_V2_API_ENABLED=false`
  **and** `OCTONOMY_NAMESPACE_WRITE_ENABLED=false`. `V2_API=false` withdraws only the namespaced v2
  **HTTP** surface: every namespaced v2 request is refused at the edge with `503
  namespace_api_disabled` *before* authentication (reads and API writes), while global v1/v2 traffic
  is untouched. That edge gate does **not** cover non-HTTP writers — management commands, background
  jobs, and the outbox dispatcher keep mutating namespaced data until `WRITE=false`, the kill-switch
  enforced on every write path. Use both to fully contain a leak; global traffic keeps working
  throughout.
- **Write-path bug, reads healthy** → graceful: set **`OCTONOMY_NAMESPACE_WRITE_ENABLED=false`**
  first. Namespaced writes get `403 namespaced_writes_disabled` on every path (HTTP, management
  commands, and the outbox dispatcher — global delivery continues while namespaced events pause as
  `pending`), while merchant reads keep serving. Escalate to `V2_API=false` only if reads must stop
  too.

**Full teardown order.** Each step is boot-legal, and the order is *forced* by the dependency check
(`manage.py check`) — you cannot disable a prerequisite while something above still depends on it:

1. **`OCTONOMY_NAMESPACE_V2_API_ENABLED=false`** — must be first: `V2_API` requires `AUTH` (E015) and
   `READ` (E014), so neither can go off while v2 is served. Namespaced v2 → `503`; global clients
   unaffected. This is the HTTP edge only — non-HTTP writers keep mutating until step 3 (`WRITE`),
   so if writes must halt now, drop `WRITE` immediately rather than waiting.
2. **`OCTONOMY_NAMESPACE_AUTH_ENFORCED=false`** — legal only once v2 is off (E015).
3. **`OCTONOMY_NAMESPACE_WRITE_ENABLED=false`** — writes revert to global-only. Must precede
   reads-off (E013: `WRITE` requires `READ`, whose message reads "disable writes before reads on
   rollback").
4. **`OCTONOMY_NAMESPACE_READ_ENABLED=false`** — last; everything above depends on it
   (E011/E013/E014). `SCHEMA` stays on.

**Never roll back by widening visibility.** Namespaced rows carry `namespace_type`/`namespace_id`, and
every read path filters them out of v1/global results, so the flags alone can never leak them —
`READ=false` fails closed to global-only, it does not "show everything." A leak only happens if you
change *how the rows are read*. During an incident, do **not**:

- deploy an application build older than the namespace-aware read path (pre-S3 selectors) — an old
  build treats namespaced rows as ordinary rows and serves them to v1/global clients;
- run a data migration that NULLs or drops `namespace_type`/`namespace_id` — that reclassifies
  merchant rows as global;
- disable or bypass the namespace read filter in code.

Use the flags above and leave the rows where they are.

**Re-enablement** walks the rollout sequence forward again, honouring the same dependencies: `READ`
before `WRITE` (E013) and `AUTH` before `V2_API` (E015). Paused namespaced outbox events resume from
`pending` once `WRITE` is back on, and the per-namespace lag metric drains. Re-run
`python manage.py verify_namespace_scope` afterward to confirm zero scope-invariant violations.

### Dashboards & metrics (must be live before v2 enablement)

Observability is structured JSON logs (no separate metrics backend). Build dashboards/alerts by
aggregating these fields in the log pipeline:

- **`request_completed`** (logger `octonomy.requests`), one line per request, carries: `version`,
  `namespace_type`, `namespace_id`, `status_code`, `error_code`, `duration_ms`. `namespace_type`/
  `namespace_id` are the *resolved* scope for a served request and the *requested* (raw, truncated)
  namespace for one rejected during scope resolution (a v1 request carrying namespace headers, or a
  malformed v2 pair) — so mismatch/format rejects still carry their namespace and stay on the
  dashboards. `namespace_requested` is `true` whenever the client sent *either* `X-Namespace-*`
  header, so a malformed reject that supplies only an id (leaving `namespace_type` null) is still
  counted. This single line covers most required signals:
  - *requests by version + namespace type* — group by `version`, `namespace_type`.
  - *endpoint latency* — `duration_ms` by `path`/`version`.
  - *4xx by mismatch reason* / *auth-deny reasons* — group by `error_code` (e.g.
    `namespace_invalid`, `namespace_not_supported`, `namespaced_writes_disabled`,
    `namespace_api_disabled`, `forbidden`, `tenant_mismatch`, `application_mismatch`). Note
    `error_code = conflict` is a *conflict rate* signal covering both uniqueness collisions and
    business-rule conflicts (e.g. scope-move-blocked) — for duplicate-key precision use the
    dedicated metric below, not this code.
- **`namespace_conflict`** (logger `octonomy.metrics`), one line per duplicate-key collision on a
  namespace-aware unique constraint, with `entity` (`tag`/`tag_alias`/`vocabulary`) and
  `namespace_type`/`namespace_id`. This is *duplicate-key errors on the new constraints*, emitted
  only from the actual uniqueness-violation branches (never business-rule conflicts); `namespace_type`
  is null for a global-scope collision, so dashboards split global vs merchant cleanly.
- **`outbox_dispatch_summary`** (logger `octonomy.metrics`), one line per dispatcher run: run totals
  (`published`, `failed`, `dead_lettered`, `recovered`) and `lag_by_namespace_type` — per namespace
  type, the deliverable `backlog` count and `oldest_pending_seconds`. This is *outbox lag by
  namespace type*: a merchant namespace falling behind shows up independently of global traffic.
- *backfill-remaining per table* — not applicable: the NULL-global design carries no data backfill
  (existing rows are already global). Use `python manage.py verify_namespace_scope` for
  scope-invariant row counts.

Example (log pipeline, pseudo-query): count namespace-related 4xx by reason —
`filter message=request_completed AND namespace_requested=true AND status_code>=400 | count by error_code`
(`namespace_requested` rather than `namespace_type!=null`, so type-only *and* id-only malformed
rejects are both counted).

### `namespace_mismatch` spike response

A spike in namespaced 4xx (`error_code` in `namespace_invalid` / `namespace_not_supported`, or a rise
in `403 forbidden` on namespaced requests) is triaged by **spread**:

- **Concentrated on one `request_id` source / service client / `namespace_id`** → most likely a
  **misconfigured client**: a caller sending `X-Namespace-*` to `/api/v1`, a typo'd `namespace_type`
  (which strands that caller's data in an unreachable scope — caller responsibility, by design), or a
  token whose grant does not cover the namespace. Response: identify the client from `request_id` /
  token prefix, confirm the intended scope, and coordinate a client-side fix. No server change.
- **Spread across many clients / tenants / `namespace_id` values** → possible **probing/enumeration**.
  Response: cross-namespace object lookups already return `404` (no existence disclosure) and
  restricted grants fail closed, so isolation holds; rate-limit or block the source at the edge and
  review auth-deny reasons.

### Backfill verification

No data backfill is required (global scope is `null`/`null`, so existing rows are already global).
Confirm scope invariants after the S1 migration and constraint swap:

```bash
python manage.py verify_namespace_scope
```

### Post-deploy verification checklist

- `python manage.py check` passes (flag dependency contract is valid) and, on the deploy host,
  `python manage.py check --deploy` passes (constraint swap applied when writes are enabled).
- `GET /health/ready` returns healthy.
- Static delivery works: `GET /api/v2/tags` **with `Accept: text/html`** returns 401/403 rather
  than 500, and `GET /static/rest_framework/css/bootstrap.min.css` returns 200. The header is not
  optional — without it DRF renders JSON, which touches no template and no `{% static %}` tag, so
  a deployment with stale or missing assets answers a healthy-looking 403 while a browser gets a
  500. A 500 on the page while the asset path still answers 200 is the signature of a stale
  `collectstatic`. With the admin on, `/admin/login/` should render styled. Do not substitute
  `manage.py check` for this probe: `octonomy.W002` fires on an empty `STATIC_ROOT` but is blind
  to a stale one, which is the failure an upgrade produces.
- The docs UI renders and is self-contained: `GET /api/docs/swagger/` returns 200 and the HTML it
  returns contains no `http://` or `https://` URL. Since the Swagger/Redoc bundles ship inside the
  release, an absolute URL there means a page has reverted to fetching code from a third party —
  and a 500 means the bundles were never collected. (A deployment that points `OCTONOMY_STATIC_URL`
  at its own CDN is the one exception: its asset origin appears here legitimately.) Check the
  response also carries a `Content-Security-Policy` header — `curl -sI .../api/docs/swagger/ |
  grep -i content-security`. That header is what blocks the requests the *bundles* make on their
  own, which no amount of reading the HTML will reveal; a proxy that strips response headers
  removes the enforcement while every other check above still passes. See
  [api.md, "Interactive Docs"](api.md#interactive-docs).
- `request_completed` and `outbox_dispatch_summary` are visible in the log pipeline and the
  namespace dashboards render.
- Smoke tests below pass against the deployed environment.

### Smoke tests

With a merchant-scoped service token (grant `tenant + application + namespace_type/namespace_id`):

```bash
BASE=https://api.example.com
TOK=<merchant-token>
NS=(-H "X-Tenant-ID: tenant_demo" -H "X-Namespace-Type: merchant" -H "X-Namespace-ID: merchant_a")

# 1. Merchant read is namespace-scoped (200, only merchant_a rows + opted-in globals).
curl -sS "$BASE/api/v2/tags?application_id=commerce" -H "Authorization: Bearer $TOK" "${NS[@]}"

# 2. v1 rejects namespace headers (400 namespace_not_supported).
curl -sS "$BASE/api/v1/tags?application_id=commerce" -H "Authorization: Bearer $TOK" "${NS[@]}"

# 3. Namespaced write is accepted only when WRITE is enabled; otherwise
#    403 namespaced_writes_disabled (kill switch) — never a 500.
curl -sS -X POST "$BASE/api/v2/tags" -H "Authorization: Bearer $TOK" "${NS[@]}" \
  -H "Content-Type: application/json" \
  -d '{"application_id":"commerce","name":"Premium","slug":"premium","type":"label"}'

# 4. With NAMESPACE_V2_API_ENABLED=false (rolled back), the same namespaced request
#    returns 503 namespace_api_disabled while global v2 continues to serve.
```

The automated equivalent is the registry-driven isolation sweep (`tests/isolation/`), which asserts
no merchant sees another merchant's rows across every v2 read endpoint.

### Staging rehearsal

Before any production flag change, rehearse the **full** sequence in staging and record the result:

1. From all-off (or a clean deploy), walk the rollout sequence above one flag per deploy, running
   the post-deploy checklist and smoke tests at each step; enable writes last and create two
   merchants with the same slug to confirm the constraint swap holds.
2. Then walk the rollback ladder, confirming: namespaced v2 returns `503` after step 1, global
   traffic is unaffected throughout, previously-written merchant rows remain intact (not deleted),
   and no namespaced row becomes visible through a v1 read.
3. Confirm `python manage.py check` rejects a deliberately invalid combination (e.g.
   `WRITE=true READ=false`) with `octonomy.E013`.

## Outbox Dispatcher

Dispatch pending events:

```bash
python manage.py dispatch_outbox_events --limit 100
```

Retry failed events:

```bash
python manage.py dispatch_outbox_events --limit 100 --retry-failed
```

The command prints:

```text
published=<count> failed=<count> dead_lettered=<count> recovered=<count>
```

Dispatcher state:

- `pending`: ready for first delivery when `available_at <= now()`.
- `processing`: claimed by a dispatcher worker until `claim_expires_at`.
- `published`: delivered successfully.
- `failed`: retryable after backoff when `available_at <= now()` and `--retry-failed` is used.
- `dead_letter`: terminal failure after `OCTONOMY_OUTBOX_MAX_ATTEMPTS` delivery attempts.

Recommended scheduling for production-like environments:

- Run one dispatcher worker on a short interval, such as every minute.
- Keep `--limit` small enough that one run finishes comfortably before the next starts.
- Use the same application image and environment as the API service.
- Include `--retry-failed` in the scheduled command when automatic retry of failed events is
  desired.

The dispatcher uses row locking with `skip_locked` where supported, so multiple workers can safely
split eligible rows on PostgreSQL. Rows are claimed inside a short transaction, published outside
that transaction, and then marked with the result — completion only applies while the worker still
holds the claim token, so a stolen claim cannot mark a delivered event failed. A later run recovers
expired `processing` claims by returning them to `pending` for redelivery (an expired claim is not a
delivery failure), without incrementing delivery `attempts`; expired-claim recoveries are tracked in
`recoveries` and counted under `recovered`, never `failed`.

Configuration:

```text
OCTONOMY_OUTBOX_TRANSPORT=logging
OCTONOMY_OUTBOX_MAX_ATTEMPTS=5
OCTONOMY_OUTBOX_RETRY_BASE_SECONDS=30
OCTONOMY_OUTBOX_RETRY_MAX_SECONDS=3600
OCTONOMY_OUTBOX_CLAIM_TIMEOUT_SECONDS=60
```

`OCTONOMY_OUTBOX_RETRY_BASE_SECONDS` has a minimum effective value of 1 second.

Webhook transport:

```text
OCTONOMY_OUTBOX_TRANSPORT=webhook
OCTONOMY_WEBHOOK_URL=https://example.internal/octonomy-events
OCTONOMY_WEBHOOK_SIGNING_SECRET=<secret>
OCTONOMY_WEBHOOK_TIMEOUT_SECONDS=10
```

Webhook requests use `POST` with `Content-Type: application/json` and the same event JSON fields
as the logging transport. Requests include `X-Octonomy-Event-ID`, `X-Octonomy-Event-Type`,
`X-Octonomy-Tenant-ID`, optional `X-Octonomy-Request-ID`, and `X-Octonomy-Signature`.
The signature value is `sha256=<hex digest>` where the digest is HMAC SHA-256 over the request
body using `OCTONOMY_WEBHOOK_SIGNING_SECRET`; [`docs/events.md`](events.md#verifying-a-delivery)
tells consumers how to verify it and how to rotate the secret. `OCTONOMY_WEBHOOK_URL` must be an
absolute `http` or `https` URL, webhook dispatch does not follow redirects, and
`OCTONOMY_OUTBOX_CLAIM_TIMEOUT_SECONDS` must be greater than
`OCTONOMY_WEBHOOK_TIMEOUT_SECONDS`.

## Outbox Inspection

Pending or retryable events:

```sql
select id, tenant_id, event_type, aggregate_type, aggregate_id,
       status, attempts, recoveries, available_at
from outbox_events
where status in ('pending', 'failed')
order by available_at asc
limit 50;
```

Expired claims:

```sql
select id, tenant_id, event_type, attempts, recoveries, claimed_at, claim_expires_at
from outbox_events
where status = 'processing' and claim_expires_at <= now()
order by claim_expires_at asc
limit 50;
```

Retryable failed events:

```sql
select id, tenant_id, event_type, attempts, recoveries, last_error, available_at
from outbox_events
where status = 'failed'
order by available_at asc
limit 50;
```

Dead-lettered events:

```sql
select id, tenant_id, event_type, attempts, recoveries, last_error, updated_at
from outbox_events
where status = 'dead_letter'
order by updated_at desc
limit 50;
```

Published event timeline for a tenant:

```sql
select id, event_type, aggregate_type, aggregate_id, published_at
from outbox_events
where tenant_id = '<tenant-id>' and status = 'published'
order by published_at desc
limit 50;
```

## Backup And Recovery

Back up PostgreSQL before release migrations in shared environments. The database contains the
canonical state for tags, vocabularies, aliases, assignments, service clients, audit logs, and
outbox events.

For restore drills, verify:

- service-token authentication still works for a known non-production client;
- tag and assignment queries return expected tenant-scoped data;
- audit logs and outbox events remain queryable;
- the dispatcher can publish or retry pending events after restore.
