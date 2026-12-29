"""Who may write rows shared by a whole tenant, and which application a write is judged by.

Two bypasses are pinned here. A request could name its own application in the query string
while the row it wrote was shared (``application_id = NULL``), and a body ``application_id``
of ``0`` was read as "none named" by the permission check but stored as application ``"0"``.
"""

from __future__ import annotations

import pytest
from rest_framework.test import APIClient

from octonomy.assignments.models import TagAssignment
from octonomy.audit.models import AuditLog
from octonomy.events.models import OutboxEvent
from octonomy.service_auth.services import create_service_client_token
from octonomy.tags.models import Tag, TagAlias, Vocabulary
from tests.factories import make_alias, make_tag, make_vocabulary
from tests.isolation.registry import _versioned_leaves

pytestmark = pytest.mark.django_db

READ_WRITE = ["tags:read", "tags:write"]
MODELS = {"tags": Tag, "tag-aliases": TagAlias, "vocabularies": Vocabulary}
VERSIONS = ["v1", "v2"]

APP = {"application_id": "commerce", "scopes": READ_WRITE}
APP_WILDCARD = {**APP, "namespace_wildcard": True}
TENANT = {"application_id": None, "scopes": READ_WRITE}
TENANT_READ = {"application_id": None, "scopes": ["tags:read"]}

RESTRICTED = {
    "application grant": [APP],
    "application grant, any namespace": [APP_WILDCARD],
    "tenant-wide read plus application write": [TENANT_READ, APP],
}
UNRESTRICTED = {
    "tenant-wide grant": [TENANT],
    "tenant-wide grant, any namespace": [{**TENANT, "namespace_wildcard": True}],
    "tenant-wide plus application grant": [TENANT, APP],
}


def client_with(grants) -> APIClient:
    token, _client = create_service_client_token(
        name="svc", grants=[{"tenant_id": "tenant_a", **grant} for grant in grants]
    )
    client = APIClient()
    client.credentials(HTTP_AUTHORIZATION=f"Bearer {token}", HTTP_X_TENANT_ID="tenant_a")
    return client


def create_body(resource: str, **extra) -> dict:
    body = {"name": "New", "slug": "new", **extra}
    if resource == "tags":
        body["type"] = "label"
    if resource == "tag-aliases":
        body.setdefault("tag_id", str(make_tag(slug="alias-target").id))
    return body


def make_row(resource: str, application_id: str | None):
    if resource == "tags":
        return make_tag(slug="row", name="Row", application_id=application_id)
    if resource == "vocabularies":
        return make_vocabulary(slug="row", name="Row", application_id=application_id)
    return make_alias(slug="row", name="Row", application_id=application_id)


def assert_refused(response) -> None:
    assert response.status_code == 400, response.content
    assert response.json()["error"]["code"] == "application_mismatch"


def assert_nothing_recorded() -> None:
    assert not AuditLog.objects.exists()
    assert not OutboxEvent.objects.exists()


# --- Shared rows -----------------------------------------------------------------------


@pytest.mark.parametrize("version", VERSIONS)
@pytest.mark.parametrize("resource", MODELS)
@pytest.mark.parametrize("grants", RESTRICTED.values(), ids=RESTRICTED.keys())
@pytest.mark.parametrize("extra", [{}, {"application_id": None}], ids=["omitted", "null"])
def test_application_grants_cannot_create_shared_rows(version, resource, grants, extra):
    body = create_body(resource, **extra)

    response = client_with(grants).post(
        f"/api/{version}/{resource}?application_id=commerce", body, format="json"
    )

    assert_refused(response)
    assert not MODELS[resource].objects.filter(slug="new").exists()
    assert_nothing_recorded()


