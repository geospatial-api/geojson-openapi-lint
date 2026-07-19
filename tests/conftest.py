"""Shared fixtures and helpers for the test suite.

Everything here builds specs in memory, so the tests never touch a network or a
database.
"""

from __future__ import annotations

import copy
from pathlib import Path
from typing import Any

import pytest
import yaml

from geojson_openapi_lint import Config, Spec, lint_spec

EXAMPLES = Path(__file__).resolve().parent.parent / "examples"

FEATURE_COLLECTION_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "type": {"type": "string", "enum": ["FeatureCollection"]},
        "features": {
            "type": "array",
            "items": {"$ref": "#/components/schemas/Feature"},
        },
    },
}

FEATURE_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "type": {"type": "string", "enum": ["Feature"]},
        "geometry": {
            "type": "object",
            "properties": {
                "type": {"type": "string", "enum": ["Point"]},
                "coordinates": {"$ref": "#/components/schemas/Position"},
            },
        },
    },
}

POSITION_SCHEMA: dict[str, Any] = {
    "type": "array",
    "items": {"type": "number"},
    "minItems": 2,
    "maxItems": 3,
}

DEFAULT_SCHEMAS: dict[str, Any] = {
    "FeatureCollection": FEATURE_COLLECTION_SCHEMA,
    "Feature": FEATURE_SCHEMA,
    "Position": POSITION_SCHEMA,
}


def make_document(
    paths: dict | None = None,
    schemas: dict | None = None,
    *,
    description: str = "Coordinates are WGS 84 (CRS84) in longitude, latitude order.",
    include_default_schemas: bool = True,
    **extra: Any,
) -> dict:
    """Build a minimal but valid OpenAPI 3.0 document."""
    components: dict[str, Any] = {}
    if include_default_schemas:
        components.update(copy.deepcopy(DEFAULT_SCHEMAS))
    if schemas:
        components.update(copy.deepcopy(schemas))
    document: dict[str, Any] = {
        "openapi": "3.0.3",
        "info": {"title": "Test API", "version": "1.0.0", "description": description},
        "paths": copy.deepcopy(paths or {}),
    }
    if components:
        document["components"] = {"schemas": components}
    document.update(copy.deepcopy(extra))
    return document


def make_spec(document: dict, filename: str = "spec.yaml") -> Spec:
    """Wrap a document dict in a :class:`Spec`, keeping YAML text for line lookups."""
    return Spec(data=document, path=filename, source_text=yaml.safe_dump(document, sort_keys=False))


def lint(document: dict, *, only: str | None = None, config: Config | None = None) -> list:
    """Lint a document, optionally restricted to a single rule."""
    if config is None:
        config = Config(select={only.upper()}) if only else Config()
    return lint_spec(make_spec(document), config)


def rule_ids(findings) -> list[str]:
    return [finding.rule_id for finding in findings]


def fires(document: dict, rule_id: str) -> bool:
    """True when ``rule_id`` produces at least one finding for the document."""
    return bool(lint(document, only=rule_id))


def geojson_response(schema_ref: str = "#/components/schemas/FeatureCollection",
                     media_type: str = "application/geo+json") -> dict:
    return {
        "200": {
            "description": "ok",
            "content": {media_type: {"schema": {"$ref": schema_ref}}},
        }
    }


@pytest.fixture
def examples_dir() -> Path:
    return EXAMPLES


@pytest.fixture
def bad_spec_path(examples_dir: Path) -> Path:
    return examples_dir / "bad-spec.yaml"


@pytest.fixture
def clean_spec_path(examples_dir: Path) -> Path:
    return examples_dir / "clean-spec.yaml"
