"""Positive and negative cases for every rule."""

from __future__ import annotations

import copy

import pytest

from geojson_openapi_lint import all_rules, get_rule

from .conftest import fires, geojson_response, lint, make_document

BBOX_PARAM = {
    "name": "bbox",
    "in": "query",
    "schema": {"type": "array", "items": {"type": "number"}, "minItems": 4, "maxItems": 4},
}
LIMIT_PARAM = {"name": "limit", "in": "query", "schema": {"type": "integer", "maximum": 1000}}
CURSOR_PARAM = {"name": "cursor", "in": "query", "schema": {"type": "string"}}


def collection_op(parameters=None, responses=None, **extra) -> dict:
    operation = {
        "operationId": "listFeatures",
        "summary": "List features",
        "parameters": copy.deepcopy(
            parameters if parameters is not None else [BBOX_PARAM, LIMIT_PARAM, CURSOR_PARAM]
        ),
        "responses": copy.deepcopy(responses if responses is not None else geojson_response()),
    }
    operation.update(extra)
    return {"get": operation}


def collection_doc(**kwargs) -> dict:
    return make_document({"/v1/features": collection_op(**kwargs)})


# ---------------------------------------------------------------------------
# registry sanity
# ---------------------------------------------------------------------------
def test_sixteen_rules_are_registered():
    assert len(all_rules()) == 16


def test_rule_ids_are_contiguous_and_stable():
    assert [rule.id for rule in all_rules()] == [f"GEO{n:03d}" for n in range(1, 17)]


@pytest.mark.parametrize("rule", all_rules(), ids=lambda r: r.id)
def test_every_rule_has_documentation_metadata(rule):
    assert rule.name and rule.summary and rule.description
    assert rule.docs_url.startswith("https://www.geospatial-api.com/")
    assert rule.docs_url.endswith("/")


def test_get_rule_is_case_insensitive():
    assert get_rule("geo001") is get_rule("GEO001")
    assert get_rule("GEO999") is None


# ---------------------------------------------------------------------------
# GEO001 -- pagination
# ---------------------------------------------------------------------------
def test_geo001_fires_without_pagination_parameters():
    assert fires(collection_doc(parameters=[BBOX_PARAM]), "GEO001")


def test_geo001_quiet_with_cursor_and_limit():
    assert not fires(collection_doc(), "GEO001")


def test_geo001_ignores_single_item_endpoints():
    doc = make_document(
        {
            "/v1/features/{featureId}": {
                "get": {
                    "operationId": "getFeature",
                    "responses": geojson_response("#/components/schemas/Feature"),
                }
            }
        }
    )
    assert not fires(doc, "GEO001")


# ---------------------------------------------------------------------------
# GEO002 -- unbounded responses
# ---------------------------------------------------------------------------
def test_geo002_fires_when_limit_has_no_maximum():
    params = [BBOX_PARAM, {"name": "limit", "in": "query", "schema": {"type": "integer"}}]
    assert fires(collection_doc(parameters=params), "GEO002")


def test_geo002_quiet_when_limit_is_capped():
    assert not fires(collection_doc(), "GEO002")


def test_geo002_quiet_when_response_declares_max_items():
    schemas = {
        "FeatureCollection": {
            "type": "object",
            "properties": {
                "type": {"type": "string", "enum": ["FeatureCollection"]},
                "features": {"type": "array", "maxItems": 500, "items": {"type": "object"}},
            },
        }
    }
    doc = make_document(
        {"/v1/features": collection_op(parameters=[BBOX_PARAM, CURSOR_PARAM])}, schemas
    )
    assert not fires(doc, "GEO002")


# ---------------------------------------------------------------------------
# GEO003 -- bbox filter
# ---------------------------------------------------------------------------
def test_geo003_fires_without_bbox_parameter():
    assert fires(collection_doc(parameters=[LIMIT_PARAM, CURSOR_PARAM]), "GEO003")


def test_geo003_quiet_with_bbox_parameter():
    assert not fires(collection_doc(), "GEO003")


def test_geo003_skips_nearest_neighbour_endpoints():
    doc = make_document(
        {"/v1/features/nearest": collection_op(parameters=[LIMIT_PARAM], operationId="nearest")}
    )
    assert not fires(doc, "GEO003")