@pytest.mark.parametrize("version", VERSIONS)
@pytest.mark.parametrize("resource", MODELS)
@pytest.mark.parametrize("grants", RESTRICTED.values(), ids=RESTRICTED.keys())
@pytest.mark.parametrize("method", ["patch", "delete"])
def test_application_grants_cannot_change_shared_rows(version, resource, grants, method):
    row = make_row(resource, None)
    body = {"name": "Renamed"} if method == "patch" else None

    response = getattr(client_with(grants), method)(
        f"/api/{version}/{resource}/{row.id}?application_id=commerce", body, format="json"
    )

    assert_refused(response)
    row.refresh_from_db()
    assert (row.name, row.is_active) == ("Row", True)
    assert_nothing_recorded()


def test_refused_deactivation_leaves_other_applications_aliases_active():
    """Deactivating a tag cascades to every alias, including other applications' ones."""

    tag = make_tag(slug="shared")
    alias = make_alias(tag=tag, slug="theirs", application_id="billing")

    assert_refused(client_with([APP]).delete(f"/api/v2/tags/{tag.id}?application_id=commerce"))

    alias.refresh_from_db()
    assert alias.is_active


@pytest.mark.parametrize("version", VERSIONS)
@pytest.mark.parametrize("resource", MODELS)
@pytest.mark.parametrize("grants", UNRESTRICTED.values(), ids=UNRESTRICTED.keys())
def test_tenant_wide_grants_still_manage_shared_rows(version, resource, grants):
    client = client_with(grants)
    base = f"/api/{version}/{resource}"

    created = client.post(base, create_body(resource), format="json")
    assert created.status_code == 201, created.content
    data = created.json()["data"]
    assert data["application_id"] is None

    renamed = client.patch(f"{base}/{data['id']}", {"name": "Renamed"}, format="json")
    assert renamed.status_code == 200, renamed.content
    assert client.delete(f"{base}/{data['id']}").status_code == 204


@pytest.mark.parametrize("version", VERSIONS)
@pytest.mark.parametrize("resource", MODELS)
def test_application_grants_keep_their_own_rows_and_shared_reads(version, resource):
    client = client_with([APP])
    base = f"/api/{version}/{resource}"
    shared = make_row(resource, None)

    assert client.get(f"{base}/{shared.id}?application_id=commerce").status_code == 200

    created = client.post(base, create_body(resource, application_id="commerce"), format="json")
    assert created.status_code == 201, created.content
    own = f"{base}/{created.json()['data']['id']}?application_id=commerce"
    assert client.patch(own, {"name": "Renamed"}, format="json").status_code == 200
    assert client.delete(own).status_code == 204


@pytest.mark.parametrize("version", VERSIONS)
def test_application_grants_can_still_assign_shared_tags(version):
    tag = make_tag(slug="shared")

    response = client_with([APP]).post(
        f"/api/{version}/tag-assignments",
        {
            "application_id": "commerce",
            "tag_id": str(tag.id),
            "resource_type": "product",
            "resource_id": "p1",
        },
        format="json",
    )

    assert response.status_code == 201, response.content


@pytest.mark.parametrize("resource", MODELS)
def test_namespaced_create_is_judged_by_the_application_it_stores(resource, settings):
    """A grant can hold padded text; the serializer strips it, so the row lands elsewhere."""

    settings.NAMESPACE_WRITE_ENABLED = True
    client = client_with(
        [
            {
                "application_id": " commerce ",
                "namespace_type": "merchant",
                "namespace_id": "m1",
                "scopes": READ_WRITE,
            }
        ]
    )
    target = make_tag(
        slug="target", application_id="commerce", namespace_type="merchant", namespace_id="m1"
    )
    body = create_body(resource, tag_id=str(target.id))

    response = client.post(
        f"/api/v2/{resource}?application_id=%20commerce%20",
        body,
        format="json",
        HTTP_X_NAMESPACE_TYPE="merchant",
        HTTP_X_NAMESPACE_ID="m1",
    )

    assert_refused(response)
    assert not MODELS[resource].objects.filter(slug="new").exists()
    assert_nothing_recorded()


# --- The body's application_id ---------------------------------------------------------


def assignment_body(**extra) -> dict:
    return {"resource_type": "product", "resource_id": "p1", **extra}


