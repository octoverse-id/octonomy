"""OpenAPI customization hooks.

The v1 and v2 contracts are generated from one view tree (the version shim), so
the namespace request surface — the ``X-Namespace-*`` headers and the
``include_global`` opt-in — must be documented on **v2 only**. This
postprocessing hook injects those parameters when drf-spectacular generates the
v2 schema (``generator.api_version == "v2"``) and leaves the v1 schema untouched.
"""

from __future__ import annotations

from drf_spectacular.settings import spectacular_settings
from drf_spectacular.utils import OpenApiParameter

# The {resource_id} path parameter of the resource routes, on both versions. Writes accept
# any non-blank resource_id, `/` included, and the routes use Django's `path` converter so
# such an id is still addressable (#191); say so where client generators will read it.
RESOURCE_ID_PATH_PARAMETER = OpenApiParameter(
    "resource_id",
    str,
    OpenApiParameter.PATH,
    description=(
        "The resource's id, exactly as it was assigned. It may contain `/`: send it as "
        "is, or with each `/` percent-encoded as `%2F`; both reach the same resource. "
        "Percent-encode any other character a URL path cannot carry, such as `?`, `#`, "
        "`%` or a space."
    ),
)

NAMESPACE_TYPE_PARAMETER = {
    "name": "X-Namespace-Type",
    "in": "header",
    "required": False,
    "description": (
        "Namespace type for merchant/sub-tenant isolation. Omit for the global "
        "(tenant-shared) namespace. When present, X-Namespace-ID is required and "
        "the request must also carry an application_id. The literal 'global' is "
        "reserved. Values are opaque, caller-canonical strings and are not "
        "case-folded."
    ),
    "schema": {"type": "string"},
}

NAMESPACE_ID_PARAMETER = {
    "name": "X-Namespace-ID",
    "in": "header",
    "required": False,
    "description": "Namespace id. Required whenever X-Namespace-Type is present.",
    "schema": {"type": "string"},
}

APPLICATION_ID_PARAMETER = {
    "name": "application_id",
    "in": "query",
    "required": False,
    "description": (
        "Application scope. Required for namespaced requests (when X-Namespace-Type "
        "is present) because namespace isolation sits below application — a "
        "namespaced request without it is rejected. Optional for global requests."
    ),
    "schema": {"type": "string"},
}

INCLUDE_GLOBAL_PARAMETER = {
    "name": "include_global",
    "in": "query",
    "required": False,
    "description": (
        "Merchant (namespaced) reads exclude global rows by default. Set true to "
        "also return global rows the caller is authorized for (fail-closed: an "
        "exact merchant grant that lacks global authority still sees none)."
    ),
    "schema": {"type": "boolean", "default": False},
}

_SAFE_METHODS = {"get", "head"}
_NAMESPACE_RESPONSE_SCHEMAS = {
    "Assignment",
    "AuditLog",
    "ResourceTag",
    "Tag",
    "TagAlias",
    "TagResource",
    "Vocabulary",
}

# The shared Octonomy error envelope (core/errors.py error_response). Documented on
# v2 as the body of the rollback 503 so generated clients can parse error.code.
ERROR_RESPONSE_SCHEMA = {
    "type": "object",
    "properties": {
        "error": {
            "type": "object",
            "properties": {
                "code": {"type": "string"},
                "message": {"type": "string"},
                "details": {"type": "object", "additionalProperties": True},
                "request_id": {"type": "string", "nullable": True},
            },
            "required": ["code", "message"],
        }
    },
    "required": ["error"],
}

# The rollback edge gate: NAMESPACE_V2_API_ENABLED=false makes every namespaced v2
# operation return 503 namespace_api_disabled. Part of the public rollback contract,
# so it is documented on the v2 operations that accept X-Namespace-* headers.
NAMESPACE_API_DISABLED_RESPONSE = {
    "description": (
        "The namespaced v2 API is disabled on this deployment "
        "(NAMESPACE_V2_API_ENABLED=false). Returned for a request carrying "
        "X-Namespace-* headers while the flag is off (rollback step 1); global v1/v2 "
        "traffic is unaffected. The error envelope carries code namespace_api_disabled."
    ),
    "content": {"application/json": {"schema": {"$ref": "#/components/schemas/ErrorResponse"}}},
}

