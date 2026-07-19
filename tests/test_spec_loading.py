"""Loading, parsing and ``$ref`` resolution."""

from __future__ import annotations

import json

import pytest
import yaml

from geojson_openapi_lint import Spec, SpecError, lint_spec
from geojson_openapi_lint.spec import parse_document

from .conftest import geojson_response, make_document

MINIMAL = make_document(
    {"/v1/features": {"get": {"operationId": "list", "responses": geojson_response()}}}
)


def test_loads_yaml_from_disk(tmp_path):
    path = tmp_path / "openapi.yaml"
    path.write_text(yaml.safe_dump(MINIMAL), encoding="utf-8")
    spec = Spec.from_file(path)
    assert spec.data["openapi"] == "3.0.3"
    assert spec.source_text


def test_loads_json_from_disk(tmp_path):
    path = tmp_path / "openapi.json"
    path.write_text(json.dumps(MINIMAL), encoding="utf-8")
    spec = Spec.from_file(path)
    assert spec.paths


def test_yaml_and_json_produce_identical_findings(tmp_path):
    yaml_path = tmp_path / "openapi.yaml"
    json_path = tmp_path / "openapi.json"
    yaml_path.write_text(yaml.safe_dump(MINIMAL), encoding="utf-8")
    json_path.write_text(json.dumps(MINIMAL), encoding="utf-8")
    from_yaml = [f.rule_id for f in lint_spec(Spec.from_file(yaml_path))]
    from_json = [f.rule_id for f in lint_spec(Spec.from_file(json_path))]
    assert from_yaml == from_json


def test_missing_file_raises_spec_error(tmp_path):
    with pytest.raises(SpecError):
        Spec.from_file(tmp_path / "nope.yaml")


def test_malformed_yaml_raises_spec_error(tmp_path):
    path = tmp_path / "openapi.yaml"
    path.write_text("openapi: 3.0.0\npaths:\n  - [unclosed\n", encoding="utf-8")
    with pytest.raises(SpecError):
        Spec.from_file(path)


def test_malformed_json_raises_spec_error(tmp_path):
    path = tmp_path / "openapi.json"
    path.write_text("{not json", encoding="utf-8")
    with pytest.raises(SpecError):
        Spec.from_file(path)


def test_non_openapi_document_is_rejected():
    with pytest.raises(SpecError):
        Spec.from_text("title: just a config file\n", "thing.yaml")


def test_swagger_2_is_rejected_with_a_clear_message():
    with pytest.raises(SpecError) as excinfo:
        Spec.from_text('{"swagger": "2.0", "paths": {}}', "legacy.json")
    assert "Swagger 2.0" in str(excinfo.value)


def test_scalar_top_level_is_rejected():
    with pytest.raises(SpecError):
        Spec.from_text("- 1\n- 2\n", "list.yaml")


def test_paths_must_be_a_mapping():
    with pytest.raises(SpecError):
        Spec.from_text('{"openapi": "3.0.0", "paths": []}', "bad.json")


def test_parse_document_accepts_yaml_flavoured_json():
    assert parse_document('{"a": 1}', "thing.yaml") == {"a": 1}


# ---------------------------------------------------------------------------
# $ref resolution
# ---------------------------------------------------------------------------
def test_resolves_component_schema_ref():
    spec = Spec(data=make_document({}), path="spec.yaml")
    resolved = spec.deref({"$ref": "#/components/schemas/Position"})
    assert resolved["type"] == "array"


def test_resolves_nested_ref_chain():
    document = make_document(
        {},
        {
            "Alias": {"$ref": "#/components/schemas/Inner"},
            "Inner": {"type": "string", "format": "uuid"},
        },
    )
    spec = Spec(data=document, path="spec.yaml")
    assert spec.deref({"$ref": "#/components/schemas/Alias"})["format"] == "uuid"


def test_ref_siblings_override_the_target():
    document = make_document({}, {"Inner": {"type": "string", "description": "base"}})
    spec = Spec(data=document, path="spec.yaml")
    merged = spec.deref({"$ref": "#/components/schemas/Inner", "description": "override"})
    assert merged == {"type": "string", "description": "override"}


def test_reference_cycles_do_not_recurse_forever():
    document = make_document(
        {}, {"A": {"$ref": "#/components/schemas/B"}, "B": {"$ref": "#/components/schemas/A"}}
    )
    spec = Spec(data=document, path="spec.yaml")
    assert spec.deref({"$ref": "#/components/schemas/A"}) == {}


def test_dangling_ref_resolves_to_empty():
    spec = Spec(data=make_document({}), path="spec.yaml")
    assert spec.deref({"$ref": "#/components/schemas/Nope"}) == {}


def test_external_refs_are_not_fetched():
    spec = Spec(data=make_document({}), path="spec.yaml")
    assert spec.resolve_ref("https://example.test/schema.json#/Point") is None


def test_pointer_escapes_are_decoded():
    document = make_document({"/v1/features": {"get": {"responses": {}}}})
    spec = Spec(data=document, path="spec.yaml")
    assert spec.resolve_ref("#/paths/~1v1~1features") == {"get": {"responses": {}}}


def test_refs_are_followed_through_parameters_and_responses():
    document = make_document(
        {
            "/v1/features": {
                "parameters": [{"$ref": "#/components/parameters/Bbox"}],
                "get": {"operationId": "list", "responses": {"$ref": "#/components/responses/FC"}},
            }
        }
    )
    document["components"]["parameters"] = {
        "Bbox": {"name": "bbox", "in": "query", "schema": {"type": "string"}}
    }
    document["components"]["responses"] = {"FC": {"200": {"description": "ok"}}}
    findings = [f.rule_id for f in lint_spec(Spec(data=document, path="spec.yaml"))]
    # The path-level $ref parameter is seen by the bbox typing rule.
    assert "GEO015" in findings


def test_line_lookup_is_best_effort():
    document = make_document(
        {"/v1/features": {"get": {"operationId": "list", "responses": geojson_response()}}}
    )
    spec = Spec(data=document, path="spec.yaml", source_text=yaml.safe_dump(document))
    line = spec.line_for("paths./v1/features.get")
    assert isinstance(line, int) and line >= 1


def test_line_lookup_returns_none_without_source_text():
    spec = Spec(data=make_document({}), path="spec.yaml")
    assert spec.line_for("paths") is None
