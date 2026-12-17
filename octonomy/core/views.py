from __future__ import annotations

from django.db import Error, connections
from django.http import JsonResponse
from django.views.defaults import page_not_found
from drf_spectacular.utils import OpenApiResponse, extend_schema
from rest_framework.decorators import api_view, permission_classes
from rest_framework.response import Response

from octonomy.core.errors import error_envelope

API_PATH_PREFIX = "/api/"


@extend_schema(responses={200: OpenApiResponse(description="Service is live.")})
@api_view(["GET"])
@permission_classes([])
def live(request):
    return Response({"status": "ok"})


@extend_schema(
    responses={
        200: OpenApiResponse(description="Service is ready."),
        503: OpenApiResponse(description="The database is unreachable."),
    }
)
@api_view(["GET"])
@permission_classes([])
def ready(request):
    # Run a real query; opening a cursor is not enough. CONN_MAX_AGE keeps each worker's
    # connection open between requests, and cursor() on an already-open connection never
    # talks to the server — so a probe that only opened a cursor kept answering 200 for up
    # to CONN_MAX_AGE seconds after the database went away (#177). SELECT 1 forces a round
    # trip on every probe.
    #
    # Catch Error, the PEP 249 base class, not DatabaseError: a dead reused connection can
    # raise InterfaceError, which is a sibling of DatabaseError rather than a subclass, and
    # would otherwise escape as a 500. The failed query marks the connection as errored, so
    # Django's end-of-request cleanup discards it and the next probe reconnects — readiness
    # recovers on its own once the database is back.
    try:
        with connections["default"].cursor() as cursor:
            cursor.execute("SELECT 1")
    except Error:
        return Response({"status": "unavailable"}, status=503)
    return Response({"status": "ok"})


def not_found(request, exception):
    # The project's handler404. DRF already answers a 404 inside a matched API view with
    # the error envelope; this covers a path under /api/ that matches no route at all,
    # which otherwise got Django's HTML page, so a client saw a 404 with no `not_found`
    # code and no request id (#191). Paths outside /api/, such as /admin/ and /health/,
    # keep Django's page. path_info, not path, so a deployment under a script prefix
    # still recognises its API paths.
    if not request.path_info.startswith(API_PATH_PREFIX):
        return page_not_found(request, exception)
    return JsonResponse(
        error_envelope("not_found", "No API endpoint matches this path.", {}, request),
        status=404,
    )
