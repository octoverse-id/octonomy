"""Two-version OpenAPI schema generation (issue #42)."""

from __future__ import annotations

from collections import Counter
from pathlib import Path

import pytest
import yaml
from drf_spectacular.generators import SchemaGenerator

REPO_ROOT = Path(__file__).resolve().parents[2]
OPENAPI_V1 = REPO_ROOT / "docs" / "openapi.yaml"
OPENAPI_V2 = REPO_ROOT / "docs" / "openapi-v2.yaml"


def generate(version):
    return SchemaGenerator(api_version=version).get_schema(request=None, public=True)


def parameter_names(operation):
    return {parameter["name"] for parameter in operation.get("parameters", [])}


def operations(schema):
    for path, path_item in schema["paths"].items():
        for method, operation in path_item.items():
            if isinstance(operation, dict) and "responses" in operation:
                yield path, method, operation


def api_operations(schema):
    # Versioned API operations only — excludes unversioned routes (health) that
    # appear in every schema and do not implement the namespace contract.
    for path, method, operation in operations(schema):
        if path.startswith("/api/"):
            yield path, method, operation


@pytest.fixture(scope="module")
def v1_schema():
    return generate("v1")


@pytest.fixture(scope="module")
def v2_schema():
    return generate("v2")


def test_versions_use_their_own_path_prefix(v1_schema, v2_schema):
    # Unversioned health endpoints appear in both; the versioned API surface must
    # not leak the other version's prefix.
    assert "/api/v1/tags" in v1_schema["paths"]
    assert not any(path.startswith("/api/v2/") for path in v1_schema["paths"])
    assert "/api/v2/tags" in v2_schema["paths"]
    assert not any(path.startswith("/api/v1/") for path in v2_schema["paths"])


def test_namespace_headers_are_v2_only(v1_schema, v2_schema):
    assert not any(
        "X-Namespace-Type" in parameter_names(op) for *_, op in api_operations(v1_schema)
    )
    assert all("X-Namespace-Type" in parameter_names(op) for *_, op in api_operations(v2_schema))
    assert all("X-Namespace-ID" in parameter_names(op) for *_, op in api_operations(v2_schema))


def test_namespace_params_only_on_versioned_paths(v2_schema):
    # Unversioned routes (health) must not advertise the namespace contract.
    for path, _method, operation in operations(v2_schema):
        has_namespace = "X-Namespace-Type" in parameter_names(operation)
        assert has_namespace == path.startswith("/api/v2/"), path


def test_namespace_operations_document_application_id(v2_schema):
    # A namespaced request is rejected without an application_id, so every
    # namespace-capable v2 operation must document the query parameter — otherwise
    # generated clients cannot construct a valid namespaced call.
    for path, method, operation in api_operations(v2_schema):
        if "X-Namespace-Type" not in parameter_names(operation):
            continue
        query = {p["name"] for p in operation.get("parameters", []) if p.get("in") == "query"}
        assert "application_id" in query, (path, method)


def test_include_global_is_v2_read_only(v1_schema, v2_schema):
    assert not any("include_global" in parameter_names(op) for *_, op in api_operations(v1_schema))
    reads = [op for _path, method, op in api_operations(v2_schema) if method == "get"]
    writes = [op for _path, method, op in api_operations(v2_schema) if method != "get"]
    assert reads and all("include_global" in parameter_names(op) for op in reads)
    assert not any("include_global" in parameter_names(op) for op in writes)


def test_namespace_identity_is_documented_on_v2_responses_only(v1_schema, v2_schema):
    response_schemas = {
        "Assignment",
        "AuditLog",
        "ResourceTag",
        "Tag",
        "TagAlias",
        "TagResource",
        "Vocabulary",
    }
    for name in response_schemas:
        v1_properties = v1_schema["components"]["schemas"][name]["properties"]
        v2_properties = v2_schema["components"]["schemas"][name]["properties"]
        assert "namespace_type" not in v1_properties, name
        assert "namespace_id" not in v1_properties, name
        assert "namespace_type" in v2_properties, name
        assert "namespace_id" in v2_properties, name


