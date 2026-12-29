from __future__ import annotations

import logging
import time
import uuid

from django.utils.cache import patch_vary_headers

logger = logging.getLogger("octonomy.requests")

# Cacheable reads vary by caller identity and the requested namespace partition,
# so a shared cache must not serve one namespace's rows to another.
VARY_HEADERS = ("Authorization", "X-Tenant-ID", "X-Namespace-Type", "X-Namespace-ID")
CACHEABLE_METHODS = frozenset({"GET", "HEAD"})

# The width of request_id on audit and outbox rows. A longer inbound id is cut, not refused:
# proxies add this header on their own, and refusing it would fail every write behind one.
REQUEST_ID_MAX_LENGTH = 100


class RequestContextMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        inbound_request_id = request.headers.get("X-Request-ID", "")[:REQUEST_ID_MAX_LENGTH]
        request.request_id = inbound_request_id or f"req_{uuid.uuid4().hex}"
        request.tenant_id = request.headers.get("X-Tenant-ID")

        started_at = time.monotonic()
        response = self.get_response(request)
        response["X-Request-ID"] = request.request_id

        if request.method in CACHEABLE_METHODS:
            patch_vary_headers(response, VARY_HEADERS)

        scope_context = getattr(request, "scope_context", None)
        # version + error_code turn this one structured line into the primary
        # dashboard source: requests by version and namespace type, endpoint
        # latency (duration_ms), and 4xx/deny reasons (error_code, stamped by the
        # error envelope). Namespaced fields are null for global/v1 traffic. When
        # scope resolution rejects the request (namespace headers on v1, malformed v2
        # pair), no scope is resolved, so fall back to the raw *requested* namespace
        # — otherwise the mismatch/format rejects drop off the namespace dashboards.
        namespace_type = getattr(scope_context, "namespace_type", None) or getattr(
            request, "requested_namespace_type", None
        )
        namespace_id = getattr(scope_context, "namespace_id", None) or getattr(
            request, "requested_namespace_id", None
        )
        logger.info(
            "request_completed",
            extra={
                "request_id": request.request_id,
                "tenant_id": request.tenant_id,
                "version": getattr(request, "api_version", None),
                "namespace_requested": getattr(request, "namespace_requested", None),
                "namespace_type": namespace_type,
                "namespace_id": namespace_id,
                "method": request.method,
                "path": request.path,
                "status_code": response.status_code,
                "error_code": getattr(request, "error_code", None),
                "duration_ms": round((time.monotonic() - started_at) * 1000, 2),
            },
        )
        return response
