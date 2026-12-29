"""Values the database cannot hold are the caller's mistake: a JSON 400, never a 500."""

from __future__ import annotations

import logging
import uuid

import pytest
from django.db import OperationalError, connection
from rest_framework.test import APIClient

from octonomy.audit.models import AuditLog
from octonomy.core.logging import JsonFormatter
from octonomy.events.models import OutboxEvent
from octonomy.tags.models import Tag

pytestmark = pytest.mark.django_db

VERSIONS = ["v1", "v2"]
postgresql_only = pytest.mark.skipif(
    "connection.vendor != 'postgresql'", reason="SQLite stores these values"
)


@pytest.fixture
def client(service_token) -> APIClient:
    # A 500 has to arrive as a response, the way a client sees it, not as a raised exception.
    client = APIClient(raise_request_exception=False)
    client.credentials(HTTP_AUTHORIZATION=f"Bearer {service_token}", HTTP_X_TENANT_ID="tenant_a")
    return client


def assert_validation_error(response) -> dict:
    assert response.status_code == 400, response.content[:300]
    error = response.json()["error"]
    assert error["code"] == "validation_error"
    assert error["request_id"]
    return error


@pytest.mark.parametrize("version", VERSIONS)
@pytest.mark.parametrize(
    "path",
    [
        "tags?parent_id=abc",
        "tags?vocabulary_id=abc",
        "tag-aliases?tag_id=abc",
        "audit-logs?tag_id=abc",
        "audit-logs?operation_id=abc",
    ],
)
def test_a_filter_that_is_not_an_id_is_a_400(client, version, path):
    assert_validation_error(client.get(f"/api/{version}/{path}"))


@postgresql_only
@pytest.mark.parametrize(
    "path",
    [
        "tags?q=%00",
        "tags?slug=%00",
        "tags?application_id=%00",
        "audit-logs?actor_id=%00",
        "resources/product/a%00b/tags?application_id=commerce",
        "tag-resolution?slug=x&application_id=%00",
    ],
)
def test_a_nul_byte_in_the_url_is_a_400(client, path):
    assert_validation_error(client.get(f"/api/v2/{path}"))


@postgresql_only
@pytest.mark.parametrize("escaped", [r"\u0000", r"\ud800"], ids=["NUL", "lone surrogate"])
def test_text_postgresql_cannot_store_is_a_400(client, escaped):
    # Built as text: json.dumps would refuse or re-escape these.
    body = '{"name":"x","slug":"x","type":"label","metadata":{"a":"VALUE"}}'.replace(
        "VALUE", escaped
    )

    assert_validation_error(
        client.generic("POST", "/api/v2/tags", body, content_type="application/json")
    )

    assert not Tag.objects.exists()
    assert not AuditLog.objects.exists()
    assert not OutboxEvent.objects.exists()


@pytest.mark.parametrize("version", VERSIONS)
@pytest.mark.parametrize("body", [[1, 2], "text", 5], ids=repr)
def test_a_resource_tags_body_that_is_not_an_object_is_a_400(client, version, body):
    response = client.post(f"/api/{version}/resources/product/p1/tags", body, format="json")

    assert "non_field_errors" in assert_validation_error(response)["details"]


def test_the_rejected_value_stays_out_of_the_logs(client, caplog):
    marker = f"private-{uuid.uuid4().hex}"
    caplog.set_level(logging.DEBUG)

    response = client.get(f"/api/v2/tags?parent_id={marker}")

    assert_validation_error(response)
    assert marker not in response.content.decode()
    lines = [JsonFormatter().format(record) for record in caplog.records]
    rejected = [line for line in lines if "request_value_rejected" in line]
    assert len(rejected) == 1
    assert response["X-Request-ID"] in rejected[0]
    assert marker not in "\n".join(line for line in lines if "octonomy" in line)


def test_an_unrelated_database_failure_is_still_a_500(client, monkeypatch):
    def fail(*args, **kwargs):
        raise OperationalError("server closed the connection unexpectedly")

    monkeypatch.setattr("octonomy.tags.views.create_tag", fail)

    response = client.post(
        "/api/v2/tags", {"name": "x", "slug": "x", "type": "label"}, format="json"
    )

    assert response.status_code == 500


def test_the_vendor_switch_above_names_a_real_backend():
    """A typo in ``postgresql_only`` would skip those tests everywhere, in silence."""

    assert connection.vendor in {"postgresql", "sqlite"}
