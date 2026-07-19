"""Rules about individual operations: KNN, tiles, rate limits, bulk ingest, media types."""

from __future__ import annotations

from collections.abc import Iterator

from .. import docs
from ..context import (
    GEOJSON_MEDIA_TYPES,
    GEOPARQUET_MEDIA_TYPES,
    LIMIT_PARAM_NAMES,
    RADIUS_PARAM_NAMES,
    LintContext,
)
from ..model import Finding, Severity
from ._helpers import (
    CACHE_HEADER_NAMES,
    CACHE_TEXT,
    JOB_TEXT,
    RATE_LIMIT_HEADER,
    RATE_LIMIT_TEXT,
    all_response_headers,
    operation_text,
    parameter_has_cap,
    response_headers,
)
from ._registry import emit, rule


@rule(
    "GEO009",
    name="knn-endpoint-unbounded",
    summary="Nearest-neighbour endpoint has no radius or result cap",
    description=(
        "A k-nearest-neighbour or proximity endpoint accepts no bounded `k`/`limit` and "
        "no bounded search radius. Without both, a query can walk the entire index: "
        "PostGIS will happily answer 'the 50000 nearest things' and the ordering operator "
        "cannot short-circuit."
    ),
    severity=Severity.WARNING,
    docs_url=docs.KNN,
)
def knn_endpoint_unbounded(ctx: LintContext) -> Iterator[Finding]:
    for op in ctx.operations():
        if not op.is_knn_endpoint():
            continue
        has_radius = any(
            str(param.get("name", "")).lower() in RADIUS_PARAM_NAMES
            and parameter_has_cap(ctx, param)
            for _location, param in op.parameters
        )
        has_cap = any(
            str(param.get("name", "")).lower() in LIMIT_PARAM_NAMES
            and parameter_has_cap(ctx, param)
            for _location, param in op.parameters
        )
        if has_radius and has_cap:
            continue
        missing = []
        if not has_cap:
            missing.append("a bounded result count (`k`/`limit` with a `maximum`)")
        if not has_radius:
            missing.append("a bounded search radius (`radius`/`max_distance` with a `maximum`)")
        yield emit(
            "GEO009",
            op.location,
            f"Nearest-neighbour endpoint {op.method.upper()} {op.path} is missing "
            + " and ".join(missing)
            + ".",
            "Cap both k and the search radius. A bounded radius lets the KNN operator "
            "stop early instead of scanning outward forever.",
        )


@rule(
    "GEO010",
    name="tile-endpoint-missing-cache-headers",
    summary="Tile endpoint documents no caching behaviour",
    description=(
        "Tile responses are the most cacheable thing a spatial API serves and the most "
        "expensive to regenerate. This endpoint declares no `Cache-Control`/`ETag` "
        "response header and says nothing about a TTL, so every CDN in front of it has "
        "to guess -- and most will guess 'do not cache'."
    ),
    severity=Severity.WARNING,
    docs_url=docs.TILE_CDN,
)
def tile_endpoint_missing_cache_headers(ctx: LintContext) -> Iterator[Finding]:
    for op in ctx.operations():
        if not op.is_tile_endpoint() or op.method != "get":
            continue
        headers = response_headers(ctx, op)
        if headers & CACHE_HEADER_NAMES:
            continue
        if CACHE_TEXT.search(operation_text(ctx, op)):
            continue
        yield emit(
            "GEO010",
            op.location,
            f"Tile endpoint {op.method.upper()} {op.path} declares no cache headers or TTL.",
            "Declare a `Cache-Control` (and ideally `ETag`) response header and document "
            "the TTL so the CDN can serve tiles without touching the origin.",
        )


@rule(
    "GEO011",
    name="expensive-endpoint-no-rate-limit",
    summary="Expensive spatial endpoint documents no rate limiting",
    description=(
        "Tile, geofence and proximity endpoints are trivially easy to hammer -- a single "
        "map pan issues dozens of requests. This operation documents no 429 response, no "
        "`RateLimit-*` headers and no throttling policy, so clients have no way to back "
        "off correctly and no way to know they are being shaped."
    ),
    severity=Severity.WARNING,
    docs_url=docs.RATE_LIMITING,
)
def expensive_endpoint_no_rate_limit(ctx: LintContext) -> Iterator[Finding]:
    for op in ctx.operations():
        if not op.is_expensive_spatial():
            continue
        if "429" in {str(code) for code in op.responses}:
            continue
        if any(RATE_LIMIT_HEADER.match(name) for name in all_response_headers(ctx, op)):
            continue
        if RATE_LIMIT_TEXT.search(operation_text(ctx, op)):
            continue
        yield emit(
            "GEO011",
            op.location,
            f"Expensive spatial endpoint {op.method.upper()} {op.path} documents no rate "
            "limiting.",
            "Document a `429` response with `Retry-After` and `RateLimit-*` headers so "
            "clients can back off instead of retrying into the failure.",
        )


@rule(
    "GEO013",
    name="synchronous-bulk-ingest",
    summary="Bulk ingest endpoint is synchronous",
    description=(
        "A bulk/batch ingest operation answers only with a synchronous 2xx. Loading a "
        "large geometry payload means parsing, validating, reprojecting and indexing -- "
        "work that routinely outlives an HTTP timeout. The fix is the 202 + job pattern: "
        "accept, enqueue, hand back a status URL."
    ),
    severity=Severity.WARNING,
    docs_url=docs.BULK_UPLOADS,
)
def synchronous_bulk_ingest(ctx: LintContext) -> Iterator[Finding]:
    for op in ctx.operations():
        if not op.is_bulk_ingest():
            continue
        codes = {str(code) for code in op.responses}
        if "202" in codes:
            continue
        if "location" in all_response_headers(ctx, op):
            continue
        if JOB_TEXT.search(operation_text(ctx, op)):
            continue
        yield emit(
            "GEO013",
            op.location,
            f"Bulk ingest endpoint {op.method.upper()} {op.path} responds synchronously "
            "(no 202 / job handle).",
            "Return `202 Accepted` with a job id and a status URL, and do the load on a "
            "worker queue such as Celery.",
        )


@rule(
    "GEO014",
    name="no-serialization-negotiation",
    summary="Feature collection offers no geo+json or GeoParquet representation",
    description=(
        "The collection is served as plain `application/json` only. Tagging the response "
        "`application/geo+json` tells geospatial clients what they are getting, and "
        "offering a columnar GeoParquet representation alongside it turns a "
        "multi-hundred-megabyte analytical export into a fraction of the bytes."
    ),
    severity=Severity.INFO,
    docs_url=docs.SERIALIZATION,
)
def no_serialization_negotiation(ctx: LintContext) -> Iterator[Finding]:
    for op in ctx.operations():
        if not (op.is_feature_collection_endpoint() or op.returns_collection()):
            continue
        media_types = {mt.lower() for _loc, _status, mt, _media in op.success_content()}
        if not media_types:
            continue
        if any(mt in GEOJSON_MEDIA_TYPES for mt in media_types):
            continue
        if any(mt in GEOPARQUET_MEDIA_TYPES for mt in media_types):
            continue
        if not op.is_feature_collection_endpoint():
            continue
        yield emit(
            "GEO014",
            op.location,
            f"{op.method.upper()} {op.path} serves features as "
            f"{', '.join(sorted(media_types))} only.",
            "Add `application/geo+json` for interoperability, and consider a GeoParquet "
            "representation for bulk/analytical consumers.",
        )
