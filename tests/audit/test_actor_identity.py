"""``actor_id`` is a claim by the caller; ``metadata.service_client_id`` is the proof."""

from __future__ import annotations

import uuid
from types import SimpleNamespace

import pytest
from django.test import RequestFactory
from rest_framework.test import APIClient

from octonomy.audit.models import AuditLog
from octonomy.audit.services import build_audit_log
from octonomy.core.admin_base import build_admin_audit_context
from octonomy.core.audit import ACTOR_ID_MAX_LENGTH, AuditContext
from octonomy.core.middleware import REQUEST_ID_MAX_LENGTH
from octonomy.events.models import OutboxEvent
from octonomy.service_auth.models import ServiceClient
from octonomy.tags.models import Tag
from tests.factories import make_tag

pytestmark = pytest.mark.django_db

TAG = {"name": "Sale", "slug": "sale", "type": "label"}


@pytest.fixture
def client(service_token) -> APIClient:
    client = APIClient()
    client.credentials(HTTP_AUTHORIZATION=f"Bearer {service_token}", HTTP_X_TENANT_ID="tenant_a")
    return client


@pytest.fixture
def client_id(service_token) -> str:
    return str(ServiceClient.objects.get(name="svc-tests").id)


@pytest.mark.parametrize("version", ["v1", "v2"])
def test_a_forged_console_actor_still_carries_the_real_client(client, client_id, version):
    response = client.post(f"/api/{version}/tags", TAG, format="json", HTTP_X_ACTOR_ID="admin:root")

    assert response.status_code == 201, response.content
    row = AuditLog.objects.get()
    assert row.actor_id == "admin:root"
    assert row.metadata["service_client_id"] == client_id

    listed = client.get(f"/api/{version}/audit-logs").json()["data"][0]
    assert listed["metadata"]["service_client_id"] == client_id


def test_every_kind_of_write_records_the_client(client, client_id):
    tag = make_tag(slug="shared")
    target = {"application_id": "commerce", "resource_type": "product", "resource_id": "p1"}

    def send(method, path, body=None):
        before = AuditLog.objects.count()
        response = getattr(client, method)(f"/api/v2/{path}", body, format="json")
        assert response.status_code in {200, 201, 204}, response.content
        assert AuditLog.objects.count() > before, f"{method} {path} wrote no audit row"
        return response.json()["data"] if response.content else None

    vocabulary = send("post", "vocabularies", {"name": "V", "slug": "v"})
    alias = send("post", "tag-aliases", {"tag_id": str(tag.id), "name": "A", "slug": "a"})
    send("post", "tag-assignments", {**target, "tag_id": str(tag.id)})
    send("delete", "tag-assignments", {**target, "tag_id": str(tag.id)})
    send("post", "tag-assignments/bulk-assign", {**target, "tag_ids": [str(tag.id)]})
    send("post", "tag-assignments/bulk-remove", {**target, "tag_ids": [str(tag.id)]})
    replace = {"application_id": "commerce", "tag_ids": [str(tag.id)]}
    send("post", "resources/product/p1/tags", replace)
    send("patch", f"vocabularies/{vocabulary['id']}", {"name": "W"})
    send("delete", f"tag-aliases/{alias['id']}")
    send("delete", f"tags/{tag.id}")

    recorded = {row.metadata.get("service_client_id") for row in AuditLog.objects.all()}
    assert recorded == {client_id}


def test_console_writes_have_no_service_client():
    request = RequestFactory().post("/admin/")
    request.user = SimpleNamespace(get_username=lambda: "root")

    row = build_audit_log(
        tenant_id="tenant_a",
        action="tag.created",
        entity_type="tag",
        entity_id="1",
        audit_context=build_admin_audit_context(request, uuid.uuid4()),
    )

    assert row.actor_id == "admin:root"
    assert row.metadata == {}


def test_metadata_cannot_stand_in_for_the_real_client():
    real = uuid.uuid4()

    row = build_audit_log(
        tenant_id="tenant_a",
        action="tag.created",
        entity_type="tag",
        entity_id="1",
        audit_context=AuditContext("svc", None, uuid.uuid4(), service_client_id=real),
        metadata={"service_client_id": "forged", "note": "kept"},
    )

    assert row.metadata == {"service_client_id": str(real), "note": "kept"}


def test_an_actor_longer_than_the_column_is_refused_by_name(client):
    longest = "a" * ACTOR_ID_MAX_LENGTH
    accepted = client.post("/api/v2/tags", TAG, format="json", HTTP_X_ACTOR_ID=longest)
    assert accepted.status_code == 201, accepted.content

    refused = client.post(
        "/api/v2/tags", {**TAG, "slug": "other"}, format="json", HTTP_X_ACTOR_ID=longest + "a"
    )

    assert refused.status_code == 400
    assert "X-Actor-ID" in refused.json()["error"]["details"]
    assert not Tag.objects.filter(slug="other").exists()


def test_a_long_request_id_is_cut_and_the_write_succeeds(client):
    kept = "r" * REQUEST_ID_MAX_LENGTH

    response = client.post("/api/v2/tags", TAG, format="json", HTTP_X_REQUEST_ID=kept + "tail")

    assert response.status_code == 201, response.content
    assert response["X-Request-ID"] == kept
    assert AuditLog.objects.get().request_id == kept


@pytest.mark.parametrize("model", [AuditLog, OutboxEvent])
def test_the_header_limits_match_the_columns(model):
    assert model._meta.get_field("request_id").max_length == REQUEST_ID_MAX_LENGTH
    assert model._meta.get_field("actor_id").max_length == ACTOR_ID_MAX_LENGTH
