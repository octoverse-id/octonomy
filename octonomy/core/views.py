from __future__ import annotations

from django.db import Error, connections
from drf_spectacular.utils import OpenApiResponse, extend_schema
from rest_framework.decorators import api_view, permission_classes
from rest_framework.response import Response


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