def test_tag_response_scope_fields_remain_required_and_bounded(v1_schema, v2_schema):
    # These response-only serializers always emit their nullable scope identity.
    # Keep generated clients from treating the fields as absent or unbounded.
    for name in ("Tag", "TagAlias", "Vocabulary"):
        v1_component = v1_schema["components"]["schemas"][name]
        v2_component = v2_schema["components"]["schemas"][name]

        assert "application_id" in v1_component["required"], name
        assert {"application_id", "namespace_type", "namespace_id"} <= set(
            v2_component["required"]
        ), name

        assert v1_component["properties"]["application_id"]["maxLength"] == 100, name
        for field in ("application_id", "namespace_type", "namespace_id"):
            assert v2_component["properties"][field]["maxLength"] == 100, (name, field)


def test_rollback_503_is_documented_on_v2_operations_only(v1_schema, v2_schema):
    # NAMESPACE_V2_API_ENABLED=false makes namespaced v2 operations return
    # 503 namespace_api_disabled; that public rollback contract is documented on
    # every namespaced v2 operation and never on v1.
    v2_ops = list(api_operations(v2_schema))
    assert v2_ops and all("503" in op["responses"] for *_, op in v2_ops)
    assert not any("503" in op["responses"] for *_, op in api_operations(v1_schema))

    schema_ref = v2_ops[0][2]["responses"]["503"]["content"]["application/json"]["schema"]["$ref"]
    assert schema_ref == "#/components/schemas/ErrorResponse"
    assert "ErrorResponse" in v2_schema["components"]["schemas"]
    # v1 also registers ErrorResponse now — for the 409 scope_immutable PATCH contract
    # (NS-1), not the 503. The 503 above stays v2-only.
    assert "ErrorResponse" in v1_schema["components"]["schemas"]


def test_scope_immutable_409_is_documented_on_detail_patch_both_versions(v1_schema, v2_schema):
    # NS-1: a scope-changing PATCH returns 409 scope_immutable. That contract is on
    # both API versions (application_id is writable on v1 too), documented on every
    # detail PATCH and referencing the shared ErrorResponse envelope.
    for schema in (v1_schema, v2_schema):
        patch_ops = [op for _, method, op in api_operations(schema) if method == "patch"]
        assert patch_ops
        for op in patch_ops:
            assert "409" in op["responses"], op.get("operationId")
            ref = op["responses"]["409"]["content"]["application/json"]["schema"]["$ref"]
            assert ref == "#/components/schemas/ErrorResponse"
        # Non-PATCH operations do not carry the scope_immutable 409.
        get_ops = [op for _, method, op in api_operations(schema) if method == "get"]
        assert all("409" not in op["responses"] for op in get_ops)


def test_shared_row_write_rule_is_documented_on_both_versions(v1_schema, v2_schema):
    """The tenant-wide grant rule reads the same on every taxonomy write, in text only.

    No operation lists its 400s, and adding one would be an additive contract change.
    """

    for version, schema in (("v1", v1_schema), ("v2", v2_schema)):
        for collection, detail in (
            ("tags", "tags/{tag_id}"),
            ("tag-aliases", "tag-aliases/{alias_id}"),
            ("vocabularies", "vocabularies/{vocabulary_id}"),
        ):
            for path, method in ((collection, "post"), (detail, "patch"), (detail, "delete")):
                operation = schema["paths"][f"/api/{version}/{path}"][method]
                assert "requires a tenant-wide grant" in operation["description"]
                assert "400" not in operation["responses"]


@pytest.mark.parametrize("version", ["v1", "v2"])
def test_operation_ids_are_unique(version):
    schema = generate(version)
    ids = [op["operationId"] for *_, op in operations(schema) if "operationId" in op]
    duplicates = [name for name, count in Counter(ids).items() if count > 1]
    assert duplicates == []


def test_both_contract_files_are_committed_and_versioned():
    v1 = yaml.safe_load(OPENAPI_V1.read_text())
    v2 = yaml.safe_load(OPENAPI_V2.read_text())
    # Schema version mirrors the package version for both; the URL contract major
    # (v1 vs v2) is carried by the path prefix, not info.version.
    assert v1["info"]["version"] == v2["info"]["version"]
    assert any(path.startswith("/api/v2/") for path in v2["paths"])
