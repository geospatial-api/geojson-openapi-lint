"""Inline ``x-geolint-ignore`` suppression."""

from __future__ import annotations

from geojson_openapi_lint import Config, lint_spec
from geojson_openapi_lint.linter import collect_inline_ignores, openapi_path_of

from .conftest import geojson_response, make_document, make_spec, rule_ids


def document(**operation_extra) -> dict:
    return make_document(
        {
            "/features": {
                "get": {
                    "operationId": "listFeatures",
                    "responses": geojson_response(media_type="application/json"),
                    **operation_extra,
                }
            }
        },
        description="Serves features.",
    )


def run(doc, only=None):
    config = Config(select={only}) if only else Config()
    return rule_ids(lint_spec(make_spec(doc), config))


def test_operation_level_ignore_suppresses_the_rule():
    assert "GEO003" not in run(document(**{"x-geolint-ignore": ["GEO003"]}), only="GEO003")


def test_operation_level_ignore_leaves_other_rules_alone():
    assert "GEO001" in run(document(**{"x-geolint-ignore": ["GEO003"]}), only="GEO001")


def test_ignore_accepts_a_comma_separated_string():
    doc = document(**{"x-geolint-ignore": "GEO001, GEO003"})
    ids = run(doc)
    assert "GEO001" not in ids and "GEO003" not in ids


def test_ignore_is_case_insensitive():
    assert "GEO003" not in run(document(**{"x-geolint-ignore": ["geo003"]}), only="GEO003")


def test_document_level_ignore_applies_everywhere():
    doc = document()
    doc["x-geolint-ignore"] = ["GEO012"]
    assert "GEO012" not in run(doc)


def test_path_item_level_ignore_covers_all_operations():
    doc = document()
    doc["paths"]["/features"]["x-geolint-ignore"] = ["GEO001"]
    assert "GEO001" not in run(doc, only="GEO001")


def test_schema_level_ignore_is_scoped_to_that_schema():
    doc = make_document(
        {},
        {
            "Position": {
                "type": "array",
                "items": {"type": "number"},
                "x-geolint-ignore": ["GEO007"],
            },
            "Envelope": {"type": "array", "items": {"type": "number"}},
        },
    )
    ids = run(doc, only="GEO007")
    assert ids == ["GEO007"]  # only Envelope is reported


def test_parameter_level_ignore_is_scoped_to_that_parameter():
    doc = make_document(
        {
            "/v1/features": {
                "get": {
                    "operationId": "list",
                    "parameters": [
                        {
                            "name": "bbox",
                            "in": "query",
                            "schema": {"type": "string"},
                            "x-geolint-ignore": ["GEO015"],
                        }
                    ],
                    "responses": geojson_response(),
                }
            },
            "/v1/other": {
                "get": {
                    "operationId": "other",
                    "parameters": [
                        {"name": "bbox", "in": "query", "schema": {"type": "string"}}
                    ],
                    "responses": geojson_response(),
                }
            },
        }
    )
    findings = lint_spec(make_spec(doc), Config(select={"GEO015"}))
    assert len(findings) == 1
    assert findings[0].location.startswith("paths./v1/other")


def test_unrelated_ignore_ids_do_not_suppress():
    assert "GEO003" in run(document(**{"x-geolint-ignore": ["GEO999"]}), only="GEO003")


def test_collect_inline_ignores_reports_locations():
    doc = document(**{"x-geolint-ignore": ["GEO003"]})
    collected = collect_inline_ignores(make_spec(doc))
    assert ("paths./features.get", {"GEO003"}) in collected


def test_collect_inline_ignores_handles_documents_without_any():
    assert collect_inline_ignores(make_spec(document())) == []


def test_openapi_path_extraction():
    assert openapi_path_of("paths./v1/features.get") == "/v1/features"
    assert openapi_path_of("paths./tiles/{z}/{x}/{y}.mvt.get.responses.200") == (
        "/tiles/{z}/{x}/{y}.mvt"
    )
    assert openapi_path_of("paths./features.parameters[0]") == "/features"
    assert openapi_path_of("components.schemas.Position") is None
