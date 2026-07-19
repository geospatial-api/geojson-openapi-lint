"""Rules about collection endpoints: paging, response caps and bbox filters."""

from __future__ import annotations

from collections.abc import Iterator

from .. import docs
from ..context import (
    BBOX_PARAM_NAMES,
    LIMIT_PARAM_NAMES,
    PAGINATION_PARAM_NAMES,
    LintContext,
    type_includes,
)
from ..model import Finding, Severity
from ._helpers import has_number, parameter_has_cap, schema_of
from ._registry import emit, rule


@rule(
    "GEO001",
    name="collection-endpoint-missing-pagination",
    summary="Collection endpoint exposes no pagination parameters",
    description=(
        "A GET operation that returns a list of features declares none of the usual "
        "paging controls (limit/offset, page, cursor, next token). Spatial result sets "
        "are notoriously bursty -- a viewport that happens to cover a dense city can "
        "return six orders of magnitude more rows than the one next to it -- so an "
        "unpaged collection endpoint is a latent outage."
    ),
    severity=Severity.WARNING,
    docs_url=docs.PAGINATION,
)
def collection_missing_pagination(ctx: LintContext) -> Iterator[Finding]:
    for op in ctx.operations():
        if not op.is_collection_get():
            continue
        if op.parameter_names() & PAGINATION_PARAM_NAMES:
            continue
        yield emit(
            "GEO001",
            op.location,
            f"{op.method.upper()} {op.path} returns a collection but declares no "
            "pagination parameters.",
            "Add a keyset/cursor parameter (e.g. `cursor` plus `limit`) rather than "
            "offset paging, which degrades badly on large spatial tables.",
        )


@rule(
    "GEO002",
    name="unbounded-feature-response",
    summary="Collection response has no hard upper bound",
    description=(
        "Neither the `limit`-style parameter nor the response array declares a ceiling "
        "(`maximum` on the parameter, `maxItems` on the array). Without a server-side "
        "cap a single request can pin a database connection for minutes and materialise "
        "a multi-hundred-megabyte GeoJSON body in memory."
    ),
    severity=Severity.WARNING,
    docs_url=docs.PAGINATION,
)
def unbounded_feature_response(ctx: LintContext) -> Iterator[Finding]:
    for op in ctx.operations():
        if not op.is_collection_get():
            continue
        if _has_limit_cap(ctx, op) or _has_max_items(ctx, op):
            continue
        yield emit(
            "GEO002",
            op.location,
            f"{op.method.upper()} {op.path} does not bound the number of features "
            "a single response can contain.",
            "Give the limit parameter a `maximum` (and a sane `default`), or declare "
            "`maxItems` on the features array, so clients cannot ask for everything.",
        )


def _has_limit_cap(ctx: LintContext, op) -> bool:
    for _location, param in op.parameters:
        if str(param.get("name", "")).lower() in LIMIT_PARAM_NAMES and parameter_has_cap(
            ctx, param
        ):
            return True
    return False


def _has_max_items(ctx: LintContext, op) -> bool:
    for _location, _status, _media_type, media in op.success_content():
        schema = ctx.deref(media.get("schema"))
        if _schema_declares_max_items(ctx, schema, depth=0):
            return True
    return False


def _schema_declares_max_items(ctx: LintContext, schema, depth: int) -> bool:
    if depth > 4 or not isinstance(schema, dict):
        return False
    if type_includes(schema, "array") and has_number(schema, "maxItems"):
        return True
    properties = schema.get("properties")
    if isinstance(properties, dict):
        for child in properties.values():
            if _schema_declares_max_items(ctx, ctx.deref(child), depth + 1):
                return True
    for keyword in ("allOf", "anyOf", "oneOf"):
        branch = schema.get(keyword)
        if isinstance(branch, list):
            for child in branch:
                if _schema_declares_max_items(ctx, ctx.deref(child), depth + 1):
                    return True
    return False


@rule(
    "GEO003",
    name="feature-collection-missing-bbox",
    summary="Feature collection endpoint has no bbox filter",
    description=(
        "A GeoJSON FeatureCollection endpoint offers no spatial filter parameter, so "
        "every call is a full-table read that a GiST index cannot help with. A `bbox` "
        "query parameter is the cheapest possible way to make the index do the work."
    ),
    severity=Severity.WARNING,
    docs_url=docs.BBOX_QUERIES,
)
def feature_collection_missing_bbox(ctx: LintContext) -> Iterator[Finding]:
    for op in ctx.operations():
        if not op.is_feature_collection_endpoint():
            continue
        if op.is_knn_endpoint():
            # A proximity search is already spatially constrained by its anchor
            # point and radius; demanding a bbox on top would be noise.
            continue
        if op.parameter_names() & BBOX_PARAM_NAMES:
            continue
        yield emit(
            "GEO003",
            op.location,
            f"{op.method.upper()} {op.path} returns a FeatureCollection but accepts no "
            "bbox/extent filter.",
            "Add a `bbox` query parameter (minLon,minLat,maxLon,maxLat) and push it into "
            "an `ST_Intersects` predicate so the spatial index is used.",
        )


@rule(
    "GEO015",
    name="bbox-parameter-untyped",
    summary="bbox parameter is a bare string with no shape",
    description=(
        "The bbox parameter is declared as a plain string with no `pattern`, `format` or "
        "array schema. Clients then guess the separator and the axis order, and the "
        "server ends up parsing free text. Prefer an array of four numbers, or at minimum "
        "a documented regex."
    ),
    severity=Severity.WARNING,
    docs_url=docs.BBOX_QUERIES,
)
def bbox_parameter_untyped(ctx: LintContext) -> Iterator[Finding]:
    seen: set[str] = set()
    for op in ctx.operations():
        for location, param in op.parameters:
            name = str(param.get("name", "")).lower()
            if name not in BBOX_PARAM_NAMES or location in seen:
                continue
            schema = schema_of(param, ctx)
            if not type_includes(schema, "string"):
                continue
            if schema.get("pattern") or schema.get("format") or schema.get("enum"):
                continue
            seen.add(location)
            yield emit(
                "GEO015",
                location,
                f"bbox parameter `{param.get('name')}` on {op.method.upper()} {op.path} "
                "is an unconstrained string.",
                "Model it as `type: array, items: {type: number}, minItems: 4, maxItems: 6`, "
                "or give the string a `pattern` that pins the axis order.",
            )
