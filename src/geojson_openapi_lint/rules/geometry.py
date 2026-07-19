"""Rules about the shape and bounds of geometry schemas."""

from __future__ import annotations

import re
from collections.abc import Iterator

from .. import docs
from ..context import GEO_SCHEMA_NAME, LintContext, type_includes, type_list
from ..model import Finding, Severity
from ._helpers import context_name, has_number, iter_descriptions, iter_examples, numeric_array
from ._registry import emit, rule

LATLNG_TEXT = re.compile(
    r"\blat(?:itude)?\s*(?:,|/|;|\s+then\s+|\s+and\s+)\s*(?:lon|lng|long|longitude)\b",
    re.IGNORECASE,
)
LATLNG_NAME = re.compile(r"^(lat[_-]?(lng|lon|long|longitude)|latlon)$", re.IGNORECASE)
POSITION_CONTEXT = re.compile(
    r"(position|coordinate|coordinates|point|bbox|bounds|envelope|extent|latlng)",
    re.IGNORECASE,
)
LON_NAMES = re.compile(r"^(lon|lng|long|longitude)$", re.IGNORECASE)
LAT_NAMES = re.compile(r"^(lat|latitude)$", re.IGNORECASE)
#: Bare `x`/`y` only count as coordinates inside an obviously spatial context.
AMBIGUOUS_AXES = {"x": ("longitude", -180, 180), "y": ("latitude", -90, 90)}


def _axis_for(name: str, location: str) -> tuple[str, int, int] | None:
    """Classify a field name as longitude or latitude, or return ``None``."""
    if LON_NAMES.match(name):
        return "longitude", -180, 180
    if LAT_NAMES.match(name):
        return "latitude", -90, 90
    ambiguous = AMBIGUOUS_AXES.get(name.lower())
    if ambiguous and POSITION_CONTEXT.search(location):
        return ambiguous
    return None


@rule(
    "GEO004",
    name="coordinate-order-looks-reversed",
    summary="Coordinates look like lat/lng instead of GeoJSON lng/lat",
    description=(
        "RFC 7946 fixes the axis order at longitude, latitude, elevation. Something in "
        "this document -- an example value, a parameter name, or prose -- announces the "
        "opposite order. Reversed axes are the single most common GeoJSON bug: nothing "
        "errors, the data just lands in the wrong hemisphere."
    ),
    severity=Severity.ERROR,
    docs_url=docs.GEOMETRY_VALIDATION,
)
def coordinate_order_reversed(ctx: LintContext) -> Iterator[Finding]:
    for location, text in iter_descriptions(ctx):
        if LATLNG_TEXT.search(text):
            yield emit(
                "GEO004",
                location,
                "Documentation describes coordinates in latitude, longitude order.",
                "GeoJSON positions are [longitude, latitude]. Reword the description, and "
                "make sure the implementation agrees with it.",
            )

    for op in ctx.operations():
        for location, param in op.parameters:
            name = str(param.get("name", ""))
            if LATLNG_NAME.match(name):
                yield emit(
                    "GEO004",
                    location,
                    f"Parameter `{name}` encodes latitude before longitude.",
                    "Either rename it to `lng_lat`/`lon_lat`, or split it into separate "
                    "`lng` and `lat` parameters to remove the ambiguity.",
                )

    for location, schema in ctx.iter_schemas():
        if not POSITION_CONTEXT.search(location):
            continue
        for example in iter_examples(schema):
            values = _first_position(example)
            if values is None:
                continue
            first, second = values[0], values[1]
            if abs(second) > 90 >= abs(first):
                yield emit(
                    "GEO004",
                    location,
                    f"Example position {values} has |second axis| > 90, which is only "
                    "valid for a longitude -- the axes appear to be swapped.",
                    "Rewrite the example as [longitude, latitude] and add a validator that "
                    "rejects out-of-range positions at the edge of the API.",
                )
                break


def _first_position(example) -> list[float] | None:
    """Find the first flat numeric pair inside an (possibly nested) example."""
    values = numeric_array(example)
    if values is not None:
        return values
    if isinstance(example, (list, tuple)):
        for item in example:
            found = _first_position(item)
            if found is not None:
                return found
    return None


@rule(
    "GEO006",
    name="geojson-schema-is-bare-object",
    summary="Geometry schema is an untyped object",
    description=(
        "A schema whose name or usage says 'geometry' resolves to a bare `type: object` "
        "with no properties and no composition keywords. Generated clients get `Any`, "
        "request validation is a no-op, and the API docs tell the reader nothing about "
        "what a valid geometry looks like."
    ),
    severity=Severity.ERROR,
    docs_url=docs.OPENAPI_SCHEMA_GENERATION,
)
def geojson_schema_is_bare_object(ctx: LintContext) -> Iterator[Finding]:
    for location, name, schema in ctx.spec.iter_component_schemas():
        if not GEO_SCHEMA_NAME.search(name):
            continue
        if _is_structured(schema):
            continue
        yield emit(
            "GEO006",
            location,
            f"Schema `{name}` is an unstructured object with no `type`/`coordinates` "
            "properties.",
            "Model the GeoJSON member explicitly: a `type` enum, a `coordinates` schema "
            "with bounded positions, and `required: [type, coordinates]`.",
        )

    for op in ctx.operations():
        for location, _status, media_type, media in op.success_content():
            if "geo+json" not in media_type.lower():
                continue
            raw = media.get("schema")
            if isinstance(raw, dict) and "$ref" in raw:
                continue
            schema = ctx.deref(raw)
            if not isinstance(schema, dict):
                continue
            if _is_structured(schema):
                continue
            yield emit(
                "GEO006",
                f"{location}.schema",
                f"`{media_type}` response on {op.method.upper()} {op.path} is typed as an "
                "unstructured object.",
                "Point the media type at a reusable FeatureCollection schema in "
                "`components/schemas` instead of an inline empty object.",
            )


