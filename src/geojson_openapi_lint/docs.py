"""Deep links to the reference material each rule is derived from.

Every rule carries a ``docs_url`` so that a finding in CI is one click away
from an explanation of *why* the pattern matters, not just what tripped.
"""

from __future__ import annotations

SITE = "https://www.geospatial-api.com/"

PAGINATION = (
    "https://www.geospatial-api.com/core-geospatial-api-architecture-with-fastapi-postgis/"
    "spatial-pagination-cursor-strategies/"
)
SERIALIZATION = (
    "https://www.geospatial-api.com/core-geospatial-api-architecture-with-fastapi-postgis/"
    "geojson-vs-geoparquet-serialization/"
)
VERSIONING = (
    "https://www.geospatial-api.com/core-geospatial-api-architecture-with-fastapi-postgis/"
    "api-versioning-for-gis-endpoints/"
)
RESOURCE_MODELING = (
    "https://www.geospatial-api.com/core-geospatial-api-architecture-with-fastapi-postgis/"
    "spatial-resource-modeling-patterns/"
)
GEOMETRY_VALIDATION = (
    "https://www.geospatial-api.com/advanced-spatial-endpoint-implementation-data-contracts/"
    "strict-pydantic-validation-for-geometry/"
)
BBOX_QUERIES = (
    "https://www.geospatial-api.com/advanced-spatial-endpoint-implementation-data-contracts/"
    "bounding-box-spatial-index-queries/"
)
KNN = (
    "https://www.geospatial-api.com/advanced-spatial-endpoint-implementation-data-contracts/"
    "k-nearest-neighbor-routing-algorithms/"
)
OPENAPI_SCHEMA_GENERATION = (
    "https://www.geospatial-api.com/advanced-spatial-endpoint-implementation-data-contracts/"
    "openapi-schema-generation-for-spatial-types/"
)
BULK_UPLOADS = (
    "https://www.geospatial-api.com/advanced-spatial-endpoint-implementation-data-contracts/"
    "async-bulk-uploads-with-celery/"
)
TILE_CDN = (
    "https://www.geospatial-api.com/high-performance-caching-query-optimization/"
    "tile-generation-cdn-distribution/"
)
RATE_LIMITING = (
    "https://www.geospatial-api.com/securing-geospatial-apis-authentication-authorization/"
    "rate-limiting-geofence-and-tile-endpoints/"
)
