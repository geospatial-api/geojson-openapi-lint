"""Small predicates shared by several rules."""

from __future__ import annotations

import re
from collections.abc import Iterator
from typing import Any

from ..context import LintContext, Operation

NUMERIC = (int, float)

CACHE_HEADER_NAMES = {
    "cache-control",
    "etag",
    "expires",
    "surrogate-control",
    "age",
    "last-modified",
}
RATE_LIMIT_HEADER = re.compile(r"^(x-)?ratelimit", re.IGNORECASE)
CACHE_TEXT = re.compile(r"(cache|ttl|max-age|s-maxage|cdn|immutable|etag)", re.IGNORECASE)
RATE_LIMIT_TEXT = re.compile(r"(rate[- ]?limit|throttl|quota|requests? per (second|minute|hour))",
                             re.IGNORECASE)
JOB_TEXT = re.compile(r"(job|task|async|queue|celery|accepted|status url|polling)", re.IGNORECASE)


def has_number(schema: Any, key: str) -> bool:
    return isinstance(schema, dict) and isinstance(schema.get(key), NUMERIC) and not isinstance(
        schema.get(key), bool
    )


def schema_of(node: Any, ctx: LintContext) -> dict:
    schema = ctx.deref(node.get("schema")) if isinstance(node, dict) else None
    return schema if isinstance(schema, dict) else {}


def parameter_has_cap(ctx: LintContext, param: dict) -> bool:
    """True when a parameter declares an upper bound (``maximum`` / enum / const)."""
    schema = schema_of(param, ctx)
    if has_number(schema, "maximum") or has_number(schema, "exclusiveMaximum"):
        return True
    if isinstance(schema.get("enum"), list) and schema["enum"]:
        return True
    if "const" in schema:
        return True
    for keyword in ("allOf", "anyOf", "oneOf"):
        branch = schema.get(keyword)
        if isinstance(branch, list):
            for child in branch:
                resolved = ctx.deref(child)
                if isinstance(resolved, dict) and (
                    has_number(resolved, "maximum") or has_number(resolved, "exclusiveMaximum")
                ):
                    return True
    return False


def response_headers(ctx: LintContext, op: Operation) -> set[str]:
    names: set[str] = set()
    for _location, _status, response in op.success_responses():
        headers = response.get("headers")
        if isinstance(headers, dict):
            names.update(str(k).lower() for k in headers)
    return names


def all_response_headers(ctx: LintContext, op: Operation) -> set[str]:
    names: set[str] = set()
    for response in op.responses.values():
        resolved = ctx.deref(response)
        if isinstance(resolved, dict):
            headers = resolved.get("headers")
            if isinstance(headers, dict):
                names.update(str(k).lower() for k in headers)
    return names


def operation_text(ctx: LintContext, op: Operation) -> str:
    """Everything textual attached to an operation, for keyword heuristics."""
    parts = [op.summary_text]
    for _location, param in op.parameters:
        parts.append(str(param.get("description") or ""))
        parts.append(str(param.get("name") or ""))
    for _location, _status, response in op.success_responses():
        parts.append(str(response.get("description") or ""))
    for response in op.responses.values():
        resolved = ctx.deref(response)
        if isinstance(resolved, dict):
            parts.append(str(resolved.get("description") or ""))
    extensions = " ".join(
        f"{k}={v}" for k, v in op.raw.items() if isinstance(k, str) and k.startswith("x-")
    )
    parts.append(extensions)
    return " ".join(parts)


def iter_descriptions(ctx: LintContext) -> Iterator[tuple[str, str]]:
    """Yield ``(location, text)`` for every description/summary in the document."""
    info = ctx.spec.data.get("info")
    if isinstance(info, dict) and isinstance(info.get("description"), str):
        yield "info.description", info["description"]
    for op in ctx.operations():
        for key in ("summary", "description"):
            value = op.raw.get(key)
            if isinstance(value, str):
                yield f"{op.location}.{key}", value
        for location, param in op.parameters:
            value = param.get("description")
            if isinstance(value, str):
                yield f"{location}.description", value
        for location, _status, response in op.success_responses():
            value = response.get("description")
            if isinstance(value, str):
                yield f"{location}.description", value
    for location, schema in ctx.iter_schemas():
        for key in ("title", "description"):
            value = schema.get(key)
            if isinstance(value, str):
                yield f"{location}.{key}", value


def numeric_array(value: Any) -> list[float] | None:
    """Return ``value`` as a list of floats when it is a flat numeric array."""
    if not isinstance(value, (list, tuple)) or not 2 <= len(value) <= 4:
        return None
    out: list[float] = []
    for item in value:
        if isinstance(item, bool) or not isinstance(item, NUMERIC):
            return None
        out.append(float(item))
    return out


def iter_examples(schema: dict) -> Iterator[Any]:
    for key in ("example", "default"):
        if key in schema:
            yield schema[key]
    examples = schema.get("examples")
    if isinstance(examples, list):
        yield from examples
    elif isinstance(examples, dict):
        for entry in examples.values():
            if isinstance(entry, dict) and "value" in entry:
                yield entry["value"]
            else:
                yield entry


def context_name(location: str) -> str:
    """The trailing identifier of a location, used for name-based heuristics."""
    trimmed = location.split("[")[0]
    return trimmed.rsplit(".", 1)[-1] if "." in trimmed else trimmed
