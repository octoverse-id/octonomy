# Changelog

All notable changes to this project are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [3.2.4] - 2026-12-29

A **security** patch release. **Upgrade if any service token is limited to one application**
(created with `--application`): from 1.0.0 to 3.2.3, such a token could change tags, vocabularies
and aliases shared by the whole tenant. The advisory is [GHSA-h8qf-pjmg-j8vr]. No new endpoint,
setting, system check or dependency; no database migration. Both generated OpenAPI schemas differ
from 3.2.3 only in `info.version` and a new description on the tag, vocabulary and alias writes.
Rollback is a redeploy of 3.2.3, which reopens the holes fixed here; no data changes either way.

**Operator note.** Before upgrading, find the services that manage shared rows with a token created
with `--application`, and give each a token created without it. Otherwise those writes get
`400 application_mismatch` after the upgrade. To look for past changes to shared rows, run the query
in the advisory.

### Security

- **A token for one application could change rows shared by the whole tenant** (#199). Naming its own
  application in the query string (`?application_id=commerce`) let such a token create, rename or
  deactivate shared tags, vocabularies and aliases (`application_id = null`) on `/api/v1` and
  `/api/v2`. Deactivating a shared tag also deactivated other applications' aliases of it. These
  writes now need a tenant-wide grant and otherwise return `400 application_mismatch`. Tenants were
  never able to reach each other's rows this way.
  - *Who is affected:* a service that manages shared rows with a token created with
    `--application`. Give it a token created without `--application`; `docs/api.md` shows how.
    Reading shared rows and assigning shared tags work as before.
- **A body `application_id` of `0` skipped the application check** (#199). A token for one
  application could add or remove assignments in an application named `0` or `0.0`. The check now
  reads the value the same way it is stored. A list, object or boolean there is a `400` instead of a
  `500` or an unchecked value.
- **Audit rows now record which token made the change** (#199). `X-Actor-ID` is set by the caller, so
  any token holder could sign a row as someone else, including as the admin console, and the row kept
  no trace of the real client. API writes now also store `metadata.service_client_id`, which the
  caller cannot set. Existing rows are unchanged.
- Updated the lockfile to sqlparse 0.6.1 (from 0.6.0), which fixes CVE-2026-112307 (#199). sqlparse
  is a dependency of Django. Octonomy does not call the affected code, but the required `security`
  check fails while the older version is locked.
- **The Swagger UI page no longer keeps your service token in the browser** (#199). It used to save
  the token in local storage, where it stayed after the tab was closed. You now paste it again after
  a reload. Upgrading does not remove a copy saved earlier; `docs/api.md` says how to clear it.
- **The example nginx config limits admin login attempts** (#199): ten a minute per client address
  after a burst of five, then `429`. Existing hosts get it only by updating their copy of
  `deploy/systemd/nginx-octonomy.conf`. `docs/operations.md` covers Kubernetes and Compose.
- Every action in `ci.yml` is now pinned to a full commit SHA, as `publish-image.yml` already was
  (#199).

### Changed

- The Kubernetes example and guide now say that the community `ingress-nginx` controller was retired
  in March 2026 and no longer gets security fixes (#199).
- `.omc/` (local agent session files) is ignored by git and left out of the image build (#199).
- Development tools in the lockfile were updated: urllib3 2.8.0 (#204), certifi 2026.10.18 (#206),
  msgpack 1.2.3 (#207) and pip 26.2 (#208). None of them is in the image.

### Fixed

- **Malformed values return `400 validation_error` instead of an HTML `500`** (#199): a filter that is
  not a valid id (such as `?parent_id=abc`), a NUL byte or an unpaired surrogate, a resource-tags body
  that is not an object, and an `X-Actor-ID` over 255 characters. An `X-Request-ID` over 100 characters
  used to fail every write and is now cut to 100. Such a request logs `request_value_rejected` with
  the error type and database code, never the value.

[GHSA-h8qf-pjmg-j8vr]: https://github.com/octoverse-id/octonomy/security/advisories/GHSA-h8qf-pjmg-j8vr

## [3.2.3] - 2026-12-17

A **patch** release: a Django security update, and two fixes to how the API routes paths. A
`resource_id` containing `/`, which writes have always accepted, can now be addressed by the
resource routes. An unmatched path under `/api/` now answers with the JSON error envelope instead of
an HTML page. No new endpoint, field, setting, system check or dependency; no database migration.
Both generated OpenAPI schemas differ from 3.2.2 only in `info.version` and a new description on the
`resource_id` path parameter. Requests that used to fail now succeed, and nothing that answered
before answers differently. Rollback is a redeploy of 3.2.2, which brings back the CVEs fixed here
and makes such resources unreachable by path again; no data changes either way.

**Operator note.** The `request_completed` log line now carries `error_code: "not_found"` for a
request to an unmatched `/api/` path, where it used to be `null`. A dashboard or alert that counts
4xx responses by `error_code` will start counting these under `not_found`.

### Security
- Updated the lockfile to Django 5.2.20 (from 5.2.19), an upstream security release (#194).
  [5.2.20] fixes CVE-2026-132092 (SQL injection via `Range` and `In` lookups), CVE-2026-132809,
  CVE-2026-127929, CVE-2026-119642, CVE-2026-125673, CVE-2026-115868 and CVE-2026-124827. The
  declared Django range (`>=5.2.8,<5.3`) already admitted it, so it is unchanged.

### Fixed

- **A `resource_id` containing `/` can be addressed by the resource routes** (#191). Writes have
  always accepted such an id, but `resources/{type}/{id}/tags` and
  `resources/{type}/{id}/audit-logs` answered `404` for it, sent as is or encoded as `%2F`, so its
  tags could not be listed or replaced, nor its audit log read, by path. Both routes now take the
  whole id, on `/api/v1` and `/api/v2`. Nothing that answered before answers differently. The two
  OpenAPI schemas change only in the `resource_id` path parameter's new description.
  `docs/api.md` describes the id rules, including why an id with an empty or dot part, such as
  `a//b` or `a/../b`, is safer reached through the query-string and body calls.
- **An unmatched path under `/api/` answers with the JSON error envelope** (#191): `404` with
  code `not_found`, the message `No API endpoint matches this path.`, and the request id. Before,
  Django's HTML page answered, with no error code or request id. Paths outside `/api/` keep the
  HTML page.

### Documentation

- **The README lists the official client libraries** (#192): PHP, Go and TypeScript, each with what
  it has published.
- **`docs/events.md` explains how to verify `X-Octonomy-Signature`** (#190): verify the raw body
  before parsing it, check the header's form and compare in constant time, rely on deduplication by
  `id` to discard replays, and accept both secrets while rotating. The page includes a Python
  example and names each SDK's verifier. Before this, the webhook consumer's page named the header
  but did not say how to check it. A new test pins the scheme to a fixed vector that `openssl`
  computed outside Octonomy.

[5.2.20]: https://docs.djangoproject.com/en/5.2/releases/5.2.20/

## [3.2.2] - 2026-12-04

A **patch** release, mostly security: the lockfile moves to Django 5.2.19 and Django REST framework
3.18.3, and the base image to Python 3.14.10. One user-visible fix: `GET /health/ready` could keep
answering `200` for up to 60 seconds after the database went away. No new endpoint, field, setting,
system check or dependency; no database migration. Both generated OpenAPI schemas differ from 3.2.1
only in `info.version` and one newly documented `503` on `/health/ready`, a status that endpoint
could already return. Rollback is a redeploy of 3.2.1, which brings back the CVEs fixed here.

**Operator note.** `/health/ready` now runs `SELECT 1` on every probe: one trivial query per probe
per instance. During a database outage instances now go not-ready within one probe interval rather
than up to 60 seconds later, so expect a Kubernetes Service or load balancer to report no ready
backends sooner. Nothing else about the outage changes: it ends when the database returns.

One other runtime dependency moved: python-dotenv 1.2.3 → 1.2.4 (#173). The remaining commits never
reach runtime: ruff 0.16.6 → 0.16.10 (#168, #170, #172, #173), pytest 9.1.1 → 9.2.0 (#178), GitHub
Actions bumps (#171, #181), and a GitHub App token for Dependabot auto-merge so that merged
dependency updates run CI on `main` (#184).

### Security
- Updated the lockfile to Django 5.2.19 (from 5.2.17), which carries two upstream security releases
  (#175, #186). [5.2.18] fixes CVE-2026-77050, CVE-2026-84429, CVE-2026-87890 and CVE-2026-87975,
  and completes the fix for CVE-2026-15830. [5.2.19] fixes CVE-2026-108147, CVE-2026-111211,
  CVE-2026-111362, CVE-2026-113593 and CVE-2026-114582. The declared Django range
  (`>=5.2.8,<5.3`) already admitted both, so it is unchanged.
- Updated the lockfile to Django REST framework 3.18.3 for CVE-2026-114136, CVE-2026-114137, and
  CVE-2026-114138 (upstream GHSA-33wh-fxxf-88vv, GHSA-3547-9m27-7rxg, GHSA-xw6w-gcfp-cf8m; fixed in
  3.18.2). The declared `djangorestframework` range widens from `<3.18` to `<3.19` to admit the fix;
  its `>=3.15` floor and the Django and Python support ranges are unchanged (#182).

### Changed
- Bumped the pinned `python:3.14-slim` base image digest from 3.2.1's `cad9a2c8…` to
  `sha256:f57c4c23b985d95deea5bc5249e2f9c8a512b4cc9d5d3fd31900cbd2f5f0a604` (#169, #185).
  The image now ships Python 3.14.10 (was 3.14.7) and picks up the Debian base updates since the
  2026-09-01 build 3.2.1 shipped on. Same tag; the supported Python range is unchanged. The base
  image stays on Python 3.14: Django 5.2 LTS does not support 3.15, and Dependabot now ignores
  `python` tags `>=3.15` so that it keeps proposing 3.14 digest refreshes instead.

### Fixed
- **`GET /health/ready` kept answering `200` for up to 60 seconds after the database went away**
  (#177). With `CONN_MAX_AGE=60`, each worker reuses its open connection, and the probe only opened
  a cursor on it, which never reaches the server. It now runs `SELECT 1` on every probe, so it
  answers `503 {"status": "unavailable"}` on the first probe after the database becomes
  unreachable, and recovers to `200` once it is back. It also now catches every database error: a
  dead connection can raise `InterfaceError`, which is not a `DatabaseError` and would have escaped
  as a `500`. Kubernetes readiness probes and the Compose healthcheck wired to this endpoint now
  take an instance out of rotation within one probe interval. Both OpenAPI schemas now document the
  existing `503` response; no other path or schema changes.

[5.2.18]: https://docs.djangoproject.com/en/5.2/releases/5.2.18/
[5.2.19]: https://docs.djangoproject.com/en/5.2/releases/5.2.19/

## [3.2.1] - 2026-09-16

A **patch** release. One user-visible fix: `GET /tags` emitted no `ORDER BY`, so paging it could
repeat and skip rows. No new endpoint, field, setting, system check or dependency; no database
migration; both generated OpenAPI schemas regenerate byte-identical apart from `info.version`.
Rollback is a redeploy of 3.2.0.

**Operator note.** The tags list now sorts on `name, slug, id`, and no tags index begins with
`name`, so its plan gains a sort over the set the `GROUP BY` already had to materialise. A bounded
top-N heapsort there is expected; an external merge sort spilling to disk is the signal to add an
index or raise `work_mem`. `docs/operations.md` folds this into the existing per-deployment
`EXPLAIN` step. `usage_count` values are unchanged.

The only other commits in this release are two dependabot bumps that never reach runtime: ruff
0.16.5 → 0.16.6 (a dev extra, #163) and `docker/setup-qemu-action` (#164).

### Fixed

- **`GET /tags` emitted no `ORDER BY`, so paging it could repeat and skip rows** (#162), on both
  `/api/v1` and `/api/v2` — `config/urls.py` routes one `api/<version>/` path into the same view.
  The list annotates `usage_count=Count("assignments")`, which makes it an aggregate query, and
  Django stopped applying `Meta.ordering` to aggregate queries in 3.1 ([ticket #32811]), so
  `Tag.Meta.ordering` (`name, slug, id`) was silently dropped. `LIMIT`/`OFFSET` over a query with
  no `ORDER BY` is undefined in SQL: when PostgreSQL switched between `HashAggregate` and
  `GroupAggregate` — which an `ANALYZE`, growth past `work_mem`, a parameter change or a version
  upgrade can do on its own — two consecutive pages delivered some rows twice and dropped others,
  with **no concurrent writes involved** and no error to tell the caller. The reproduction on the
  issue lost 23 of 100 rows across a two-page walk. `tags_for_tenant` now orders explicitly after
  annotating; the `id` tiebreaker is what makes it total, since `name` and `slug` are both
  non-unique. No migration, no schema change, and `usage_count` values are unaffected — adding an
  `ORDER BY` changes neither the grouping cardinality nor the counts. (On PostgreSQL the `GROUP BY`
  stays keyed on the primary key alone; SQLite groups by every selected non-aggregate column, as it
  already did before this change, and the pk in that list keeps the groups identical.)

  Callers that worked around this are safe to stop: the Go SDK's best-effort-walk caveat on
  `Each` (octoverse-id/octonomy-go#49) no longer applies once a release carrying this fix is
  deployed. Paging a list that is being written to stays best-effort regardless — ordering cannot fix
  that, and comparing `pagination.count` against the distinct ids you walked only detects the drift
  in one direction. `docs/api.md` now says so, and says what is actually available instead.

- **Pagination could not warn about this, so nothing did.**
  `django.core.paginator.Paginator` raises `UnorderedObjectListWarning` for exactly this hazard,
  but DRF's `LimitOffsetPagination` never builds a `Paginator` — it slices the queryset directly —
  so that detector could not fire anywhere in this codebase, which is how an unordered tags list
  survived to 3.2.0. `OctonomyLimitOffsetPagination.paginate_queryset` now runs the same check and
  warns at runtime (a warning, not a 500: an unordered page is degraded, not unserveable), and
  pytest promotes it to an error so the next occurrence fails in CI. All six `paginate_queryset`
  call sites route through that class. The check proves an `ORDER BY` exists, not that it is
  total — `.ordered` is `True` for `order_by("?")` too — so endpoint tests still pin the full
  tiebreaker chain.

[ticket #32811]: https://code.djangoproject.com/ticket/32811

## [3.2.0] - 2026-09-04

A **minor** release. Both live REST surfaces keep the same paths, fields, validation, and runtime
behavior — both generated OpenAPI schemas regenerate byte-identical apart from `info.version`. It
is a minor rather than a patch because it adds backward-compatible capability: two new operator
settings (`OCTONOMY_STATIC_URL`, `OCTONOMY_FORCE_SCRIPT_NAME`, which together enable subpath
deployments), two new system checks (`octonomy.W002`, `octonomy.W003`), and two new runtime
dependencies (`whitenoise`, `drf-spectacular[sidecar]`) that let the API docs render with no
internet egress. Python 3.12 remains the floor, there is no database migration, and rollback is a
redeploy of 3.1.1.

**Upgrading a venv or VPS install requires re-running `collectstatic`.** The admin console, the
DRF browsable API and — new in this release — the API docs pages are all served from
`STATIC_ROOT` by the application itself. `octonomy.W002` warns at boot when that root is missing
or unreadable, but it stays **silent for a populated-but-stale root**, which is the shape an
upgrade produces. The container channels collect at image build time and need nothing further.

### Added

- **The CI static gate now covers the docs pages too** (#146). `scripts/assert-static-served.sh`
  additionally renders `/api/docs/swagger/` and `/api/docs/redoc/`, asserts each references at
  least one hashed `drf_spectacular_sidecar` asset, fetches every one of them, and — the part
  no in-process test can give — asserts the rendered HTML contains **no** absolute or
  protocol-relative URL to any host. That is what would catch a future drf-spectacular
  template reintroducing a CDN or font reference. Verified by running the gate against a
  pre-#146 image, where it fails naming the four jsDelivr URLs.
- **CI now asserts that a real image actually serves its static assets.** The bug fixed
  above survived a full release because no deploy channel was ever booted and probed end to
  end. The existing `docker` job already builds the production image and polls
  `/health/live`; it now also starts it with `OCTONOMY_ADMIN_ENABLED=true` and runs
  `scripts/assert-static-served.sh`, which renders `/admin/login/`, extracts a **hashed**
  asset URL from that HTML and fetches it, checks the browsable API's own asset, and
  asserts that no `Access-Control-Allow-Origin` header is present at all. Probing a known
  unhashed path would prove nothing — `collectstatic` writes both names, so it answers 200
  even with a broken manifest. What this establishes is that the built image carries a
  usable production manifest and that those two surfaces render; it does not render every
  admin page, and the test suite cannot cover this class because it runs the plain
  staticfiles backend.
- `make static-check` (`scripts/check_static_serving.py`), a drift gate over the deploy
  channels: every channel file must still declare how static is served, and no Compose or
  Kubernetes manifest may mount anything over `/app` or `/app/staticfiles`, which would hide
  the assets baked into the image. Mounts are found by parsing the YAML rather than matching
  lines, so `volumes`, `tmpfs`, short and long syntax, flow style and anonymous volumes are
  all covered. It proves nothing about an HTTP response — that is the CI job's job — so it
  is labelled accordingly in its own header.

- System check `octonomy.W002`: a non-blocking warning at boot on any `DEBUG=false` host whose
  `STATIC_ROOT` cannot back the pages served from it — missing, empty, holding no readable file
  (an interrupted `collectstatic`, or a tree the service account cannot read), or lacking the
  `staticfiles.json` the manifest backend needs. A host that never ran `collectstatic` is told
  at startup instead of failing on an operator's first page load. Registered as an ordinary
  check, not a deploy check, so the plain `manage.py check` that `docker-entrypoint.sh` and the
  systemd `ExecStartPre` already run will surface it. It is a `Warning`, never an `Error`, and
  the message names the affected surfaces and says plainly that the JSON API is unaffected.

  It deliberately does **not** condition on `OCTONOMY_ADMIN_ENABLED`. Gating it that way would
  have been defensible while the admin console was the only page an operator was likely to open
  — the DRF browsable API needed static too, but it is a developer convenience. Self-hosting the
  docs assets (below) put the product's primary documented surface on the same footing:
  `/api/docs/*` is always on, and under manifest storage it now 500s on an uncollected root
  where it previously rendered from a CDN. Warning only on the admin-enabled shape would have
  stayed silent for exactly the default deployments this release changes.

  It stays silent for a populated-but-**stale** `STATIC_ROOT`, which is the shape an upgrade
  produces. That case is a runbook fix (#145), not a check — see the upgrade note at the top of
  this release.
- `OCTONOMY_STATIC_URL` and `OCTONOMY_FORCE_SCRIPT_NAME` for subpath deployments (the app
  mounted at `/octonomy` rather than `/`). `STATIC_URL` is now absolute by default
  (`/static/`) instead of relative. A relative value is script-prefixed by Django on first
  read and then cached for the life of the process, so which prefix got baked in depended
  on which request arrived first — and a Kubernetes health probe reaches the pod with no
  prefix at all. Set both variables together to serve a subpath correctly; the effective
  value is unchanged for every deployment that is not on a subpath. Both are validated at
  boot: a relative `OCTONOMY_STATIC_URL`, or an `OCTONOMY_FORCE_SCRIPT_NAME` carrying a
  scheme, host, query or fragment, refuses to start. Django prepends `FORCE_SCRIPT_NAME`
  to every `reverse()` result verbatim, so a value like `https://evil.example` would
  otherwise render the admin login form posting to another host. A second check,
  `octonomy.W003`, warns when `FORCE_SCRIPT_NAME` is set but `STATIC_URL` is not under it —
  the half-configured subpath that links assets outside the app's own mount. A warning
  rather than a refusal, because whether it breaks depends on proxy routing the process
  cannot see.

### Changed

- **Removed the `location /static/` alias from `deploy/systemd/nginx-octonomy.conf`.** Static
  now falls through to the app on the VPS channel too, which puts all three channels on one
  caching contract: WhiteNoise stamps `immutable` on content-addressed filenames and a
  conservative 60s on the unhashed originals, and negotiates the pre-compressed files
  `collectstatic` writes. The alias was removed rather than retuned because a single `expires`
  value cannot serve both filename kinds — `7d` under-caches the hashed assets, and
  `max`/`immutable` pins the unhashed paths in browser caches indefinitely so the next upgrade
  never reaches those clients. Fronting `/static/` from nginx or a CDN remains supported as an
  optional override, and such a block still wins over the app; the file explains what taking
  that on now requires.

- Bumped the pinned `python:3.14-slim` base image digest to `sha256:cad9a2c871761c413caa6fdd6441c783451e740a48aaeba60ae62a8b53525ef6` (#157). Same tag and same interpreter version — the digest pin is what makes the rebuild explicit and reviewable rather than silent.
- Updated Ruff to 0.16.5 in the dev dependency group (#158). Lint and format tooling only; no runtime dependency changed.

### Fixed

- **Static assets are now served by the app itself.** With `DJANGO_DEBUG=false` nothing in
  the Octonomy process answered `/static/*`, so every request 404'd: the admin console
  rendered unstyled and unusable, and DRF's browsable API — which is enabled by default on
  every view, not opt-in — lost its own CSS/JS. The assets were already baked into the
  container image; they were simply unreachable, on all three production channels
  (`deploy/docker`, `deploy/kubernetes`, and `deploy/systemd` on a clean install).
  `whitenoise.middleware.WhiteNoiseMiddleware` now runs directly after `SecurityMiddleware`
  and serves `STATIC_ROOT`, with `STORAGES["staticfiles"]` set to WhiteNoise's hashed,
  compressed `CompressedManifestStaticFilesStorage`.

  This **reverses** the "Octonomy bundles no static-serving middleware — collect
  `STATIC_ROOT` and serve it externally" decision recorded under 3.0.0 below. That
  instruction could not be carried out on the container channels at all: the assets live
  inside the image with no volume, no export step, a non-root user, and a read-only root
  filesystem. Static responses carry no `Access-Control-Allow-Origin` header
  (`WHITENOISE_ALLOW_ALL_ORIGINS = False`). The `location /static/` alias that
  `deploy/systemd/nginx-octonomy.conf` shipped at the time answered first on that channel;
  it has since been removed (see Changed above), so all three channels now reach WhiteNoise
  by default and an external static route is an operator-added override. REST
  responses are unchanged — WhiteNoise only ever acts on paths under `STATIC_URL`.

### Security

- **The API docs UI no longer loads code from a third-party CDN** (#146). `/api/docs/swagger/`
  and the three Redoc pages pulled their JavaScript and CSS from
  `cdn.jsdelivr.net/npm/swagger-ui-dist@latest` and `.../redoc@latest` — drf-spectacular's
  defaults, which `config/settings.py` never overrode. On an unpinned `@latest` tag the bytes
  executing in an operator's browser could change under a fixed Octonomy release, with no
  lockfile entry, no SBOM entry and no attestation, while the image around them is
  digest-pinned, SLSA-attested and SBOM'd. Octonomy now ships `drf-spectacular[sidecar]` and
  sets `SWAGGER_UI_DIST`, `SWAGGER_UI_FAVICON_HREF` and `REDOC_DIST` to `SIDECAR`, so every
  byte comes out of `STATIC_ROOT` like the admin and browsable-API assets. The UI version is
  pinned by `uv.lock` and appears in the image SBOM.

  Two calls that live inside the JavaScript rather than the HTML needed separate handling,
  because self-hosting a bundle does not change what that bundle asks for at runtime and
  nothing that inspects the served HTML can see those requests. Swagger UI's "online
  validator" badge defaults `validatorUrl` to `https://validator.swagger.io/validator` and
  renders an `<img>` there carrying this deployment's absolute schema URL — telling
  swagger.io the hostname of every Octonomy whose docs someone opens; it is now disabled
  (`validatorUrl: null`). Redoc's "API docs by Redocly" attribution logo is fetched from
  `cdn.redoc.ly` and has no configuration switch at all.

  So both docs pages now also carry a **`Content-Security-Policy`** restricting scripts,
  styles, images, fonts and connections to this origin (plus `data:`, and `blob:` for the
  worker Redoc builds its search index in; an off-origin `OCTONOMY_STATIC_URL` is added
  automatically so a CDN topology still works — including the protocol-relative
  `//cdn.example.com/static/` form the setting's validator accepts, which is emitted as a
  bare host because a leading `//` matches no CSP source-expression). Where that origin
  *cannot* be written as a CSP source — an IPv6 literal, which CSP's grammar has no form
  for, or a non-ASCII hostname, where Python's IDNA-2003 encoder and browsers disagree —
  the pages send **no policy at all** rather than one that would block the deployment's own
  bundles and blank the docs; such a deployment keeps the self-hosted assets and loses only
  the enforcement, and spelling the origin plainly restores it. The same applies to a
  `STATIC_URL` whose origin a browser reads and Python's `urlsplit` does not —
  `///cdn.example.com/static/`, `https:////cdn.example.com/static/`,
  `/\cdn.example.com/static/` all load from `cdn.example.com` in Chromium — since reading
  those as same-origin is the one direction that would fail closed. It is an egress control rather than an XSS
  one — it permits `'unsafe-inline'`, because both pages are inline-script by construction
  upstream — and it is the only control that covers what a future bundle upgrade *adds*.
  Verified in a real browser against a `DEBUG=false` Gunicorn: Swagger renders its 29
  operations and the v1/v2 dropdown with an empty console, Redoc renders its sidebar, search
  and every operation, and the cdn.redoc.ly request is refused with a CSP violation while the
  attribution link still renders as text with no broken image.

  The Redoc page needed one more change: the shipped `drf_spectacular/redoc.html` also
  preconnects to `fonts.googleapis.com` and loads a stylesheet from it, which the `SIDECAR`
  setting does not touch. `octonomy.openapi.views.SelfHostedRedocView` renders an override
  template that drops those links and inherits everything else, so Redoc now renders in the
  browser's default sans-serif rather than fetching Roboto and Montserrat from Google.

  Consequences for operators: **the docs pages now work with no internet egress**, which they
  never did before — an air-gapped install got blank pages. In exchange they are now
  static-dependent, so a host that skipped `collectstatic` gets a 500 there instead of a page
  that quietly reached the internet; `octonomy.W002` names that at boot (see Added).
  The image grows from 191 MB to 226 MB uncompressed (+35 MB, ~+18%; roughly 13 MB on the
  wire), of which about 6 MB is the source maps — kept because the manifest staticfiles
  backend resolves the `sourceMappingURL` references in `swagger-ui.css` and
  `redoc.standalone.js`, and a partial collection fails the build.

- **The deployment docs no longer claim the service rejects a weak secret — because it never
  did.** `deploy/.env.production.example` and `docs/deployment.md` stated that a half-edited
  production env file "fails fast instead of running on a weak/publicly-known secret". The boot
  guard in `config/settings.py` tests two things per secret: the value is non-empty, and it is not
  the local-dev literal. It has never judged strength, so
  `DJANGO_SECRET_KEY=thisisthedjangomostsecretkey` starts normally with `DJANGO_DEBUG=false`, and so
  does a whitespace-only `" "`. An operator who filled the template with an obvious placeholder was
  told they were protected when they were not.

  **Runtime behavior is unchanged — this release corrects the documentation, not the guard.** No
  deployment that boots today will stop booting. Both files now name the exact rejected values
  (`local-dev-secret`, `local-dev-service-token-pepper`) and say plainly that a placeholder or a
  whitespace-only value is accepted. They also document Django's `security.W009` with its real
  limits rather than as a strength check: it tests three syntactic conditions (under 50 characters,
  fewer than 5 distinct characters, a `django-insecure-` prefix), measures neither entropy nor
  secrecy, so a long publicly-known string passes it and the absence of a warning is not evidence
  of a good key. Being a warning it does not on its own make `manage.py check --deploy` exit
  nonzero, so the post-deploy step now says to read the output rather than trust the exit status.
  `SERVICE_TOKEN_PEPPER` has no equivalent check anywhere and is described separately instead of
  sharing a paragraph that implied parity.

  This corrects wording that has stood since 3.0.1 below, which added the empty-`DJANGO_SECRET_KEY`
  rejection and described the guard more broadly than it behaves. Hardening the guard was
  considered and deliberately deferred — the same change would break every short secret fixture in
  the CI workflows and the test suite, and could refuse to start a deployment already running a
  short but random secret. That work
  is tracked as `CFG-2` in `TODOS.md`, with `CFG-3` covering the related
  `OCTONOMY_WEBHOOK_SIGNING_SECRET` gap. **Operators who supplied a hand-written secret should
  rotate it to a generated one** (`python -c "import secrets; print(secrets.token_urlsafe(64))"`).

### Documentation

- **Corrected the operator runbooks for static assets** (#145). The VPS/systemd runbook never
  mentioned `collectstatic`, on install or on upgrade. The upgrade omission was the one that
  bit: an upgrade moving Django or django-unfold ships new templates against the old assets,
  `STATIC_ROOT` is still non-empty so `octonomy.W002` stays quiet, and nothing warns. Both
  steps are now explicit, with the ordering spelled out — collecting *after* the restart
  leaves the running workers disagreeing with each other (measured: ten requests to
  `/admin/login/` on a two-worker container returned five 500s, two 200s, then three more
  500s).
- Added an **Enabling the admin console** recipe covering flag → superuser → verify on all
  three channels, so the journey is one section instead of three spread across two documents.
  Post-deploy verification now includes static delivery, and checks the *page* as well as the
  asset — a stale collect shows up as a 500 while the asset path still answers 200.
- Recorded on the 3.0.0 entry that its "no WhiteNoise" decision has since been reversed, and
  noted in `deploy/kubernetes/deployment.yaml` that static needs no sidecar, static
  Deployment, shared volume or Ingress path.

## [3.1.1] - 2026-08-26

A **patch** release: both live REST surfaces keep the same paths, fields, validation, and runtime
behavior. The OpenAPI changes restore scope fields that the API already always emitted and document
the existing `is_active=true` default; they do not add a capability. Python 3.12 remains supported,
there is no database migration, and rollback is a redeploy of 3.1.0.

### Security
- Updated the lockfile to Django 5.2.17 for PYSEC-2026-3717 and sqlparse 0.6.0 for
  CVE-2026-71491, CVE-2026-59894, CVE-2026-59893, and CVE-2026-54284. The declared Django and
  Python support ranges are unchanged.
- SHA-pinned the Docker build actions that can populate the publish cache, bounded every CI job
  with an explicit timeout, and expanded Dependabot coverage to include the privileged image-
  publishing composite action. Major GitHub Actions updates are now isolated for review instead of
  being bundled with security and maintenance updates.

### Fixed
- Restored `application_id`, `namespace_type`, and `namespace_id` as required, length-bounded
  fields in generated tag, alias, and vocabulary response schemas after drf-spectacular 0.30 began
  honoring serializer requiredness more precisely. The runtime payloads never stopped emitting
  these nullable scope fields.
- The publish workflow now refuses a version tag unless it targets the release merge where that
  version first appears. This prevents a later commit carrying the same package version from being
  published under the immutable release image tag.
- Corrected Dependabot to read the native `uv.lock`, detect the literal pinned Docker base image,
  use the correct `github-actions` ecosystem identifier in the auto-merge gate, and require review
  for base-image updates.

### Changed
- The official container image now ships **Python 3.14** (was 3.12). The supported runtime floor is
  unchanged — `requires-python` is still `>=3.12`, and CI continues to test both 3.12 and 3.14 — so
  this changes what you get when you *pull the image*, not what the project supports. It arrived as
  Dependabot PR #134, the first base image update Dependabot was ever able to see: the pin had been
  hidden behind an interpolated `ARG` that its Docker parser cannot resolve (#132).
- Refreshed locked runtime and development dependencies within their existing declared ranges,
  including Django REST framework, drf-spectacular, django-unfold, dj-database-url, pytest,
  pytest-cov, pytest-django, pip-audit, python-dotenv, and Ruff.
- Made repository protections reviewable and recoverable by recording the live main-branch and
  release-tag rulesets in the repository with a deterministic export script. The live GitHub
  rulesets remain the enforcement source of truth.
- Hardened release recovery guidance around immutable tags, draining in-flight publish runs, image
  verification, and attestation/source binding before a GitHub release is announced.

## [3.1.0] - 2026-08-11

A **minor** release: the REST contract is unchanged on both surfaces, and no request or response
shape moves. What is new is how you *get* Octonomy — there is now an official container image, and
the example deployments use it.

### Added
- Container images are now published to
  [GHCR](https://github.com/octoverse-id/octonomy/pkgs/container/octonomy). Tagging `vX.Y.Z`
  builds `linux/amd64` + `linux/arm64`, smoke-tests the pushed digest on **both** architectures,
  attaches SLSA provenance and a per-architecture SPDX SBOM as separate attestations, checks the
  image is anonymously pullable, and only then promotes the digest to `:X.Y.Z` — plus `:X.Y` and
  `:latest`, each only when no newer release claims it, so a backport or a re-run can never move a
  moving tag backward. Every green CI run on `main` also publishes `:edge` — amd64 only,
  unattested, and **unsupported**. Verify a release with:

  ```bash
  gh attestation verify oci://ghcr.io/octoverse-id/octonomy:<version> \
    --repo octoverse-id/octonomy \
    --signer-workflow octoverse-id/octonomy/.github/workflows/publish-image.yml \
    --predicate-type https://slsa.dev/provenance/v1
  ```

  `--signer-workflow` is not optional detail: `--repo` alone only validates the certificate's
  source *repository*, so it would accept a predicate signed by any workflow here. Needs `gh`
  2.51+. See [deployment.md](docs/deployment.md#verifying-what-you-pulled) for the SBOM predicate
  and the tag-binding option.

  A version tag is immutable: re-running a publish re-promotes the digest already published under
  that version (which is how a partially-promoted release recovers) and **fails** if the version
  resolves to different bytes. There is no overwrite switch — republishing different bytes under a
  shipped version is what a patch release is for.

- The example deployments now **pull** that image instead of asking you to build one.
  `deploy/kubernetes/` applies verbatim — no registry of your own, no `imagePullSecrets`, and no
  edit to any `image:` field — and `deploy/docker/compose.yaml` starts without a build step.
  Building it yourself is still documented, now as the alternative rather than the only path.

  Kubernetes was the reason this mattered: Compose users only ever needed `docker build` on the
  host they were already deploying to, but a cluster needs a registry it can pull from, which is
  an infrastructure prerequisite rather than a command.

### Changed
- `make version-check` now also verifies every published-image reference in the example configs,
  `docs/deployment.md`, and the `README.md` quickstart via `scripts/check-image-refs.sh`, so a
  release cannot ship examples pointing at the previous version — or at a typo'd tag. The gate
  asserts per-file presence, so a file that loses its reference entirely fails rather than
  passing silently, and it additionally rejects a **moving** tag (`:latest`, `:edge`) in the
  example deployments, which must pin an immutable `X.Y.Z`.
- `docs/release.md` gains a **mandatory verification gate** between pushing the version tag and
  publishing the GitHub release: the release is not announced until its image is confirmed
  published, anonymously pullable, and attested.

## [3.0.1] - 2026-08-05

A **patch** release: the REST contract is untouched (no path or schema diff on either surface), and
the OpenAPI `info.version` is the only version string that advances. `/api/v2` stays primary and
`/api/v1` stays supported.

It ships the self-hosting deployment guide and, with it, the boot guard the guide's templates depend
on. `deploy/.env.production.example` ships both required secrets **empty** so a half-edited file
fails closed — but on 3.0.0 only `SERVICE_TOKEN_PEPPER` actually rejected an empty value. An operator
who copied the template, hit the pepper error, set the pepper, and started the service would have
been running on a blank signing key. Both guards now fail closed, so the template's promise holds.

**Upgrade action:** if a deployment is currently running with an empty `DJANGO_SECRET_KEY` and
`DJANGO_DEBUG=false`, set a real value before upgrading or the service will not start. Generate one
with `python -c "import secrets; print(secrets.token_urlsafe(64))"`. No database migration is
required.

**Rollback:** redeploy 3.0.0. No schema or data change to reverse.

### Added
- Self-hosting [deployment guide](docs/deployment.md) covering Docker Compose, Kubernetes, and a
  VPS/systemd box, with ready-to-edit example configs under [`deploy/`](deploy) — env template,
  Compose stack, Kubernetes manifests (namespace, ConfigMap, Secret template, migrate `Job`,
  `Deployment`, `Service`, `Ingress`, dispatcher `CronJob`), and systemd units plus an nginx reverse
  proxy. Every topology runs the same three processes — the Gunicorn API, a one-shot `migrate`, and
  the outbox dispatcher — off one build: a container image for Docker/Kubernetes, or a source
  checkout and virtualenv on the VPS path.

### Changed
- **An empty `DJANGO_SECRET_KEY` now refuses to boot when `DJANGO_DEBUG=false`**, matching the
  existing `SERVICE_TOKEN_PEPPER` guard. Previously only the literal `local-dev-secret` default was
  rejected, so a blank signing key could start the service — the container entrypoint runs plain
  `manage.py check`, which imports settings and so enforces this. **Operator action:** a deployment
  that was running with an empty `DJANGO_SECRET_KEY` will now fail to start; set a real value
  (`python -c "import secrets; print(secrets.token_urlsafe(64))"`) before upgrading.

## [3.0.0] - 2026-08-03

This release ships the optional, superuser-only [django-unfold](https://unfoldadmin.com/) admin
console and raises the runtime floor to **Python 3.12+** and the **Django 5.2 LTS** line
(`>=5.2.8,<5.3`). The runtime/deployment requirement is the breaking trigger for the package
**major**: Python 3.10/3.11 and Django 5.0/5.1 deployments cannot upgrade in place. The **REST
contract is unchanged** — `/api/v2` stays primary, `/api/v1` stays supported, and there is **no**
`/api/v3`; only the OpenAPI `info.version` advances to `3.0.0`.

There is **no migration to Octonomy's taxonomy data**. Enabling the admin creates Django's built-in
`auth`/`admin`/`sessions`/`contenttypes` tables via the standard `migrate`, and the admin is **off by
default in production** — it mounts only when `OCTONOMY_ADMIN_ENABLED` is true (defaulting to
`DJANGO_DEBUG`) and admits only active superusers. Serving the admin with `DEBUG=false` needs
`make collectstatic`.

**Rollback:** redeploy the prior 2.x application code/runtime if necessary (the built-in
admin/session tables may remain unused). As the immediate admin-surface rollback, set
`OCTONOMY_ADMIN_ENABLED=false`. Do **not** remove or mutate tenant taxonomy data as part of rollback.

### Added
- Optional, superuser-only Django admin console themed with
  [django-unfold](https://unfoldadmin.com/), mounted at `/admin/`. It is a thin operator
  interface over the headless REST service and is **off by default in production**: it mounts only
  when `OCTONOMY_ADMIN_ENABLED` is true (which defaults to `DJANGO_DEBUG`), and even then admits
  only active superusers. Bootstrap access with `python manage.py createsuperuser`.
- Service-backed taxonomy administration in the admin console. Vocabularies, tags, and tag aliases
  can be created, updated, deactivated (soft delete), and reactivated, and tag assignments can be
  idempotently created and removed — every write routes through the existing domain services, so it
  inherits tenant/application/namespace isolation, the namespaced-write kill-switch, soft-deletion
  and cascade semantics, idempotency, and the audit-log + outbox side effects exactly as the REST
  API does. Each mutation is attributed to `admin:<username>`. Domain rejections (cross-scope
  relationships, duplicate active slugs, disabled namespaced writes) surface as admin errors instead
  of HTTP 500s; scope fields are immutable after creation; and the stock hard-delete routes are
  disabled in favour of the auditable Deactivate/Reactivate actions.
- Read-only diagnostics in the admin console for audit logs, outbox events, and service
  clients/grants (view/list/search/filter only, with index-aligned filters). Service-token secrets
  are never exposed: the `ServiceClient` view uses a safe-field allowlist, so `hashed_key` (and any
  future sensitive column) never appears. Token creation and revocation remain in the existing
  management-command workflow.
- Curated the admin sidebar into domain groups — **Taxonomy**, collapsible **Diagnostics**, and
  collapsible **Access** — instead of Django's default per-app list, with per-model icons and a
  search box (`UNFOLD["SIDEBAR"]`). Also set `verbose_name_plural` on `Vocabulary` and `TagAlias`
  so the admin shows "Vocabularies"/"Tag aliases" instead of the naive "Vocabularys"/"Tag aliass".
- Added a site-header dropdown (`UNFOLD["SITE_DROPDOWN"]`) with quick links to the GitHub
  repository and the Swagger and ReDoc API docs, each opening in a new tab.
- Deploy system check `octonomy.W001`: a non-blocking warning when the admin is enabled with
  `DEBUG=false`, reminding operators it is a trusted development/operator interface rather than a
  public surface.
- `make collectstatic` target and `STATIC_URL`/`STATIC_ROOT` settings for serving the admin's
  static assets in production (no WhiteNoise or external service introduced). **Superseded:**
  that decision was reversed in 3.2.0 above — nothing served `STATIC_ROOT` on any container
  channel, so every asset 404'd with `DEBUG=false`. The app bundles WhiteNoise and serves them
  itself now.

### Changed
- **Runtime floor raised.** Minimum Python is now **3.12** (was 3.10) and Django is pinned to the
  **5.2 LTS line** (`>=5.2.8,<5.3`), the baseline required by the Unfold release. PostgreSQL CI now
  runs on Python 3.12 and 3.14 (3.10 dropped). This is a breaking runtime/deployment requirement and
  will drive the next package **major**, but the REST contract is unchanged: `/api/v2` stays primary
  and `/api/v1` stays supported — there is no `/api/v3`.
- `SESSION_COOKIE_SECURE` and `CSRF_COOKIE_SECURE` now default to true when `DEBUG=false` (each
  overridable via its own environment variable for unusual deployments).
- Enabled Django's standard `AUTH_PASSWORD_VALIDATORS` (the admin is the first password
  surface); `createsuperuser` enforces them even on the non-interactive
  `DJANGO_SUPERUSER_PASSWORD` + `--noinput` bootstrap, which stock Django skips.
- Added `django-unfold` as a runtime dependency so operators can enable the admin in production
  without a development-only extra.

## [2.0.0] - 2026-07-29

v2 is now the primary, advertised API surface. The default `/api/schema/`, `/api/docs/redoc/`, and
the Swagger UI's default "Select a definition" entry now resolve to **v2** (previously v1) — the
breaking trigger for this major bump. **v1 is unchanged and still fully supported** (not deprecated),
now browsable at the new `/api/v1/schema/` and `/api/docs/v1/redoc/` routes. No database migration;
rollback is a redeploy of 1.x.

### Added
- `/api/v2` API surface via a version shim (`NamespaceURLPathVersioning`), adding the
  merchant/sub-tenant namespace axis. v2 callers select a namespace with `X-Namespace-Type` /
  `X-Namespace-ID` headers (absent type = global); v1 stays global-only and rejects those headers
  with a named `400 namespace_not_supported`.
- v2 merchant reads exclude global rows by default with an `include_global=true` fail-closed opt-in;
  merged merchant+global result sets order deterministically (existing ordering + `id` tiebreaker).
- Namespace-scoped `usage_count` on v2 reads (v1/global keep the legacy tenant-wide count).
- `Vary: Authorization, X-Tenant-ID, X-Namespace-Type, X-Namespace-ID` on cacheable reads.
- Per-version OpenAPI contracts: `docs/openapi.yaml` (v1) and `docs/openapi-v2.yaml` (v2), both
  held by the drift gate; namespace headers and `include_global` documented on v2 only.
- Outbox webhook transport with HMAC-signed delivery, configurable timeout, and event
  correlation headers.
- Outbox retry backoff, expired-claim recovery tracking, and dead-letter handling for failed
  deliveries.
- Namespace propagation through audit and outbox: audit rows and outbox events carry the mutated
  row's `namespace_type`/`namespace_id`, so a merchant mutation never emits a namespace-blind
  (global) audit row or event. Global mutations stay `null`/`null`.
- Audit list/read endpoints are namespace-filtered: a merchant-restricted grant reads only its own
  namespace slice and global rows fail closed (an exact merchant grant cannot opt into global even
  with `include_global=true`).
- `docs/events.md`: the outbox consumer contract — event envelope, per-event payload schemas,
  namespace routing guidance, and at-least-once replay/redelivery semantics.
- Namespace rollout control plane: env-backed flags `OCTONOMY_NAMESPACE_SCHEMA_ENABLED`,
  `OCTONOMY_NAMESPACE_READ_ENABLED`, `OCTONOMY_NAMESPACE_AUTH_ENFORCED`, and
  `OCTONOMY_NAMESPACE_V2_API_ENABLED` (all default on), joining the existing
  `OCTONOMY_NAMESPACE_WRITE_ENABLED`. A Django system check enforces the dependency contract at boot
  (`octonomy.E010`–`E016`), so an invalid combination — notably v2 accepting namespaced writes that
  no read path can return (`WRITE` on with `READ` off) — refuses to start. The `WRITE`-requires-swap
  gate (E016) is deploy-tagged so it never blocks `manage.py migrate`.
- `NAMESPACE_V2_API_ENABLED=false` (rollback step 1) refuses namespaced v2 requests with
  `503 namespace_api_disabled` while global v1/v2 traffic continues; the 503 and its shared
  `ErrorResponse` envelope are documented on every namespaced v2 operation in `docs/openapi-v2.yaml`.
- Namespace observability via structured logs: `request_completed` now carries `version`,
  `namespace_type`/`namespace_id`, `error_code`, and `duration_ms` (requests by version + namespace,
  endpoint latency, 4xx/deny reasons). Requests rejected during scope resolution (namespace headers
  on v1, a malformed v2 pair) log the *requested* namespace, so mismatch/format rejects stay on the
  namespace dashboards instead of logging a null scope. A dedicated `namespace_conflict` metric counts duplicate-key
  collisions on the namespace-aware unique constraints (entity + namespace, emitted only from the
  actual uniqueness branches), and the outbox dispatcher emits an `outbox_dispatch_summary` metric
  with run totals and `lag_by_namespace_type`.
- `docs/operations.md`: "Namespace Rollout & Operations" runbook — flag reference, dependency
  contract, rollout/rollback ladders, dashboards/metrics reference, `namespace_mismatch`-spike
  response, backfill verification, post-deploy checklist, curl smoke tests, and staging rehearsal.

### Tests
- Registry-driven namespace isolation sweep (`tests/isolation/`): walks the live v2 URL registry
  and asserts a `merchant_b` caller can never see a `merchant_a` row on any read endpoint, with a
  non-vacuous positive control per endpoint. A newly registered v2 read endpoint without a fixture
  mapping fails CI loudly, keeping isolation coverage at 100% of the read surface.
- Semantic-leak, flag-chaos, conflict/concurrency, and duplicate-slug resolution-order suites:
  bulk partial-failure atomicity and non-disclosure, per-namespace audit/outbox event partitioning,
  read-after-write durability across `NAMESPACE_WRITE_ENABLED` flips, same-slug 409 conflict
  envelopes scoped per namespace with a deactivate→recreate→reactivate matrix, and deterministic
  merchant-before-global resolution (single and bulk paths).

### Changed
- Default OpenAPI schema and docs now advertise v2: the un-versioned `/api/schema/`,
  `/api/docs/redoc/`, and the Swagger UI's default "Select a definition" entry resolve to v2, with
  new `/api/v1/schema/` and `/api/docs/v1/redoc/` routes keeping v1 fully browsable. This flip of the
  default `/api/schema/` artifact from v1 to v2 is the breaking trigger for the major bump; no v1
  data-API behavior changed.
- Outbox event payloads gain additive `namespace_type`/`namespace_id` JSON fields (`null` for
  global). Existing consumers ignore the new keys; every pre-existing field is unchanged, so the
  serialized shape stays backward compatible.
- `NAMESPACE_WRITE_ENABLED` (env `OCTONOMY_NAMESPACE_WRITE_ENABLED`, default off) gates namespaced
  writes: v2 reads are namespace-aware, but a write carrying a namespace scope returns
  `403 namespaced_writes_disabled` until the flag is enabled. Global writes are unaffected. The kill
  switch is now enforced in the domain-service layer as well as HTTP routing, so management commands
  and any programmatic writer are gated too (raw ORM writes — test factories, data migrations — are
  intentionally not gated). The outbox dispatcher is gated as well: while writes are off it claims,
  publishes, and recovers global outbox rows only, so namespaced events stay `pending` (never lost)
  until writes are re-enabled while global delivery continues.
- Outbox dispatch now claims rows before publishing so network delivery happens outside the
  row-locking transaction.

### Fixed
- Bulk tag assignment no longer distinguishes a tag in another namespace from a nonexistent one:
  both are rejected identically as `Unknown tag ids`, closing a cross-namespace existence oracle
  (previously an out-of-scope tag returned `Tag was not found` while a missing id returned
  `Unknown tag ids`, letting a caller probe whether an id named a real tag in another namespace).
- Outbox dispatcher no longer conflates an expired processing claim with a delivery failure. A
  recovered claim is re-queued for redelivery (`pending`) instead of being marked `failed`, so the
  recovery itself never records a successfully-delivered-but-claim-expired event as failed, and
  recoveries count only under `recovered` (previously each recovery was counted as both `failed` and
  `recovered`). Recovery still never increments `attempts`, so a repeatedly-recovered event is
  retried rather than dead-lettered. (A genuine failure of the redelivery still follows the normal
  failed/dead-letter path.)

## [1.0.0] - 2026-06-08

First stable release. The Octonomy REST v1 API contract is now stable and follows Semantic
Versioning; breaking changes to v1 are avoided unless they fix a correctness or security issue.

### Added
- OpenAPI contract drift gate: CI regenerates `docs/openapi.yaml` and fails on any uncommitted
  change, keeping the published v1 contract authoritative.
- Test-coverage threshold enforced in CI via `pytest-cov` (`--cov-fail-under`).
- Dependency vulnerability scan (`pip-audit`) over the locked runtime dependencies, in CI and via
  `make audit`.

### Changed
- Project metadata now reports package version `1.0.0`.
- Generated OpenAPI metadata and the `OCTONOMY_API_VERSION` default now report `1.0.0`.
- Security policy now tracks the `1.0.x` line as supported.
- README, architecture, and release documentation now describe the stable `1.0.0` posture.

## [1.0.0-rc.1] - 2026-06-04

Release candidate for the Octonomy REST v1 API contract.

### Added
- Release readiness documentation, including deployment checks, smoke tests, rollback notes, and
  operational runbooks.
- CI jobs for Django system checks, migration drift checks, OpenAPI schema generation, SQLite
  tests, and PostgreSQL tests across supported Python versions.
- Production readiness Django system checks for default secrets, missing token pepper, wildcard
  hosts, and SQLite usage when `DJANGO_DEBUG=false`.

### Changed
- Project metadata now reports package version `1.0.0rc1`.
- Generated OpenAPI metadata now defaults to API version `1.0.0-rc.1`.
- README project status now describes the v1 release candidate stabilization posture.

## [0.1.0] - 2026-06-04

Initial public release.

### Added
- Tag management service: shared and application-scoped tags with `JSONB` metadata.
- Tag vocabularies for grouping tags.
- Tag aliases and synonym resolution.
- Tag assignments for external resources, including bulk replace endpoints.
- Audit logs and usage counts.
- Transactional event outbox with an outbox dispatch management command.
- Service API key authentication: hashed, peppered tokens scoped by tenant, application, and
  scopes, with create/revoke management commands.
- Multi-tenant and multi-application isolation enforced via `X-Tenant-ID` and `application_id`.
- OpenAPI schema and Swagger/ReDoc docs via drf-spectacular.
- Apache License 2.0.

[Unreleased]: https://github.com/octoverse-id/octonomy/compare/v3.2.4...HEAD
[3.2.4]: https://github.com/octoverse-id/octonomy/compare/v3.2.3...v3.2.4
[3.2.3]: https://github.com/octoverse-id/octonomy/compare/v3.2.2...v3.2.3
[3.2.2]: https://github.com/octoverse-id/octonomy/compare/v3.2.1...v3.2.2
[3.2.1]: https://github.com/octoverse-id/octonomy/compare/v3.2.0...v3.2.1
[3.2.0]: https://github.com/octoverse-id/octonomy/compare/v3.1.1...v3.2.0
[3.1.1]: https://github.com/octoverse-id/octonomy/compare/v3.1.0...v3.1.1
[3.1.0]: https://github.com/octoverse-id/octonomy/compare/v3.0.1...v3.1.0
[3.0.1]: https://github.com/octoverse-id/octonomy/compare/v3.0.0...v3.0.1
[3.0.0]: https://github.com/octoverse-id/octonomy/compare/v2.0.0...v3.0.0
[2.0.0]: https://github.com/octoverse-id/octonomy/compare/v1.0.0...v2.0.0
[1.0.0]: https://github.com/octoverse-id/octonomy/compare/v1.0.0-rc.1...v1.0.0
[1.0.0-rc.1]: https://github.com/octoverse-id/octonomy/compare/v0.1.0...v1.0.0-rc.1
[0.1.0]: https://github.com/octoverse-id/octonomy/releases/tag/v0.1.0
