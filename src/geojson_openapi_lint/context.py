"""The lint context: the view of a spec that rules are written against."""

from __future__ import annotations

import re
from collections.abc import Iterator
from dataclasses import dataclass, field
from typing import Any

from .spec import Spec

HTTP_METHODS = ("get", "put", "post", "delete", "options", "head", "patch", "trace")

#: Extension used to suppress rules inline, e.g. ``x-geolint-ignore: [GEO003]``.
IGNORE_EXTENSION = "x-geolint-ignore"

PAGINATION_PARAM_NAMES = {
    "limit",
    "offset",
    "page",
    "page_size",
    "pagesize",
    "per_page",
    "perpage",
    "cursor",
    "next",
    "next_token",
    "nexttoken",
    "page_token",
    "pagetoken",
    "start_index",
    "startindex",
    "after",
    "before",
    "count",
}

LIMIT_PARAM_NAMES = {"limit", "page_size", "pagesize", "per_page", "perpage", "count", "k", "n"}

BBOX_PARAM_NAMES = {"bbox", "bounds", "extent", "envelope", "bbox_crs", "in_bbox"}

RADIUS_PARAM_NAMES = {
    "radius",
    "distance",
    "max_distance",
    "maxdistance",
    "within",
    "buffer",
    "radius_m",
    "distance_m",
}

FEATURE_WORDS = re.compile(
    r"(features?|collections?|geometr(?:y|ies)|parcels?|places?|points?of"
    r"interest|pois?|assets?|stops?|sites?|zones?|regions?|areas?|"
    r"boundar(?:y|ies)|geofences?)",
    re.IGNORECASE,
)

TILE_PATTERN = re.compile(r"(\{z\}|\{x\}|\{y\}|/tiles?/|\bmvt\b|\bpbf\b|\bxyz\b)", re.IGNORECASE)

KNN_PATTERN = re.compile(r"(nearest|nearby|knn|closest|proximit|within-?distance)", re.IGNORECASE)

BULK_PATTERN = re.compile(r"(bulk|batch|import|ingest|upload|load)", re.IGNORECASE)

GEOFENCE_PATTERN = re.compile(
    r"(geo-?fence|intersects?|isochrone|isoline|heat-?map|cluster(?:ing)?|viewport)",
    re.IGNORECASE,
)

VERSION_IN_PATH = re.compile(r"/v\d+(?:[./]|$)", re.IGNORECASE)
VERSION_IN_MEDIA_TYPE = re.compile(r"(version=|\.v\d+\+|;\s*v=\d)", re.IGNORECASE)

GEOJSON_TYPE_NAMES = {
    "point",
    "multipoint",
    "linestring",
    "multilinestring",
    "polygon",
    "multipolygon",
    "geometrycollection",
    "feature",
    "featurecollection",
}

GEO_SCHEMA_NAME = re.compile(
    r"(geojson|geometry|feature|position|coordinate|point|polygon|linestring|bbox|envelope)",
    re.IGNORECASE,
)

GEOJSON_MEDIA_TYPES = ("application/geo+json", "application/vnd.geo+json")
GEOPARQUET_MEDIA_TYPES = (
    "application/vnd.apache.parquet",
    "application/parquet",
    "application/x-parquet",
    "application/vnd.geoparquet",
    "application/geoparquet",
)


