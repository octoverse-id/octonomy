"""A path under /api/ that matches no route answers with the JSON error envelope (#191).

Before this, Django's HTML "Not Found" page answered, so a client got a 404 without the
server's `not_found` code or a request id to quote. Paths outside /api/ keep Django's page.
"""

from __future__ import annotations

import pytest

pytestmark = pytest.mark.django_db


@pytest.mark.parametrize(
    "path",
    [
        "/api/v2/no-such-route",
        "/api/v1/no-such-route",
        # A resource route without its suffix.
        "/api/v2/resources/product/a/b",
        # The version root and the API root have no route of their own.
        "/api/v2",
        "/api/",
    ],
)
def test_unmatched_api_path_answers_with_the_json_error_envelope(api_client, path):
    response = api_client.get(path, HTTP_X_REQUEST_ID="req_unmatched")

    assert response.status_code == 404
    assert response["Content-Type"] == "application/json"
    assert response.json() == {
        "error": {
            "code": "not_found",
            "message": "No API endpoint matches this path.",
            "details": {},
            "request_id": "req_unmatched",
        }
    }
    assert response["X-Request-ID"] == "req_unmatched"


def test_unmatched_api_path_carries_the_generated_request_id(client):
    response = client.get("/api/v2/no-such-route")

    assert response.status_code == 404
    request_id = response.json()["error"]["request_id"]
    assert request_id.startswith("req_")
    assert response["X-Request-ID"] == request_id


@pytest.mark.parametrize("path", ["/no-such-page", "/apiary", "/health/no-such-probe"])
def test_unmatched_path_outside_the_api_keeps_the_html_page(client, path):
    response = client.get(path)

    assert response.status_code == 404
    assert response["Content-Type"].startswith("text/html")
