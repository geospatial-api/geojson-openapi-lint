"""Document-level rules: coordinate reference systems and API versioning."""

from __future__ import annotations

import re
from collections.abc import Iterator

from .. import docs
from ..context import VERSION_IN_MEDIA_TYPE, VERSION_IN_PATH, LintContext
from ..model import Finding, Severity
from ._registry import emit, rule

EPSG_CODE = re.compile(r"(?:EPSG[:\s/]*|urn:ogc:def:crs:EPSG::)(\d{4,6})", re.IGNORECASE)
WGS84_MENTION = re.compile(r"(4326|CRS84|WGS[\s-]*84)", re.IGNORECASE)
CRS_MENTION = re.compile(r"(coordinate reference system|\bcrs\b|\bsrid\b|\bsrs\b)", re.IGNORECASE)


@rule(
    "GEO005",
    name="crs-not-declared",
    summary="Coordinate reference system is never pinned down",
    description=(
        "GeoJSON is defined in WGS 84 (CRS84) and the `crs` member was removed from the "
        "spec, so a document that ships geometry without saying which datum it is in "
        "leaves consumers guessing. Worse is a document that mentions a projected EPSG "
        "code without explaining where the conversion happens: metres and degrees look "
        "identical to a JSON schema."
    ),
    severity=Severity.INFO,
    docs_url=docs.GEOMETRY_VALIDATION,
)
def crs_not_declared(ctx: LintContext) -> Iterator[Finding]:
    text = ctx.full_text()
    has_geometry = any(
        ctx.schema_looks_geojson(schema, name)
        for _location, name, schema in ctx.spec.iter_component_schemas()
    ) or any(op.is_feature_collection_endpoint() for op in ctx.operations())
    if not has_geometry:
        return

    codes = set(EPSG_CODE.findall(text)) - {"4326"}
    if codes:
        listed = ", ".join(f"EPSG:{code}" for code in sorted(codes))
        yield emit(
            "GEO005",
            "info",
            f"Document references non-WGS84 coordinate systems ({listed}) alongside "
            "GeoJSON payloads.",
            "GeoJSON bodies must be WGS 84 (CRS84). Document where reprojection happens, "
            "or expose the projected data through a separate, clearly-typed media type.",
        )
        return

    if not WGS84_MENTION.search(text) and not CRS_MENTION.search(text):
        yield emit(
            "GEO005",
            "info",
            "Geometry is exposed but no coordinate reference system is documented "
            "anywhere in the spec.",
            "State explicitly that coordinates are WGS 84 / CRS84 (EPSG:4326) in "
            "`info.description` or on the geometry schemas.",
        )


@rule(
    "GEO012",
    name="api-not-versioned",
    summary="No API version in the path, server URL or media type",
    description=(
        "Nothing in the document identifies an API version: no `/v1` path prefix, no "
        "versioned server URL, no versioned media type. Spatial contracts change more "
        "often than people expect -- axis order fixes, precision changes, new geometry "
        "types -- and without a version there is no way to ship the change without "
        "breaking every existing client at once."
    ),
    severity=Severity.WARNING,
    docs_url=docs.VERSIONING,
)
def api_not_versioned(ctx: LintContext) -> Iterator[Finding]:
    for path in ctx.spec.paths:
        if VERSION_IN_PATH.search(str(path)):
            return

    servers = ctx.spec.data.get("servers")
    if isinstance(servers, list):
        for server in servers:
            if isinstance(server, dict) and VERSION_IN_PATH.search(str(server.get("url", ""))):
                return

    for op in ctx.operations():
        media_types = [mt for _loc, _status, mt, _media in op.success_content()]
        media_types += [mt for _loc, mt, _media in op.request_content()]
        if any(VERSION_IN_MEDIA_TYPE.search(mt) for mt in media_types):
            return

    yield emit(
        "GEO012",
        "paths",
        "No API version is expressed in any path, server URL or media type.",
        "Prefix routes with `/v1` (or negotiate a versioned media type) before the first "
        "consumer integrates -- retrofitting a version is far more disruptive.",
    )