@dataclass
class Operation:
    """One HTTP operation, with path-level parameters already merged in."""

    ctx: LintContext
    path: str
    method: str
    raw: dict
    path_item: dict

    @property
    def location(self) -> str:
        return f"paths.{self.path}.{self.method}"

    @property
    def operation_id(self) -> str:
        value = self.raw.get("operationId")
        return value if isinstance(value, str) else ""

    @property
    def summary_text(self) -> str:
        parts = [
            self.path,
            self.operation_id,
            str(self.raw.get("summary") or ""),
            str(self.raw.get("description") or ""),
        ]
        tags = self.raw.get("tags")
        if isinstance(tags, list):
            parts.extend(str(t) for t in tags)
        return " ".join(parts)

    # -- parameters ----------------------------------------------------
    @property
    def parameters(self) -> list[tuple[str, dict]]:
        """``(location, parameter)`` pairs, path-level parameters first."""
        result: list[tuple[str, dict]] = []
        for source, base in (
            (self.path_item.get("parameters"), f"paths.{self.path}.parameters"),
            (self.raw.get("parameters"), f"{self.location}.parameters"),
        ):
            if not isinstance(source, list):
                continue
            for index, param in enumerate(source):
                resolved = self.ctx.spec.deref(param)
                if isinstance(resolved, dict):
                    result.append((f"{base}[{index}]", resolved))
        return result

    def parameter_names(self) -> set[str]:
        return {
            str(param.get("name", "")).lower() for _, param in self.parameters if param.get("name")
        }

    def find_parameter(self, names: set[str]) -> tuple[str, dict] | None:
        for location, param in self.parameters:
            if str(param.get("name", "")).lower() in names:
                return location, param
        return None

    # -- responses -----------------------------------------------------
    @property
    def responses(self) -> dict:
        responses = self.raw.get("responses")
        return responses if isinstance(responses, dict) else {}

    def success_responses(self) -> Iterator[tuple[str, str, dict]]:
        """Yield ``(location, status, response)`` for 2xx (and ``default``) responses."""
        for status, response in self.responses.items():
            text = str(status)
            if not (text.startswith("2") or text == "default"):
                continue
            resolved = self.ctx.spec.deref(response)
            if isinstance(resolved, dict):
                yield f"{self.location}.responses.{text}", text, resolved

    def success_content(self) -> Iterator[tuple[str, str, str, dict]]:
        """Yield ``(location, status, media_type, media_object)``."""
        for location, status, response in self.success_responses():
            content = response.get("content")
            if not isinstance(content, dict):
                continue
            for media_type, media in content.items():
                if isinstance(media, dict):
                    yield (
                        f"{location}.content.{media_type}",
                        status,
                        str(media_type),
                        media,
                    )

    def request_content(self) -> Iterator[tuple[str, str, dict]]:
        body = self.ctx.spec.deref(self.raw.get("requestBody"))
        if not isinstance(body, dict):
            return
        content = body.get("content")
        if not isinstance(content, dict):
            return
        for media_type, media in content.items():
            if isinstance(media, dict):
                yield (
                    f"{self.location}.requestBody.content.{media_type}",
                    str(media_type),
                    media,
                )

    # -- classification -------------------------------------------------
    def is_collection_get(self) -> bool:
        """A read operation that returns a list of things (not a single item)."""
        if self.method != "get":
            return False
        if self.path.rstrip("/").endswith("}"):
            return False
        if self.is_tile_endpoint():
            return False
        return self.returns_collection() or bool(FEATURE_WORDS.search(self.path))

    def returns_collection(self) -> bool:
        for _, _, _, media in self.success_content():
            schema = self.ctx.spec.deref(media.get("schema"))
            if self.ctx.schema_is_collection(schema):
                return True
        return False

    def is_feature_collection_endpoint(self) -> bool:
        if self.method != "get":
            return False
        if self.is_tile_endpoint():
            return False
        for _, _, media_type, media in self.success_content():
            schema = self.ctx.spec.deref(media.get("schema"))
            if self.ctx.schema_is_geojson_collection(schema):
                return True
            if media_type.lower() in GEOJSON_MEDIA_TYPES and self.ctx.schema_is_collection(schema):
                return True
        return False

    def is_tile_endpoint(self) -> bool:
        return bool(TILE_PATTERN.search(self.path)) or bool(
            TILE_PATTERN.search(self.operation_id)
        )

    def is_knn_endpoint(self) -> bool:
        return bool(KNN_PATTERN.search(self.summary_text)) or bool(
            self.parameter_names() & {"knn", "nearest", "k"}
        )

    def is_bulk_ingest(self) -> bool:
        if self.method not in {"post", "put", "patch"}:
            return False
        return bool(BULK_PATTERN.search(self.path)) or bool(
            BULK_PATTERN.search(self.operation_id)
        )

    def is_expensive_spatial(self) -> bool:
        return (
            self.is_tile_endpoint()
            or self.is_knn_endpoint()
            or bool(GEOFENCE_PATTERN.search(self.summary_text))
        )


