"""GitHub Actions workflow-command output (inline PR annotations)."""

from __future__ import annotations

from pathlib import Path

from ..config import Config
from ..linter import LintResult
from ..model import GITHUB_LEVELS


def _escape_property(value: str) -> str:
    return (
        value.replace("%", "%25")
        .replace("\r", "%0D")
        .replace("\n", "%0A")
        .replace(":", "%3A")
        .replace(",", "%2C")
    )


def _escape_message(value: str) -> str:
    return value.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")


def _relative(path: str) -> str:
    p = Path(path)
    try:
        p = p.resolve().relative_to(Path.cwd().resolve())
    except (ValueError, OSError):
        pass
    return p.as_posix()


def format_github(result: LintResult, config: Config) -> str:
    lines: list[str] = []
    for error in result.errors:
        lines.append(f"::error title=geojson-openapi-lint::{_escape_message(error)}")

    for finding in result.findings:
        level = GITHUB_LEVELS[finding.severity]
        title = _escape_property(f"{finding.rule_id} {finding.location}")
        file_name = _escape_property(_relative(finding.spec_path))
        message = _escape_message(
            f"{finding.message} {finding.remediation} See {finding.docs_url}"
        )
        lines.append(
            f"::{level} file={file_name},line={finding.line or 1},title={title}::{message}"
        )

    counts = result.counts()
    total = sum(counts.values())
    lines.append(
        f"::notice title=geojson-openapi-lint::Checked {len(result.specs)} spec(s), "
        f"{total} finding(s): {counts['error']} error, {counts['warning']} warning, "
        f"{counts['info']} info."
    )
    return "\n".join(lines) + "\n"
