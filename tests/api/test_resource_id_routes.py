"""The resource routes reach every resource_id a write accepts, including one with a `/` (#191).

Writes accept any non-blank resource_id of up to 255 characters, so a `/` is legal in one.
These tests pin that the two routes carrying the id in the path,
`resources/{type}/{id}/tags` and `resources/{type}/{id}/audit-logs`, still address such a
resource, on both API versions, without leaking across ids, tenants, or applications.
"""

from __future__ import annotations

from urllib.parse import quote, urlsplit

import pytest

from octonomy.assignments.models import TagAssignment
from tests.factories import make_tag

pytestmark = pytest.mark.django_db

VERSIONS = ["v1", "v2"]
# Each id contains a `/`. Three end in a route suffix, so a converter that matched the
# suffix inside the id would resolve the wrong resource or the wrong route. The last five
# have an empty or dot `/`-separated part: Octonomy routes them, though docs/api.md warns
# that HTTP clients and proxies may rewrite such a path before it arrives.
SLASHED_IDS = [
    "a/b",
    "sku/2024/blue",
    "x/tags",
    "x/audit-logs",
    "x/tags/audit-logs",
    "a//b",
    "/leading",
    "trailing/",
    "a/./b",
    "a/../b",
]


def _assign(client, version, tag, resource_id, application_id="commerce"):
    response = client.post(
        f"/api/{version}/tag-assignments",
        {
            "application_id": application_id,
            "tag_id": str(tag.id),
            "resource_type": "product",
            "resource_id": resource_id,
        },
        format="json",
    )
    assert response.status_code == 201, response.content
    return response


def _slugs(response):
    return sorted(row["tag"]["slug"] for row in response.json()["data"])


@pytest.mark.parametrize("version", VERSIONS)
@pytest.mark.parametrize("resource_id", SLASHED_IDS)
@pytest.mark.parametrize("encode", [False, True], ids=["literal", "percent-encoded"])
def test_resource_tags_lists_a_resource_id_containing_a_slash(
    api_client, version, resource_id, encode
):
    _assign(api_client, version, make_tag(slug="featured"), resource_id)
    path_id = quote(resource_id, safe="") if encode else resource_id

    response = api_client.get(
        f"/api/{version}/resources/product/{path_id}/tags?application_id=commerce"
    )

    assert response.status_code == 200, response.content
    assert _slugs(response) == ["featured"]


@pytest.mark.parametrize("version", VERSIONS)
@pytest.mark.parametrize("resource_id", SLASHED_IDS)
def test_resource_audit_logs_reach_a_resource_id_containing_a_slash(
    api_client, version, resource_id
):
    _assign(api_client, version, make_tag(slug="featured"), resource_id)

    response = api_client.get(f"/api/{version}/resources/product/{resource_id}/audit-logs")

    assert response.status_code == 200, response.content
    rows = response.json()["data"]
    assert [row["action"] for row in rows] == ["assignment.created"]
    assert {row["resource_id"] for row in rows} == {resource_id}


@pytest.mark.parametrize("version", VERSIONS)
def test_a_resource_id_with_url_special_characters_routes_when_percent_encoded(api_client, version):
    resource_id = "a b?c#d%e/f"
    _assign(api_client, version, make_tag(slug="featured"), resource_id)
    path_id = quote(resource_id, safe="")

    tags = api_client.get(
        f"/api/{version}/resources/product/{path_id}/tags?application_id=commerce"
    )
    audit = api_client.get(f"/api/{version}/resources/product/{path_id}/audit-logs")

    assert _slugs(tags) == ["featured"]
    assert {row["resource_id"] for row in audit.json()["data"]} == {resource_id}


@pytest.mark.parametrize("version", VERSIONS)
def test_resource_replace_writes_the_slashed_resource_id(api_client, version):
    featured = make_tag(slug="featured")

    response = api_client.post(
        f"/api/{version}/resources/product/a/b/tags",
        {"application_id": "commerce", "tag_ids": [str(featured.id)]},
        format="json",
    )

    assert response.status_code == 200, response.content
    assert response.json()["data"]["created"] == 1
    assignment = TagAssignment.objects.get()
    assert (assignment.resource_type, assignment.resource_id) == ("product", "a/b")


@pytest.mark.parametrize("version", VERSIONS)
def test_a_slashed_resource_id_never_resolves_to_its_prefix(api_client, version):
    # `a` and `a/b` are different resources. The route must hand the view the whole id, so
    # neither resource's tags or audit rows show up under the other.
    _assign(api_client, version, make_tag(slug="on-a"), "a")
    _assign(api_client, version, make_tag(slug="on-a-b"), "a/b")

    on_a = api_client.get(f"/api/{version}/resources/product/a/tags?application_id=commerce")
    on_a_b = api_client.get(f"/api/{version}/resources/product/a/b/tags?application_id=commerce")
    audit_a_b = api_client.get(f"/api/{version}/resources/product/a/b/audit-logs")

    assert _slugs(on_a) == ["on-a"]
    assert _slugs(on_a_b) == ["on-a-b"]
    assert {row["resource_id"] for row in audit_a_b.json()["data"]} == {"a/b"}


@pytest.mark.parametrize("version", VERSIONS)
def test_pagination_links_on_a_slashed_resource_id_resolve(api_client, version):
    _assign(api_client, version, make_tag(slug="first"), "a/b")
    _assign(api_client, version, make_tag(slug="second"), "a/b")

    first_page = api_client.get(
        f"/api/{version}/resources/product/a/b/tags?application_id=commerce&limit=1"
    )
    next_link = first_page.json()["pagination"]["next"]
    parts = urlsplit(next_link)
    second_page = api_client.get(f"{parts.path}?{parts.query}")

    assert first_page.status_code == 200
    assert second_page.status_code == 200, second_page.content
    assert len(first_page.json()["data"]) == len(second_page.json()["data"]) == 1
    assert _slugs(first_page) != _slugs(second_page)


@pytest.mark.parametrize("version", VERSIONS)
def test_a_slashed_resource_id_stays_inside_its_tenant(api_client, other_tenant_client, version):
    _assign(api_client, version, make_tag(slug="featured"), "a/b")

    tags = other_tenant_client.get(
        f"/api/{version}/resources/product/a/b/tags?application_id=commerce"
    )
    audit = other_tenant_client.get(f"/api/{version}/resources/product/a/b/audit-logs")

    assert tags.status_code == 200
    assert tags.json()["data"] == []
    assert audit.status_code == 200
    assert audit.json()["data"] == []


@pytest.mark.parametrize("version", VERSIONS)
def test_a_slashed_resource_id_stays_inside_its_application(api_client, version):
    _assign(api_client, version, make_tag(slug="featured"), "a/b", application_id="commerce")

    response = api_client.get(f"/api/{version}/resources/product/a/b/tags?application_id=cms")

    assert response.status_code == 200
    assert response.json()["data"] == []