@dataclass
class LintContext:
    """Everything a rule needs: the spec, plus cached derived views."""

    spec: Spec
    _operations: list[Operation] | None = field(default=None, repr=False)
    _collection_cache: dict[int, bool] = field(default_factory=dict, repr=False)

    # -- operations ------------------------------------------------------
    def operations(self) -> list[Operation]:
        if self._operations is None:
            ops: list[Operation] = []
            for path, path_item in self.spec.paths.items():
                resolved_item = self.spec.deref(path_item)
                if not isinstance(resolved_item, dict):
                    continue
                for method in HTTP_METHODS:
                    raw = resolved_item.get(method)
                    if isinstance(raw, dict):
                        ops.append(
                            Operation(
                                ctx=self,
                                path=str(path),
                                method=method,
                                raw=raw,
                                path_item=resolved_item,
                            )
                        )
            self._operations = ops
        return self._operations

    # -- schemas ---------------------------------------------------------
    def iter_schemas(self) -> Iterator[tuple[str, dict]]:
        """Yield ``(location, schema)`` for every reachable schema object.

        ``components/schemas`` entries are walked once at their canonical
        location; inline ``$ref``s to them are not followed again, so a finding
        is reported exactly once per definition.
        """
        seen: set[int] = set()

        def walk(location: str, node: Any) -> Iterator[tuple[str, dict]]:
            if not isinstance(node, dict):
                return
            if "$ref" in node:
                return
            if id(node) in seen:
                return
            seen.add(id(node))
            yield location, node
            properties = node.get("properties")
            if isinstance(properties, dict):
                for name, child in properties.items():
                    yield from walk(f"{location}.properties.{name}", child)
            items = node.get("items")
            if isinstance(items, dict):
                yield from walk(f"{location}.items", items)
            elif isinstance(items, list):  # OpenAPI 3.1 tuple form
                for index, child in enumerate(items):
                    yield from walk(f"{location}.items[{index}]", child)
            prefix_items = node.get("prefixItems")
            if isinstance(prefix_items, list):
                for index, child in enumerate(prefix_items):
                    yield from walk(f"{location}.prefixItems[{index}]", child)
            extra = node.get("additionalProperties")
            if isinstance(extra, dict):
                yield from walk(f"{location}.additionalProperties", extra)
            for keyword in ("allOf", "anyOf", "oneOf"):
                branch = node.get(keyword)
                if isinstance(branch, list):
                    for index, child in enumerate(branch):
                        yield from walk(f"{location}.{keyword}[{index}]", child)
            not_schema = node.get("not")
            if isinstance(not_schema, dict):
                yield from walk(f"{location}.not", not_schema)

        for location, _name, schema in self.spec.iter_component_schemas():
            yield from walk(location, schema)

        for op in self.operations():
            for param_location, param in op.parameters:
                yield from walk(f"{param_location}.schema", param.get("schema"))
            for media_location, _media_type, media in op.request_content():
                yield from walk(f"{media_location}.schema", media.get("schema"))
            for media_location, _status, _media_type, media in op.success_content():
                yield from walk(f"{media_location}.schema", media.get("schema"))

    # -- schema classification -------------------------------------------
    def schema_is_collection(self, schema: Any) -> bool:
        """True when a schema represents a list-shaped payload."""
        schema = self.deref(schema)
        if not isinstance(schema, dict):
            return False
        if _type_includes(schema, "array"):
            return True
        properties = schema.get("properties")
        if isinstance(properties, dict):
            for key in ("features", "items", "results", "data", "records"):
                child = self.deref(properties.get(key))
                if isinstance(child, dict) and _type_includes(child, "array"):
                    return True
        for keyword in ("allOf", "anyOf", "oneOf"):
            branch = schema.get(keyword)
            if isinstance(branch, list) and any(self.schema_is_collection(c) for c in branch):
                return True
        return False

    def schema_is_geojson_collection(self, schema: Any) -> bool:
        schema = self.deref(schema)
        if not isinstance(schema, dict):
            return False
        if _const_or_enum_contains(schema, "FeatureCollection"):
            return True
        properties = schema.get("properties")
        if isinstance(properties, dict):
            if "features" in properties:
                return True
            type_prop = self.deref(properties.get("type"))
            if isinstance(type_prop, dict) and _const_or_enum_contains(
                type_prop, "FeatureCollection"
            ):
                return True
        for keyword in ("allOf", "anyOf", "oneOf"):
            branch = schema.get(keyword)
            if isinstance(branch, list) and any(
                self.schema_is_geojson_collection(c) for c in branch
            ):
                return True
        return False

    def schema_looks_geojson(self, schema: Any, name: str = "") -> bool:
        schema = self.deref(schema)
        if not isinstance(schema, dict):
            return False
        properties = schema.get("properties")
        if isinstance(properties, dict) and {"type", "coordinates"} <= set(properties):
            return True
        if isinstance(properties, dict) and "geometry" in properties:
            return True
        for key in ("title", "format"):
            value = schema.get(key)
            if isinstance(value, str) and value.replace("-", "").lower() in GEOJSON_TYPE_NAMES:
                return True
        if name and name.replace("-", "").replace("_", "").lower() in GEOJSON_TYPE_NAMES:
            return True
        return _const_or_enum_matches_geojson_type(schema)

    def deref(self, node: Any) -> Any:
        return self.spec.deref(node)

    # -- inline ignores ---------------------------------------------------
    def inline_ignores(self, *nodes: Any) -> set[str]:
        """Collect ``x-geolint-ignore`` rule ids from the given nodes."""
        ignored: set[str] = set()
        for node in nodes:
            if not isinstance(node, dict):
                continue
            value = node.get(IGNORE_EXTENSION)
            if isinstance(value, str):
                ignored.update(part.strip().upper() for part in value.split(","))
            elif isinstance(value, list):
                ignored.update(str(part).strip().upper() for part in value)
        return {i for i in ignored if i}

    # -- misc --------------------------------------------------------------
    def full_text(self) -> str:
        if self.spec.source_text:
            return self.spec.source_text
        return repr(self.spec.data)