# ---------------------------------------------------------------------------
# GEO004 -- axis order
# ---------------------------------------------------------------------------
def test_geo004_fires_on_lat_lng_prose():
    doc = collection_doc()
    doc["paths"]["/v1/features"]["get"]["description"] = (
        "Positions are returned as latitude, longitude pairs."
    )
    assert fires(doc, "GEO004")


def test_geo004_fires_on_latlng_parameter_name():
    params = [{"name": "latlng", "in": "query", "schema": {"type": "string"}}, BBOX_PARAM]
    assert fires(collection_doc(parameters=params), "GEO004")


def test_geo004_fires_on_swapped_example_position():
    schemas = {
        "Position": {
            "type": "array",
            "items": {"type": "number"},
            "minItems": 2,
            "maxItems": 3,
            "example": [51.5074, -122.4194],
        }
    }
    assert fires(make_document({}, schemas), "GEO004")


def test_geo004_quiet_on_correct_example_position():
    schemas = {
        "Position": {
            "type": "array",
            "items": {"type": "number"},
            "minItems": 2,
            "maxItems": 3,
            "example": [-0.1276, 51.5074],
        }
    }
    assert not fires(make_document({}, schemas), "GEO004")


def test_geo004_quiet_on_lng_lat_prose():
    doc = collection_doc()
    doc["paths"]["/v1/features"]["get"]["description"] = "Positions are longitude, latitude pairs."
    assert not fires(doc, "GEO004")


# ---------------------------------------------------------------------------
# GEO005 -- CRS
# ---------------------------------------------------------------------------
def test_geo005_fires_when_no_crs_is_documented():
    assert fires(make_document({}, description="Serves features."), "GEO005")


def test_geo005_fires_on_non_wgs84_epsg_code():
    doc = make_document({}, description="Geometry is stored in EPSG:27700.")
    findings = lint(doc, only="GEO005")
    assert findings and "27700" in findings[0].message


def test_geo005_quiet_when_wgs84_is_declared():
    assert not fires(make_document({}), "GEO005")


def test_geo005_quiet_without_any_geometry():
    doc = make_document({}, description="No geometry here.", include_default_schemas=False)
    assert not fires(doc, "GEO005")


# ---------------------------------------------------------------------------
# GEO006 -- bare object geometry
# ---------------------------------------------------------------------------
def test_geo006_fires_on_bare_geometry_object():
    doc = make_document({}, {"Geometry": {"type": "object", "description": "Any geometry."}})
    assert fires(doc, "GEO006")


def test_geo006_quiet_on_structured_geometry():
    schemas = {
        "Geometry": {
            "oneOf": [
                {"$ref": "#/components/schemas/Feature"},
                {"$ref": "#/components/schemas/Position"},
            ]
        }
    }
    assert not fires(make_document({}, schemas), "GEO006")


def test_geo006_fires_on_inline_empty_geojson_response_schema():
    doc = make_document(
        {
            "/v1/features": collection_op(
                responses={
                    "200": {
                        "description": "ok",
                        "content": {"application/geo+json": {"schema": {"type": "object"}}},
                    }
                }
            )
        }
    )
    assert fires(doc, "GEO006")


def test_geo006_ignores_non_spatial_schemas():
    assert not fires(make_document({}, {"Pagination": {"type": "object"}}), "GEO006")


# ---------------------------------------------------------------------------
# GEO007 -- position bounds
# ---------------------------------------------------------------------------
def test_geo007_fires_on_unbounded_position():
    doc = make_document({}, {"Position": {"type": "array", "items": {"type": "number"}}})
    assert fires(doc, "GEO007")


def test_geo007_quiet_on_bounded_position():
    assert not fires(make_document({}), "GEO007")


def test_geo007_reports_which_bound_is_missing():
    doc = make_document(
        {}, {"Position": {"type": "array", "items": {"type": "number"}, "minItems": 2}}
    )
    findings = lint(doc, only="GEO007")
    assert findings and "maxItems" in findings[0].message and "minItems" not in findings[0].message


# ---------------------------------------------------------------------------
# GEO008 -- stringly typed coordinates
# ---------------------------------------------------------------------------
def test_geo008_fires_on_string_coordinates():
    schemas = {
        "PointGeometry": {
            "type": "object",
            "properties": {"coordinates": {"type": "string"}},
        }
    }
    assert fires(make_document({}, schemas), "GEO008")