# The grant rule behind require_row_write_access (core/auth.py). Text only: no operation in
# either schema lists its 400s, so adding one here would be an additive contract change.
SHARED_ROW_WRITE_DESCRIPTION = (
    "A row with `application_id` null is shared by every application in the tenant. Creating, "
    "changing or deactivating one requires a tenant-wide grant with `tags:write`; a grant "
    "limited to an application gets a 400 with code `application_mismatch`."
)

# Scope immutability (NS-1): a PATCH that changes application_id/namespace_type/
# namespace_id is rejected on every scoped detail endpoint, on both API versions.
SCOPE_IMMUTABLE_RESPONSE = {
    "description": (
        "The request tried to change a row's application_id, namespace_type, or "
        "namespace_id. Scope is fixed at creation (NS-1); the error envelope carries "
        "code scope_immutable. Re-create the row in the target scope instead."
    ),
    "content": {"application/json": {"schema": {"$ref": "#/components/schemas/ErrorResponse"}}},
}


def _ensure_error_response_component(result) -> None:
    result.setdefault("components", {}).setdefault("schemas", {}).setdefault(
        "ErrorResponse", dict(ERROR_RESPONSE_SCHEMA)
    )


def _document_scope_immutable(result) -> bool:
    """Document 409 scope_immutable on every detail PATCH (both API versions).

    The only PATCH operations under /api/ are the scoped-entity detail endpoints
    (tags, vocabularies, aliases); assignments and audit expose no PATCH.
    """

    documented = False
    for path, path_item in result.get("paths", {}).items():
        if not path.startswith("/api/") or not isinstance(path_item, dict):
            continue
        patch = path_item.get("patch")
        if isinstance(patch, dict) and "responses" in patch:
            patch["responses"].setdefault("409", dict(SCOPE_IMMUTABLE_RESPONSE))
            documented = True
    return documented


def add_namespace_parameters(result, generator, request, public, **kwargs):
    # Both versions mirror the package version (versioning.md); the URL prefix
    # carries the contract major. Drop drf-spectacular's " (vN)" suffix so the
    # version-check release gate keeps matching the bare package version.
    if spectacular_settings.VERSION:
        result.setdefault("info", {})["version"] = spectacular_settings.VERSION

    # scope_immutable (NS-1) is a PATCH contract on both API versions.
    documented_scope_immutable = _document_scope_immutable(result)

    api_version = getattr(generator, "api_version", None)
    if api_version != "v2":
        if documented_scope_immutable:
            _ensure_error_response_component(result)
        # Response serializers declare namespace identity so the v2 schema and
        # runtime payload can expose row ownership. Remove those properties from
        # the shared v1 components to preserve the established v1 contract.
        for name in _NAMESPACE_RESPONSE_SCHEMAS:
            schema = result.get("components", {}).get("schemas", {}).get(name)
            if schema is None:
                continue
            for field in ("namespace_type", "namespace_id"):
                schema.get("properties", {}).pop(field, None)
                if field in schema.get("required", []):
                    schema["required"].remove(field)
        return result

    # Only the versioned API paths implement the namespace contract. Unversioned
    # routes (e.g. /health/live, /health/ready) appear in every schema and must
    # not advertise X-Namespace-* / include_global.
    version_prefix = f"/api/{api_version}/"
    documented_disabled_response = False
    for path, path_item in result.get("paths", {}).items():
        if not path.startswith(version_prefix):
            continue
        for method, operation in path_item.items():
            if not isinstance(operation, dict) or "responses" not in operation:
                continue
            parameters = operation.setdefault("parameters", [])
            _add_parameter(parameters, NAMESPACE_TYPE_PARAMETER)
            _add_parameter(parameters, NAMESPACE_ID_PARAMETER)
            # A namespaced request must name its application; document the query
            # parameter on operations that don't already declare one, so generated
            # clients can construct valid namespaced calls (detail GET/DELETE, audit).
            _add_parameter(parameters, APPLICATION_ID_PARAMETER)
            if method.lower() in _SAFE_METHODS:
                _add_parameter(parameters, INCLUDE_GLOBAL_PARAMETER)
            # Document the rollback 503 on every namespaced v2 operation.
            operation["responses"].setdefault("503", dict(NAMESPACE_API_DISABLED_RESPONSE))
            documented_disabled_response = True

    if documented_disabled_response or documented_scope_immutable:
        _ensure_error_response_component(result)

    return result


def _add_parameter(parameters, parameter) -> None:
    key = (parameter["name"], parameter["in"])
    if any((p.get("name"), p.get("in")) == key for p in parameters):
        return
    parameters.append(dict(parameter))