def _type_list(schema: dict) -> list[str]:
    value = schema.get("type")
    if isinstance(value, str):
        return [value.lower()]
    if isinstance(value, list):
        return [str(v).lower() for v in value]
    return []


def _type_includes(schema: Any, wanted: str) -> bool:
    return isinstance(schema, dict) and wanted in _type_list(schema)


def _const_or_enum_contains(schema: dict, wanted: str) -> bool:
    const = schema.get("const")
    if isinstance(const, str) and const.lower() == wanted.lower():
        return True
    enum = schema.get("enum")
    if isinstance(enum, list):
        return any(isinstance(v, str) and v.lower() == wanted.lower() for v in enum)
    return False


def _const_or_enum_matches_geojson_type(schema: dict) -> bool:
    const = schema.get("const")
    if isinstance(const, str) and const.lower() in GEOJSON_TYPE_NAMES:
        return True
    enum = schema.get("enum")
    if isinstance(enum, list):
        return any(isinstance(v, str) and v.lower() in GEOJSON_TYPE_NAMES for v in enum)
    return False


def type_list(schema: dict) -> list[str]:
    """Public alias used by rules."""
    return _type_list(schema)


def type_includes(schema: Any, wanted: str) -> bool:
    """Public alias used by rules."""
    return _type_includes(schema, wanted)
