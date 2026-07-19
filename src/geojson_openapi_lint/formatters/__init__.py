"""Output formatters."""

from __future__ import annotations

from ..config import Config
from ..linter import LintResult
from .github import format_github
from .json_output import format_json
from .pretty import format_pretty
from .sarif import format_sarif

FORMATTERS = {
    "pretty": format_pretty,
    "json": format_json,
    "sarif": format_sarif,
    "github": format_github,
}

FORMAT_CHOICES = tuple(FORMATTERS)


def render(result: LintResult, config: Config, fmt: str, *, color: bool = False) -> str:
    """Render a lint result in the requested format."""
    try:
        formatter = FORMATTERS[fmt]
    except KeyError as exc:  # pragma: no cover - argparse guards this
        raise ValueError(f"unknown output format: {fmt}") from exc
    if formatter is format_pretty:
        return format_pretty(result, config, color=color)
    return formatter(result, config)


__all__ = [
    "FORMATTERS",
    "FORMAT_CHOICES",
    "format_github",
    "format_json",
    "format_pretty",
    "format_sarif",
    "render",
]