def test_geo008_fires_on_array_of_strings():
    schemas = {
        "PointGeometry": {
            "type": "object",
            "properties": {
                "coordinates": {"type": "array", "items": {"type": "string"}},
            },
        }
    }
    assert fires(make_document({}, schemas), "GEO008")


def test_geo008_quiet_on_numeric_coordinates():
    assert not fires(make_document({}), "GEO008")


# ---------------------------------------------------------------------------
# GEO009 -- KNN bounds
# ---------------------------------------------------------------------------
def nearest_doc(parameters) -> dict:
    return make_document(
        {
            "/v1/features/nearest": {
                "get": {
                    "operationId": "nearestFeatures",
                    "summary": "Nearest features",
                    "parameters": copy.deepcopy(parameters),
                    "responses": geojson_response(),
                }
            }
        }
    )


def test_geo009_fires_without_radius_or_cap():
    assert fires(nearest_doc([{"name": "lng", "in": "query", "schema": {"type": "number"}}]),
                 "GEO009")


def test_geo009_fires_with_cap_but_no_radius():
    assert fires(nearest_doc([LIMIT_PARAM]), "GEO009")


def test_geo009_quiet_with_bounded_radius_and_cap():
    params = [
        LIMIT_PARAM,
        {"name": "radius", "in": "query", "schema": {"type": "number", "maximum": 25000}},
    ]
    assert not fires(nearest_doc(params), "GEO009")


def test_geo009_ignores_ordinary_endpoints():
    assert not fires(collection_doc(), "GEO009")


# ---------------------------------------------------------------------------
# GEO010 / GEO011 -- tiles, caching and rate limiting
# ---------------------------------------------------------------------------
def tile_doc(responses) -> dict:
    return make_document(
        {
            "/v1/tiles/{z}/{x}/{y}.mvt": {
                "get": {"operationId": "getTile", "responses": copy.deepcopy(responses)}
            }
        }
    )


def test_geo010_fires_without_cache_headers():
    assert fires(tile_doc({"200": {"description": "a tile"}}), "GEO010")


def test_geo010_quiet_with_cache_control_header():
    responses = {
        "200": {
            "description": "a tile",
            "headers": {"Cache-Control": {"schema": {"type": "string"}}},
        }
    }
    assert not fires(tile_doc(responses), "GEO010")


def test_geo010_quiet_when_ttl_is_documented_in_prose():
    doc = tile_doc({"200": {"description": "Cached at the edge for 24 hours (max-age=86400)."}})
    assert not fires(doc, "GEO010")


def test_geo011_fires_on_tile_endpoint_without_rate_limiting():
    assert fires(tile_doc({"200": {"description": "a tile"}}), "GEO011")


def test_geo011_quiet_with_429_response():
    responses = {"200": {"description": "a tile"}, "429": {"description": "slow down"}}
    assert not fires(tile_doc(responses), "GEO011")


def test_geo011_quiet_with_ratelimit_headers():
    responses = {
        "200": {
            "description": "a tile",
            "headers": {"RateLimit-Limit": {"schema": {"type": "integer"}}},
        }
    }
    assert not fires(tile_doc(responses), "GEO011")


def test_geo011_ignores_cheap_endpoints():
    assert not fires(collection_doc(), "GEO011")


# ---------------------------------------------------------------------------
# GEO012 -- versioning
# ---------------------------------------------------------------------------
def test_geo012_fires_without_any_version():
    doc = make_document({"/features": collection_op()})
    assert fires(doc, "GEO012")


def test_geo012_quiet_with_versioned_path():
    assert not fires(collection_doc(), "GEO012")


def test_geo012_quiet_with_versioned_server_url():
    doc = make_document({"/features": collection_op()}, servers=[{"url": "https://x.test/v2"}])
    assert not fires(doc, "GEO012")


def test_geo012_quiet_with_versioned_media_type():
    responses = {
        "200": {
            "description": "ok",
            "content": {
                "application/vnd.example.v2+json": {
                    "schema": {"$ref": "#/components/schemas/FeatureCollection"}
                }
            },
        }
    }
    doc = make_document({"/features": collection_op(responses=responses)})
    assert not fires(doc, "GEO012")