@pytest.mark.parametrize("version", VERSIONS)
@pytest.mark.parametrize(
    ("value", "code"),
    [
        (0, "application_mismatch"),
        (0.0, "application_mismatch"),
        ("0", "application_mismatch"),
        (" billing ", "application_mismatch"),
        (False, "validation_error"),
        ([], "validation_error"),
        (["commerce"], "validation_error"),
        ({}, "validation_error"),
        ({"a": 1}, "validation_error"),
    ],
    ids=repr,
)
@pytest.mark.parametrize("query", ["", "?application_id=commerce"], ids=["no query", "query"])
def test_body_application_is_judged_as_it_would_be_stored(version, value, code, query):
    tag = make_tag(slug="shared")

    response = client_with([APP]).post(
        f"/api/{version}/tag-assignments{query}",
        assignment_body(application_id=value, tag_id=str(tag.id)),
        format="json",
    )

    assert response.status_code == 400, response.content
    assert response.json()["error"]["code"] == code
    assert not TagAssignment.objects.exists()
    assert_nothing_recorded()


def test_padded_body_application_still_reaches_the_granted_application():
    tag = make_tag(slug="shared")

    response = client_with([APP]).post(
        "/api/v2/tag-assignments",
        assignment_body(application_id=" commerce ", tag_id=str(tag.id)),
        format="json",
    )

    assert response.status_code == 201, response.content
    assert TagAssignment.objects.get().application_id == "commerce"


@pytest.mark.parametrize("version", VERSIONS)
@pytest.mark.parametrize("stored", ["0", "0.0"])
@pytest.mark.parametrize("operation", ["remove", "bulk-remove", "replace with nothing"])
def test_another_applications_assignments_cannot_be_removed(version, stored, operation):
    tag = make_tag(slug="shared")
    TagAssignment.objects.create(
        tenant_id="tenant_a", application_id=stored, tag=tag, **assignment_body()
    )
    client = client_with([APP])
    value = 0 if stored == "0" else 0.0
    query = "?application_id=commerce"

    if operation == "remove":
        body = assignment_body(application_id=value, tag_id=str(tag.id))
        response = client.delete(f"/api/{version}/tag-assignments{query}", body, format="json")
    elif operation == "bulk-remove":
        body = assignment_body(application_id=value, tag_ids=[str(tag.id)])
        response = client.post(
            f"/api/{version}/tag-assignments/bulk-remove{query}", body, format="json"
        )
    else:
        response = client.post(
            f"/api/{version}/resources/product/p1/tags{query}",
            {"application_id": value, "tag_ids": []},
            format="json",
        )

    assert_refused(response)
    assert TagAssignment.objects.filter(application_id=stored).count() == 1
    assert_nothing_recorded()


# --- Completeness ----------------------------------------------------------------------

# Taxonomy writes: the row may be shared, so the view must call require_row_write_access.
# Covered by the tests above through MODELS.
ROW_CHECKED = {
    ("tags-collection", "POST"),
    ("tag-detail", "PATCH"),
    ("tag-detail", "DELETE"),
    ("tag-aliases-collection", "POST"),
    ("tag-alias-detail", "PATCH"),
    ("tag-alias-detail", "DELETE"),
    ("vocabularies-collection", "POST"),
    ("vocabulary-detail", "PATCH"),
    ("vocabulary-detail", "DELETE"),
}
# Assignment writes: application_id is required in the body, which the permission class checks.
BODY_CHECKED = {
    ("tag-assignments", "POST"),
    ("tag-assignments", "DELETE"),
    ("tag-assignments-bulk-assign", "POST"),
    ("tag-assignments-bulk-remove", "POST"),
    ("resource-tags", "POST"),
}


def test_every_write_route_is_classified():
    """A new write route has to be put in one of the two sets, and tested, on purpose."""

    writes = {
        (pattern.name, method)
        for _route, pattern in _versioned_leaves()
        for method in getattr(pattern.callback.cls, "required_scopes", {})
        if method not in {"GET", "HEAD", "OPTIONS"}
    }

    assert writes == ROW_CHECKED | BODY_CHECKED
