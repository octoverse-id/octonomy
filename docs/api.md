# API Notes

Base path: `/api/v2` (the primary surface; adds the namespace axis) or `/api/v1` (global-only,
**still supported — not deprecated**). Both are served by one view tree; see [API Versions and the
Namespace Surface (v2)](#api-versions-and-the-namespace-surface-v2). The endpoint paths below are
shown under the primary `/api/v2`; the same resources exist under `/api/v1`.

Required headers for tenant-owned endpoints:

```text
Authorization: Bearer <service-token>
X-Tenant-ID: tenant_demo
```

Service tokens are created by operators with `python manage.py create_service_token`. The command
accepts optional application, namespace, and `--metadata '<json-object>'` arguments. Tokens are
scoped by tenant, optional application, optional namespace restriction, and API scopes:

- `tags:read`: read tag, vocabulary, assignment, and resource tag endpoints.
- `tags:write`: mutate tags, vocabularies, and assignments.
- `audit:read`: read audit log endpoints.

A grant with `application_id = null` allows all applications in that tenant. A grant with a
specific `application_id` only allows requests that supply the same application scope.

**Changing shared rows needs a tenant-wide grant.** Tags, vocabularies and aliases with
`application_id = null` belong to every application in the tenant. A grant for one application can
read them and assign shared tags, but creating, changing or deactivating one returns `400` with code
`application_mismatch`, whatever `application_id` the query string names. To manage shared rows, use
a token created without `--application`:

```bash
python manage.py create_service_token \
  --name svc-taxonomy-admin \
  --tenant tenant_demo \
  --scope tags:read \
  --scope tags:write
```

Such a token can write in every application of the tenant, so give it only to the service that
manages the shared taxonomy.

Namespace grants are fail-closed:

- Omitting namespace arguments creates a global-only grant.
- `--namespace-type <type> --namespace-id <id>` creates an exact namespace grant and requires
  `--application`.
- `--namespace-wildcard` is an explicit broad grant across global and namespaced requests. It may
  be tenant-wide or application-specific.

Example exact merchant grant:

```bash
python manage.py create_service_token \
  --name svc-merchant-a \
  --tenant tenant_demo \
  --application commerce \
  --namespace-type merchant \
  --namespace-id merchant_a \
  --scope tags:read \
  --scope tags:write
```

## Interactive Docs

Four routes — one Swagger page and three Redoc pages — all served by the app itself:

```text
GET /api/docs/swagger/    # Swagger UI, with a v1/v2 "Select a definition" dropdown
GET /api/docs/redoc/      # Redoc, v2 (the default routes serve v2)
GET /api/docs/v1/redoc/   # Redoc, v1
GET /api/docs/v2/redoc/   # Redoc, v2
```

**They are self-contained.** The Swagger UI and Redoc bundles, and Swagger's favicon, are
shipped inside the release and served from this deployment's own `/static/` — the pages make
**no request to any third-party host**, so they render on an isolated network exactly as they
do on a connected one. Nothing is fetched from a CDN, and no third party learns that someone
opened your API docs.

Two consequences worth knowing:

- The docs UI version is pinned by `uv.lock` and listed in the image SBOM, like every other
  dependency. Previously the pages loaded `swagger-ui-dist@latest` and `redoc@latest` from
  jsDelivr, so the JavaScript could change under a fixed Octonomy release.
- Because they are ordinary static assets, these pages need `STATIC_ROOT` collected, just like
  the admin console and the DRF browsable API. The container image does that at build time; a
  venv install runs `make collectstatic` (see [deployment.md](deployment.md)). Without it the
  docs pages return 500 rather than falling back to the internet — deliberately, since a silent
  fallback is the behaviour this replaced.

Redoc's default theme asks for Roboto and Montserrat, which are **not** fetched from Google
Fonts; the page renders in whatever the browser resolves those names to locally, usually its
default sans-serif.

**Swagger UI does not keep your token.** After a page reload you paste it again. Releases up to
3.2.3 saved it in the browser's local storage, where it stayed after the tab was closed, and
upgrading does not remove a copy saved earlier. To clear one, open the page on that browser and run
`localStorage.removeItem("authorized")` in the developer console, or clear the site's data. If other
people can use that browser, replace the token too.

**Two of those requests come from inside the bundles, not from the page.** Self-hosting a
bundle does not change what that bundle asks for at runtime, and both of these ask for
something — neither URL appears anywhere in the HTML:

- Swagger UI's "online validator" badge defaults to sending your deployment's absolute schema
  URL to `https://validator.swagger.io/validator` on every page load, and rendering the result
  as an image. It is disabled outright (`validatorUrl: null`).
- Redoc's sidebar attribution fetches its small "API docs by Redocly" logo from `cdn.redoc.ly`.
  Redoc offers no setting to turn this off.

Both pages therefore carry a `Content-Security-Policy` that permits scripts, styles, images,
fonts and connections from this origin only (plus `data:` URIs, and `blob:` for the worker
Redoc builds its search index in). If a bundle tries to reach a third party, the browser
refuses. Redoc drops the logo element when its request fails, so the attribution renders as
text with no broken image. The policy also covers what a future upgrade *adds*: a new CDN
reference inside a bundle is invisible to anything that inspects the served HTML.

The `Content-Security-Policy` here is an **egress** control, not an XSS one — it permits
`'unsafe-inline'` because both pages are inline-script by construction upstream. If
`OCTONOMY_STATIC_URL` points at a CDN of your own, that origin is added to the policy
automatically.

Some asset origins cannot be named in a CSP, and on those the docs pages send **no policy at
all** rather than one that would block your own bundles:

- an **IPv6 literal** (`http://[::1]:9000/static/`) — CSP's grammar has no IPv6 form, and
  browsers discard such a source;
- a **non-ASCII hostname** — Python's IDNA-2003 encoder and your browser disagree on hosts
  like `faß.de`;
- a URL whose origin **your browser reads and Python does not**: extra leading slashes or a
  backslash (`///cdn.example.com/static/`, `https:////cdn.example.com/static/`,
  `/\cdn.example.com/static/`). Browsers resolve all of those to `cdn.example.com`.

Each keeps working, just without the enforcement. Spelling the origin plainly restores it:
`https://cdn.example.com/static/` or `//cdn.example.com/static/`, punycode for an IDN, and a
DNS name rather than an IPv6 literal.

## Namespace Trust Model

Octonomy enforces exact namespace grants against the request namespace. A token restricted to
`merchant/merchant_a` cannot access global data or another merchant namespace. Legacy grants with
null namespace fields remain global-only; null is not a namespace wildcard.

An explicit namespace-wildcard grant authorizes the client to assert any namespace inside the
grant's tenant and optional application boundary. Under that broad grant, namespace selection is
caller-asserted partitioning: the client backend is responsible for authenticating the merchant
and sending the correct namespace. Do not expose service tokens to browsers or mobile clients.
Use exact per-merchant grants for untrusted tiers and reserve wildcard grants for trusted backend
services.

Optional mutation audit actor header:

```text
X-Actor-ID: svc-catalog
```

When `X-Actor-ID` is omitted, audit logs use the authenticated service client name. A value over 255
characters is a `400`.

`X-Actor-ID` is what the caller says, not proof: any valid token can send any name. Each audit row
written through the API also carries `metadata.service_client_id`, the id of the service client whose
token made the request. The caller cannot set or change it. Rows written before 3.2.4 do not have it,
and neither do rows written in the admin console.

## API Versions and the Namespace Surface (v2)

`/api/v1` and `/api/v2` are served by one view/serializer tree (a version shim). The version is
chosen by the URL prefix; only the namespace surface differs.

- **`/api/v1` is global-only and unchanged.** It ignores namespaces and **rejects** any
  `X-Namespace-Type`/`X-Namespace-ID` header with `400 namespace_not_supported` — a misrouted v2
  client fails loudly rather than silently reading or writing the global namespace. This rejection
  is resolved before authentication, so it is never masked by a `401` on an unauthenticated request.
- **`/api/v2` adds the namespace axis** through request headers:

```http
X-Namespace-Type: merchant
X-Namespace-ID: merchant_a
```

### v2 header contract

- **Absent `X-Namespace-Type` = the global namespace** (global is `null`, not the string `global`).
- If `X-Namespace-Type` is present, `X-Namespace-ID` is **required** (and vice versa).
- A namespaced request must also identify its application (`application_id` query/body param);
  namespace isolation sits below application.
- The literal `global` is **reserved** as a type and rejected.
- Values are opaque, caller-canonical strings: validated for blank/whitespace via the same
  `validate_external_id` hygiene as `application_id`, **not** case-folded (`merchant_a` ≠
  `Merchant_A`), and capped at 100 characters. There is no server-side type registry/allowlist —
  a typo strands the caller's own data in an unreachable scope (fail-safe), it does not leak.
- Each namespace header must be sent exactly once (a comma-folded/repeated header is rejected).

### v2 error codes

| Code | Status | When |
| ---- | ------ | ---- |
| `namespace_not_supported` | 400 | `X-Namespace-*` sent to `/api/v1`. |
| `namespace_invalid` | 400 | Reserved `global`, type without id (or id without type), or a folded/repeated header. |
| `validation_error` | 400 | Blank/whitespace namespace value (field-level detail). |
| `namespaced_writes_disabled` | 403 | A namespaced write while `NAMESPACE_WRITE_ENABLED` is off (see below). |
| `scope_immutable` | 409 | A PATCH that changes a row's `application_id`/`namespace_type`/`namespace_id`. Scope is fixed at creation (v1 and v2); re-create in the target scope instead. |
| `namespace_mismatch` | — | Reserved for visible-object cases only. Cross-namespace object lookups return `404` (no existence disclosure), never `namespace_mismatch`. |

### Merchant reads, global rows, and discovery

v2 merchant (namespaced) reads **exclude global rows by default** — isolation is fail-closed,
matching the v1 `include_shared` precedent. Pass `include_global=true` to also return global rows,
but only rows the caller is actually authorized for are merged (an exact merchant grant that lacks
global authority still sees none, even with `include_global=true`).

To **discover global tags** (e.g. to assign a shared tag by id or alias) from the exclude-default
world, list them explicitly: issue a global request (omit the namespace headers) or send
`include_global=true` on the merchant request. Resource-tag and assignment reads still return a
global tag object when a merchant has assigned a global tag, regardless of the `include_global`
default — that is the intended contract, not a leak.

Mixed merchant+global result sets are ordered by the endpoint's existing ordering plus an `id`
tiebreaker, so a **fixed** result set pages deterministically. Slug collisions across scopes (e.g. a
global `premium` and a merchant `premium`) are **distinct rows and are not de-duplicated**.

That guarantee has a boundary worth stating plainly: ordering makes an unchanging result set
deterministic, it does not give you a snapshot. A row inserted, renamed or deactivated between two
requests shifts every later offset, so a limit/offset walk over a *changing* list can still repeat or
miss rows. Comparing `pagination.count` against the number of distinct ids you walked catches some of
that, but only in one direction: a **mismatch proves** the list drifted under you, while a match
proves nothing. One delete plus one insert during a walk leaves the count unchanged and still skips a
row — page 1 of `A,B,C,D` returns `A,B`; `A` is then deleted and `E` appended; offset 2 returns `D,E`;
four distinct ids, `count` still 4, and `C` was never delivered.

Octonomy offers **offset pagination only**. There is no cursor parameter, and the list filters
(`type`, `slug`, `parent_id`, `vocabulary_id`, `application_id`, `is_active`, `q`) all narrow a set
rather than resume from a position, so a client cannot assemble a key-set walk on top of them. If you
need a complete inventory, walk while writes are quiesced, or re-walk and union by id — treating a
`count` mismatch as proof that you have to. A cursor would not settle this on its own either: `name`
and `slug` are mutable, so a rename can move a row from ahead of the cursor to behind it and a
key-set walk would miss it just the same. Snapshot semantics need more than an ordering.

(Before the fix for issue #162, `GET /tags` had no ordering at all and could lose rows with no
concurrent writes whatsoever; see the CHANGELOG.)

### Namespaced writes are gated

`NAMESPACE_WRITE_ENABLED` (env `OCTONOMY_NAMESPACE_WRITE_ENABLED`, default **off**) is the write
kill-switch. While off, v2 reads are namespace-aware but any **write** carrying a namespace scope
returns `403 namespaced_writes_disabled`; global writes (v1 and v2-global) are unaffected. The flag
stays off until audit/outbox propagate namespace and the rollout controls land. Because of this,
**v1 writers govern the merchant-visible global taxonomy**: legacy v1 integrations create global
rows that v2 merchants may consume via `include_global`.

### Caching

Cacheable reads (`GET`/`HEAD`) send `Vary: Authorization, X-Tenant-ID, X-Namespace-Type,
X-Namespace-ID` so a shared cache never serves one caller's or namespace's rows to another.

### usage_count per version

`usage_count` is computed from current assignments, not persisted. v1/global responses keep the
legacy tenant-wide count. v2 counts only assignments visible to the requesting scope: a global v2
view counts global assignments only, a merchant view counts same-merchant plus global assignments.
Global and merchant counts are expected to differ.

Tag responses include `usage_count`, computed from current tag assignments, and
`vocabulary_id` when the tag belongs to a vocabulary.

Tag aliases are alternate tenant-scoped names for canonical tags. Alias read endpoints require
`tags:read`; alias mutation endpoints require `tags:write`. Aliases can only point at active
canonical tags, and deactivating a tag also deactivates its aliases.

Errors use this shape:

```json
{
  "error": {
    "code": "validation_error",
    "message": "Request validation failed.",
    "details": {},
    "request_id": "req_..."
  }
}
```

A path under `/api/` that matches no endpoint also answers `404` in this shape, with code
`not_found` and the message `No API endpoint matches this path.` Paths outside `/api/` keep an
HTML error page.

Audit endpoints:

```text
GET /api/v2/audit-logs
GET /api/v2/tags/{tag_id}/audit-logs
GET /api/v2/resources/{resource_type}/{resource_id}/audit-logs
```

`GET /api/v2/audit-logs` supports filters for `application_id`, `action`, `entity_type`,
`entity_id`, `tag_id`, `resource_type`, `resource_id`, `actor_id`, and `operation_id`.
Vocabulary mutations emit `vocabulary.created`, `vocabulary.updated`, and
`vocabulary.deactivated` audit actions with `entity_type = "vocabulary"`.
Alias mutations emit `tag_alias.created`, `tag_alias.updated`, and `tag_alias.deactivated` audit
actions with `entity_type = "tag_alias"`.

Vocabulary endpoints:

```text
GET /api/v2/vocabularies
POST /api/v2/vocabularies
GET /api/v2/vocabularies/{vocabulary_id}
PATCH /api/v2/vocabularies/{vocabulary_id}
DELETE /api/v2/vocabularies/{vocabulary_id}
```

Vocabularies are tenant-scoped and may be shared across applications by leaving
`application_id` null. Application-specific vocabularies may only contain tags for the same
application. Shared tags can only belong to shared vocabularies.

`GET /api/v2/vocabularies` supports `application_id`, `include_shared`, `slug`, `is_active`,
`q`, `limit`, and `offset`.

Tag endpoints:

```text
GET /api/v2/tags?vocabulary_id={vocabulary_id}
POST /api/v2/tags
PATCH /api/v2/tags/{tag_id}
```

`POST` and `PATCH` accept optional `vocabulary_id`. `GET /api/v2/tags` supports filtering by
`vocabulary_id`.

Alias and resolution endpoints:

```text
GET /api/v2/tag-aliases
POST /api/v2/tag-aliases
GET /api/v2/tag-aliases/{alias_id}
PATCH /api/v2/tag-aliases/{alias_id}
DELETE /api/v2/tag-aliases/{alias_id}
GET /api/v2/tags/{tag_id}/aliases
GET /api/v2/tag-resolution?slug={slug}&type={type}&application_id={application_id}
```

`POST /api/v2/tag-aliases` accepts `application_id`, `tag_id`, `name`, `slug`, `metadata`, and
`is_active`. `GET /api/v2/tag-aliases` supports `application_id`, `include_shared`, `tag_id`,
`slug`, `is_active`, `q`, `limit`, and `offset`.
`GET /api/v2/tag-resolution` resolves active canonical tags first, then active aliases whose
canonical tag is also active. Without `application_id`, only shared tags and aliases are resolved.
If multiple active canonical tags share the same slug across different tag types, provide `type`
to disambiguate.

Assignment writes can use aliases:

```json
{
  "application_id": "commerce",
  "alias_slug": "promo",
  "resource_type": "product",
  "resource_id": "prod_123"
}
```

`POST /tag-assignments` accepts exactly one of `tag_id`, `alias_id`, or `alias_slug`.
Bulk assign and resource replace accept `tag_ids`, `alias_slugs`, or both.

Resource endpoints carry the resource's id in the path:

```text
GET /api/v2/resources/{resource_type}/{resource_id}/tags
POST /api/v2/resources/{resource_type}/{resource_id}/tags
GET /api/v2/resources/{resource_type}/{resource_id}/audit-logs
```

`resource_id` is the id exactly as it was assigned, and it may contain `/`. Send it as is
(`/resources/product/sku/2024/blue/tags`) or with each `/` percent-encoded as `%2F`; Octonomy
decodes both to the same id. Some proxies refuse or rewrite an encoded slash, so the literal
form is the safer one. Percent-encode any other character a URL path cannot carry, such as `?`,
`#`, `%` or a space.

Octonomy also routes an id with an empty or dot part, such as `a//b`, `/a`, `a/` or `a/../b`,
but HTTP clients and proxies commonly merge repeated slashes and resolve `.` and `..` before the
request arrives, so such a path may reach a different resource or none. Reach such an id through
the calls that carry it in the query string or body instead: `GET /api/v2/tags/{tag_id}/resources`,
`GET /api/v2/audit-logs?resource_type=...&resource_id=...`, and `DELETE /api/v2/tag-assignments`.

Paginated list endpoints use:

```json
{
  "data": [],
  "pagination": {
    "limit": 50,
    "offset": 0,
    "count": 0,
    "next": null,
    "previous": null
  }
}
```