# ---------------------------------------------------------------------------
# GEO013 -- bulk ingest
# ---------------------------------------------------------------------------
def bulk_doc(responses) -> dict:
    return make_document(
        {
            "/v1/features/bulk": {
                "post": {
                    "operationId": "bulkImport",
                    "summary": "Import features",
                    "responses": copy.deepcopy(responses),
                }
            }
        }
    )


def test_geo013_fires_on_synchronous_bulk_import():
    assert fires(bulk_doc({"200": {"description": "imported"}}), "GEO013")


def test_geo013_quiet_with_202_accepted():
    assert not fires(bulk_doc({"202": {"description": "queued"}}), "GEO013")


def test_geo013_quiet_with_location_header():
    responses = {
        "200": {"description": "ok", "headers": {"Location": {"schema": {"type": "string"}}}}
    }
    assert not fires(bulk_doc(responses), "GEO013")


def test_geo013_ignores_non_bulk_posts():
    doc = make_document(
        {"/v1/features": {"post": {"operationId": "create", "responses": {"201": {"description": "ok"}}}}}
    )
    assert not fires(doc, "GEO013")


# ---------------------------------------------------------------------------
# GEO014 -- serialization negotiation
# ---------------------------------------------------------------------------
def test_geo014_fires_on_plain_json_feature_collection():
    doc = collection_doc(responses=geojson_response(media_type="application/json"))
    assert fires(doc, "GEO014")


def test_geo014_quiet_with_geojson_media_type():
    assert not fires(collection_doc(), "GEO014")


def test_geo014_quiet_with_geoparquet_media_type():
    doc = collection_doc(responses=geojson_response(media_type="application/vnd.apache.parquet"))
    assert not fires(doc, "GEO014")


# ---------------------------------------------------------------------------
# GEO015 -- bbox typing
# ---------------------------------------------------------------------------
def test_geo015_fires_on_bare_string_bbox():
    params = [{"name": "bbox", "in": "query", "schema": {"type": "string"}}, LIMIT_PARAM]
    assert fires(collection_doc(parameters=params), "GEO015")


def test_geo015_quiet_on_array_bbox():
    assert not fires(collection_doc(), "GEO015")


def test_geo015_quiet_when_pattern_is_declared():
    params = [
        {"name": "bbox", "in": "query", "schema": {"type": "string", "pattern": "^-?\\d+(\\.\\d+)?(,-?\\d+(\\.\\d+)?){3}$"}},
        LIMIT_PARAM,
    ]
    assert not fires(collection_doc(parameters=params), "GEO015")


# ---------------------------------------------------------------------------
# GEO016 -- coordinate bounds
# ---------------------------------------------------------------------------
def test_geo016_fires_on_unbounded_lat_lon_properties():
    schemas = {
        "Centroid": {
            "type": "object",
            "properties": {"lat": {"type": "number"}, "lon": {"type": "number"}},
        }
    }
    findings = lint(make_document({}, schemas), only="GEO016")
    assert len(findings) == 2


def test_geo016_quiet_on_bounded_properties():
    schemas = {
        "Centroid": {
            "type": "object",
            "properties": {
                "lat": {"type": "number", "minimum": -90, "maximum": 90},
                "lon": {"type": "number", "minimum": -180, "maximum": 180},
            },
        }
    }
    assert not fires(make_document({}, schemas), "GEO016")


def test_geo016_fires_on_unbounded_query_parameters():
    params = [{"name": "lng", "in": "query", "schema": {"type": "number"}}, BBOX_PARAM]
    assert fires(collection_doc(parameters=params), "GEO016")


def test_geo016_ignores_tile_coordinates():
    doc = make_document(
        {
            "/v1/tiles/{z}/{x}/{y}.mvt": {
                "get": {
                    "operationId": "getTile",
                    "parameters": [
                        {"name": "x", "in": "path", "required": True, "schema": {"type": "integer"}},
                        {"name": "y", "in": "path", "required": True, "schema": {"type": "integer"}},
                    ],
                    "responses": {"200": {"description": "a tile"}},
                }
            }
        }
    )
    assert not fires(doc, "GEO016")


def test_geo016_ignores_ambiguous_x_outside_spatial_context():
    schemas = {"Widget": {"type": "object", "properties": {"x": {"type": "number"}}}}
    assert not fires(make_document({}, schemas), "GEO016")