def _is_structured(schema: dict) -> bool:
    if not isinstance(schema, dict):
        return False
    if "$ref" in schema:
        return True
    if any(schema.get(k) for k in ("allOf", "anyOf", "oneOf", "not", "enum", "const")):
        return True
    properties = schema.get("properties")
    if isinstance(properties, dict) and properties:
        return True
    types = type_list(schema)
    if types and "object" not in types:
        return True
    if isinstance(schema.get("items"), (dict, list)):
        return True
    extra = schema.get("additionalProperties")
    if isinstance(extra, dict) and extra:
        return True
    return bool(isinstance(schema.get("patternProperties"), dict) and schema["patternProperties"])


@rule(
    "GEO007",
    name="position-array-unbounded",
    summary="Position array declares no minItems/maxItems",
    description=(
        "A coordinate/position array has no length bounds, so `[]` and a 40-element array "
        "both validate. GeoJSON positions are 2 or 3 numbers; bounding boxes are 4 or 6. "
        "Declaring the bounds turns a class of malformed payload into a 422 at the edge."
    ),
    severity=Severity.WARNING,
    docs_url=docs.OPENAPI_SCHEMA_GENERATION,
)
def position_array_unbounded(ctx: LintContext) -> Iterator[Finding]:
    for location, schema in ctx.iter_schemas():
        if not type_includes(schema, "array"):
            continue
        name = context_name(location)
        if not (POSITION_CONTEXT.search(name) or POSITION_CONTEXT.search(location)):
            continue
        items = ctx.deref(schema.get("items"))
        if not (isinstance(items, dict) and (type_includes(items, "number") or
                                             type_includes(items, "integer"))):
            continue
        if has_number(schema, "minItems") and has_number(schema, "maxItems"):
            continue
        missing = [
            key for key in ("minItems", "maxItems") if not has_number(schema, key)
        ]
        yield emit(
            "GEO007",
            location,
            f"Position array `{name}` is missing {' and '.join(missing)}.",
            "Add `minItems: 2` and `maxItems: 3` for positions (4 or 6 for bounding "
            "boxes) so the array length is part of the contract.",
        )


@rule(
    "GEO008",
    name="coordinates-typed-as-string",
    summary="Geometry coordinates typed as a string",
    description=(
        "`coordinates` is declared as a string, which usually means the API is passing "
        "WKT or a comma-joined blob through a GeoJSON-shaped envelope. Consumers cannot "
        "parse it generically, and the schema no longer validates anything about the "
        "geometry."
    ),
    severity=Severity.ERROR,
    docs_url=docs.GEOMETRY_VALIDATION,
)
def coordinates_typed_as_string(ctx: LintContext) -> Iterator[Finding]:
    for location, schema in ctx.iter_schemas():
        name = context_name(location)
        if name.lower() not in {"coordinates", "coordinate", "position", "geometry"}:
            continue
        if type_includes(schema, "string"):
            yield emit(
                "GEO008",
                location,
                f"`{name}` is typed as a string rather than nested arrays of numbers.",
                "Type coordinates as arrays of numeric positions. If you really are "
                "carrying WKT/WKB, name the field accordingly and document the format.",
            )
            continue
        items = ctx.deref(schema.get("items"))
        if type_includes(schema, "array") and type_includes(items, "string"):
            yield emit(
                "GEO008",
                f"{location}.items",
                f"`{name}` is an array of strings rather than an array of numbers.",
                "Each position element must be a number; strings force clients to parse "
                "coordinates by hand.",
            )


@rule(
    "GEO016",
    name="coordinate-bounds-missing",
    summary="Longitude/latitude fields have no numeric bounds",
    description=(
        "Fields that clearly hold a longitude or latitude are declared without "
        "`minimum`/`maximum`. Bounds of [-180, 180] and [-90, 90] are free validation: "
        "they catch swapped axes, projected metres accidentally sent as degrees, and "
        "the classic 'null island' zero pair."
    ),
    severity=Severity.WARNING,
    docs_url=docs.GEOMETRY_VALIDATION,
)
def coordinate_bounds_missing(ctx: LintContext) -> Iterator[Finding]:
    for location, schema in ctx.iter_schemas():
        name = context_name(location)
        if not (type_includes(schema, "number") or type_includes(schema, "integer")):
            continue
        axis_info = _axis_for(name, location)
        if axis_info is None:
            continue
        axis, low, high = axis_info
        if has_number(schema, "minimum") and has_number(schema, "maximum"):
            continue
        yield emit(
            "GEO016",
            location,
            f"`{name}` holds a {axis} but declares no numeric bounds.",
            f"Add `minimum: {low}` and `maximum: {high}` so out-of-range values are "
            "rejected before they reach PostGIS.",
        )

    for op in ctx.operations():
        if op.is_tile_endpoint():
            # z/x/y on a tile route are tile indices, not degrees.
            continue
        for location, param in op.parameters:
            name = str(param.get("name", ""))
            schema = ctx.deref(param.get("schema"))
            if not isinstance(schema, dict):
                continue
            if not (type_includes(schema, "number") or type_includes(schema, "integer")):
                continue
            axis_info = _axis_for(name, location)
            if axis_info is None:
                continue
            axis, low, high = axis_info
            if has_number(schema, "minimum") and has_number(schema, "maximum"):
                continue
            yield emit(
                "GEO016",
                location,
                f"Parameter `{name}` on {op.method.upper()} {op.path} holds a {axis} but "
                "declares no numeric bounds.",
                f"Add `minimum: {low}` and `maximum: {high}` to the parameter schema.",
            )
