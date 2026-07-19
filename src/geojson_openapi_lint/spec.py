"""Loading OpenAPI documents (JSON or YAML) and resolving local ``$ref``s."""

from __future__ import annotations

import json
import os
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import unquote

import yaml


class SpecError(Exception):
    """Raised when a spec cannot be read, parsed or is structurally unusable."""


def _unescape_pointer_token(token: str) -> str:
    return unquote(token).replace("~1", "/").replace("~0", "~")


def load_document(path: str | os.PathLike[str]) -> Any:
    """Parse a JSON or YAML document from disk.

    YAML is a superset of JSON, so YAML parsing is used for every extension
    except ``.json`` (where the stricter, faster JSON parser gives better error
    messages).
    """
    p = Path(path)
    try:
        text = p.read_text(encoding="utf-8")
    except OSError as exc:
        raise SpecError(f"cannot read {p}: {exc}") from exc
    return parse_document(text, filename=str(p))


def parse_document(text: str, filename: str = "<string>") -> Any:
    suffix = Path(filename).suffix.lower()
    try:
        if suffix == ".json":
            return json.loads(text)
        return yaml.safe_load(text)
    except (json.JSONDecodeError, yaml.YAMLError) as exc:
        raise SpecError(f"cannot parse {filename}: {exc}") from exc


@dataclass
class Spec:
    """An OpenAPI document plus the helpers rules need to walk it."""

    data: dict
    path: str = "<string>"
    source_text: str = ""
    _line_cache: dict[str, int] = field(default_factory=dict, repr=False)

    # ------------------------------------------------------------------
    # construction
    # ------------------------------------------------------------------
    @classmethod
    def from_file(cls, path: str | os.PathLike[str]) -> Spec:
        p = Path(path)
        data = load_document(p)
        if not isinstance(data, dict):
            raise SpecError(f"{p}: top level of an OpenAPI document must be a mapping")
        try:
            text = p.read_text(encoding="utf-8")
        except OSError:  # pragma: no cover - already read once above
            text = ""
        spec = cls(data=data, path=str(p), source_text=text)
        spec.validate_shape()
        return spec

    @classmethod
    def from_text(cls, text: str, filename: str = "<string>") -> Spec:
        data = parse_document(text, filename)
        if not isinstance(data, dict):
            raise SpecError(f"{filename}: top level of an OpenAPI document must be a mapping")
        spec = cls(data=data, path=filename, source_text=text)
        spec.validate_shape()
        return spec

    def validate_shape(self) -> None:
        if "openapi" not in self.data and "swagger" not in self.data:
            raise SpecError(
                f"{self.path}: not an OpenAPI document "
                "(no top-level 'openapi' or 'swagger' key)"
            )
        if "swagger" in self.data and "openapi" not in self.data:
            raise SpecError(
                f"{self.path}: Swagger 2.0 documents are not supported; "
                "convert to OpenAPI 3.0 or 3.1 first"
            )
        paths = self.data.get("paths")
        if paths is not None and not isinstance(paths, dict):
            raise SpecError(f"{self.path}: 'paths' must be a mapping")

    # ------------------------------------------------------------------
    # $ref resolution
    # ------------------------------------------------------------------
    def resolve_ref(self, ref: str) -> Any:
        """Resolve a local JSON pointer such as ``#/components/schemas/Point``.

        External refs (anything not starting with ``#/``) are not fetched -- the
        linter is strictly offline -- and resolve to ``None``.
        """
        if not isinstance(ref, str) or not ref.startswith("#"):
            return None
        pointer = ref[1:]
        if pointer.startswith("/"):
            pointer = pointer[1:]
        node: Any = self.data
        if pointer == "":
            return node
        for raw_token in pointer.split("/"):
            token = _unescape_pointer_token(raw_token)
            if isinstance(node, dict):
                if token not in node:
                    return None
                node = node[token]
            elif isinstance(node, list):
                try:
                    node = node[int(token)]
                except (ValueError, IndexError):
                    return None
            else:
                return None
        return node

    def deref(self, node: Any, _seen: frozenset[str] | None = None) -> Any:
        """Follow ``$ref`` chains until a concrete node is reached.

        Sibling keys next to a ``$ref`` (legal in OpenAPI 3.1) are merged over
        the target. Reference cycles resolve to ``{}`` rather than recursing.
        """
        seen = _seen or frozenset()
        if not isinstance(node, dict) or "$ref" not in node:
            return node
        ref = node["$ref"]
        if not isinstance(ref, str) or ref in seen:
            return {}
        target = self.resolve_ref(ref)
        if target is None:
            return {}
        resolved = self.deref(target, seen | {ref})
        siblings = {k: v for k, v in node.items() if k != "$ref"}
        if siblings and isinstance(resolved, dict):
            merged = dict(resolved)
            merged.update(siblings)
            return merged
        return resolved

    # ------------------------------------------------------------------
    # traversal helpers
    # ------------------------------------------------------------------
    @property
    def paths(self) -> dict:
        paths = self.data.get("paths") or {}
        return paths if isinstance(paths, dict) else {}

    @property
    def component_schemas(self) -> dict:
        components = self.data.get("components") or {}
        if not isinstance(components, dict):
            return {}
        schemas = components.get("schemas") or {}
        return schemas if isinstance(schemas, dict) else {}

    def iter_component_schemas(self) -> Iterator[tuple[str, str, dict]]:
        """Yield ``(location, name, schema)`` for every ``components/schemas`` entry."""
        for name, schema in self.component_schemas.items():
            if isinstance(schema, dict):
                yield f"components.schemas.{name}", name, schema

    # ------------------------------------------------------------------
    # best-effort line lookup, used by SARIF / GitHub annotations
    # ------------------------------------------------------------------
    def line_for(self, location: str) -> int | None:
        """Guess a 1-based line number for a dotted location.

        This is a heuristic: it scans the raw source forward looking for each
        location token in order. It never throws, and returns ``None`` when the
        document was not loaded from text.
        """
        if not self.source_text:
            return None
        if location in self._line_cache:
            return self._line_cache[location]
        tokens = [t for t in _location_tokens(location) if t]
        lines = self.source_text.splitlines()
        cursor = 0
        found: int | None = None
        for token in tokens:
            needle = token.strip()
            if not needle:
                continue
            for idx in range(cursor, len(lines)):
                if needle in lines[idx]:
                    cursor = idx + 1
                    found = idx + 1
                    break
        self._line_cache[location] = found or 1
        return self._line_cache[location]


def _location_tokens(location: str) -> list[str]:
    """Split ``paths./features.get.parameters[2]`` into searchable tokens."""
    tokens: list[str] = []
    buf = ""
    depth = 0
    for ch in location:
        if ch == "[":
            depth += 1
            continue
        if ch == "]":
            depth -= 1
            continue
        if depth:
            continue
        if ch == "." and buf and not buf.endswith("/"):
            tokens.append(buf)
            buf = ""
            continue
        buf += ch
    if buf:
        tokens.append(buf)
    return [t for t in tokens if t not in {"", "."}]
